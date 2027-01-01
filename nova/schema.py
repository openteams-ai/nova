"""Record types: the object model, as data.

A record type is a JSON document, versioned and approved like a workflow (change control ``kind = "type"``). A pack
or module ships the first versions in ``types/*.json``; an organization changes them from the UI (``/types``). Every
record the hub writes is checked against its type, whoever writes it: a person's form, an automation, an agent's
answer that becomes a record, an engine calling the API.

    id = "Observation"            # the record type (a module's own: Document, Folder)
    label = "Result"
    plural = "Results"
    instead_of = { page-changed = "notice-changed" }   # JSON: "instead_of": {"page-changed": "notice-changed"}. For a type under
                                  #   another whose module's workflow starts on that type's events (an event of a type is one
                                  #   of the types it extends too, so both would start): the workflow named first is not
                                  #   started for its records, by an event, a schedule or by hand, and the second, its own, runs
                                  #   in its place, on the same event of this type (``record.updated:<this type>``). The types
                                  #   under it keep it. A run already under way goes on (core 1.94; ``_check_instead_of``)
    key = "LAB"                   # its records' keys, counted per type: LAB-1, LAB-2... (one to eight capital letters
                                  #   and digits, starting with a letter). Given when a record is made and never
                                  #   changed; work on the record shows it. None set: taken from the label (Result:
                                  #   RES). Once records carry it, the type keeps it, and no other type may take it.
    # key = { from = "client.code" }   # or: a key taken from a record it points at, as a Client's code starts its
                                  #   engagements' keys: WEB-1, WEB-2 (a client coded WEB), OPS-1 (one coded OPS). "from"
                                  #   is a required reference field of the type, a dot, and the field of the record it
                                  #   points at that holds the code (marked ``key_code = true`` there). A record that points at
                                  #   another client is keyed anew in that write (WEB-2 becomes OPS-2), and its old key
                                  #   still finds it. The types under it share the key
    [number]                      # optional: a number of its own the hub gives each record once, in a series with no
    field = "number"              #   gaps (a document number). A string field, not required: the hub writes it, and
                                  #   nobody else (no person, workflow or import) does
    pattern = "TW-{year}-{seq:04}"  # {seq} once ({seq:04}: at least four digits); {year} and {month} of its date; between
                                  #   them letters, digits and - / . _. Each year (or month) the pattern names counts
                                  #   from 1 again
    date = "issued_on"            #   the date field it reads (default: the type's date); a record numbered by its date
                                  #   keeps that date
    when = ["sent"]               #   given by the write that puts the record in one of these states (default: when it
                                  #   is made). A numbered record keeps its number and is never converted into another
                                  #   type: no number is skipped or given twice
    scope = "account"             #   optional: a required reference to one type; each record it names has a series of
                                  #   its own, counting from 1. A numbered record keeps it. A number is then unique only
                                  #   within its scope, so a record is found by its key, not by its number alone
    [package]                     # optional, on a type under the core Folder: a folder that governs what is below it. Each
                                  #   lifecycle state of the folder is in one of four holds: ``editable`` (the usual grants),
                                  #   ``locked`` (what is below changes only by a run about the folder itself), ``frozen`` (by
                                  #   no one) and ``let_go`` (it no longer governs: the records below follow their own
                                  #   workflows again). While it governs, the records below of the ``contents`` types have
                                  #   their own workflows suspended and their own state moved only by the folder's.
                                  #   ``own_workflows`` lists the editable states in which they follow their own all the
                                  #   same, so each is worked on, reviewed and moved by itself while the folder is made. One
                                  #   signature on it (``signed``, one of its signature meanings) covers a manifest of all of
                                  #   them (each with the version and hash it had); ``sign_before`` lists the states (frozen
                                  #   or let go) that only a current signature lets it into
    contents = ["Section", "Page"]
    editable = ["drafting"]
    locked = ["review"]
    frozen = ["closed"]
    let_go = ["released"]
    own_workflows = ["drafting"]
    signed = "approved"
    sign_before = ["released"]
    [members]                     # optional: its records say in fields of their own who is in each, and what these come to is
                                  #   the record's limit on seeing (nova/limits.py), which is set in no other way. Each lists its
                                  #   members (people and agents) in
    field = "members"             #   this member field (a list), and the records of the types that name it in [access] (and
                                  #   their parts) are seen only by those members and by who holds an override role. Reading
                                  #   still needs the data class: membership only narrows. ``override``: roles that reach every
                                  #   record of the type. ``restricted``: a boolean field; only a record with it true is limited
                                  #   (the others stay open to every reader), else every record is. The scope record itself is
                                  #   seen by its members and the override roles only (a family of scope types is allowed)
    override = ["auditor"]
    restricted = "private"
    # roles = "reach_roles"       # a field (a list, ``people = true``) of each scope record naming roles that reach that
                                  #   record alone, and what falls under it: the override of one record, where
                                  #   ``override`` is the override of every record of the type
    [access]                      # optional, on a type that is not a scope: the required reference (one value, not a list)
    scope = "client"              #   that names the scope record its records fall under (one hop: a scope is never itself
                                  #   under [access], and a part takes its owner's scope with no [access] of its own)
    scheme = "restricted"           # its access scheme: who may view, create, edit, delete and move its records (the overlay's ``access.schemes``)
    subject = false               # true: work is about records of this type (Client, Matter)
    strict = true                 # refuse top-level keys no field declares (one a record already holds, unchanged, still saves)
    # object_references = true    # its references are held as {"reference": "Type/id"} whoever wrote them (a form
                                  #   sends the plain text); a placeholder's {{record.client.reference}} reads one shape
    date = "effectiveDateTime"    # the path that dates a record (charts and lists sort by it, newest first). A date
                                  #   or date and time field says the same itself ("date": true), which is how shipped
                                  #   types say it; the key is for a date inside an object or a list
    flag = "interpretation.0.text"  # a path whose value is shown as a flag beside a record in a list (abnormal,
                                  #   high, overdue...): a choice in the tone its field's ``tones`` give it
    flag_tones = { critical = ["HH"], normal = ["N"] }   # how a flag's own codes read (a flag that is not a choice):
                                  #   critical | normal | abnormal; the words any trade uses read as they say
    version = "revision"          # the field (a number or text of one value) its readers number its versions by: a
                                  #   record that pins one names the version it keeps by it ("revision 4"), not by the
                                  #   hub's own count of its writes
    title = "{name}[ (born {birthDate})]"   # how a record is named: field (or base field) values; [...] is optional
    short_title = "{name}"        # how it is named where a name travels on screen (tab title, breadcrumbs, headings,
                                  #   tooltips, notices): leave out an identifier that belongs only on the record itself
    parent = "parent"             # a reference field to the same type: its records form a tree (pages under pages, folders);
                                  #   ``parent = "owned_by"``: the owners are the tree (a parent's children, and theirs), the
                                  #   types of one family walk it as one and a widget's ``via = "owned_by"`` reads everything below
    owner = "Project"             # the type (or list of types: ["Space", "DocumentFolder"], its own kind among them for a
                                  #   tree) of the one record that owns each of its records: a task's project, a
                                  #   page's space or page. Every record of it has exactly one, never none and
                                  #   never one of another type: the core adds a required reference field to it,
                                  #   ``owned_by`` (a field of that name in the type only labels it). Owned records are
                                  #   listed and searched as any are. Changing the owner is one tracked change
                                  #   (``record.owner_changed``). It is the default source of ``key = { from = "owner" }``
                                  #   (the code of the root owner, up the chain: NOVA-42) and of
                                  #   ``workflow = { id = ..., from = "owner" }`` (the workflow the owner, or the nearest
                                  #   owner up the chain that lists some, chooses). A type under it may name some of its
                                  #   owners, never others.
    hidden = true                 # with owner: its records are reached only through their owner, in its page (no list or
                                  #   create of its own). An allergy or a visit is part of its client, a visit note part
                                  #   of its visit. Never the type's own kind. A hidden record stays with the owner it was
                                  #   made for.
    part_of = "subject"           # (older) a reference field (or base field) naming the one record that owns it:
                                  #   ``owner`` and ``hidden = true`` in one, over a field of your own. A record that merely
                                  #   refers to another (a result to the order it answers) links to it instead: ``rel`` on
                                  #   the reference field.
    [navigator]                   # with a tree: a second navigation column, its tops (spaces) and the open one's tree
    tops = "Spaces"               #   what the records at the top of the tree are called
    hide = ["archived"]           #   lifecycle states left out of it (a record in one still shows when it is open)
    contact = "email"             # a message sent to a record of it goes to this field's address (copied onto the
                                  #   message when it is queued); a table names one per channel, { fax = "fax" }. A
                                  #   message on such a channel to a record with no address there is refused
    followers = ["owner", "reviewer"]   # member fields: the people in them follow its records without asking
                                  #   (nova/following.py): a move, a comment or a change by someone else sends each
                                  #   one notice, counting repeats, naming the record by its key and never the values
    assignee = "keeper"           # a member field of one value: the field that says who has the record already, so it is
                                  #   the record's assignee (nova/assignees.py) and there are never two. A type that names
                                  #   none loses nothing: every record has an assignee, kept by the core. Also said by the
                                  #   field itself ("assignee": true), which is how shipped types say it
    due = "due"                   # a date or datetime field of one value: when a record is due (a date: by the end of that
                                  #   day). Past it, it is urgent to whoever has it until it is finished (nova/given.py).
                                  #   Also said by the field itself ("due": true)
    totals = [{ label = "Estimate", measure = "sum(estimate)" }]   # what its page adds up over every record under it, at every
                                  #   level (nova/under.py): sum(), min() or max() of the field of that name in whatever types
                                  #   have it, a number, or for min() and max() a date
    change_kind_by = { fields = ["keeper"], roles = ["admin"] }   # only a member named in one of these member fields
                                  #   (as the record stands) or holding one of these roles changes a record's kind
                                  #   (``Hub.change_kind``, to another kind of its family with the same lifecycle,
                                  #   while no run is open on it); a type that says nothing leaves it to whoever writes
                                  #   it. A type under it keeps the rule
    made_by = { workflow = "monthly-check", says = "the monthly check makes each month's batch" }   # JSON: a table of two strings
                                  # only that workflow makes a record of it: no page offers New for it (Start, a
                                  #   folder's "+", a list's Create), its create form says who makes one, and a person
                                  #   or an agent outside a run makes none (``Hub.create_record``). Not inherited
    pattern_field = "blank"       # a yes/no field: a record of it with the box ticked is only a pattern to make others from,
                                  #   so a step's broad source (``type:Type``) leaves it out (``record:`` and ``tree:`` still
                                  #   read it); a type under it keeps the rule (core 1.37)
    agent_drafts = true           # whoever has a record may ask an agent to write a draft of it beside them (nova/agent_drafts.py):
                                  #   the person still has it and finishes it, and the agent gets no right by it
    one_file = true               # it holds one file: one attachment field, a single file at a plain path (not a list,
                                  #   not inside a list, a table or an object). A type under it keeps the rule and adds no
                                  #   second attachment field, and cannot say false: the file of another goes in its own
                                  #   record, linked (core 1.42)
    space = true                  # its records are spaces: what the organization keeps its work in, above everything it
                                  #   holds (``Hub.space_types``), so it has no owner. What a space holds are the types that
                                  #   name it as an owner. Its page is the outline of what each holds. A type under it is one too
    [keep]                        # an agent's answer is kept as a record of this type (nova/keep.py): the markdown
    text = "body"                 #   or text field the answer goes in, and the text an agent is given framed,
    title = "title"               #   the string field its first heading names, and (optional) the member field
    by = "owner"                  #   that is the person keeping it
    layout = "page"               # "record" (the default) or "page": its formatted text is the page, read first, with
                                  #   the other fields and the controls in a bar above it, and edited in place
    alert = false                 # show active records of this type in a banner on the subject's page
    active = "record.status != 'inactive'"   # which records are current (a condition over ``record``)
    order = 10                    # where it sits on a subject's page

    [[field]]
    name = "status"               # the key in the record, unless ``path`` says where (``code.text``, ``name.0.family``)
    type = "choice"               # string text markdown number decimal boolean date datetime choice member reference
                                  #   attachment json object list table
    choices = ["preliminary", "final", "amended"]
    # labels = { amended = "Corrected" }   # a choice's words where its code is not words (AMB = "In office")
    # tones = { amended = "attention" }    # how a choice reads where it is shown as a lozenge (the type's flag, in
                                  #   a list and beside its title): waiting | active | attention | done | ended; one
                                  #   it gives none reads as a state of that word does (quiet where the hub has none)
    # choices_from = "services"   # in place of choices and labels: a provider of the pack's (pack.py PROVIDERS) gives
                                  #   both ([{value, label}]) as the organization has them now; a form offers them, and
                                  #   a value it no longer gives is kept (catalog _with_provided_choices)
    required = true

    [[field]]
    name = "subject"
    type = "reference"            # {"reference": "Client/<id>"} or "Client/<id>"
    target = ["Client"]
    rel = "subject"               # the link written for it; ``subject`` makes it what the record is about
    # pin = true                  # keeps the version and hash of what it refers to, as they were when it was given:
                                  #   {"reference", "version", "sha256"}. A signature on this record covers what it
                                  #   pins; it is not signed while a pin is behind, and only "Use version M" (repin)
                                  #   moves one on. One field (``list = true`` for several), not a path through a list
    # back = "Planned from here"  # how the link reads from the record it names: that record's page lists, under
                                  #   these words, the records that name it here; this record shows it beside its title
    # fact = true                 # shown among a subject's headline facts
    # match = true                # with the name, how a second registration of the same subject is noticed
    # identifier = true           # what people name a record by (a string of one value: a document's number,
                                  #   SOP-014): [[SOP-014]] in a page's text links the record, the search box opens it.
                                  #   Not unique: of several, the one changed last that the reader may find
    # key_code = true             # a required string of one value: the code that starts the keys of the records a type
                                  #   keys ``from`` this one (WEB for WEB-12). One to eight capital letters and digits,
                                  #   starting with a letter; no two records share one, and it is never a type's key or
                                  #   the organization's code. Writing it claims it at once. It changes only while no record
                                  #   is keyed by it
    # made_from = "name"          # with key_code, which then need not be required: left empty, the code is made from that field
                                  #   (Website: WEB, Customer portal: CP, WEB2 where it is taken), and a record from before the
                                  #   field was there gets one when the first record is keyed by it (``nova/codes.py``)
    # scheme = "restricted"         # a field of its own scheme: only who may view that scheme sees it (on every
                                  #   page, list, export and history), only who may edit it sets it. The type's scheme
                                  #   still says who sees the record exists, lists it and creates it.
    # people = true               # a list (or a string) whose values name roles or members by id (who is to sign
                                  #   it off): each is shown by its name, a role's as the role's, never its id
    # show = "record.x != 'y'"    # shown on a record only while the condition holds of it (show = false: never);
                                  #   the value is kept
    # by = "move"                 # who writes it: anyone (the default); "workflow", only a workflow step (stock on
                                  #   hand; a field inside one is the workflow's too), off every form; "move", only a
                                  #   lifecycle move that asks for it (and a workflow): a later step's decision, so not
                                  #   on the create or edit form, refused in a plain edit, and what a signed move
                                  #   decided stays as it was signed. Neither is required
    # note = true                 # with by = "workflow": the workflow's note on the record, not what the record says
                                  #   (the record whose work traces itself on it, how that ended, a running total). A
                                  #   signature does not cover it: writing it leaves the signature on this version.
                                  #   One field, not a pin, a stamp or a path through a list; a table's column only a
                                  #   workflow writes (its by or its table's) may be one too, left out of each row
    # rank = true                 # a string field that keeps the record's place in a manual order (``nova/ranks.py``):
                                  #   written by dragging (``Hub.place_record``, POST /records/<T>/<id>/place), one
                                  #   record at a time, and read by a view's list or board with ``order = "rank"``.
                                  #   One a type; not required (a record not yet placed comes last); with show = false
                                  #   it is on no page
    # section = true              # a reference to the record it is listed under (a view's ``sections``). Like the rank
                                  #   and where it is kept, that is where it is, not what it says: a write of nothing
                                  #   else makes no version, and no signature covers it (``place_paths``)
    # same = "site"               # a reference to one record whose target must share a scope with this record: the
                                  #   record it names has the same ``site`` (a field of both types, a reference or
                                  #   a plain value) as this one. Checked by every write that adds the reference or
                                  #   changes the scope, whoever writes; one kept from before is taken as it was
    # default = "today"           # what a new record's form starts the field with: "today" (a date or datetime field: the
                                  #   organization's today) or "me" (a member field: whoever is making the record, when a
                                  #   person). The form only: a record made another way takes what it is given, and
                                  #   an edit shows what the record holds
    # change_by = { fields = ["lead"], roles = ["admin"] }
                                  # once the record exists, only a member named in one of these fields of the record
                                  #   (as it stood before the write) or holding one of these roles changes this field;
                                  #   a record made with it, a workflow's own write and Nova itself are not limited
    # empty = "As its level sets" # what leaving it empty means, where that is not "nothing": a form's empty choice
                                  #   says it (an optional choice's blank card, a yes or no left unset, a number's
                                  #   placeholder). A value something else fills in later says so here

    [[field]]
    name = "file"
    type = "attachment"           # one stored file: {"blob": <sha256>, "name", "contentType", "size"}
    [[field]]
    name = "text"
    type = "text"
    from_file = "file"            # filled with the words of the file in ``file`` when one is attached (a document,
                                  #   a text file, a PDF's text layer), unless the same write gives it. A picture or
                                  #   a scan has no words here: the field is left as it was, for an agent that can see
                                  #   (a step's ``file:<field>`` context) or a person

    [[field]]
    name = "file"
    type = "attachment"
    office = true                 # an OpenDocument file here (.odt, .ods, .odp) is edited together in the browser,
                                  #   in the office suite, by people who may write the record and while
                                  #   its lifecycle does not lock it; each save is a new version of the record. A
                                  #   file in an attachment field without it opens to read only
    # attach = false              # its file is not attached, or made blank, by hand on the record's page: its workflow
                                  #   makes it (it is still edited in the office suite, with office)
    # accept = ["docx", "pdf"]    # the kinds of file it takes, by extension: a write that names a new file of another
                                  #   kind is refused, in words (a file kept from before still saves)

    [[field]]
    name = "amount"
    type = "decimal"              # an exact number (money, a quantity, a rate): kept to ``scale`` places, rounded half
    scale = 2                     #   up as it is written (12.345 is 12.35), never a float: 0.10 + 0.20 is 0.30. At most
    # unit = "%"                  #   15 digits. ``unit``: a few characters shown beside it (also on a number). min and
    min = 0                       #   max are exact too. JSON gives it as its text ("12.30")

    [[field]]
    name = "lines"
    type = "table"                # rows of the same columns (the lines of an order, a log): each row checked as its
    min_rows = 1                  #   columns say ("Lines, row 2: Amount is required"); at most max_rows (1000)
    [[field.column]]              # a column is a field of one value: string text number decimal boolean date datetime
    name = "item"                 #   choice member reference. It has no path of its own (it is at lines.*.item: a
    type = "reference"            #   reference column links as a reference field does); a table's ``by``, data class
    target = ["Part"]             #   and path are said of the table. A column may say by = "workflow": only a
                                  #   workflow writes it (what came in against an order's line), off every form and
                                  #   tool; by hand each row's values stay as they were, but for a row taken out.
                                  #   Such a column (or one of a table only a workflow writes) may be a note (note =
                                  #   true): a signature covers each row without it, so what a workflow counts on an
                                  #   approved record's rows leaves its approval on this version
    [[field.column]]
    name = "amount"
    type = "decimal"
    scale = 2
    required = true

    # (no new check is taken on a proposed type, #768: a rule is a gate of the workflow)
    [[check]]                     # a rule every write keeps, whoever writes (a person, the API, an agent, a workflow,
    when = "record.status != 'draft'"   # a convert; a pack upgrade carries records over as they were): what ``must``
    must = "record.amount == sum(record.lines.*.amount)"   # hold while ``when`` does (none: always), over the record
    message = "the amount is the sum of its lines"         # by its fields' names and ``today``; ``message`` says why
                                  #   not. A record's check reads only the record (parts: a move's check, below)

    [lifecycle]                   # optional: the states a record moves through
    field = "status"              # the field that holds the state; its choices are the states
    initial = "preliminary"
    # locked = ["final"]          # people change nothing but the state (its own workflow still writes it)
    # final = ["entered"]         # nothing changes it, no one (a workflow, an upgrade, a signature's move), and no move
                                  #   leaves it (``from = ["*"]`` does not match it)
    # terminal = ["amended"]      # the work on a record is finished here. It says neither that nothing may change it (final) nor
                                  #   that no move leaves it: one that is moved on is open again. A state no move leaves is
                                  #   listed. A type with a workflow of its own lists only the values that workflow, or a kind's own, has no state for
    # progress = { waiting = "todo" }   # the column of a board of several types a state is in (todo, doing, done), where
                                  #   what it is otherwise is wrong: the first is to do, a finished, a final and the one in use are done, the rest are in progress
    # uncounted = ["wont-do"]     # of the states the work is finished in, those in which it was never done: left out of how far the
                                  #   work above it is (``Hub.under``)
    # gone = ["discarded"]        # a record put aside: locked, no move leaves it, and it is left out of trees, outlines,
                                  #   the navigator and a package's contents and counts; it is still a record (it opens
                                  #   by its link, its history shows, nothing deletes it)
    # drop_revision = { from = ["amended"], only_by = { roles = ["admin"] } }   # a revision opened by mistake is dropped: the
                                  #   version in use is the record again, and what was written stays in its history
                                  #   (``Hub.drop_revision``; ``clear``: notes emptied with it; ``label``: its words)
    # abandoned = { amended = "final" }   # where a record goes when the work moving it is cancelled: a move of its
                                  #   own, with no transition written for it; a state named as its own target stays
    [[lifecycle.transition]]      # a move people make by hand
    from = ["final"]
    to = "amended"
    # label = "Amend"             # the move's words (default: the state it goes to, in words)
    # asks = ["conclusion"]       # fields the move's screen asks for, written in the same move
    # requires = ["conclusion"]   # fields that must be set once it has moved (whoever moves it, a workflow too);
                                  #   the type's own field rules check what they hold
    # sign = "Approved"           # the mover signs it with this meaning (a person: an agent never signs)
    # stamp = ["amended_by", "amended_on"]   # fields the move sets as it is made, in its own write (a signature
                                  #   that makes it covers them): a member field to who made it (for a workflow's
                                  #   move, whoever did the step), a date to today, a time to now. Nothing else
                                  #   writes them (an import that brings a record in as it was aside); none is
                                  #   asked for, a list or the state field
    # writes = "<module>.<writes>"   # code that works out fields the move writes, in its own write (so a signature
                                  #   that makes it covers them): WRITES in a pack's or module's pack.py, given the
                                  #   record as it would be once moved (a move made by hand). Not loaded, it refuses
    # today = ["amended_on"]      # dates it asks for that its screen starts at the organization's today while the
                                  #   record holds none: the mover may change them (one a mover may not: stamp)
    # only_by = { fields = ["owner"], roles = ["admin"], escalation = true }   # a person makes it only if named in one of
                                  #   these member fields (as the record stands before the move) or holding one of these
                                  #   roles (escalation: or the organization's escalation_role group); a
                                  #   workflow's own move and Nova itself are not limited. The refusal names who may
    # by = "workflow"             # not by hand: see below
    # [[lifecycle.transition.check]]   # the move is made only while this holds, whoever makes it (a person, a
    # must = "count(parts.Point.*, it.record.status != 'closed') == 0"   # workflow, a signature): a condition over
    # message = "every review point is closed"   # the record as it would be once moved, ``today``, and its parts:
                                  #   ``parts.<part type>`` is a list of {record, signed}, ``signed`` the meanings of
                                  #   the part's current signatures (``'Reviewed' in it.signed``); and the records that
                                  #   point at it: ``linked.<type>.<its reference field>``, the records of that type
                                  #   whose field (one reference, or a list's ``list.*``) names this one, each
                                  #   {record, signed} too (``count(linked.Task.project.*, it.record.status != 'done')``).
                                  #   Both are read for the hub, whatever the mover may see; the refusal says only the
                                  #   message. A task whose move it refuses is not done
    # [[lifecycle.transition.check]]   # or code, for a rule a condition cannot say (one that reads the organization's
    # code = "<module>.<check>"   #   settings): CHECKS in a pack's or module's pack.py, which says what does not
                                  #   hold itself (no must or message; when still limits it). Not loaded, it refuses
    # [lifecycle.labels]          # a state's words, where its code is not words: onleave = "On leave"

A type that names its own workflow (``workflow``) lists the values its state field takes and the moves people make
by hand. The moves that workflow makes are its edges (``nova/states.py``), not written here: read with its
workflow in force, the type has them as moves by the workflow (``CatalogMixin._with_workflow_moves``), and the
workflow's states carry their own words and tone. What the two may not both say is checked by
``catalog.lifecycle_fit``. A transition ``by = "workflow"`` is still the type's to write for a move no edge of its
own workflow makes (one made from outside its own run: another workflow's, or a signature's ``moves_to``), for a move
from a value its workflow has no state for, and for a move it attaches ``asks``, ``requires``, ``sign``, ``stamp``,
``confirm`` or a ``check`` to: an edge making that move keeps what the row says.

**A record carries its workflow from creation** (``records.workflow``, in its ``meta.workflow`` too): the id, never a
version, so a new version of that workflow is its own as ever. A type that names another workflow later, or none, changes
only the records made from then on: those there are keep theirs, its open work goes on, and ``Hub.type_for(type, record)`` is
the type as that record has it, with the ``when`` and ``again`` the type gave that workflow while it named it. A record that
holds none (made before records held one, or while its type named none) follows the workflow its type names, and is given it
by the hub, with no new version (``Hub.give_workflows``). A workflow its records follow is not retired; where a module or an
overlay takes one away, a record with no run of it under way follows its type's again.

A type may leave the choice of that workflow to a scope record: ``workflow = { id = "<default>", from =
"<reference field>.<choice field>" }``. The reference field names the scope record (a client), and its choice field
lists the workflows the records pointing at it may follow (``choices = ["engagement-simple", "engagement-review"]``).
Each choice, and the default, must be an approved workflow about the type, written as states and edges, that uses only
values of the type's state field, starts where the type starts and fits it (``catalog.lifecycle_fit``); a state two of
them share has the same label and tone in both. A record is given the one chosen for it when it is
made. When its scope record chooses another workflow, or the record moves to a scope that does, its open run is stopped
(with the reason on the track), it is given the new workflow, and that starts where the record is (``Hub._hand_over``);
a type keyed from the same scope (``key = { from }``) also keys the record anew in that write: both happen, or neither.
It is refused, in words, when the new workflow has no state for where the record is. A workflow a scope lists, or a
record follows, is not retired.

A path may use ``*`` for every item of a list (``participant.*.actor``).

Screens. A record has any number of screens, each under a name: what a form shows, in what tabs and order. Three names are
the actions, ``create``, ``edit`` and ``view``; the rest are whatever the organization needs (``triage``, ``sign-off``). A type
draws one for itself alone (``screen``: its id, the actions it is shown for in ``on``, its tabs) or takes one that several types
share, a definition of its own (``nova/screens.py``), in ``screens``: a name and the shared screen it means.

    "screens": {"create": "case-intake", "edit": "case-intake", "sign-off": "case-sign-off"}

A name has one screen. With none for an action, its form shows every field. Which screen has a name on a record is asked of the
hub (``CatalogMixin.screen_for``), never of the type.

Inheritance. A type may extend another (``extends = "<Type>"``): one of the core's base types, or any type of the
hub. The core ships abstract base types (``nova/base/*.json``: ``Subject``, ``Booking``, ``Page``) that say what the
core and its modules need from a record, and nothing about any organization. A type that extends one says which of its fields
holds each of the base's fields:

    id = "Appointment"
    extends = "Booking"           # the core's calendar, free slots and booking.book now handle it
    [base]                        # which of its fields holds each of the base type's fields
    reason = "description"        # its own field (same name: nothing to say; absent: the base field is inherited)
    subject = "client"           # a reference to a type that extends the base's target (Client extends Subject)
    with = "participants"         # references to member types give the members' ids
    cancelled = { when = "record.status in ['cancelled', 'noshow']" }   # a condition, for a true/false field
    # name = ["given", "family"]  # several fields: their words, in order (read only)
    # contact = false             # an optional base field it does not keep
    [[field]]                     # a field of the base's repeated with no type: it says only what it changes
    name = "kind"
    label = "Sort of visit"

The core reads such a record only through ``project`` (the base fields, as the base declares them) and writes one
through ``compose``. That is the contract between core and pack (``contract.py`` exports it as Avro schemas).

A type may extend any of the hub's own types as well: a module's, the organization's or an overlay's. A chain runs from a
type that extends nothing (so is under ``Record``, the root of every type) or a core base, through at most eight
types counting from Record, and never loops; a module's types extend only
the core's, the module's own and those of the modules it requires. A type under another is its parent and more: its
definition is its parent's as in force, with what it says itself merged in.

    id = "Party"                  # abstract: no records of its own; the types under it have them
    abstract = true
    extends = "Subject"
    scheme = "parties"
    key = "PTY"                   # shared: a person's and an organization's keys are PTY-1, PTY-2, ...
    [[field]]
    name = "name"
    [[field]]
    name = "email"

    id = "Person"
    extends = "Party"
    [[field]]                     # a field of its own
    name = "birth_date"
    type = "date"
    [[field]]                     # one of its parent's, narrowed: it says only what it changes
    name = "email"
    required = true

- Fixed, the parent's: [base], lifecycle, [number], [package],
  part_of, hidden, parent, strict, subject, active, date, flag, [members] and [access]. A type under it that says one
  otherwise is refused. (``object_references`` is its own when it says it, else its parent's.)
- Added to: its fields, checks, signatures (each a meaning of its own), links (each a rel of its own) and unique keys
  come after its parent's.
- Narrowed: a field named as one of its parent's says only what it changes. It may make it required, give fewer
  choices (not of the lifecycle's field), a tighter min, max, max_length, min_rows or max_rows, fewer roles, a target
  that is under the parent's (the type itself, where the parent's takes the parent), and its own label and help. Its type, path,
  list, data class, by, pin, rel, with, live, scale, unit, required_unless and columns stay. So it is with a field the core base
  gives and none of its parents writes. A field it narrows stands where its parent has it.
- Its own when it says one, else its parent's: workflow (the one that walks its records: a kind of record that walks a
  workflow of its own, over the same lifecycle states, names it; the parent's workflow, and a scope's choice of one,
  do not apply to it), summary, title, short_title, order, layout, navigator, alert, its
  screens (one of the same id, or for the same name, replaces the parent's; a parent's screen it keeps, shared or not, gets a
  last tab, its label, of the fields it adds) and key. A type that sets no key shares its parent's, and so
  the counter its records' keys are given from.
- Narrowed: ``owner``: a type under it names some of its parent's owners (a subset), never others.
- Narrowed: the lifecycle's moves (``_lifecycle_narrowed``). A ``[lifecycle]`` of only ``transition`` and
  ``abandoned`` names moves of its parent's by their labels: a move it drops (``drop = true``), leaves to its workflow
  (``by = "workflow"``) or makes from fewer states (``from``) is so for its records, on their pages and boards; it may
  say where cancelled work leaves a state the parent's ``abandoned`` leaves out, list more ``terminal`` states, and hold back a move its own workflow
  makes with checks of its own (``_workflow_move_checked``). The states, locks and words stay.
- Never inherited: id, label, plural and slug (each from its own id when it says none), and abstract.

A tree of kinds. A base that names a ``parent`` (``Page``) makes one tree of every type under it. Each type keeps its
own data class, lifecycle, key and workflow (under a base, each is the top of its own family), and holds the tree
field through its own ``parent`` field, which may point at any type under the base: a type says which in its
``target``. The tree, a record's children and its ancestors, the navigator, and ``[[Title]]`` links run across the
kinds, and a reader sees a kind's pages only if they may read its data class, never as a count or a gap. One type
gives the tree's tops (``[navigator] tops``); the others say only ``hide = [states]``, their own. A type under such a
base is laid out as a page unless it says ``layout = "record"``, and a search or count on the base takes in the kinds
the reader may read.

``abstract = true``: nothing creates a record of the type; the types under it have the records (those it had before
it became abstract stay, and change only by moving under it). Naming a type (a reference's target, a view, a data
class, a workflow's record) takes in every type under it, its family. A family shares its key and counter, its
number's series (``[number]`` is the top type's), each unique key across the family of the type that set it, and
its ids; a record moved to another type of its family keeps its key and number.
"""

from __future__ import annotations

import difflib
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import NamedTuple

from . import definitions, remarks, type_keys
from . import decimals, expr, ranks
from .workflows import NAMED_EDITORS, NAMED_MEMBERS, DefinitionError

TYPE_ID = re.compile(r"[A-Za-z][A-Za-z0-9\-]*")
# A type's key: the start of its records' keys (ENG-12, ENG-3), as a Jira project's key starts its issues'.
TYPE_KEY = re.compile(r"[A-Z][A-Z0-9]{0,7}")
_KEY_SMALL_WORDS = {"a", "an", "and", "of", "or", "the", "to", "for", "in", "on"}


def default_key(label: str) -> str:
    """The key of a type that does not set one, from its label: a word's first three letters (Engagement: ENG), or the
    first letter of each word (Change order: CO), a word with digits in it whole (Q4 plan: Q4P)."""
    plain = "".join(c for c in unicodedata.normalize("NFKD", label or "") if not unicodedata.combining(c))
    words = [w for w in re.split(r"[^A-Za-z0-9]+", plain) if w and w.lower() not in _KEY_SMALL_WORDS]
    if len(words) == 1:
        key = words[0][:3].upper()
    else:
        key = "".join(w.upper() if any(c.isdigit() for c in w) else w[0].upper() for w in words[:4])[:8]
    key = key.lstrip("0123456789")  # a key starts with a letter (2024 file: F)
    return key or "REC"


def new_key(label: str) -> str:
    """The key a new type is offered: a name of one word of two to four letters whole (Deal: DEAL), any other as ``default_key`` has it.
    A type that is there and sets none keeps ``default_key``: its records are counted under that."""
    plain = "".join(c for c in unicodedata.normalize("NFKD", label or "") if not unicodedata.combining(c)).strip()
    return plain.upper() if re.fullmatch(r"[A-Za-z][A-Za-z0-9]{1,3}", plain) else default_key(label)


# A ``[number]`` pattern: {seq} once, {year} and {month} of the record's date, and between them these characters only.
NUMBER_TOKEN = re.compile(r"\{(year|month|seq(?::0([1-9]))?)\}")
NUMBER_TEXT = re.compile(r"[A-Za-z0-9\-/._]*")


def number_reads_date(pattern: str) -> bool:
    """Whether a ``[number]`` pattern names its record's date ({year} or {month})."""
    return any(m.group(1) in ("year", "month") for m in NUMBER_TOKEN.finditer(pattern))


def number_series(pattern: str, d: date | None) -> str:
    """The series a number of this pattern dated ``d`` is counted in: the pattern with its year and month filled in
    ("TW-{year}-{seq:04}" on 2026-03-04: "TW-2026-{seq}"). Each series counts from 1."""
    def fill(m):
        return {"year": f"{d.year:04d}" if d else "", "month": f"{d.month:02d}" if d else ""}.get(m.group(1), "{seq}")
    return NUMBER_TOKEN.sub(fill, pattern)


def render_number(pattern: str, d: date | None, seq: int) -> str:
    """The ``seq``-th number of its series ("TW-{year}-{seq:04}", 2026-03-04, 12: "TW-2026-0012")."""
    def fill(m):
        if m.group(1) == "year":
            return f"{d.year:04d}"
        if m.group(1) == "month":
            return f"{d.month:02d}"
        return str(seq).zfill(int(m.group(2) or 1))
    return NUMBER_TOKEN.sub(fill, pattern)


def number_in_series(series: str, number) -> int | None:
    """The place of ``number`` in ``series`` (``number_series``), or None when it is not one of the series'."""
    if not isinstance(number, str):
        return None
    head, _, tail = series.partition("{seq}")
    m = re.fullmatch(re.escape(head) + r"([0-9]{1,18})" + re.escape(tail), number)
    return int(m.group(1)) if m else None


FIELD_TYPES = {"string", "text", "markdown", "number", "decimal", "boolean", "date", "datetime", "choice", "member",
               "reference", "attachment", "json", "object", "list", "table"}
# a field's kind of value in the words a person reads (never the raw id): the one mapping every page uses
FIELD_TYPE_WORDS = {"string": "Short text", "text": "Long text", "markdown": "Formatted text", "number": "Number",
                    "decimal": "Amount", "boolean": "Yes or no", "date": "Date", "datetime": "Date and time",
                    "choice": "One of a list", "member": "A person", "reference": "A link to a record",
                    "attachment": "A file", "json": "Structured data", "object": "Structured data", "list": "A list",
                    "table": "A table of rows"}


def field_type_words(f: dict | str | None) -> str:
    """A field's kind of value in words ("Short text", "A person"); a field that holds several says so (several)."""
    typ = f.get("type") if isinstance(f, dict) else f
    kind = FIELD_TYPE_WORDS.get(str(typ), str(typ or ""))
    return kind + (" (several)" if isinstance(f, dict) and f.get("list") and typ != "list" else "")


# what a table's column may be: one plain value in each row
COLUMN_TYPES = ("string", "text", "number", "decimal", "boolean", "date", "datetime", "choice", "member", "reference")
MAX_ROWS = 1000
RESERVED = {"resourceType", "id", "meta"}
BY = ("anyone", "workflow")
FIELD_BY = (*BY, "move", "account")  # a field's: also the lifecycle move that asks for it (``by = "move"``), and the account a
# member's record is kept in step with (``by = "account"``: only a base type of the core's says it, ``nova/people.py``)
OPS = ("create", "edit", "view")   # what a screen is shown for (a transition names its own screen)
BESIDE = "beside"   # and the name of the screen of cards drawn after a record's content, which holds widgets only (#770)
SCREEN_ID = re.compile(r"[a-z][a-z0-9-]*")
BASE_DIR = Path(__file__).parent / "base"
ROOT = "Record"  # every record type is a Record
COPIED_FROM = "made_from"  # the field of the base types Page and SavedView that says what a copy was made from (``Hub.create_record``)
VIEW_BASE = "SavedView"   # the core base of the one type the organization's views are of (nova/view_records.py)
MEMBER_BASE = "OrganizationMember"  # the core base of the record kept for each member (``nova/people.py``)
FIELD_PATH = re.compile(r"[A-Za-z][A-Za-z0-9_]*(\.[A-Za-z][A-Za-z0-9_]*)*")  # keys only: what a store can range over


class SchemaError(ValueError):
    def __init__(self, problems: list[str]):
        super().__init__("; ".join(problems))
        self.problems = problems


class Members(NamedTuple):
    """``[members]`` of a scope type: the member field listing who is in a record (``field``, a list of members), the
    roles that reach every record of the type (``override``) and the optional boolean field that limits a record
    (``restricted``: only a record with it true is limited; None: every record is). ``path`` and ``restricted_path``:
    where those fields are in a record. ``roles``: the optional field of a record listing roles that reach that record
    alone (``roles_path``: where it is)."""
    field: str
    override: tuple = ()
    restricted: str | None = None
    path: str = ""
    restricted_path: str | None = None
    roles: str | None = None
    roles_path: str | None = None


@dataclass
class Screen:
    """One screen of a record as what draws it reads it: tabs, each a label and the names of the fields on it. A type's own
    (``RecordType.own_screen``: no title) and one that several types share (``nova/screens.py``) read the same."""
    id: str
    title: str = ""
    summary: str = ""
    tabs: list[dict] = field(default_factory=list)  # [{"label", "fields": [names]}]
    source: str = ""
    of_type: str = ""   # a screen of its own: the record type it is for (its text's ``for``)
    shows: bool | None = None   # whether it is a page rather than a form (``shows``); None: written before there was the key
    suggested: tuple = ()   # the names a shipped one is meant to be shown for (its text's ``as``: ``nova/screen_rows.py``)
    drawn: bool = False   # made from what a type drew, whose tabs without a label stay without one (``screen_rows``)

    @property
    def fields(self) -> list[str]:
        """The names of the fields on it, in its order."""
        return list(dict.fromkeys(n for t in self.tabs for n in tab_names(t)))


@dataclass
class RecordType:
    id: str
    label: str
    plural: str
    data_class: str                 # the id of the access scheme its records are in (the key is ``scheme``)
    fields: list[dict] = field(default_factory=list)
    subject: bool = False
    agent_drafts: bool = False      # an agent may write a draft beside whoever has a record (``nova/agent_drafts.py``)
    space: bool = False             # its records are spaces: what the organization keeps its work in, above everything it holds
    strict: bool = True
    object_references: bool = False  # its references are held as {"reference": "Type/id"}, whoever writes them
    date: str | None = None
    flag: str | None = None
    flag_tones: dict = field(default_factory=dict)  # a flag's value (lower case) -> critical | normal | abnormal
    version: str | None = None  # the path of the field its readers number its versions by (a document's revision)
    alert: bool = False
    active: str | None = None
    order: int = 100
    lifecycle: dict | None = None
    summary: str = ""
    source: str = ""
    signatures: list[dict] = field(default_factory=list)  # [{meaning, roles, states}]: who signs it, and for what
    abstract: bool = False   # nothing creates a record of it; the types under it have them (a core base type, say)
    dropped_notes: tuple = ()  # names of notes the type no longer has: a signature leaves what a record still holds there out
    dropped_signatures: tuple = ()   # meanings a type above it signs and its own records never do (``drop``): a workflow they share asks none of them
    extends: str | None = None   # the type it extends: its parent, a core base type or one of the hub's
    base_map: dict = field(default_factory=dict)   # base field -> {"fields": [own field names]} or {"when": expr}
    title: str | None = None  # how a record of it is named: "{name}", "{start}[ {reason}]"
    short_title: str | None = None  # how it is named in navigation (tab title, crumbs, headings, tooltips); else title
    key: str = ""  # the start of its records' keys (ENG-12): set, or default_key(label); none when keyed ``key_from``
    key_from: dict | None = None  # key = { from = "client.code" }: {field, path, code, target}: _check_key_from
    screens: dict = field(default_factory=dict)  # id -> {"id", "on": [ops], "tabs": [{"label", "fields": [names]}]}: its own
    shared_screens: dict = field(default_factory=dict)  # name -> the id of the shared screen (``nova/screens.py``) it means
    screen_adds: dict = field(default_factory=dict)  # name -> the tabs that end a shared screen it takes from its parent: the
    #   fields it and the types between add
    parent: str | None = None  # the path of a reference to its own type: its records form a tree
    owner: dict | None = None  # {"field", "path", "target", "hidden"}: ``owner = ...``: the types that may own a record
    #   of it and the required reference field (``owned_by``) that names which does
    links: list[dict] = field(default_factory=list)  # [{rel, label, to, many, help, back}]: links a person may make
    slug: str = ""  # a part's segment in its address under its owner (/clients/7f3a/line-items/b147); else its plural
    navigator: dict | None = None  # {"tops": words, "hide": [states]}: a second navigation column for the tree
    layout: str = "record"   # "page": its formatted text is the page, with its fields and controls in a bar above
    contact: dict = field(default_factory=dict)  # {channel or "*": path}: where a message to a record of it goes
    followers: list[str] = field(default_factory=list)  # paths of the member fields whose people follow its records
    assignee: str | None = None  # the path of the member field that says who has a record, where its type has one for it
    due: str | None = None  # the path of the date or datetime field that says when a record of it is due
    totals: list[dict] = field(default_factory=list)  # {"label", "fn", "field"}: what its page adds up over the records under it
    change_kind_by: dict | None = None  # {"fields": paths, "roles": role ids}: who changes a record's kind (``Hub.change_kind``)
    keep: dict | None = None  # {"text", "title", "by": paths}: an agent's answer is kept as one (_check_keep)
    making: object = field(default=None, repr=False, compare=False)   # what else a new record is asked (``gates.Making``)
    made_by: dict | None = None  # {"workflow", "says"}: only that workflow makes a record of it (``_check_made_by``)
    pattern_field: str | None = None  # the path of the yes/no field that marks a record as a pattern (``_check_pattern_field``)
    instead_of: dict = field(default_factory=dict)  # {workflow id: the workflow that runs in its place for its records}: what it
    #   and the types above it say (``_check_instead_of``, ``Hub.runs_instead``)
    says_instead_of: dict = field(default_factory=dict)  # the part of ``instead_of`` its own text says
    stands_by_workflow: tuple = ()  # those of ``says_instead_of`` that a workflow says and no text (``nova/workflow_says.py``)
    workflow: dict | None = None  # {"id", "when", "again", "from"}: the workflow a new record of it starts, about it
    #   (_check_workflow); with "from" ("<reference field>.<choice field>") "id" is the default, and each record
    #   follows the one its scope record chooses (``Hub.type_for``)
    bare_lifecycle: dict | None = None  # its lifecycle before its workflow's moves were merged in (``_with_workflow_moves``)
    on_version: int | None = None  # the version of its workflow whose moves it has, when that is not the one in force: a record's
    #   run finishes on the version it started on (``Hub.type_for``)
    as_named: RecordType | None = field(default=None, repr=False, compare=False)  # for the type as a record that carries another
    #   workflow has it (``Hub.type_for``): the type itself, with the workflow it names
    lent: "RecordType | None" = None  # the type as written, which names no states, where ``lifecycle`` is the one an earlier
    # version of it said, for a workflow written beside that one (``CatalogMixin._as_before``)
    walks: bool = True  # whether the workflow whose moves it has holds any work or automation: a run of one that holds none would do nothing
    says_none: bool = False  # the version of the workflow whose moves it has lists ``"signatures": []`` in a state
    states_by: str | None = None  # the workflow whose states it has, all and only, in place of its own (``catalog.takes_states``);
    #   then nothing it says of a state is in it, and ``written`` is the type as it was before
    written: RecordType | None = field(default=None, repr=False, compare=False)
    unique: list[list[str]] = field(default_factory=list)  # keys (field names) no two of its records share (_check_unique)
    number: dict | None = None  # [number]: {field, path, pattern, date (a field's name, or None), when, scope,
    #   scope_path}: _check_number
    unmerged: tuple | None = None  # (package, signatures) as they were before a workflow's states were read into them
    package: dict | None = None  # [package]: {contents, editable, locked, frozen, let_go, own_workflows, signed, sign_before, hold}: _check_package
    members: Members | None = None  # [members]: it is a scope: its records list who is in them (_check_members)
    access: str | None = None  # [access] scope: the reference field naming the scope record its records fall under
    checks: list[dict] = field(default_factory=list)  # [[check]]: {when, must, message, parts}: every write keeps them
    ancestors: tuple = ()  # the types above it, its parent first, up to the core base type at the root (if any);
    #   never Record, which every type is under (``is_a``)
    base: str | None = None  # the core base type at the root of its chain: what project and compose read it through
    base_last: tuple = ()  # the names of the core base's fields that the type right under it does not write: they stand after its
    #   own fields, in the base's order, on every type of the chain
    doc: dict = field(default_factory=dict, repr=False, compare=False)  # its definition merged with its parents'
    chain: tuple = field(default=(), repr=False, compare=False)  # ((id, version, sha), ...): itself and its parents

    @property
    def part_of(self) -> dict | None:
        """``{"field", "path", "target"}``: where the records are kept, for a type whose records are reached only through
        that one (``owner`` with ``hidden``); None for any other type. The older ``part_of = "<field>"`` is read into ``owner``."""
        kept = self.owner
        return {k: kept[k] for k in ("field", "path", "target")} if kept and kept["hidden"] else None

    def own_screen(self, name: str) -> Screen | None:
        """The screen of its own under a name: the one shown for that action, else the one of that id. A shared screen may have the
        name instead, so what draws a form asks the hub (``CatalogMixin.screen_for``)."""
        sc = next((s for s in self.screens.values() if name in s["on"]), None) if name in OPS else self.screens.get(name)
        return Screen(id=sc["id"], tabs=sc["tabs"]) if sc else None

    @property
    def screen_names(self) -> list[str]:
        """The names its records' screens are under: the actions first, then the others as its text gives them."""
        said = [*(op for s in self.screens.values() for op in s["on"]), *(i for i in self.screens if i not in OPS),
                *self.shared_screens]
        return [*(op for op in OPS if op in said), *(n for n in dict.fromkeys(said) if n not in OPS)]

    def own_field_name(self, name: str) -> str | None:
        """What it calls the field a screen names: a field of its own, or a base field's by what holds it (``subject``)."""
        return _own_name(name, {f["name"] for f in self.fields}, self.base_map)

    @property
    def depth(self) -> int:
        """How many types lie between Record and it, itself and a core base type included (a type that extends
        nothing is 1: Record itself is 0 and is never in ``ancestors``, every type being under it)."""
        return 0 if self.id == ROOT else len(self.ancestors) + 1

    def is_a(self, base: str) -> bool:
        """Whether its records may stand where ``base`` is asked for: itself, any type above it, or any record."""
        return base in ("*", ROOT) or base == self.id or base in self.ancestors

    def signature(self, meaning: str) -> dict | None:
        return next((g for g in self.signatures if g["meaning"] == meaning), None)

    def field(self, name: str) -> dict | None:
        return next((f for f in self.fields if f["name"] == name), None)

    def link(self, rel: str) -> dict | None:
        """The link a person may make from a record of it, by its rel: one it declares, or one of its reference fields
        (``{rel, label, to, many, field}``: made by filling in the field, never by hand)."""
        own = next((x for x in self.links if x["rel"] == rel), None)
        if own:
            return own
        f = next((f for f in self.references if f["rel"] == rel), None)
        return {"rel": rel, "label": f["label"], "to": list(f["target"]), "many": bool(f.get("list")) or "*" in f["path"],
                "field": f["name"], "help": f.get("help", ""), "back": f.get("back") or ""} if f else None

    def allowed_links(self) -> list[dict]:
        """Every link a record of it may have: its reference fields', then those it declares to be made by hand."""
        seen, out = set(), []
        for x in [*(self.link(f["rel"]) for f in self.references), *self.links]:
            if x["rel"] not in seen:
                seen.add(x["rel"])
                out.append(x)
        return out

    @property
    def scheme(self) -> str:
        """The access scheme its records are in: its own, else its parent's."""
        return self.data_class

    def field_class(self, f: dict) -> str:
        """The data class that guards a field's value: its own, else the type's."""
        return f.get("data_class") or self.data_class

    @property
    def classed_fields(self) -> list[dict]:
        """The fields whose own data class differs from the type's: those some readers of the record do not see."""
        return [f for f in self.fields if f.get("data_class") and f["data_class"] != self.data_class]

    @property
    def unsearched(self) -> list[dict]:
        """The fields that say ``"search": false``: no search finds a record by what they hold."""
        return [f for f in self.fields if f.get("search") is False]

    @property
    def id_of_words(self) -> bool:
        """Whether a record's id is made of what people wrote (a view's, of its title), so that somebody could guess it. One they may not open
        is then refused as an id that is nobody's is (``Hub.closed_refusal``). Other ids are random, or are everybody's to read (a member's,
        a group's, a definition's)."""
        return self.is_a(VIEW_BASE)

    @property
    def code_field(self) -> dict | None:
        """The field marked ``key_code``: the code that starts the keys of the records keyed from this one's."""
        return next((f for f in self.fields if f.get("key_code")), None)

    @property
    def references(self) -> list[dict]:
        """Its reference fields, a table's reference columns among them (at their paths: lines.*.item)."""
        return [f for f in self.fields + self.cells() if f["type"] == "reference"]

    def cells(self) -> list[dict]:
        """Its tables' columns as fields at their paths in the record (``lines.*.amount``), each naming its table."""
        return [{**c, "path": f"{t['path']}.*.{c['name']}", "table": t["name"],
                 "by": "workflow" if c.get("by") == "workflow" else t["by"], "data_class": t.get("data_class")}
                for t in self.fields if t["type"] == "table" for c in t["columns"]]

    @property
    def graphs(self) -> list[dict]:
        """The references to its own records that never lead back to where they start (``graph``), a table's columns
        among them."""
        return [f for f in self.fields + self.cells() if f.get("graph")]

    @property
    def graph_groups(self) -> list[dict]:
        """The graph references by the words they are shown under: the fields that share them are walked as one
        (a lot built from lots, and a lot split off another, are both traced as what it came from). Each: ``down``,
        ``up``, ``fields`` and their ``rels``."""
        out: dict[tuple, dict] = {}
        for f in self.graphs:
            g = out.setdefault((f["graph"]["down"], f["graph"]["up"]),
                               {"down": f["graph"]["down"], "up": f["graph"]["up"], "fields": [], "rels": []})
            g["fields"].append(f)
            if f["rel"] not in g["rels"]:
                g["rels"].append(f["rel"])
        return list(out.values())

    def top_keys(self) -> set[str]:
        kept = {self.lifecycle["path"].split(".")[0]} if self.states_by else set()   # (the core's own, where no field holds it)
        return {f["path"].split(".")[0] for f in self.fields} | RESERVED | kept

    def states(self) -> list[str]:
        return list((self.lifecycle or {}).get("states") or [])

    def state_of(self, rec: dict | None):
        """The lifecycle state ``rec`` is in: a record filed before its type had a lifecycle holds none, and is in the
        first one. None for a type with no lifecycle."""
        if not self.lifecycle:
            return None
        st = first(rec, self.lifecycle["path"])
        return self.lifecycle.get("initial") if st is None else st

    @property
    def only_aside(self) -> bool:
        """Whether its lifecycle only puts a record aside: its first state, and the ``gone`` ones, nothing between. Such a
        record goes through no stages: it is there, or it was put aside. Its page draws no workflow strip and no status
        until it is put aside, and lists and searches leave out the ones that are."""
        lc = self.lifecycle or {}
        return bool(lc.get("gone")) and set(lc.get("states") or []) == {lc.get("initial"), *lc["gone"]}

    @property
    def unstaged(self) -> bool:
        """Whether none of its states is a piece of work: ``only_aside``, or a lifecycle that puts a record aside and counts none of
        its states as progress (a folder: a draft, active or archived). Such a record is removed from its row in a tree, and a
        signature covers the same with its first state as with none."""
        lc = self.lifecycle or {}
        return self.only_aside or bool(lc.get("gone")) and set(lc.get("states") or []) - set(lc["gone"]) <= set(lc.get("uncounted") or [])

    @property
    def stages(self) -> dict | None:
        """Its lifecycle, when a record goes through its states as stages (what a workflow strip draws); None for a type with
        none, or with one that only puts a record aside (``only_aside``)."""
        return None if self.only_aside else self.lifecycle

    def state_label(self, st) -> str:
        """A lifecycle state in words: its label, else its code with the dashes as spaces."""
        if st is None:
            return ""
        return ((self.lifecycle or {}).get("labels") or {}).get(st) or state_words(st)

    def status_label(self, st) -> str:
        """A state in the words of the status itself: where a kind's own workflow names a state of its family's in
        words of its own (``Management review`` for a document's ``In review``), the family's (``statuses``, set by
        ``Catalog._with_workflow_moves``); else ``state_label``."""
        return ((self.lifecycle or {}).get("statuses") or {}).get(st) or self.state_label(st)

    def transition(self, old, new) -> dict | None:
        for t in (self.lifecycle or {}).get("transition", []):
            if new == t["to"] and leaves(self.lifecycle, t, old):
                return t
        return None

    def base_field(self, name: str) -> dict | None:
        """The type's own field that holds its core base's field ``name`` (a page's title, its keeper): what the type
        maps it to, which need not be called the same. None when the type has no base or holds it nowhere."""
        got = (self.base_map.get(name) or {}).get("fields") or []
        return self.field(got[0]) if got else None

    def progress(self, st) -> str:
        """How far the work on a record in state ``st`` is, a key of :data:`PROGRESS`: the column it is in on a board that holds
        records of several types. What the type says for the state (``lifecycle.progress``). Else one in which the work is
        finished (``is_terminal``), a final one, the one in use and one that puts the record aside are done; the one a record
        starts in, and none yet, are to do; the rest are in progress."""
        lc = self.lifecycle or {}
        said = (lc.get("progress") or {}).get(st)
        if said:
            return said
        if self.is_final(st) or self.is_terminal(st) or st is not None and st in (lc.get("in_use"), *(lc.get("gone") or ())):
            return "done"
        return "todo" if st in (None, "", lc.get("initial")) else "doing"

    def counts(self, st) -> bool:
        """Whether a record in state ``st`` is part of how far the work above it is (not ``lifecycle.uncounted``): not one whose work is
        over and was never done, nor one there is no work in."""
        return st not in (self.lifecycle.get("uncounted") or [])

    def takes_work(self) -> bool:
        """Whether some state of it holds work to be done: one that counts, and in which the work isn't finished."""
        return any(self.counts(st) and not self.is_terminal(st) for st in self.states())

    def given_up(self, st) -> bool:
        """Whether a record in state ``st`` was given up: put aside (``gone``), or over and never done (``counts``). A card dropped on
        Done is never moved there: whoever drops it there says that it is done."""
        return st in ((self.lifecycle or {}).get("gone") or ()) or self.is_terminal(st) and not self.counts(st)

    def marked(self, mark: str) -> tuple[str, ...]:
        """The states that carry ``mark``, one of :data:`MARKS`: the one place that says so. A mark says what a state means, whatever
        it is called. The record's workflow says it on the state (``terminal``, ``in_force``, ``locked``, ``put_aside``), and the
        type in its lifecycle (``terminal``, ``in_use``, ``locked``, ``gone``); both are in ``lifecycle`` as the record has it
        (``Hub.type_for``). No state carries one by its name."""
        got = (self.lifecycle or {}).get(MARKS[mark])
        return (got,) if isinstance(got, str) else tuple(got or ())

    def is_marked(self, st, mark: str) -> bool:
        """Whether a record in state ``st`` is what ``mark`` says (``marked``)."""
        return st is not None and st in self.marked(mark)

    def is_final(self, st) -> bool:
        """Whether a record in state ``st`` is final (``lifecycle.final``): nothing changes it or moves it again."""
        return st is not None and st in ((self.lifecycle or {}).get("final") or [])

    def is_terminal(self, st) -> bool:
        """Whether the work on a record in state ``st`` is finished: the one place that says so. The states are marked: by its
        workflow (``"terminal": true`` on a state) and in ``lifecycle.terminal``. In a definition from before the mark, a state
        with no way out counts until it is next changed (``lifecycle["unmarked"]``: those that count without being marked).
        It is no lock (``is_final``), and a move may leave it: the record is then open again. ``st`` may be a state only the
        workflow has (``Hub.stops_of``)."""
        return st is not None and st in ((self.lifecycle or {}).get("terminal") or [])

    @property
    def begins(self) -> str | None:
        """The state a record is made in, where the type has a move of its own out of it (what a workflow adds aside). None: it has no
        such move. No work is finished there by there being no way on in a workflow (``states.terminal_states``): only a mark says so."""
        lc = self.bare_lifecycle or self.lifecycle or {}
        first = lc.get("initial")
        return first if any(leaves(lc, t, first) and t["to"] != first and not t.get("abandon") for t in lc.get("transition") or []) else None

    def pulls_back(self, old, new) -> bool:
        """Whether a move from ``old`` to ``new`` pulls the record back: out of a state in which the work on it is finished, to one in
        which it is not. It always says why (``Hub.asks_why``)."""
        return self.is_terminal(old) and new is not None and not self.is_terminal(new)

    def left_use(self) -> list[str]:
        """The states in which a record is out of use, and which a move brings it back from: one that was withdrawn and is pulled back to be
        written again has no version in force until it is in use again (``Hub.out_of_use``)."""
        lc = self.lifecycle or {}
        out = [s for s in lc.get("terminal") or [] if s != lc.get("in_use")] if lc.get("in_use") else []
        return [s for s in out if any(leaves(lc, t, s) and self.pulls_back(s, t["to"]) and not t.get("entry") for t in lc["transition"])]


STATE_KEY = "status"   # where the state of a record is kept when its type keeps none and its workflow has states


# The marks a state carries, few and fixed (``RecordType.marked``), each by where a lifecycle keeps its states
MARKS = {"finished": "terminal", "in_force": "in_use", "locked": "locked", "put_aside": "gone"}


# A part's address is its owner's, then its slug and its id, to any depth (/clients/7f3a/visits/91c2/notes/44de).
# A slug is never one of the words that follow a record's address for its own pages and actions, nor one a module's pages follow
# it with (``hooks.segments``).
SLUG = re.compile(r"[a-z][a-z0-9-]*")
RESERVED_SEGMENTS = frozenset({"new", "export", "edit", "move", "sign", "attach", "override", "files", "workflow",
                               "reschedule", "everything", "link", "unlink", "links", "drop-revision", "take-back", "limits", "why"})


LANGUAGES = ("javascript",)   # what a text field may say it is written in (``language``): code, shown and edited as code
SIGNING_POWERS = ("policy_owner",)   # whose signature a type may ask for as a power of the organization's (a signature's ``power``)
PROGRESS = {"todo": "To do", "doing": "In progress", "done": "Done"}  # the columns of a board of records of any type, in order
# Every key each table of a record type may hold: anything else is a typo, said so rather than quietly ignored.
KEYS = {
    "": {"id", "label", "plural", "scheme", "subject", "strict", "object_references", "date", "flag", "flag_tones", "version", "alert", "active",
         "order",
         "field", "lifecycle", "summary", "signature", "abstract", "extends", "base", "title", "short_title", "screen", "screens",
         "parent",
         "part_of", "owner", "hidden", "slug", "link", "links", "key", "space",
         "navigator", "layout", "workflow", "unique", "number",
         "package", "check", "contact", "followers", "assignee", "agent_drafts", "due", "totals", "change_kind_by", "keep", "made_by", "pattern_field", "instead_of", "adds", "adds_when", "offered_in", "members", "access", "also", "one_file", "dropped_notes"},
    "field": {"name", "path", "type", "label", "required", "help", "target", "rel", "choices", "choices_from", "labels",
              "tones", "max_length", "format", "min",
              "max", "above", "list", "show", "advanced", "with", "fact", "match", "by", "live", "scheme", "pin",
              "roles", "required_unless", "scale", "unit", "column", "min_rows", "max_rows", "from_file", "graph",
              "identifier", "agents", "people", "empty", "note", "key_code", "made_from", "rank", "section", "same", "default", "change_by",
              "back", "row_key", "row_link", "office", "attach", "accept", "language", "self_change", "search", "unique", "pattern", "assignee", "due", "date"},
    "lifecycle": {"field", "states", "initial", "starts", "transition", "locked", "final", "terminal", "gone", "abandoned", "in_use",
                  "labels", "tones", "progress", "uncounted", "edit_by", "comment_by", "obsolete", "drop_revision"},
    "transition": {"from", "to", "by", "label", "screen", "comment", "asks", "requires", "sign", "opens", "confirm",
                   "check", "stamp", "today", "writes", "only_by", "main", "drop"},
    "check": {"when", "must", "message", "code"},
    "totals": {"label", "measure"},
    "signature": {"meaning", "roles", "power", "states", "moves_to", "readers", "not_by", "drop"},
    "link": {"rel", "label", "to", "many", "help", "back", "same_owner", "refuse_states"},
    "screen": {"id", "on", "tab", "fields", "label"},
    "tab": {"label", "fields"},
    "navigator": {"tops", "hide"},
    "number": {"field", "pattern", "date", "when", "scope"},
    "key": {"from"},
    "members": {"field", "override", "restricted", "roles"},
    "access": {"scope"},
    "package": {"contents", "editable", "locked", "frozen", "let_go", "own_workflows", "signed", "sign_before", "pattern"},
    "keep": {"text", "title", "by"},
}
FIELD_BOOLS = ("required", "list", "show", "advanced", "fact", "match", "live", "pin", "identifier", "agents",
               "people", "note", "key_code", "rank", "section", "row_key", "row_link", "office", "attach", "self_change",
               "search", "unique", "pattern", "assignee", "due", "date")
# A key that is another table's word for what this one calls something else, and is nowhere near it in spelling: a
# screen lists its ``fields``; a move ``asks`` for them.
OTHER_WORD = {"transition": {"fields": "asks"}}
# A key that is no longer read, and the one that says it now: refused with that said, not as a typo.
REMOVED_KEY = {"": {"data_class": ("scheme", "the access scheme its records belong to")},
               "field": {"data_class": ("scheme", "the access scheme a field of its own is read and changed in")}}


def _unknown(where: str, table: dict, kind: str) -> list[str]:
    """``where: unknown key "requried" (did you mean "required"?)`` for each key the table may not hold."""
    out = []
    for k in table:
        if k in REMOVED_KEY.get(kind, {}):
            new, what = REMOVED_KEY[kind][k]
            out.append(f'{where}: "{k}" is no longer read: say "{new}", {what}')
        elif k not in KEYS[kind]:
            near = [w for w in [OTHER_WORD.get(kind, {}).get(k)] if w] \
                or difflib.get_close_matches(str(k), sorted(KEYS[kind]), n=1)
            out.append(f'{where}: unknown key "{k}"' + (f' (did you mean "{near[0]}"?)' if near else ""))
    return out


def _strings(v) -> bool:
    return isinstance(v, list) and all(isinstance(x, str) for x in v)


def default_label(name: str) -> str:
    """A label from a field name: ``serviceProvider`` and ``service_provider`` are both "Service provider"."""
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z][a-z])", " ", name).replace("_", " ").strip().capitalize()


def mid_sentence(label: str) -> str:
    """A label or name lower-cased for the middle of a sentence, keeping acronyms (SOP, PDF) as they are:
    "Quality manager" is "quality manager", "Partner (CPA)" is "partner (CPA)"."""
    return " ".join(w if w.isupper() and len(w) > 1 or w[:-1].isupper() and len(w) > 2 else w.lower()
                    for w in str(label).split())


def field_words(label: str) -> str:
    """A field's name as it stands after "the" or "its" in a sentence: its label as in the middle of one, or ``field “Label”``
    where the label begins with a word that cannot follow (an article, a question word): "The draft as written", "What was read"."""
    first = str(label).split()[:1]
    if first and first[0].lower() in ("the", "a", "an", "its", "what", "how", "why", "when", "where", "who", "which", "whether"):
        return f"field “{label}”"
    return mid_sentence(label)


def sentence(text: str) -> str:
    """The text as a sentence starts: its first letter a capital (a refusal's reason is written to follow "may not
    do that: ...", and is shown on its own too). Nothing else is changed."""
    return text[:1].upper() + text[1:]


# What a refusal says to do first, where what it names may simply not be in force yet
NOT_HERE_YET = "If it is still coming, propose it first, or both together."
TYPE_FIRST = "A type that is still coming is approved before what names it."


def a_an(words: str) -> str:
    """The words with "a" or "an" before them, by how they are said: an appointment, a unit, an SOP."""
    w = words.strip()
    first = w.split(" ", 1)[0] if w else ""
    if len(first) > 1 and first.isupper():  # an acronym is said letter by letter
        return ("an " if first[0] in "AEFHILMNORSX" else "a ") + w
    low = w.lower()
    if low.startswith(("uni", "use", "usu", "uti", "eu", "one", "once")):
        return "a " + w
    if low.startswith(("hour", "honest", "honour", "heir")):
        return "an " + w
    return ("an " if low[:1] in "aeiou" else "a ") + w


def with_article(noun: str) -> str:
    """``noun`` with its article, as it is said (``a_an``): "a design project", "an internal audit", "an SOP"."""
    return a_an(noun)


_PAST = {"written": "wrote", "done": "did", "run": "ran", "taken": "took", "given": "gave", "drawn": "drew",
         "chosen": "chose", "seen": "saw", "shown": "showed", "undertaken": "undertook", "overseen": "oversaw",
         "driven": "drove", "begun": "began", "spoken": "spoke", "known": "knew", "risen": "rose"}


def member_fact(f: dict) -> str:
    """What a member field naming someone says about them, to them: "Reported by" is "you reported it", "Lead
    auditor" is "you are its lead auditor", a list ("Attendees") "you are one of its attendees"."""
    return _member_said(f, "you")


def member_whoever(f: dict) -> str:
    """Whom a member field names, said of anyone (a ``not_by`` naming it): "Built by" is "whoever built it", "Lead
    auditor" is "whoever is its lead auditor", a list ("Attendees") "whoever is one of its attendees"."""
    return _member_said(f, "whoever")


def _member_said(f: dict, who: str) -> str:
    label = str(f.get("label") or default_label(f.get("name") or "")).strip().lower()
    head, _, by = label.rpartition(" ")
    if by == "by" and head and " " not in head:
        return f"{who} {_PAST.get(head, head)} it"
    return f"{who} {'are' if who == 'you' else 'is'} {'one of its' if f.get('list') else 'its'} {label}"


def _not_a_note(where: str) -> str:
    return (f"{where}: note is for a field only a workflow writes (\"by\": \"workflow\"; a column's own or its "
            f"table's), one field and not a pin: the workflow's note on the record (what another record's work traces "
            f"on it), which a signature does not cover")


def _spec(raw, i: int, table: str | None = None) -> tuple[dict | None, list[str]]:
    """One ``[[field]]``; ``table``: one column of that table field (``[[field.column]]``)."""
    if not isinstance(raw, dict):
        return None, [f"field {i + 1}: a field is a table ([[field]] with name = ..., type = ...)"]
    name = str(raw.get("name", ""))
    where = f"field {name or i + 1}" if table is None else f"field {table}, column {name or i + 1}"
    problems = _unknown(where, raw, "field")
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
        problems.append(f"{where}: a name is letters, digits and underscores")
    typ = raw.get("type", "string")
    if typ not in FIELD_TYPES:
        problems.append(f"{where}: unknown type {typ!r} (one of {', '.join(sorted(FIELD_TYPES))})")
    elif table is not None and typ not in COLUMN_TYPES:
        problems.append(f"{where}: a column is one value in each row ({', '.join(COLUMN_TYPES)}), not {typ}")
    if table is not None:
        problems += [f"{where}: {k} is said of the table, not of a column" for k in
                     ("path", "list", "scheme", "pin", "column", "min_rows", "max_rows", "live", "fact",
                      "match", "advanced", "required_unless", "with", "from_file", "identifier", "key_code", "made_from", "rank", "section", "same",
                      "default", "change_by", "back", "office", "attach", "accept", "self_change", "search", "pattern", "assignee", "due", "date")
                     if k in raw]
        if "unique" in raw:
            problems.append(f"{where}: unique is for a field with one value per record, not for a column of a table")
    scale = raw.get("scale")
    if typ == "decimal":
        if isinstance(scale, bool) or not isinstance(scale, int) or not 0 <= scale <= decimals.MAX_SCALE:
            problems.append(f"{where}: a decimal keeps a set number of places: \"scale\": 2 (a whole number from 0 to "
                            f"{decimals.MAX_SCALE})")
    elif scale is not None:
        problems.append(f"{where}: scale is for a decimal field")
    unit = raw.get("unit")
    if unit is not None and (not isinstance(unit, str) or not unit.strip() or len(unit) > 20):
        problems.append(f'{where}: unit is a few characters shown beside the value (at most 20), e.g. "%" or "kg"')
    elif unit is not None and typ not in ("number", "decimal"):
        problems.append(f"{where}: unit is for a number or decimal field")
    columns, rows = [], {}
    if typ == "table":
        raw_cols = raw.get("column")
        if not isinstance(raw_cols, list) or not raw_cols:
            problems.append(f"{where}: a table names its columns: [[field.column]] with name = ..., type = ...")
        else:
            for j, rc in enumerate(raw_cols):
                c, ps = _spec(rc, j, table=name)
                problems += ps
                if c:
                    columns.append(c)
                if c and c["note"] and "workflow" not in (c["by"], raw.get("by")):  # its own by, or its table's
                    problems.append(_not_a_note(f"{where}, column {c['name']}"))
            names = [c["name"] for c in columns]
            problems += [f"{where}: two columns are called {n}" for n in sorted({n for n in names if names.count(n) > 1})]
        for k in ("min_rows", "max_rows"):
            v = raw.get(k)
            if v is not None and (isinstance(v, bool) or not isinstance(v, int) or not 0 <= v <= MAX_ROWS):
                problems.append(f"{where}: {k} is a whole number of rows, at most {MAX_ROWS}")
            else:
                rows[k] = v
        if isinstance(rows.get("min_rows"), int) and isinstance(rows.get("max_rows"), int) \
                and rows["min_rows"] > rows["max_rows"]:
            problems.append(f"{where}: min_rows {rows['min_rows']} is above max_rows {rows['max_rows']}")
        if raw.get("list") is True:
            problems.append(f"{where}: a table holds its rows; it is not a list of tables")
        if "*" in str(raw.get("path") or ""):
            problems.append(f"{where}: a table is one field, not a path through a list")
    else:
        problems += [f"{where}: {k} is for a table field" for k in ("column", "min_rows", "max_rows") if k in raw]
    if raw.get("row_key") is not None and table is None:
        problems.append(f"{where}: row_key is for a column of a table: a row of the grid left without it is dropped")
    if raw.get("row_link") is not None and (table is None or typ != "reference"):
        problems.append(f"{where}: row_link is for a column of a table that refers to a record: whoever may not open that record has the row without it")
    for k in FIELD_BOOLS:
        if k == "show" and isinstance(raw.get(k), str):  # shown on a record only while a condition holds of it
            try:
                read = expr.paths(raw[k])
                why = "" if read and all(p == "record" or p.startswith("record.") for p in read) \
                    else "it reads nothing of the record"
            except expr.ExprError as exc:
                why = str(exc)
            if why:
                problems.append(f"{where}: show is true or false, or a condition over record "
                                f"(e.g. \"record.status != 'withdrawn'\"), not {raw[k]!r}: {why}")
            continue
        if k in raw and not isinstance(raw[k], bool):
            problems.append(f"{where}: {k} is true or false, not {raw[k]!r}"
                            + (" (or a condition over record)" if k == "show" else ""))
    for k in ("label", "help", "rel", "scheme"):
        if k in raw and not isinstance(raw[k], str):
            problems.append(f"{where}: {k} is text, not {raw[k]!r}")
    if "empty" in raw and (not isinstance(raw["empty"], str) or not raw["empty"].strip() or len(raw["empty"]) > 60):
        problems.append(f'{where}: empty is a few words for what leaving it empty means (at most 60), e.g. '
                        f'"As its level sets"')
    ml = raw.get("max_length")
    if ml is not None and (isinstance(ml, bool) or not isinstance(ml, int) or ml < 1):
        problems.append(f"{where}: max_length is a whole number of characters, not {ml!r}")
    if raw.get("format") is not None and (raw["format"] not in FORMATS or typ != "string"):
        problems.append(f"{where}: format is for a string field: what else its value has to be ({', '.join(FORMATS)})")
    if raw.get("language") is not None and (raw["language"] not in LANGUAGES or typ != "text"):
        problems.append(f"{where}: language is for a text field that holds code: {' or '.join(LANGUAGES)}")
    for k in ("min", "max", "above"):
        v = raw.get(k)
        if v is None:
            continue
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            problems.append(f"{where}: {k} is a number, not {v!r}")
        elif typ not in ("number", "decimal"):
            problems.append(f"{where}: {k} is for a number or decimal field")
    if isinstance(raw.get("min"), (int, float)) and isinstance(raw.get("max"), (int, float)) \
            and raw["min"] > raw["max"]:
        problems.append(f"{where}: min {raw['min']} is above max {raw['max']}")
    if raw.get("above") is not None and raw.get("min") is not None:
        problems.append(f"{where}: give min (that number or more) or above (more than it), not both")
    if isinstance(raw.get("above"), (int, float)) and isinstance(raw.get("max"), (int, float)) \
            and raw["above"] >= raw["max"]:
        problems.append(f"{where}: above {raw['above']} leaves nothing up to max {raw['max']}")
    choices = raw.get("choices")
    if choices is not None:
        if not _strings(choices):
            problems.append(f"{where}: choices is a list of words, e.g. [\"draft\", \"final\"]")
        elif len(set(choices)) != len(choices):
            problems.append(f"{where}: choices lists {next(c for c in choices if choices.count(c) > 1)!r} twice")
    provided = raw.get("choices_from")  # a provider of the pack's (pack.py PROVIDERS): its list, as the organization has it
    if provided is not None and not (isinstance(provided, str) and re.fullmatch(r"[a-z][a-z0-9_-]*", provided)):
        problems.append(f"{where}: choices_from names a provider of the pack's (pack.py PROVIDERS), e.g. \"services\"")
    elif provided is not None and (typ != "choice" or choices is not None or "labels" in raw):
        problems.append(f"{where}: choices_from is for a choice field, in place of its choices and labels: the "
                        f"provider gives both")
    if typ == "choice" and not choices and not provided:
        problems.append(f"{where}: a choice needs choices")
    labels = raw.get("labels")
    if labels is not None:
        if not isinstance(labels, dict) or not all(isinstance(v, str) and v.strip() for v in labels.values()):
            problems.append(f"{where}: labels is an object of choice: its words, e.g. {{ \"wip\": \"In progress\" }}")
        elif not choices:
            problems.append(f"{where}: labels are the words of its choices; it has none")
        else:
            problems += [f"{where}: labels: {k!r} is not one of its choices" for k in labels
                         if k not in [str(c) for c in choices]]
    tones = raw.get("tones")  # how a choice reads at a glance where it is shown as a lozenge (its type's flag)
    if tones is not None:
        if not isinstance(tones, dict) or not all(isinstance(v, str) for v in tones.values()):
            problems.append(f"{where}: tones is a table of choice = " + " | ".join(TONES))
        elif not choices:
            problems.append(f"{where}: tones say how its choices read; it has none")
        else:
            problems += [f"{where}: tones: {k!r} is not one of its choices" for k in tones
                         if k not in [str(c) for c in choices]]
            problems += [f"{where}: tones: {k} is {t!r}, not one of {', '.join(TONES)}" for k, t in tones.items()
                         if t not in TONES]
    target = raw.get("target")
    if target is not None and not (isinstance(target, str) or _strings(target)):
        problems.append(f"{where}: target is a record type, or a list of them")
    elif typ == "reference" and not target:
        problems.append(f"{where}: a reference needs a target: the record types it may point at")
    elif target and typ != "reference":
        problems.append(f"{where}: target is for a reference field (this one is {typ})")
    if "with" in raw and not isinstance(raw["with"], dict):
        problems.append(f"{where}: with is an object of sibling keys and values, e.g. {{ \"system\": \"phone\" }}")
    if raw.get("live") is True and typ != "markdown":
        problems.append(f"{where}: live is for a markdown field (several people write it at once)")
    if "from_file" in raw and not (isinstance(raw["from_file"], str) and raw["from_file"]):
        problems.append(f"{where}: from_file names the attachment field whose file's words fill this one")
    elif "from_file" in raw and typ != "text":
        problems.append(f"{where}: from_file is for a text field (it holds the words read from a file)")
    if raw.get("office") is True and typ != "attachment":
        problems.append(f"{where}: office is for an attachment field (its file is edited in the office suite)")
    if "attach" in raw and typ != "attachment":
        problems.append(f"{where}: attach is for an attachment field (whether a person attaches its file on the "
                        f"record's page)")
    if "accept" in raw:
        acc = raw["accept"]
        if typ != "attachment":
            problems.append(f"{where}: accept is for an attachment field (the kinds of file it takes)")
        elif not (isinstance(acc, list) and acc and all(isinstance(x, str) and re.fullmatch(r"\.?[A-Za-z0-9]{1,10}", x)
                                                         for x in acc)):
            problems.append(f"{where}: accept is a list of file extensions, e.g. [\"docx\", \"odt\", \"pdf\"]")
    if raw.get("identifier") is True and (typ != "string" or raw.get("list") or "*" in str(raw.get("path") or "")):
        problems.append(f"{where}: identifier is for a string field of one value: what people name a record by "
                        f"(a document's number, SOP-014)")
    if raw.get("key_code") is True and (typ != "string" or raw.get("list") or "*" in str(raw.get("path") or "")
                                        or raw.get("required") is not True and not raw.get("made_from")):
        problems.append(f"{where}: key_code is for a required string field of one value: the code that starts the "
                        f"keys of the records a type keys from this one (WEB for WEB-12); one that says made_from need not be required")
    if raw.get("made_from") is not None and (raw.get("key_code") is not True or not isinstance(raw["made_from"], str)):
        problems.append(f"{where}: made_from is for a key_code field, and names the field a code is made from when none is given, "
                        f"e.g. \"made_from\": \"name\"")
    if raw.get("rank") is True and (typ != "string" or raw.get("list") or "*" in str(raw.get("path") or "")):
        problems.append(f"{where}: rank is for a string field of one value: the record's place in a manual order, "
                        f"which dragging writes")
    elif raw.get("rank") is True and (raw.get("required") is True or raw.get("by", "anyone") != "anyone"):
        problems.append(f"{where}: a rank is not required, and no workflow or move writes it: a person's drag does "
                        f"(a record not yet placed comes last)")
    if raw.get("section") is True and (typ != "reference" or raw.get("list") or "*" in str(raw.get("path") or "")
                                       or raw.get("pin") is True or raw.get("by", "anyone") != "anyone"):
        problems.append(f"{where}: section is for a reference to one record that a person gives: the section a list shows the record "
                        f"in, which a drag changes with no new version")
    if "default" in raw and not (
            (typ in ("date", "datetime") and raw["default"] == "today") or (typ == "member" and raw["default"] == "me")
            or (typ == "boolean" and isinstance(raw["default"], bool))
            or (typ == "choice" and isinstance(raw["default"], str) and raw["default"] in (choices or []))):
        problems.append(f"{where}: default is for a date field (today) or a member field "
                        f"(me: whoever is making the record, when a person) or a yes-or-no field "
                        f"(yes or no) or a choice field (one of its choices): what a new record's form starts with")
    if "change_by" in raw and not _change_by_shape(raw["change_by"]):
        problems.append(f"{where}: change_by is an object of who may change the field once the record exists: "
                        f"{{ \"fields\": [\"lead\"], \"roles\": [\"admin\"] }} (fields: member fields of the record, "
                        f"whoever they name; roles: group ids)")
    if "same" in raw and (typ != "reference" or raw.get("list") or "*" in str(raw.get("path") or "")):
        problems.append(f"{where}: same is for a reference to one record: the field of this record that the record "
                        f"it names must share")
    elif "same" in raw and (not isinstance(raw["same"], str) or not raw["same"].strip()):
        problems.append(f"{where}: same names a field of this record whose value the record it points at must "
                        f"share, e.g. \"same\": \"site\"")
    back = raw.get("back")
    if back is not None and (typ != "reference" or not isinstance(back, str) or not back.strip() or len(back) > 60):
        problems.append(f"{where}: back is for a reference field: a few words (at most 60) the record it names lists "
                        f"the records naming it under, e.g. \"back\": \"Planned from here\"")
    if raw.get("pin") is True and typ != "reference":
        problems.append(f"{where}: pin is for a reference field (it keeps the version of the record it points at)")
    elif raw.get("pin") is True and "*" in str(raw.get("path") or ""):
        problems.append(f"{where}: a pinned reference is one field (\"list\": true for several), not a path through a list")
    if raw.get("people") is True and typ not in ("list", "string"):
        problems.append(f"{where}: people is for a list (or a string) whose values name groups or members by id, "
                        f"each shown by its name (this one is {typ})")
    if raw.get("agents") is True and typ != "member":
        problems.append(f"{where}: agents is for a member field (an agent may be chosen for it, not only a person)")
    if "roles" in raw and not (_strings(raw["roles"]) and raw["roles"]):
        problems.append(f"{where}: roles is a list of group ids, e.g. [\"lead\"]: only members holding one of them")
    elif "roles" in raw and typ not in ("reference", "member"):
        problems.append(f"{where}: roles is for a member field, or a reference field that points at members (this one "
                        f"is {typ})")
    by = raw.get("by", "anyone")
    if table is not None and by not in BY:
        problems.append(f"{where}: a column's by is 'anyone' or 'workflow' (only a workflow writes it, like what "
                        f"came in against an order's line); a move asks for a field, not a column")
    elif by not in FIELD_BY:
        problems.append(f"{where}: by is 'anyone', 'workflow' (only a workflow step changes it, like stock on hand) "
                        f"or 'move' (only the lifecycle move that asks for it)")
    elif by in ("workflow", "move") and raw.get("required") is True:
        problems.append(f"{where}: a field only {a_an(by)} sets cannot be required: a person creating the record "
                        f"could never give it, so every new record would fail")
    if raw.get("note") is True and table is None and (by != "workflow" or raw.get("pin") is True
                                                      or "*" in str(raw.get("path") or "")):
        problems.append(_not_a_note(where))
    if raw.get("pattern") is True and (typ != "boolean" or table is not None or raw.get("list")):
        problems.append(f"{where}: pattern (a record with the box ticked is only a pattern to make others from) is for a yes/no "
                        f"field of one value")
    if raw.get("assignee") is True and (typ != "member" or table is not None or raw.get("list") or raw.get("scheme")):
        problems.append(f"{where}: assignee (the person named here has the record) is for a member field that names one person, "
                        f"with no access scheme of its own: who has a record is said to whoever may open it")
    if raw.get("due") is True and (typ not in ("date", "datetime") or table is not None or raw.get("list")):
        problems.append(f"{where}: due (the record is due then) is for a date or a date and time of one value")
    if raw.get("date") is True and (typ not in ("date", "datetime") or table is not None or raw.get("list")):
        problems.append(f"{where}: date (the record is dated by it) is for a date or a date and time of one value")
    if raw.get("self_change") is True and (typ == "member" or by != "anyone" or raw.get("change_by") is not None):
        problems.append(f"{where}: self_change (the person a record is about may change the field themselves) is not for a "
                        f"field that names a member, nor for one with by or change_by of its own")
    unless = raw.get("required_unless")
    if unless is not None:
        if raw.get("required") is not True:
            problems.append(f"{where}: required_unless is for a required field: when the condition holds it may be "
                            f"left empty")
        elif not isinstance(unless, str) or not unless.strip():
            problems.append(f"{where}: required_unless is a condition over record, e.g. "
                            f"\"record.status == 'requested'\"")
        else:
            try:
                expr.check(unless)
            except expr.ExprError as exc:
                problems.append(f"{where}: required_unless: {exc}")
    path = raw.get("path") or name
    if not isinstance(path, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*(\.([A-Za-z0-9_]+|\*))*", path):
        problems.append(f"{where}: path {path!r} is dotted keys and list positions, e.g. name.0.family")
    graph = raw.get("graph")
    if graph is not None:
        if not isinstance(graph, dict) or set(graph) != {"down", "up"} or not all(
                isinstance(v, str) and v.strip() for v in graph.values()):
            problems.append(f"{where}: graph is an object of the words for each way, e.g. "
                            f"{{ \"down\": \"Bill of materials\", \"up\": \"Used in\" }}")
        elif typ != "reference":
            problems.append(f"{where}: graph is for a reference field (this one is {typ})")
    if problems:
        return None, problems
    target = target or []
    f = {"name": name, "path": path, "type": typ, "label": raw.get("label") or default_label(name),
         "required": raw.get("required", False), "help": raw.get("help", ""),
         "target": [target] if isinstance(target, str) else list(target), "rel": raw.get("rel") or None,
         "choices": list(choices or []), "labels": dict(labels or {}), "tones": dict(tones or {}),
         "choices_from": raw.get("choices_from") or None,
         "max_length": ml, "format": raw.get("format"), "language": raw.get("language"), "min": raw.get("min"), "max": raw.get("max"), "above": raw.get("above"),
         "list": raw.get("list", False), "show": raw.get("show", True),
         "advanced": raw.get("advanced", False), "with": dict(raw.get("with") or {}),
         "fact": raw.get("fact", False), "match": raw.get("match", False), "by": by,
         "live": raw.get("live", False), "data_class": raw.get("scheme") or None,
         "roles": list(raw.get("roles") or []), "required_unless": unless or None, "pin": raw.get("pin") is True,
         "scale": scale if typ == "decimal" else None, "unit": unit or None, "from_file": raw.get("from_file") or None,
         "graph": dict(graph) if graph else None, "identifier": raw.get("identifier") is True,
         "office": raw.get("office") is True and typ == "attachment",
         "attach": raw.get("attach") is not False,
         "accept": (sorted({x.lower().lstrip(".") for x in raw["accept"]})
                    if typ == "attachment" and isinstance(raw.get("accept"), list) else []),
         "key_code": raw.get("key_code") is True, "made_from": raw.get("made_from") or None, "row_key": raw.get("row_key") is True and table is not None,
         "row_link": raw.get("row_link") is True and table is not None,
         "agents": raw.get("agents") is True, "people": raw.get("people") is True, "rank": raw.get("rank") is True, "section": raw.get("section") is True,
         "same": raw["same"].strip() if isinstance(raw.get("same"), str) and raw["same"].strip() else None,
         "empty": str(raw.get("empty") or "").strip() or None, "note": raw.get("note") is True,
         "form_default": raw["default"] if raw.get("default") is not None else None,
         "self_change": raw.get("self_change") is True, "search": raw.get("search") is not False,
         "pattern": raw.get("pattern") is True and typ == "boolean" and table is None,
         "assignee": raw.get("assignee") is True and typ == "member" and table is None and not raw.get("list") and not raw.get("scheme"),
         "due": raw.get("due") is True and typ in ("date", "datetime") and table is None and not raw.get("list"),
         "date": raw.get("date") is True and typ in ("date", "datetime") and table is None and not raw.get("list"),
         "back": back.strip() if isinstance(back, str) and back.strip() else None,
         "change_by": ({"fields": list(raw["change_by"].get("fields") or []), "roles": list(raw["change_by"].get("roles") or [])}
                       if _change_by_shape(raw.get("change_by")) else None)}
    if typ == "decimal":  # its bounds, exactly
        f["min"], f["max"], f["above"] = (None if v is None else decimals.to_decimal(v)
                                          for v in (f["min"], f["max"], f["above"]))
    if typ == "table":
        f.update(columns=columns, min_rows=rows.get("min_rows"), max_rows=rows.get("max_rows") or MAX_ROWS)
    if typ == "reference" and not f["rel"]:
        f["rel"] = name
    return f, []


def _signature_not_by(meaning: str, raw, fields: list[dict], problems: list) -> list[str]:
    """A signature's ``not_by``: who may not sign it, by the record's people (``Hub.not_by_refusal``):
    ``record.editors``, ``record.<reference field>.editors``, ``record.<member field>``."""
    names = [raw] if isinstance(raw, str) else raw if raw is not None else []
    where = f"signature {meaning!r}: not_by"
    if not _strings(names):
        problems.append(f"{where} is a list of names")
        return []
    byname = {f["name"]: f for f in fields}
    out = []
    for n in names:
        ed, mem = NAMED_EDITORS.fullmatch(n), NAMED_MEMBERS.fullmatch(n)
        f = byname.get((ed or mem).group(1)) if (ed or mem) and n != "record.editors" else None
        if n == "record.editors" or (ed and f and f["type"] == "reference") or (mem and f and f["type"] == "member"):
            out.append(n)
        elif ed or mem:
            problems.append(f"{where}: {n} names {'no field' if not f else 'a ' + f['type'] + ' field'}; it is "
                            f"record.<reference field>.editors or record.<member field>")
        else:
            problems.append(f"{where}: {n!r} is not one of record.editors, record.<reference field>.editors or "
                            f"record.<member field> (run and a step's id are a workflow's)")
    return out


def _check_graphs(rt) -> list[str]:
    """``graph``: a reference to the type's own records that never leads back to the record it starts from (a part
    made of parts, a lot built into lots), shown on a record's page both ways. It sits at a key, a list or a table's
    column. A type under another inherits its graph: it points at the family's records (the parent's type, or its
    own)."""
    problems = []
    words: dict[str, tuple] = {}
    for f in rt.graphs:
        if f["target"] != [rt.id] and not (len(f["target"]) == 1 and f["target"][0] in rt.ancestors):
            problems.append(f"field {f['name']}: graph is for a reference to its own type's records ({rt.id})")
        elif not (f.get("table") or re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*(\.\*)?", f["path"])):
            problems.append(f"field {f['name']}: a graph's references sit at a key (next), a list (next.*) or a "
                            f"table's column")
        if f.get("data_class"):  # the trace shows every level to whoever reads the type
            problems.append(f"field {f['name']}: a graph is traced for whoever reads {mid_sentence(rt.label)} records: it "
                            f"has the type's data class, not one of its own")
        both = (f["graph"]["down"], f["graph"]["up"])
        for way in both:  # fields shown under the same words are walked as one: they share both ways' words
            if words.setdefault(way, both) != both:
                problems.append(f"field {f['name']}: {way!r} already names a way of another graph field, whose "
                                f"words are {' / '.join(words[way])}: graph fields shown together share both words")
    return problems


def parse(source: str, catalog=None, *, base_ok: bool = False, parent: RecordType | None = None,
          numbers: dict | None = None) -> RecordType:
    """Parse and check a record type. ``catalog`` (the hub) checks the data class and reference targets exist, and
    gives the type it extends when that is one of the hub's. ``parent``: that type, given (read as in force, or
    another version of it being checked). ``base_ok``: the core's own base types, which keep no records and need no
    data class. ``numbers``: the organization's patterns for number series by type id (default: the catalog's pack's).
    Every problem is a DefinitionError, whatever shape the document has."""
    try:
        doc = remarks.loads(source)
    except remarks.TextError as exc:
        raise DefinitionError([f"The record type is {exc}"]) from None
    try:
        return _parse(doc, source, catalog, base_ok, parent, numbers)
    except DefinitionError:
        raise
    except (TypeError, ValueError, AttributeError, KeyError, IndexError) as exc:  # a shape no check below foresaw
        raise DefinitionError([f"the record type is not shaped as expected ({type(exc).__name__}: {exc})"]) from None


def _tables(doc: dict, key: str, problems: list, what: str) -> list[dict]:
    """``[[key]]``: a list of tables (anything else is a problem, and left out)."""
    v = doc.get(key)
    if v is None:
        return []
    if not isinstance(v, list):
        problems.append(f"{what}: a list of tables ([[{what}]])")
        return []
    bad = [x for x in v if not isinstance(x, dict)]
    if bad:
        problems.append(f"{what}: each one is a table ([[{what}]]), not {bad[0]!r}")
    return [x for x in v if isinstance(x, dict)]


def _resolves(path: str, fields: list[dict]) -> bool:
    """Whether a dotted path is a declared field's, inside one (an object or list it holds), or around some."""
    return any(path == f["path"] or path.startswith(f["path"] + ".") or f["path"].startswith(path + ".")
               for f in fields)


def move_row(frm, to, *, by, label, asks=(), requires=(), **more) -> dict:
    """One move of a lifecycle, as everything that reads a type's transitions takes it: a ``[[lifecycle.transition]]``
    as parsed, and a move the type's workflow makes (``catalog._with_workflow_moves``). ``asks``: the fields its
    screen asks for; ``requires``: those that must be set once it has moved. ``more``: its ``screen``, ``comment``,
    ``sign``, ``opens`` and ``confirm``, ``main`` (the one drawn as the main button), ``fill`` (of ``asks``, those it only requires: its screen asks for each only
    while the record holds nothing there), ``screens``, ``tabs`` and ``edits`` (what its way out asks, where, and what of it only who may edit
    the record gives: ``nova/screens.py``), and what marks a move no transition was written for: a workflow's
    (``edge``, ``entry``), or where ``abandoned`` sends a record whose work is cancelled (``abandon``)."""
    return {"from": list(frm), "to": to, "by": by, "label": label, "screen": None, "asks": list(asks),
            "requires": list(requires), "comment": False, "sign": None, **more}


def leaves(lc: dict | None, t: dict, st) -> bool:
    """Whether the move ``t`` is made from state ``st``: a state it names, or any state (``*``) but a final one,
    which nothing leaves."""
    return st in t["from"] or ("*" in t["from"] and st not in ((lc or {}).get("final") or []))


def revising_states(states: list, trans: list, in_use, final=(), finished=()) -> list:
    """The states a revision passes through: those with a way back to ``in_use`` (not 'obsolete'). One in which the work is
    ``finished`` is none, though a record may be pulled back from it."""
    if in_use not in states:
        return []
    final = {*final, *finished} - {in_use}
    trans = [{**t, "from": [f for f in t["from"] if f == "*" or f not in final]} for t in trans]
    reach, grew = {in_use}, True
    while grew:
        grew = False
        for t in trans:
            for f in ([s for s in states if s not in final] if "*" in t["from"] else t["from"]):
                if t["to"] in reach and f not in reach:
                    reach.add(f)
                    grew = True
    return [x for x in states if x in reach and x != in_use]


# The type-level keys a module's ``extends/types/<Type>.json`` may give a type that leaves them unset (``[also]``): what
# a type says about itself as a whole, which a list of tables cannot carry. Never a key the type already has.
ALSO_KEYS = ("active", "date", "workflow", "lifecycle", "flag", "flag_tones", "number", "unique", "abstract", "adds")


def _with_also(doc: dict, problems: list) -> dict:
    """``[also.<module>]``: what modules add to the type's own keys (``hub._extended_source`` files each module's
    ``[also]`` under its id). A key is added only where the type leaves it unset: one the type already says, or two
    modules both add, is a problem, and the type's own is kept. Not ``adds``, a list of what a record is offered first: each module
    puts its own kinds in it, one after another."""
    also = doc.pop("also", None)
    if also is None:
        return doc
    if not (isinstance(also, dict) and all(isinstance(v, dict) for v in also.values())):
        problems.append("also: a module's additions to the type's own keys: [also] active = ..., [also.lifecycle] ...")
        return doc
    own, doc = set(doc), dict(doc)
    for mid, keys in also.items():
        for k, v in keys.items():
            if k == "adds" and k not in own and isinstance(v, list) and isinstance(doc.get(k, []), list):
                doc[k] = [*doc.get(k, []), *(x for x in v if x not in doc.get(k, []))]
            elif k not in ALSO_KEYS:
                problems.append(f"also.{k}: a module may add {', '.join(ALSO_KEYS)} to a type, not {k}")
            elif k in doc:
                problems.append(f"also.{k}: {k} is the type's own (or another module's already); a module only adds "
                                f"what the type leaves unset (the {mid} module)")
            else:
                doc[k] = v
    return doc


def _number_words(doc: dict, catalog, numbers: dict | None) -> dict:
    """The pattern of the type's number series the organization chose (``[types.<TypeId>] number`` in its overlay, pinned
    with the organization: ``Pack.type_numbers``, handed over by the hub as ``numbers``, or read from the catalog's pack),
    in place of the one the type (or a module's ``[also.number]``) says."""
    if numbers is None:
        numbers = getattr(getattr(catalog, "pack", None), "type_numbers", None)
    pattern = (numbers or {}).get(doc.get("id"))
    if pattern and isinstance(doc.get("number"), dict):
        doc = {**doc, "number": {**doc["number"], "pattern": pattern}}
    return doc


def _check_one_file(holder: str, fields: list[dict]) -> list[str]:
    """``one_file``: the type holds one attachment field, a single file at a plain path of its own (not a list, not inside
    a list, a table or an object). ``holder`` is how the problems name the type that says so."""
    problems = []
    seen = []   # (name) of the attachment fields: a second one is refused naming the first

    def one(f: dict) -> None:
        if f["list"] or "*" in f["path"]:
            problems.append(f"a {holder} holds one file: `{f['name']}` is a list of files, or in one. Keep each file in its "
                            f"own {holder} and link them")
        elif "." in f["path"]:
            problems.append(f"a {holder} holds one file: `{f['name']}` sits inside an object ({f['path']}), not at the "
                            f"top of the record")
    for f in fields:   # (a table column cannot be an attachment: ``_spec`` refuses it)
        if f["type"] == "attachment":
            one(f)
            if seen:
                problems.append(f"a {holder} holds one file (`{seen[0]}`); `{f['name']}` would be a second. Keep that file "
                                f"in its own {holder} and link it")
            seen.append(f["name"])
    return problems


def _parse(doc: dict, source: str, catalog, base_ok: bool, parent: RecordType | None,
           numbers: dict | None = None) -> RecordType:
    if gone := type_keys.gone_in(doc):
        raise DefinitionError([type_keys.gone_said(k) for k in gone])
    problems: list[str] = _unknown("top level", doc, "")
    doc = _with_also(doc, problems)
    doc = _number_words(doc, catalog, numbers)
    doc = fold_links_table(doc, problems)
    tid = str(doc.get("id", ""))
    if not TYPE_ID.fullmatch(tid) or tid.lower() == "new":
        problems.append("id: give the record type an id of letters, digits and dashes, starting with a letter")
    for k in ("subject", "strict", "alert", "abstract", "object_references", "hidden", "one_file", "space", "agent_drafts"):
        if k in doc and not isinstance(doc[k], bool):
            problems.append(f"{k}: true or false, not {doc[k]!r}")
    for k in ("label", "plural", "summary", "scheme", "title", "short_title", "active", "date", "flag", "version",
              "parent", "extends", "part_of", "slug"):
        if k in doc and not isinstance(doc[k], str):
            problems.append(f"{k}: text, not {doc[k]!r}")
            doc.pop(k)
    abstract = doc.get("abstract") is True or doc.get("extends") == MEMBER_BASE and not base_ok   # (a member's record is of its kind: ``nova/people.py``)
    if doc.get("extends") == ROOT:  # every type is under Record: to say so is to extend nothing else
        doc.pop("extends")
    if tid == ROOT and not base_ok:
        problems.append(f"id: {ROOT} is the core's own root type; give the record type another id")
    elif not base_ok and tid in bases():
        problems.append(f"id: {tid} is one of the core's base types; give the record type another id")
    own, ext = doc, doc.get("extends")
    unresolved = False
    if not base_ok and ext is not None and ext not in bases():  # one of the hub's types: its definition, then ours
        if parent is None or parent.id != ext:
            parent, why = catalog.type_parent(ext, tid) if catalog is not None else (None, None)
            if parent is None:
                unresolved = True
                problems.append(why or f"extends: {ext!r} is neither one of the core's base types "
                                       f"({', '.join(sorted(bases()))}) nor a record type in force here")
        if parent is not None:
            doc, more = _merge(parent, own, catalog)
            problems += more
    elif base_ok and parent is not None:  # a core base under another (``Folder`` under ``Page``): it adds to it or narrows it
        doc, more = _merge(parent, own, catalog)
        problems += more
    else:
        parent = None
    after: tuple = ()
    if not base_ok:
        doc = _with_base_fields(doc)
    order = doc.get("order", 100)
    if isinstance(order, bool) or not isinstance(order, int):
        problems.append(f"order: a whole number (where it sits on a subject's page), not {order!r}")
        order = 100
    owners = _owner_decl(doc, problems)  # the types that may own a record of it, or None
    fields, names, paths, refused = [], set(), set(), set()
    for i, raw in enumerate(_tables(doc, "field", problems, "field")):
        if owners and isinstance(raw, dict) and raw.get("name") == OWNER_FIELD:  # the core's field: only its words are its own
            raw = _owner_field_raw(raw, owners, problems)
        f, ps = _spec(raw, i)
        problems += ps
        if not f and isinstance(raw, dict) and isinstance(raw.get("name"), str):
            refused.add(raw["name"])  # what refers to it says nothing more of it (see the end of this function)
        if f:
            if f["name"] in names:
                problems.append(f"field {f['name']}: two fields share this name")
            if f["path"] in paths:
                problems.append(f"field {f['name']}: two fields share the path {f['path']}")
            names.add(f["name"])
            paths.add(f["path"])
            fields.append(f)
    if owners and OWNER_FIELD not in names:  # the reference every owned record holds to its owner
        f, ps = _spec(_owner_field_raw({}, owners, problems), len(fields))
        problems += ps
        if f:
            fields.append(f)
            names.add(OWNER_FIELD)
            paths.add(f["path"])
    if not base_ok:  # what only a member's record says (``nova/people.py``)
        for raw in own.get("field") if isinstance(own.get("field"), list) else []:
            if isinstance(raw, dict) and raw.get("by") == "account" and not (parent is not None and parent.is_a(MEMBER_BASE)):
                problems.append(f"field {raw.get('name')}: by 'account' is for Nova's own fields of a member's record")
            if isinstance(raw, dict) and raw.get("self_change") is True and doc.get("extends") != MEMBER_BASE:
                problems.append(f"field {raw.get('name')}: self_change is for a field of a member's record: the person it is "
                                f"about may change it themselves")
        above = parent or (bases().get(doc["extends"]) if isinstance(doc.get("extends"), str) else None)
        for raw in own.get("field") if above is not None and isinstance(own.get("field"), list) else []:
            up = above.field(raw["name"]) if isinstance(raw, dict) and isinstance(raw.get("name"), str) else None
            if up is not None and up.get("search") is False and raw.get("search") is True:
                problems.append(f"field {raw['name']}: search is false at {above.id}: a type under it keeps its words out of the search too")
    by_name = {f["name"]: f for f in fields}
    for f in fields:  # filled with a file's words: from one file, in an attachment field of this type
        src = by_name.get(f["from_file"]) if f["from_file"] else None
        if f["from_file"] and not (src and src["type"] == "attachment" and not src["list"]
                                   and "*" not in src["path"] + f["path"]):
            problems.append(f"field {f['name']}: from_file names {f['from_file']!r}, which is not one of this type's "
                            f"attachment fields (one file, not a list, and neither field a path through a list)")
    if doc.get("one_file") is True:
        holder = str(own.get("label") or tid) if own.get("one_file") is True or parent is None else parent.label
        problems += _check_one_file(holder, fields)
    if parent is not None:  # a field of its parent's it names again: narrowed, never changed
        problems += _narrowed(parent, own, fields, doc, catalog)
    ext, base_map, base = doc.get("extends"), {}, None  # under one of the hub's types: the core base at its root
    spec = doc.get("base")
    if spec is not None and not isinstance(spec, dict):
        problems.append("base: a table of base field = the field that holds it")
        spec = None
    if ext is not None and base_ok:
        problems.append(f"extends: a core base type extends only {ROOT} or another core base type")
    elif ext is not None and ext in bases():
        base = bases()[ext]
        after = parent.base_last if parent is not None else tuple(
            f["name"] for f in base.fields if f["name"] not in names and f["name"] not in (spec or {}))
        fields, base_map, ps = _inherit(base, fields, spec or {}, after)
        if base.id == MEMBER_BASE:   # what the account says of one kind alone comes after what it says of them all
            fields.sort(key=lambda f: f["by"] == "account" and base.field(f["name"]) is None)
        problems += ps
    elif spec and ext is None:
        problems.append("base: says which fields hold a base type's fields; say which type it extends")
    if not unresolved:  # how far below Record it sits (Record is 0), whatever its chain is made of
        depth = (len(parent.ancestors) + 2) if parent else 2 if base else 1
        if depth > MAX_CHAIN:
            problems.append(f"extends: a chain runs through at most {MAX_CHAIN} types counting from {ROOT}, and "
                            f"{tid} would be {depth} below it")
    seen: dict = {}
    for f in fields:  # a form with two "Status" boxes: nobody can tell which is which
        other = seen.setdefault(f["label"].strip().lower(), f["name"])
        if other != f["name"]:
            problems.append(f"field {f['name']}: {other} has the same label {f['label']!r}; give one a label of its own")
    if any(f["path"].split(".")[0] in RESERVED for f in fields):
        problems.append("field: resourceType, id and meta are kept by Nova")
    active = doc.get("active")
    if active:
        try:
            expr.check(active)
        except expr.ExprError as exc:
            problems.append(f"active: {exc}")
    lc = doc.get("lifecycle")
    if lc is not None and not isinstance(lc, dict):
        problems.append("lifecycle: a table ([lifecycle]) with its field, initial state and transitions")
        lc = None
    if lc is not None:
        problems += _unknown("lifecycle", lc, "lifecycle")
        lf = lc.get("field", "status")
        if not isinstance(lf, str):
            problems.append(f"lifecycle.field: the name of the field that holds the state, not {lf!r}")
            lf = "status"
        fd = next((f for f in fields if f["name"] == lf), None)
        if not fd:
            problems.append(f"lifecycle.field: there is no field {lf!r}")
        elif fd["by"] == "workflow":
            problems.append(f"lifecycle.field: {lf} says \"by\": \"workflow\", which would stop every move, even those "
                            f"the transitions give to anyone; say by on each transition instead")
        if fd and fd.get("labels"):  # nothing that shows a state reads them: its words are said once
            problems.append(f"field {lf}: a state's words are lifecycle.labels (its workflow names its own states), "
                            f"not the field's labels")
        if fd and fd.get("tones"):  # and its tone, likewise
            problems.append(f"field {lf}: a state's tone is lifecycle.tones (its workflow gives its own states "
                            f"theirs), not the field's tones")
        if fd and (fd.get("rank") or fd.get("section")):  # where the record is listed (``listed_paths``), not what it says
            problems.append(f"lifecycle.field: {lf} says where the record is listed ({'rank' if fd.get('rank') else 'section'}), so "
                            f"it keeps no state: name another field")
        if fd and fd.get("form_default") is not None:
            problems.append(f"field {lf}: a lifecycle's state field takes no default: lifecycle.initial says where a "
                            f"record starts")
        states = lc.get("states") or (fd or {}).get("choices") or []
        if not _strings(states):
            problems.append("lifecycle.states: a list of words")
            states = []
        states = list(states)
        if not states:
            problems.append("lifecycle: list its states (or make its field a choice)")
        labels = lc.get("labels") or {}  # a state's words where its code is not (onleave: "On leave")
        if not isinstance(labels, dict) or not all(isinstance(v, str) for v in labels.values()):
            problems.append("lifecycle.labels: a table of state = its words")
            labels = {}
        for st in labels:
            if st not in states:
                problems.append(f"lifecycle.labels: {st!r} is not one of its states")
        labels = {st: words for st, words in labels.items() if st in states and words}  # only what the type says
        initial = lc.get("initial")
        if initial is None:
            problems.append("lifecycle.initial: say which state a new record starts in")
        elif initial not in states:
            problems.append(f"lifecycle.initial: {initial!r} is not one of its states")
        trans = []
        for t in _tables(lc, "transition", problems, "lifecycle.transition"):
            frm = t.get("from", ["*"])
            frm = [frm] if isinstance(frm, str) else frm
            to = t.get("to")
            where = f"lifecycle.transition to {to!r}"
            problems += _unknown(where, t, "transition")
            if "drop" in t:  # read only where a type under another narrows its parent's moves (``_lifecycle_narrowed``)
                problems.append(f"{where}: drop is for a type under another, naming a move of its parent's by its label "
                                f"that its records never make")
            if not _strings(frm) or not isinstance(to, str):
                problems.append(f"{where}: from is a state or a list of them, and to is one state")
                continue
            by = t.get("by", "anyone")
            for s in frm + [to]:
                if s != "*" and s not in states:
                    problems.append(f"lifecycle.transition: {s!r} is not one of its states")
            if by not in BY:
                problems.append(f"{where}: by is one of {', '.join(BY)}")
            asks, requires = ([v] if isinstance(v, str) else v or [] for v in (t.get("asks"), t.get("requires")))
            if not _strings(asks) or not _strings(requires):
                problems.append(f"{where}: asks and requires are lists of field names")
                asks, requires = [], []
            sign = t.get("sign")
            if sign is not None and not (isinstance(sign, str) and sign.strip()):
                problems.append(f"{where}: sign is what the mover's signature means, e.g. \"sign\": \"Approved\"")
                sign = None
            if not isinstance(t.get("comment", False), bool):
                problems.append(f"{where}: comment is true or false")
            if not isinstance(t.get("main", False), bool):
                problems.append(f"{where}: main is true or false: whether this is the move its records' pages draw as the main button")
            elif t.get("main") and (twice := next((x for x in trans if x.get("main") and set(x["from"]) & set(frm)), None)):
                problems.append(f"{where}: main is said of one move out of a state, and {twice['label']!r} has it already")
            if t.get("screen") is not None and not isinstance(t["screen"], str):
                problems.append(f"{where}: screen is a screen id")
            opens = _transition_opens(t.get("opens"), where, problems)
            if t.get("confirm") is not None and not isinstance(t["confirm"], str):
                problems.append(f"{where}: confirm is what the person is told before the move, in words")
            stamp = t.get("stamp", [])
            stamp = [stamp] if isinstance(stamp, str) else stamp
            if not _strings(stamp):
                problems.append(f"{where}: stamp is a list of fields the move sets to who made it and when, "
                                f"e.g. \"stamp\": [\"reviewed_by\", \"reviewed_on\"]")
                stamp = []
            today = t.get("today", [])
            today = [today] if isinstance(today, str) else today
            if not _strings(today):
                problems.append(f"{where}: today is a list of the dates it asks for that its screen starts at today, "
                                f"e.g. \"today\": [\"amended_on\"]")
                today = []
            writes = t.get("writes")
            if writes is not None and not (isinstance(writes, str) and writes.strip()):
                problems.append(f"{where}: writes names code in a pack's or module's pack.py (WRITES) that gives the "
                                f"fields the move writes, e.g. \"writes\": \"<module>.<writes>\"")
                writes = None
            only_by = t.get("only_by")
            if only_by is not None and not _only_by_shape(only_by):
                problems.append(f"{where}: only_by is an object of who may make the move: "
                                f"{{ \"fields\": [\"owner\"], \"roles\": [\"admin\"], \"escalation\": true }} (fields: member fields of "
                                f"the record, whoever they name; roles: group ids; escalation: the organization's escalation group)")
                only_by = None
            trans.append(move_row(frm, to, by=by, label=str(t.get("label") or labels.get(to) or state_words(to)),
                                  asks=asks, requires=requires,
                                  screen=t.get("screen") if isinstance(t.get("screen"), str) else None,
                                  comment=t.get("comment") is True, sign=sign.strip() if sign else None,
                                  **({"opens": opens} if opens else {}),
                                  **({"confirm": t["confirm"]} if isinstance(t.get("confirm"), str) else {}),
                                  **({"main": True} if t.get("main") is True else {}),
                                  **({"check": t["check"]} if t.get("check") is not None else {}),
                                  **({"stamp": list(stamp)} if stamp else {}),
                                  **({"writes": writes.strip()} if writes else {}),
                                  **({"only_by": _only_by_row(only_by)} if only_by else {}),
                                  **({"today": list(today)} if today else {})))
        # further states a person may make a new record in, besides the initial one (a record of work already done,
        # filed after the fact), each starting whatever the type's workflow starts for it
        starts = lc.get("starts") or []
        if not _strings(starts):
            problems.append("lifecycle.starts: a list of its states")
            starts = []
        for st in starts:
            if st not in states:
                problems.append(f"lifecycle.starts: {st!r} is not one of its states")
        locked = lc.get("locked") or []  # states in which people change nothing but the state itself
        if not _strings(locked):
            problems.append("lifecycle.locked: a list of its states")
            locked = []
        for st in locked:
            if st not in states:
                problems.append(f"lifecycle.locked: {st!r} is not one of its states")
        # States nothing changes or moves a record out of, by anyone (a workflow, a signature, an upgrade). A final
        # state is locked too.
        final = lc.get("final") or []
        if not _strings(final):
            problems.append("lifecycle.final: a list of its states")
            final = []
        for st in final:
            if st not in states:
                problems.append(f"lifecycle.final: {st!r} is not one of its states")
        final = [st for st in final if st in states]
        for t in trans:
            for st in t["from"]:
                if st in final:
                    problems.append(f"lifecycle.transition to {t['to']!r}: nothing moves a record out of {st!r}, "
                                    f"which is final")
        locked = list(dict.fromkeys([*locked, *final]))
        # States a record is put aside in (a draft discarded): locked, and no move leaves one. Trees, the navigator,
        # outlines and what a package holds leave the record out; it stays on record, as any other.
        gone = lc.get("gone") or []
        if not _strings(gone):
            problems.append("lifecycle.gone: a list of its states")
            gone = []
        for st in gone:
            if st not in states:
                problems.append(f"lifecycle.gone: {st!r} is not one of its states")
        gone = [st for st in gone if st in states]
        for t in trans:
            for st in t["from"]:
                if st in gone:
                    problems.append(f"lifecycle.transition to {t['to']!r}: nothing moves a record out of {st!r}, "
                                    f"which is gone (put aside)")
        locked = list(dict.fromkeys([*locked, *gone]))
        edit_by = _edit_by(lc.get("edit_by"), states, problems)
        comment_by = _comment_by(lc.get("comment_by"), states, edit_by, problems)
        edit_by, comment_by = _by_state(edit_by), _by_state(comment_by)
        obsolete = _obsolete(lc.get("obsolete"), states, problems)
        # Where a record goes when the work that was moving it is cancelled: a state that only workflows leave
        # would otherwise strand the record for good. It is a move of its own, which the engine makes
        # (``Engine._abandon``): no transition is written for it. A state named as its own target stays where it is.
        abandoned = lc.get("abandoned") or {}
        if not isinstance(abandoned, dict):
            problems.append("lifecycle.abandoned: a table of state = the state it goes to")
            abandoned = {}
        abandoned = dict(abandoned)
        for st, to in abandoned.items():
            if st not in states or to not in states:
                problems.append(f"lifecycle.abandoned: {st!r} = {to!r}: both must be its states")
            elif st in final and to != st:
                problems.append(f"lifecycle.abandoned: {st!r} is final: a record stays there when its work is "
                                f"cancelled; leave it out")
        for st in states:
            exits = [t for t in trans if leaves({"final": final}, t, st) and t["to"] != st]
            if exits and all(t["by"] == "workflow" for t in exits) and st not in abandoned:
                problems.append(f"lifecycle.abandoned: only workflows move a record out of {st!r}; say where it goes "
                                f"if that work is cancelled (\"abandoned\": {{ {st!r}: ... }})".replace("'", '"'))
        for t in trans:  # a move by the workflow that says nothing but what abandoned says already
            if t["by"] == "workflow" and not (t["asks"] or t["requires"] or t["sign"] or t["screen"]) \
                    and t["from"] and all(f in states and abandoned.get(f) == t["to"] for f in t["from"]):
                frm = [repr(f) for f in t["from"]]
                problems.append(f"lifecycle.transition to {t['to']!r}: abandoned already moves a record there from "
                                f"{' and '.join([', '.join(frm[:-1]), frm[-1]] if frm[:-1] else frm)} when its work "
                                f"is cancelled; leave it out")
        for st, to in abandoned.items():  # the move itself, for each pair no transition of the type's makes
            if st != to and st in states and to in states and st not in final \
                    and not any(x["to"] == to and leaves({"final": final}, x, st) for x in trans):
                trans.append(move_row([st], to, by="workflow", label=labels.get(to) or state_words(to), abandon=True))
        progress = lc.get("progress") or {}  # the column of a board of several types each state is in, where the type says it
        if not isinstance(progress, dict):
            problems.append("lifecycle.progress: a table of state = " + " | ".join(PROGRESS))
            progress = {}
        problems += [f"lifecycle.progress: {st!r} is not one of its states" for st in progress if st not in states]
        problems += [f"lifecycle.progress: {st} is {v!r}, not one of {', '.join(PROGRESS)}" for st, v in progress.items()
                     if v not in PROGRESS]
        in_use = lc.get("in_use")  # the state people work from; while revised, the last such version stays shown
        if in_use is not None and in_use not in states:
            problems.append(f"lifecycle.in_use: {in_use!r} is not one of its states")
        finished = lc.get("terminal") or []
        revising = revising_states(states, trans, in_use, final, finished if _strings(finished) else ())
        drop_revision = _drop_revision(lc.get("drop_revision"), revising, problems)
        tones = _lifecycle_tones(lc.get("tones"), states, problems)
        terminal = lc.get("terminal") or []  # the states in which the work on a record is finished
        if not _strings(terminal):
            problems.append("lifecycle.terminal: a list of its states")
            terminal = []
        for st in terminal:
            if st not in states:
                problems.append(f"lifecycle.terminal: {st!r} is not one of its states")
        # one that no move leaves and that is not marked counts all the same: a type from before the mark. A new version
        # marks it (``catalog.unmarked_problems``). The state a record starts in is never taken for an end.
        unmarked = [st for st in states if st not in terminal and st != initial
                    and not any(leaves({"final": final}, t, st) and t["to"] != st for t in trans)]
        uncounted = lc.get("uncounted") or []  # states that are no part of how far the work above is: work never done, or no work at all
        if not _strings(uncounted) or not set(uncounted) <= set(states):
            problems.append("lifecycle.uncounted: a list of its states, those that are no part of how far the work above it is, "
                            "e.g. \"uncounted\": [\"wont-do\"]")
            uncounted = []
        lc = {"field": lf, "path": (fd or {}).get("path", lf), "states": states, "initial": initial, "tones": tones, "progress": dict(progress),
              "uncounted": list(uncounted),
              "starts": list(starts), "transition": trans, "locked": locked, "final": final, "gone": gone,
              "terminal": [st for st in states if st in terminal or st in unmarked], "unmarked": unmarked,
              "abandoned": abandoned, "in_use": in_use, "revising": revising, "labels": labels,
              "edit_by": edit_by, "comment_by": comment_by, "obsolete": obsolete, "drop_revision": drop_revision}
    flag_tones = _flag_tones(doc.get("flag_tones"), bool(doc.get("flag")), problems)
    for key in ("date", "flag", "version"):
        p = doc.get(key)
        if p and not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*(\.([A-Za-z0-9_]+))*", str(p)):
            problems.append(f"{key}: {p!r} is a dotted path into the record")
        elif p and not _resolves(p, fields) and not (p == STATE_KEY and key == "flag" and not doc.get("lifecycle")):   # (a workflow's states)
            problems.append(f"{key}: {p!r} is not the path of any of its fields")
    vf = next((f for f in fields if f["path"] == doc.get("version")), None) if doc.get("version") else None
    if doc.get("version") and _resolves(doc["version"], fields) and (
            vf is None or vf["type"] not in ("number", "decimal", "string") or vf.get("list")):
        problems.append(f"version: {doc['version']!r} is not a number or text field of one value (what its readers "
                        f"number its versions by: a document's revision)")
    sigs = []
    for g in _tables(doc, "signature", problems, "signature"):
        meaning = str(g.get("meaning", "")).strip()
        problems += _unknown(f"signature {meaning or len(sigs) + 1!r}", g, "signature")
        if not meaning:
            problems.append("signature: say what signing means, e.g. 'Approved for release'")
            continue
        if "drop" in g:  # a type under another drops its parent's signature (``_merge``): none is left to drop here
            problems.append(f"signature {meaning!r}: drop is for a type under another, which has none of that meaning")
            continue
        states = g.get("states", []) or []
        states = [states] if isinstance(states, str) else states
        roles = g.get("roles", []) or []
        roles = [roles] if isinstance(roles, str) else roles
        if not _strings(states) or not _strings(roles):
            problems.append(f"signature {meaning!r}: states and roles are lists of words")
            continue
        for st in states:
            if lc is not None and st not in lc["states"]:
                problems.append(f"signature {meaning!r}: {st!r} is not one of its states")
        power = g.get("power")   # a power's instead of a group's: signed as a definition is approved (``Hub.power_refusal``)
        if power is not None and power not in SIGNING_POWERS:
            problems.append(f"signature {meaning!r}: power is {' or '.join(SIGNING_POWERS)}, not {power!r}")
            power = None
        if power and (roles or g.get("readers") or g.get("moves_to")):
            problems.append(f"signature {meaning!r}: power says who signs it, by a move that names it: no roles, readers or moves_to beside it")
        sigs.append({"meaning": meaning, "roles": list(roles), "power": power, "states": list(states), "moves_to": g.get("moves_to"),
                     "readers": g.get("readers") is True,  # readers: everyone who reads it is asked to sign it
                     "not_by": _signature_not_by(meaning, g.get("not_by"), fields, problems)})
        if "readers" in g and not isinstance(g["readers"], bool):
            problems.append(f"signature {meaning!r}: readers is true or false")
        if g.get("moves_to") and (lc is None or g["moves_to"] not in lc["states"]):
            problems.append(f"signature {meaning!r}: moves_to {g['moves_to']!r} is not one of its states")
        if g.get("moves_to") and not g.get("roles"):
            problems.append(f"signature {meaning!r}: a signature that moves the record says which groups may sign it")
    for t in (lc or {}).get("transition", []):
        # a type that lists no signature at all lets whoever may write it sign with the meaning of the move (a training record's own);
        # one under another, or one that lists some, names the signature its move signs
        if t.get("sign") and (sigs or parent is not None) and not any(g["meaning"] == t["sign"] for g in sigs):
            problems.append(f"lifecycle.transition to {t['to']!r}: sign {t['sign']!r} is not one of its signatures' "
                            f"meanings ({', '.join(repr(g['meaning']) for g in sigs) or 'none'})")
    screens = _screens(doc, fields, base_map, lc, problems)
    shared = _shared_screens(doc, screens, problems)
    moved = {f["name"] for f in fields if f.get("by") == "move"}  # a later step's: given only by its move
    asked = {n for t in (lc or {}).get("transition", []) for n in t["asks"]}
    if parent is not None:  # its parent's, which a move it drops asked for (``_lifecycle_narrowed``): a field stays
        asked |= {n for t in (parent.lifecycle or {}).get("transition", []) for n in t.get("asks") or []}
    # a screen it shares, or one its workflow asks, may show it: which fields those show is not known here (``CatalogMixin._screen_problems``)
    # (a type with no lifecycle of its own has the moves of a workflow: the one it names, or the one that says it is its usual one)
    elsewhere = bool(doc.get("workflow")) or not doc.get("lifecycle") or any(t["screen"] in shared for t in (lc or {}).get("transition", []))
    problems += [UNASKED.format(n) for n in sorted(moved - asked) if not elsewhere]
    for sc in screens.values():
        forms = [o for o in sc["on"] if o in ("create", "edit")]
        for n in [n for tab in sc["tabs"] for n in tab["fields"] if n in moved] if forms else []:
            problems.append(f"screen {sc['id']}: {n} is \"by\": \"move\", given only by the move that asks for it, "
                            f"not on the {' or '.join(forms)} form")
    label = str(doc.get("label") or tid)
    rt = RecordType(id=tid, label=label, plural=str(doc.get("plural") or plural_of(label)),
                    data_class=str(doc.get("scheme") or ("" if base_ok or unresolved else
                                                         parent.data_class if parent is not None else unsaid_scheme(tid))), fields=fields,
                    subject=doc.get("subject") is True, space=doc.get("space") is True,
                    agent_drafts=doc.get("agent_drafts") is True,
                    strict=doc.get("strict", True) is not False, date=doc.get("date"), flag=doc.get("flag"),
                    flag_tones=flag_tones,
                    object_references=doc.get("object_references") is True,
                    dropped_notes=_dropped_notes(doc.get("dropped_notes"), fields, problems),
                    version=doc.get("version"),
                    alert=doc.get("alert") is True, active=active, order=order,
                    lifecycle=lc, summary=str(doc.get("summary", "")), source=source, signatures=sigs,
                    abstract=abstract, extends=parent.id if parent else base.id if base else None, base_map=base_map,
                    title=doc.get("title"), short_title=doc.get("short_title"), screens=screens,
                    shared_screens=shared, screen_adds=_screen_adds(parent, own, shared),
                    dropped_signatures=_dropped_signatures(parent, own, sigs),
                    ancestors=(parent.id, *parent.ancestors) if parent else (base.id, *base.ancestors) if base else (),
                    base=base.id if base else None, base_last=after, doc=doc)
    kin = {tid, *rt.ancestors}  # its own kind: itself and the types above it
    problems += _check_owner(rt, doc, owners, base_map, kin)
    if "key" in doc:
        if isinstance(doc["key"], dict):
            problems += _check_key_from(rt, doc["key"])
        elif isinstance(doc["key"], str) and TYPE_KEY.fullmatch(doc["key"]):
            rt.key = doc["key"]
        else:
            problems.append(f"key: one to eight capital letters and digits, starting with a letter (ENG, OPS), not "
                            f"{doc['key']!r}; or an object saying where it comes from: {{\"from\": \"project.code\"}}")
    if parent is not None and parent.key_from and "key" in doc and doc["key"] != parent.doc.get("key"):
        problems.append(f"key: {parent.id} is keyed from {parent.doc['key']['from']}; a type under it shares that key "
                        f"and sets none of its own")
    if not rt.key and not rt.key_from:
        rt.key = default_key(label)
    codes = [f["name"] for f in fields if f.get("key_code")]
    problems += [f"field {f['name']}: made_from: {f['made_from']!r} is not a field of one line of text of this type" for f in fields
                 if f.get("made_from") and not any(x["name"] == f["made_from"] and x["type"] == "string" and not x.get("list") for x in fields)]
    if len(codes) > 1:
        problems.append(f"field {codes[1]}: key_code: {codes[0]} is the code already; a type has one")
    said, why = _said_of_field(rt, doc, own, "date", "date")   # (a key may be a path into the record, which no field is)
    problems += why
    rt.date = said if isinstance(said, str) else None
    if base is not None:
        rt.date = rt.date or base.date
        rt.subject = doc.get("subject", base.id == "Subject") is True
    for key in ("title", "short_title"):
        tmpl = getattr(rt, key)
        if not tmpl:
            continue
        problems += [f"{key}: {p}" for p in _check_title(tmpl)]
        known = {f["name"] for f in fields if "*" not in f["path"]} | set(base_map)
        for n in TITLE_PART.findall(tmpl):
            if n not in known:
                near = difflib.get_close_matches(n, sorted(known), n=1)
                problems.append(f"{key}: {{{n}}} is not one of its fields" + (f" (did you mean {{{near[0]}}}?)"
                                                                           if near else ""))
    parent_name = doc.get("parent")
    if parent_name is None and base is not None and base.parent:  # a base that names its tree field: the field that holds it
        parent_name = ((base_map.get(base.doc["parent"]) or {}).get("fields") or [None])[0]
    in_tree = base is not None and bool(base.parent)  # one tree with every type under the base (``tree_base``)
    if parent_name:
        pf = rt.field(str(parent_name))
        # under a base that names a tree, the field may point at any type under the base, not only its own kind
        # (the catalog checks the types it names: ``CatalogMixin._tree_problems``)
        if not pf or pf["type"] != "reference" or pf.get("list") or "*" in pf["path"] \
                or not (in_tree or kin & set(pf["target"]) or pf["name"] == OWNER_FIELD):
            problems.append(f"parent: {parent_name!r} is not a field that refers to one other {tid}")
        else:
            rt.parent = pf["path"]
    if doc.get("members") is not None:
        problems += _check_members(rt, doc["members"])
    if doc.get("access") is not None:
        problems += _check_access(rt, doc["access"])
    problems += _check_graphs(rt)
    rt.slug = str(doc.get("slug") or re.sub(r"[^a-z0-9]+", "-", rt.plural.lower()).strip("-"))
    if not SLUG.fullmatch(rt.slug) or rt.slug in RESERVED_SEGMENTS:
        problems.append(f"slug: {rt.slug!r} cannot be a part of an address: give one of lowercase letters, digits and "
                        f"dashes, starting with a letter, and not one of {', '.join(sorted(RESERVED_SEGMENTS))}")
    rt.links, more = _check_links(doc.get("link", []), rt)
    problems += more
    problems += _check_field_classes(rt)
    nav = doc.get("navigator")
    if nav is not None:
        hide = nav.get("hide", []) if isinstance(nav, dict) else None
        states = set((rt.lifecycle or {}).get("states", [])) or set(
            next((f.get("choices", []) for f in rt.fields if rt.lifecycle and f["path"] == rt.lifecycle["path"]), []))
        if not isinstance(nav, dict):
            problems.append("navigator: a table of tops (words) and hide (states)")
        elif set(nav) - KEYS["navigator"]:
            problems += _unknown("navigator", nav, "navigator")
        elif not parent_name:
            problems.append("navigator: only a type whose records form a tree (parent) has one")
        elif not isinstance(hide, list) or any(not isinstance(h, str) or (states and h not in states) for h in hide):
            problems.append(f"navigator.hide: states of its lifecycle ({', '.join(sorted(states)) or 'none'})")
        else:
            # ``says_tops``: it gives the tree's tops (its spaces); in a tree of several types only one does, the others
            # say only which of their own states to hide
            rt.navigator = {"tops": str(nav.get("tops") or rt.plural)[:40], "hide": list(hide),
                            "says_tops": bool(nav.get("tops"))}
    has_text = any(f["type"] == "markdown" for f in rt.fields)
    if "layout" not in doc and base is not None and base.layout == "page" and has_text:
        rt.layout = "page"  # a base that is a page lays out the types under it as pages, unless they say otherwise
    else:
        layout = doc.get("layout", "record")
        if layout not in ("record", "page"):
            problems.append(f"layout: 'record' or 'page', not {layout!r}")
        elif layout == "page" and not has_text:
            problems.append("layout: a page is formatted text; give the type a field of type markdown")
        else:
            rt.layout = layout
    if doc.get("contact") is not None:
        problems += _check_contact(rt, doc["contact"])
    if doc.get("followers") is not None:
        problems += _check_followers(rt, doc["followers"])
    said, why = _said_of_field(rt, doc, own, "assignee", "assignee")
    problems += why
    if said is not None:
        f, why = _one_field(rt, said, "a member field that names one person", ("member",), "assignee")
        if f and f.get("data_class"):
            why = f"assignee: {f['name']} is read on an access scheme of its own; who has a record is said to whoever may open it"
        problems += [why] if why else []
        rt.assignee = f["path"] if f else None
    elif base is not None and base.assignee:   # as its core base says, by whatever field holds it here (none: the type has none)
        f = rt.base_field(next(x["name"] for x in base.fields if x["path"] == base.assignee))
        rt.assignee = f["path"] if f and f["type"] == "member" and not f.get("list") and not f.get("data_class") else None
    if rt.agent_drafts and rt.assignee:
        problems.append("agent_drafts: an agent is asked beside the assignee the core keeps, and a field of this type says who has its records (assignee)")
    said, why = _said_of_field(rt, doc, own, "due", "due")
    problems += why
    if said is not None:
        f, why = _one_field(rt, said, "a date or a time of one value", ("date", "datetime"), "due")
        problems += [why] if why else []
        rt.due = f["path"] if f else None
    if doc.get("totals") is not None:
        problems += _check_totals(rt, doc["totals"])
    if doc.get("change_kind_by") is not None:
        problems += _check_change_kind_by(rt, doc["change_kind_by"])
    if doc.get("made_by") is not None:
        problems += _check_made_by(rt, doc["made_by"])
    problems += _check_pattern(rt, doc, own)
    if doc.get("instead_of") is not None:
        problems += _check_instead_of(rt, doc["instead_of"], own.get("instead_of"))
    adds = doc.get("adds")
    if adds is not None and not (isinstance(adds, list) and all(isinstance(x, str) and x for x in adds)):
        problems.append('adds: a list of record type ids, as in "adds": ["Page", "Procedure"]: the kinds its page offers '
                        'to add under a record first, in this order')
    when = doc.get("adds_when")
    if when is not None:
        try:
            if not isinstance(when, str) or not when.strip():
                raise expr.ExprError("a condition")
            bad = [p for p in expr.paths(when) if not p.startswith("record.") and p != "today"]
        except expr.ExprError:
            bad = ["a condition"]
        if bad:
            problems.append('adds_when: a condition over the record, as in adds_when = "record.status != \'done\'": '
                            'its page offers to add under it only while it holds')
    offered = doc.get("offered_in")
    if offered is not None:
        try:
            if not isinstance(offered, str) or not offered.strip():
                raise expr.ExprError("a condition")
            bad = [p for p in expr.paths(offered) if not p.startswith("record.") and p != "today"]
        except expr.ExprError:
            bad = ["a condition"]
        if bad:
            problems.append('offered_in: a condition over the record at the top of the place (the space, for a folder in one), as in '
                            'offered_in = "record.holds_templates": a page offers to make one there only while it holds')
    if doc.get("workflow") is not None:
        problems += _check_workflow(rt, doc["workflow"])
    for f in rt.fields:
        if f.get("same"):
            other, why = _one_field(rt, f["same"], "a field of one value", tuple(FIELD_TYPES - {"table"}), f"field {f['name']}: same")
            if why is None and other["name"] == f["name"]:
                why = f"field {f['name']}: same: a field cannot share a scope with itself"
            if why:
                problems.append(why)
    for f in rt.fields:
        for name in (f.get("change_by") or {}).get("fields", []):
            _, why = _one_field(rt, name, "a member field of one value", ("member",), f"field {f['name']}: change_by")
            if why:
                problems.append(why)
    for t in (rt.lifecycle or {}).get("transition", []):
        for name in (t.get("only_by") or {}).get("fields", []):
            _, why = _one_field(rt, name, "a member field of one value", ("member",),
                                f"lifecycle.transition to {t['to']!r}: only_by")
            if why:
                problems.append(why)
    for name in dict.fromkeys(n for rules in ((rt.lifecycle or {}).get("edit_by") or {}).values() for r in rules for n in r["fields"]):
        _, why = _one_field(rt, name, "a member field of one value", ("member",), "lifecycle.edit_by")
        if why:
            problems.append(why)
    drops = (rt.lifecycle or {}).get("drop_revision") or {}
    for name in (drops.get("only_by") or {}).get("fields", []):
        _, why = _one_field(rt, name, "a member field of one value", ("member",), "lifecycle.drop_revision: only_by")
        if why:
            problems.append(why)
    for name in drops.get("clear") or []:   # a note alone: clearing what a signature covers would undo the approval that stands
        if not (rt.field(name) or {}).get("note"):
            problems.append(f"lifecycle.drop_revision: clear: {name!r} is not a field of it that is a note (\"note\": true)")
    for key, types in (("on", ("date", "datetime")), ("by", ("reference",))):
        name = ((rt.lifecycle or {}).get("obsolete") or {}).get(key)
        if name:
            _, why = _one_field(rt, name, f"a {'/'.join(types)} field of one value", types, f"lifecycle.obsolete: {key}")
            if why:
                problems.append(why)
    if sum(1 for f in rt.fields if f.get("rank")) > 1:
        problems.append("rank: a type keeps one manual order: only one of its fields has \"rank\": true")
    said = [x["name"] for x in _tables(doc, "field", [], "field") if x.get("unique") is True and isinstance(x.get("name"), str)]
    if doc.get("unique") is not None or said:
        problems += _check_unique(rt, doc.get("unique"), said)
    problems += _check_unsearched(rt)
    if doc.get("number") is not None:
        problems += _check_number(rt, doc["number"])
    if doc.get("package") is not None:
        problems += _check_package(rt, doc["package"])
    if doc.get("check") is not None:
        rt.checks, more = _check_checks(rt, doc["check"], "check")
        problems += more
    for t in (rt.lifecycle or {}).get("transition", []):  # a move's checks read fields the type now has
        if t.get("check"):
            t["check"], more = _check_checks(rt, t["check"], f"lifecycle.transition to {t['to']!r}: check",
                                             parts=True)
            problems += more
    if doc.get("keep") is not None:  # after the checks: whether only a workflow makes it reads them
        problems += _check_keep(rt, doc["keep"])
    if catalog is not None:
        try:
            problems += [p for p in catalog.check_type(rt) if p not in problems]
        except Exception:  # noqa: BLE001 - the type's own problems say why
            pass
    if refused:
        problems = _without_echoes(problems, refused, lc)
    if problems:
        raise DefinitionError(problems)
    return rt


def _without_echoes(problems: list[str], refused: set[str], lc) -> list[str]:
    """A field refused for its own reason (a choice with no choices) is said once: what then fails only for want of
    the field ("there is no field 'status'", and, when it is the lifecycle's field, "'x' is not one of its states") is
    left out, and comes back as a real problem if the field is fixed and the rest still fails."""
    states_lost = isinstance(lc, dict) and str(lc.get("field", "status")) in refused and not lc.get("states")
    out = []
    for p in problems:
        m = re.search(r"there is no field '([^']*)'", p)
        if m and m.group(1) in refused:
            continue
        if states_lost and ("is not one of its states" in p or "list its states" in p):
            continue
        out.append(p)
    return out


OWNER_FIELD = "owned_by"  # the reference field the core gives a type that says ``owner = ...``


def _owner_decl(doc: dict, problems: list) -> list[str] | None:
    """``owner = "Project"`` or ``owner = ["Space", "DocumentFolder"]``: the types whose records may own a record of this
    type, as a list; None when the type has no owner (or says it wrongly: the problem is added)."""
    said, old = doc.get("owner"), doc.get("part_of")
    if doc.get("space") is True and (said is not None or old):
        problems.append("space: a space is above everything it holds, so it is kept in nothing: give it no owner")
    if "hidden" in doc and doc.get("hidden") is True and said is None and not old:
        problems.append("hidden: says a type's records are reached only through their owner; give it an owner")
    if said is None:
        return None
    if old:
        problems.append("part_of: is the older way to say owner (with \"hidden\": true), over a field of your own; say one of them")
        return None
    names = [said] if isinstance(said, str) else said
    if not (isinstance(names, list) and names and all(isinstance(n, str) and TYPE_ID.fullmatch(n) for n in names)):
        problems.append('owner: a record type, or a list of them, e.g. "owner": "Boat" or "owner": ["Dock", "Boat"]')
        return None
    if len(set(names)) != len(names):
        problems.append(f"owner: {next(n for n in names if names.count(n) > 1)} is named twice")
        return None
    return list(names)


def _owner_field_raw(raw: dict, owners: list[str], problems: list) -> dict:
    """The core's reference to the owner (``owned_by``) as a field: required, to the owner types the type names. A type
    that writes the field itself gives only its words (label, help, show, ...); what it points at is ``owner``'s."""
    said = raw.get("target")
    said = [said] if isinstance(said, str) else said
    if said and set(said) != set(owners):
        problems.append(f"field {OWNER_FIELD}: it points at the owner ({', '.join(owners)}), as owner says; say none of its own")
    if raw.get("type", "reference") != "reference" or raw.get("list") or "path" in raw or raw.get("required") is False:
        problems.append(f"field {OWNER_FIELD}: the reference to the owner is required and one record; a type gives only its label and help")
    return {"label": "Belongs to", "help": "the record this one belongs to", **raw, "name": OWNER_FIELD, "type": "reference",
            "target": list(owners), "required": True, "rel": raw.get("rel") or OWNER_FIELD}


def _check_owner(rt: "RecordType", doc: dict, owners: list[str] | None, base_map: dict, kin: set) -> list[str]:
    """Sets ``rt.owner``, ``hidden`` where its records are reached only through their owner (``hidden = true``, or the
    older ``part_of``). ``part_of = "<field>"`` is ``owner`` over a field of the type's own, which holds the one record
    that owns it; it is hidden, never of its own kind, and must be required."""
    if owners:
        pf = rt.field(OWNER_FIELD)
        if pf is None:  # the field was refused: its problems are said
            return []
        rt.owner = {"field": pf["name"], "path": pf["path"], "target": list(owners), "hidden": doc.get("hidden") is True}
        if rt.owner["hidden"] and kin & set(owners):
            return ["hidden: a record is not hidden under its own kind; for a tree, say parent"]
        return []
    if not doc.get("part_of"):
        return []
    name = str(doc["part_of"])
    own = ((base_map.get(name) or {}).get("fields") or [name])[0] if name in base_map else name
    pf = rt.field(own)
    if not pf or pf["type"] != "reference" or pf.get("list") or "*" in pf["path"]:
        return [f"part_of: {name!r} is not a field that refers to one record (the one that owns it)"]
    if not pf.get("required"):
        return [f"part_of: {name!r} must be required: {a_an(mid_sentence(rt.label))} never exists without its owner"]
    if kin & set(pf["target"]):
        return ["part_of: a record is not part of its own kind; for a tree, say parent"]
    rt.owner = {"field": pf["name"], "path": pf["path"], "target": list(pf["target"]), "hidden": True}
    return []


def owner_chain_types(rt: "RecordType", record_type) -> list[str]:
    """Every type up the owner chain of ``rt`` (its owners, theirs, ...), nearest first, none twice; ``record_type``
    reads a type by id (None: unknown, so not followed)."""
    out, todo = [], list((rt.owner or {}).get("target") or [])
    while todo:
        t = todo.pop(0)
        if t in out or t in ("*", ROOT):
            continue
        out.append(t)
        ort = record_type(t)
        todo += [x for x in ((ort.owner or {}).get("target") or []) if ort is not None]
    return out


def _check_key_from(rt: RecordType, raw: dict) -> list[str]:
    """``key = { from = "client.code" }``: a record's key starts with the code of the record it points at, as a
    client's code starts its engagements' keys (WEB-1, WEB-2; OPS-1). ``from`` is a required reference field of the
    type, a dot, and the field of the record it points at that holds the code (``key_code = true`` there, which the
    catalog checks: ``CatalogMixin._key_problems``). A record that points at another client is keyed anew in that
    write and its old key still finds it. Sets ``rt.key_from`` when sound."""
    out = _unknown("key", raw, "key")
    said = raw.get("from")
    name, _, code = said.partition(".") if isinstance(said, str) else ("", "", "")
    word = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
    if name == "owner" and rt.owner and (not code or word.fullmatch(code)):  # the owner's: the root of its chain's code
        rt.key_from = {"field": rt.owner["field"], "path": rt.owner["path"], "code": code or None,
                       "target": rt.owner["target"][0], "owner": True}
        return out
    if name == "owner" and not rt.owner:
        return out + ['key.from: "owner" is the owner\'s code, for a type that says "owner": "<Type>"']
    if not (word.fullmatch(name) and word.fullmatch(code)):
        return out + ['key.from: name a reference field of this type and, after a dot, the field of the record it '
                      'points at that holds the code, e.g. {"from": "project.code"}']
    f, why = _one_field(rt, name, "a reference to one record", ("reference",), "key.from")  # a field of this type
    if why:
        return out + [why]
    if not f.get("required"):
        out.append(f"key.from: {name} is not required: a record with none could not be keyed")
    if len(f["target"]) != 1 or f["target"][0] == "*":
        out.append(f"key.from: {name} points at {' or '.join(f['target']) or 'nothing'}; it must point at one type, "
                   f"whose {code} field holds the code")
    if not out:
        rt.key_from = {"field": f["name"], "path": f["path"], "code": code, "target": f["target"][0]}
    return out


def _check_workflow(rt: RecordType, w) -> list[str]:
    """``workflow``: the workflow that moves a record of this type from open to closed. Creating a record starts it,
    about that record, however it is created (a form, the calendar, the API, another workflow's step); the record's
    lifecycle state is where that work is. Sets ``rt.workflow`` when sound.

        workflow = "order-handling"
        workflow = { id = "order-handling", when = "record.status in ['requested', 'booked']" }   # only these start it
        workflow = { id = "lab-result-review", again = "record.status == 'corrected'" }

    ``again``: a write that does not move the record's state (a lab writing status = "corrected" on a result already
    reviewed) and makes this condition hold, where it did not before, starts the workflow about the record again,
    from where it is, when no run of it is walking it (``starts_again``). ``when`` does not apply to it.

        workflow = { id = "engagement-simple", from = "client.workflow" }   # the id is the default

    ``from``: the workflow is chosen by a scope record: the type's reference field ``client`` names it, and that
    record's choice field ``workflow`` lists the workflows its records may follow (the catalog checks each one,
    ``CatalogMixin._from_problems``). A record keeps the workflow it was given (``records.workflow``) until its scope
    record chooses another, or it moves to a scope that does (``Hub._hand_over``).
    """
    if isinstance(w, str):
        w = {"id": w}
    if not isinstance(w, dict) or set(w) - {"id", "when", "again", "from"} or not isinstance(w.get("id"), str) \
            or not re.fullmatch(r"[a-z0-9][a-z0-9-]*", w.get("id") or ""):
        return ["workflow: the id of a workflow, e.g. \"order-handling\", or { \"id\": ..., \"when\": \"<condition over "
                "record>\", \"from\": \"<reference field>.<choice field>\" }"]
    scope = w.get("from")
    if scope is not None and isinstance(scope, str) and re.fullmatch(r"owner(\.[a-z][a-z0-9_]*)?", scope):
        if not rt.owner:
            return ['workflow.from: "owner" is the workflow the owner chooses, for a type that says "owner": "<Type>"']
        scope = f"{rt.owner['field']}.{scope.partition('.')[2] or 'workflow'}"   # the owner's choice field: workflow
        w = {**w, "from": scope, "owner": True}
    if scope is not None:
        said = re.fullmatch(r"([a-z][a-z0-9_]*)\.([a-z][a-z0-9_]*)", scope) if isinstance(scope, str) else None
        if not said:
            return ["workflow.from: the reference field that names the scope record and the choice field of that "
                    "record that lists the workflows, e.g. \"client.workflow\""]
        ref = rt.field(said[1])
        if ref is None or ref["type"] != "reference" or "*" in ref["path"]:
            return [f"workflow.from: {said[1]!r} is not a reference field of this type (one record, not a list)"]
    conds = {}
    for key in ("when", "again"):
        cond = w.get(key)
        if cond is None:
            continue
        if not isinstance(cond, str) or not cond.strip():
            return [f"workflow.{key}: a condition over record, e.g. \"record.status == 'requested'\""]
        try:
            expr.check(cond)
        except expr.ExprError as exc:
            return [f"workflow.{key}: {exc}"]
        conds[key] = cond
    if not rt.lifecycle and (scope is not None or any(f["path"].split(".")[0] == STATE_KEY for f in rt.fields)):
        return [f"workflow: a type with no lifecycle has the states of the one workflow it names, kept under {STATE_KEY!r}: give it "
                f"a lifecycle, or leave out from and a field of that name"]
    rt.workflow = {"id": w["id"], "when": conds.get("when"), **({"again": conds["again"]} if "again" in conds else {}),
                   **({"from": scope} if scope is not None else {}), **({"owner": True} if w.get("owner") else {})}
    return []


def scope_of(rt: RecordType) -> tuple[str, str] | None:
    """(the reference field, the choice field of the record it names) when the type's workflow is chosen by a scope
    record (``workflow.from``), else None."""
    scope = (rt.workflow or {}).get("from")
    return tuple(scope.split(".", 1)) if scope else None


UNIQUE_TYPES = ("string", "number", "decimal", "date", "datetime", "choice", "member", "reference")


def _check_unsearched(rt: RecordType) -> list[str]:
    """``"search": false`` on a field that a record is named or looked up by: its title, its code, its identifier, what makes it the
    same as another. Those are looked for among the words of the records, so one left out of them would be missed without a word."""
    named = {n for t in (rt.title, rt.short_title) if t for n in TITLE_PART.findall(t)} | {"name", "identifier"} & set(rt.base_map)
    by = {**{n: "a key in unique" for k in rt.unique for n in k},
          **{x: "its name" for n in named for x in (rt.base_map.get(n) or {}).get("fields") or [n]}}
    return [f"field {f['name']}: \"search\": false is not for a field its records are found by ({why})" for f in rt.unsearched
            if (why := by.get(f["name"]) or next((k for k in ("identifier", "key_code", "match") if f.get(k)), None))]


def _not_unique(f: dict) -> str:
    """Why no key is made of the field ``f``, or nothing."""
    if f.get("list") or "*" in f["path"]:
        return "holds several values; a key is one value per record"
    return "" if f["type"] in UNIQUE_TYPES else f"is {f['type']}; a key is one of {', '.join(UNIQUE_TYPES)}"


def _check_unique(rt: RecordType, raw, said=()) -> list[str]:
    """Values no two records of the type share. A field says so itself (``"unique": true``; ``said``: the names of those that do), or
    the type's ``unique`` lists keys: each a field, or a list of fields that together are the key (a serial is unique
    within its part), which only the list says. Sets ``rt.unique`` when sound.

        unique = ["code"]
        unique = ["code", ["part", "serial"]]

    A key is checked when a record is written with every one of its fields filled in; a record that leaves one empty
    (a part with no serials) shares nothing. Text is compared as a search compares it: "GL-M", "gl-m" and " GL-M"
    are one code."""
    if raw is not None and (not isinstance(raw, list) or not raw):
        return ['unique: a list of fields, or of lists of fields that together are unique, e.g. ["code"] or '
                '[["part", "serial"]]']
    keys, problems = [], []
    for k in raw or []:
        names = [k] if isinstance(k, str) else k
        if not _strings(names) or not names:
            problems.append(f"unique: {k!r} is a field name, or a list of field names")
            continue
        if len(set(names)) != len(names):
            problems.append(f"unique: {names!r} names a field twice")
            continue
        for n in names:
            f = rt.field(n)
            if f is None:
                near = difflib.get_close_matches(n, [x["name"] for x in rt.fields], n=1)
                problems.append(f"unique: there is no field {n!r}" + (f' (did you mean "{near[0]}"?)' if near else ""))
            elif why := _not_unique(f):
                problems.append(f"unique: {n} {why}")
        if sorted(names) in [sorted(x) for x in keys]:
            problems.append(f"unique: {names!r} is listed twice")
        keys.append(list(names))
    for n in dict.fromkeys(said):
        if (f := rt.field(n)) is None:
            continue   # (what is wrong with the field itself is said of it)
        if why := _not_unique(f):
            problems.append(f"field {n}: unique: it {why}")
        elif [n] not in keys:
            keys.append([n])
    if not problems:
        rt.unique = keys
    return problems


def _check_members(rt: RecordType, raw) -> list[str]:
    """``[members]``: the type is a scope whose records' own fields say who may see each (``limits.said``). They list who is in them in
    ``field`` (a member field that holds a list); ``override`` names roles that reach every record of the type (the catalog checks they exist);
    ``restricted`` names a boolean field: only a record with it true is limited; ``roles`` names a field listing
    the roles that reach that record alone. Sets ``rt.members`` when sound."""
    if not isinstance(raw, dict):
        return ['members: a table naming its field, e.g. [members] field = "members"']
    out = _unknown("members", raw, "members")
    f = rt.field(raw["field"]) if isinstance(raw.get("field"), str) else None
    if f is None:
        near = difflib.get_close_matches(str(raw.get("field")), [x["name"] for x in rt.fields], n=1)
        out.append(f"members.field: name the field that lists its members ({raw.get('field')!r} is not one of its "
                   f"fields" + (f'; did you mean "{near[0]}"?' if near else "") + ")")
    elif f["type"] != "member" or not f.get("list") or "*" in f["path"]:
        what = f"{'a list of ' if f.get('list') else ''}{f['type']}"
        out.append(f"members.field: {f['name']} is {what}; a record lists its members in a field of type member "
                   f"that holds a list (\"list\": true)")
    override = raw.get("override", [])
    if not _strings(override) or len(set(override)) != len(override):
        out.append('members.override: a list of the groups that reach every record of the type, each once, e.g. '
                   '["auditor"]')
        override = []
    rf = None
    if raw.get("restricted") is not None:
        rf, why = _one_field(rt, raw["restricted"], "a yes or no (boolean) of one value", ("boolean",), "members.restricted")
        if why:
            out.append(why)
    lf = None
    if raw.get("roles") is not None:
        lf = rt.field(raw["roles"]) if isinstance(raw["roles"], str) else None
        if lf is None or lf["type"] not in ("string", "choice") or "*" in lf["path"] or not (
                lf.get("list") or lf["type"] == "string"):
            out.append("members.roles: name a field (a list of words or choices) that lists the groups "
                       "that reach a record of the type")
            lf = None
    if not out:
        rt.members = Members(f["name"], tuple(override), rf["name"] if rf else None, f["path"],
                             rf["path"] if rf else None, lf["name"] if lf else None, lf["path"] if lf else None)
    return out


def _check_access(rt: RecordType, raw) -> list[str]:
    """``[access] scope = "<field>"``: a record of the type is seen only by the members of the scope record that field
    names (and who holds one of its type's override roles). The field is a required reference of one value; the
    catalog checks it points at scope types (those with ``[members]``). A scope is not under another scope, and a part
    takes its owner's scope, so says none of its own. Sets ``rt.access`` (the field's name) when sound."""
    if not isinstance(raw, dict):
        return ['access: a table naming the scope field, e.g. [access] scope = "client"']
    out = _unknown("access", raw, "access")
    f, why = _one_field(rt, raw.get("scope"), "a reference to one record", ("reference",), "access.scope")
    if why:
        out.append(why)
    elif not f.get("required"):
        out.append(f"access.scope: {f['name']} is required: a record never exists outside a scope, so it names one")
    if rt.doc.get("members") is not None:
        out.append("access: a scope is never itself under [access]: one hop only, no chains of scopes")
    if rt.owner:
        out.append("access: a part takes its owner's scope: leave [access] to the type that owns it")
    if not out:
        rt.access = f["name"]
    return out


def _check_number(rt: RecordType, raw) -> list[str]:
    """``[number]``: the number the hub gives each record of the type once, in a series with no gaps. Sets
    ``rt.number`` when sound, and marks its field as written by no one's hand (off every form)."""
    if not isinstance(raw, dict):
        return ['number: a table naming its field and pattern, e.g. { field = "number", pattern = "INV-{seq:04}" }']
    out = _unknown("number", raw, "number")
    f = rt.field(str(raw.get("field") or ""))
    if f is None:
        out.append(f"number.field: name the string field that holds it ({raw.get('field')!r} is not one of its fields)")
    elif f["type"] != "string" or f.get("list") or "*" in f["path"]:
        out.append(f"number.field: {f['name']} is {a_an(f['type'])} field{' of several values' if f.get('list') else ''}"
                   f"; a number is held in a string field, one per record")
    elif f.get("required"):
        out.append(f"number.field: {f['name']} is not required: Nova writes it, when the record is numbered")
    elif rt.lifecycle and f["path"] == rt.lifecycle["path"]:
        out.append(f"number.field: {f['name']} holds the record's state")
    pattern = raw.get("pattern")
    if not isinstance(pattern, str) or not pattern or len(pattern) > 40:
        out.append('number.pattern: text of at most 40 characters, e.g. "INV-{year}-{seq:04}"')
        pattern = ""
    elif sum(1 for m in NUMBER_TOKEN.finditer(pattern) if m.group(1).startswith("seq")) != 1:
        out.append(f"number.pattern: {pattern!r} names {{seq}} (the number in its series) once, e.g. "
                   f"\"INV-{{seq:04}}\"")
    elif not NUMBER_TEXT.fullmatch(NUMBER_TOKEN.sub("", pattern)) or NUMBER_TOKEN.sub("", pattern).count("{"):
        out.append(f"number.pattern: {pattern!r}: between {{seq}}, {{year}} and {{month}}, only letters, digits and "
                   f"- / . _")
    dated = None
    if raw.get("date") is not None:
        df = rt.field(str(raw["date"]))
        if df is None or df["type"] not in ("date", "datetime") or df.get("list") or "*" in df["path"]:
            out.append(f"number.date: name its date field ({raw['date']!r} is not one)")
        else:
            dated = df["name"]
    else:
        dated = next((x["name"] for x in rt.fields if rt.date and x["path"] == rt.date
                      and x["type"] in ("date", "datetime") and not x.get("list")), None)
        if pattern and number_reads_date(pattern) and not dated:
            out.append(f"number.date: {pattern!r} names the year or month: say which date field it reads")
    when = raw.get("when", [])
    states = (rt.lifecycle or {}).get("states") or []
    if not _strings(when):
        out.append("number.when: a list of states")
        when = []
    elif when and not rt.lifecycle:
        out.append("number.when: states of its lifecycle, and it has none")
    for st in when if rt.lifecycle else []:
        if st not in states:
            out.append(f"number.when: {st!r} is not one of its states ({', '.join(states)})")
    sf, more = _scope_of(rt, raw, "number")
    out += more
    if sf is not None and len(sf.get("target") or []) != 1:
        out.append(f"number.scope: {sf['name']} refers to {' or '.join(sf.get('target') or ['any record'])}; a scope "
                   f"names one type, whose records each have a series of their own")
    elif sf is not None and not sf.get("required"):
        out.append(f"number.scope: {sf['name']} is required: a record is numbered in its {sf['label'].lower()}'s "
                   f"series, so it names one")
    if not out:
        f["by"] = "workflow"  # off every form and every tool's input: the hub alone writes it
        rt.number = {"field": f["name"], "path": f["path"], "pattern": pattern, "date": dated, "when": list(when),
                     "scope": sf["name"] if sf else None, "scope_path": sf["path"] if sf else None}
    return out


def clip(text: str, limit: int) -> str:
    """``text`` cut at a word end, with an ellipsis, when it is longer than ``limit``; whole otherwise."""
    text = str(text or "").strip()
    if len(text) <= limit:
        return text
    cut = text[:limit]
    if not text[limit].isspace():
        cut = cut.rsplit(None, 1)[0] if len(cut.split()) > 1 else cut
    return cut.rstrip(" ,;:.") + "…"


def counted(n: int, noun: str, plural: str | None = None) -> str:
    """``n`` with its noun in the right number: "1 signature", "2 signatures", "0 agencies"."""
    return f"{n} {noun if n == 1 else plural or plural_of(noun)}"


def plural_of(label: str) -> str:
    """A label's plural when the type gives none: Entry, Entries; Box, Boxes; Visit, Visits."""
    if re.search(r"[^aeiou]y$", label):
        return label[:-1] + "ies"
    return label + ("es" if re.search(r"(s|x|z|ch|sh)$", label) else "s")


def _by_state(by: dict | None) -> dict | None:
    """A lifecycle's ``edit_by`` or ``comment_by`` as a type read has it: ``{state: [rule]}``, the form a workflow's states add to
    (``catalog._with_workflow_moves``). Whoever edits or comments passes every rule of the state the record is in."""
    if by is None:
        return None
    rule = {"fields": [], "roles": [], "authors": False, **{k: v for k, v in by.items() if k != "states"}}
    return {st: [rule] for st in by["states"]}


def state_rule(v, keys: tuple, where: str, problems: list) -> dict | None:
    """A workflow state's ``edit_by`` (``keys``: fields, roles, authors, work) or ``comment_by`` (roles, work): who of those the
    permission specification lets may do it while a record is there. None when what it says is wrong."""
    ok = isinstance(v, dict) and set(v) <= set(keys) and isinstance(v.get("authors", False), bool) \
        and all(_strings(v.get(k) or []) for k in keys if k != "authors") and any(v.get(k) for k in keys)
    if not ok:
        problems.append(f"{where}: who of those the permission specification lets may do it, by any of " + ", ".join(keys)
                        + " (fields: member fields of the record; roles: group ids; authors: true, whoever wrote it so far; "
                          "work: steps whose open work on the record makes its holder one)")
        return None
    return {"fields": list(v.get("fields") or []), "roles": list(v.get("roles") or []), "authors": v.get("authors") is True,
            "work": list(v.get("work") or [])}


def _edit_by(v, states: list, problems: list) -> dict | None:
    """A lifecycle's ``edit_by``: ``{ states, fields, roles, authors, work }``. While a record is in one of ``states``, a
    person edits it only if a member field in ``fields`` names them (as it stands), they hold one of ``roles``, (``authors``)
    they wrote what it says now, or (``work``, step ids of the record's workflow) open work of one of those steps on it was
    given to them or taken by them. Others comment. None when the lifecycle says nothing."""
    if v is None:
        return None
    ok = (isinstance(v, dict) and set(v) <= {"states", "fields", "roles", "authors", "work"} and _strings(v.get("states") or [])
          and v.get("states") and _strings(v.get("fields") or []) and _strings(v.get("roles") or [])
          and _strings(v.get("work") or [])
          and isinstance(v.get("authors", False), bool)
          and (v.get("fields") or v.get("roles") or v.get("authors") or v.get("work")))
    if not ok:
        problems.append("lifecycle.edit_by: an object of who edits a record in some states: { \"states\": [\"draft\"], "
                        "\"fields\": [\"keeper\"], \"roles\": [\"editor\"], \"authors\": true, \"work\": [\"revise\"] } (fields: member fields of the "
                        "record; roles: group ids; authors: whoever wrote it so far; work: steps whose open work on it makes "
                        "its holder one); others comment")
        return None
    bad = [st for st in v["states"] if st not in states]
    for st in bad:
        problems.append(f"lifecycle.edit_by: {st!r} is not one of its states")
    if bad:
        return None
    return {"states": list(v["states"]), "fields": list(v.get("fields") or []), "roles": list(v.get("roles") or []),
            "authors": v.get("authors") is True, "work": list(v.get("work") or [])}


def _comment_by(v, states: list, edit_by: dict | None, problems: list) -> dict | None:
    """A lifecycle's ``comment_by``: ``{ states, work }``. While a record is in one of ``states`` (locked ones: nobody edits
    its words there), a member who holds open work of one of ``work`` (step ids of the record's workflow: given to them or
    taken by them) may open its office file with editing to comment in it; a save is kept only when the file's words
    are unchanged (checked by what edits office files here, ``EDITING`` in nova/hooks.py). None when the lifecycle says nothing."""
    if v is None:
        return None
    ok = (isinstance(v, dict) and set(v) <= {"states", "work"} and _strings(v.get("states") or [])
          and v.get("states") and _strings(v.get("work") or []) and v.get("work"))
    if not ok:
        problems.append("lifecycle.comment_by: an object of who comments in a record's file while it is locked: "
                        "{ \"states\": [\"review\"], \"work\": [\"approve\"] } (states: lifecycle states; work: step ids "
                        "whose open work on the record makes its holder one)")
        return None
    bad = [st for st in v["states"] if st not in states]
    for st in bad:
        problems.append(f"lifecycle.comment_by: {st!r} is not one of its states")
    both = [st for st in v["states"] if st in ((edit_by or {}).get("states") or [])]
    for st in both:
        problems.append(f"lifecycle.comment_by: {st!r} is a state its edit_by names: there the words are edited, not only "
                        f"commented on")
    if bad or both:
        return None
    return {"states": list(v["states"]), "work": list(v["work"])}


def _obsolete(v, states: list, problems: list) -> dict | None:
    """A lifecycle's ``obsolete``: ``{ states, on, by }``. A record in one of ``states`` is out of use: its page says so (when,
    and by what, from the date field ``on`` and the reference field ``by``), its muted badge shows no review date, and its
    files are downloaded and printed marked OBSOLETE. None when the lifecycle says nothing."""
    if v is None:
        return None
    ok = (isinstance(v, dict) and set(v) <= {"states", "on", "by"} and _strings(v.get("states") or []) and v.get("states")
          and all(isinstance(v.get(k, ""), str) for k in ("on", "by")))
    if not ok:
        problems.append("lifecycle.obsolete: an object of the states a record is out of use in: { \"states\": [\"superseded\"], "
                        "\"on\": \"superseded_on\", \"by\": \"replaced_by\" } (on: a date field, by: a reference field; both optional)")
        return None
    bad = [st for st in v["states"] if st not in states]
    for st in bad:
        problems.append(f"lifecycle.obsolete: {st!r} is not one of its states")
    if bad:
        return None
    return {"states": list(v["states"]), "on": v.get("on") or "", "by": v.get("by") or ""}


def _drop_revision(v, revising: list, problems: list) -> dict | None:
    """A lifecycle's ``drop_revision``: ``{ from, label, only_by, clear }``. A record in one of the states ``from`` that was in its
    ``in_use`` state before is a revision that may be dropped, with a reason, by whoever ``only_by`` says (as a move's): the
    version in use is the record again, and the draft stays in its history (``Hub.drop_revision``). ``clear``: notes that are
    emptied as it comes back (what had asked for the revision). ``label``: its words, "Drop this revision". None when the
    lifecycle says nothing."""
    if v is None:
        return None
    ok = (isinstance(v, dict) and set(v) <= {"from", "label", "only_by", "clear"} and _strings(v.get("from") or []) and v.get("from")
          and isinstance(v.get("label", ""), str) and _strings(v.get("clear") or [])
          and (v.get("only_by") is None or _only_by_shape(v["only_by"])))
    if not ok:
        problems.append("lifecycle.drop_revision: an object of when a revision opened by mistake is dropped: { \"from\": [\"draft\"], "
                        "\"label\": \"Drop this revision\", \"only_by\": { \"fields\": [\"owner\"], \"roles\": [\"editor\"] }, "
                        "\"clear\": [\"asked\"] } (from: states a revision is written in; only_by: as a move's; clear: notes emptied)")
        return None
    bad = [st for st in v["from"] if st not in revising]
    for st in bad:
        problems.append(f"lifecycle.drop_revision: {st!r} is not a state with a way back to its in_use state")
    if bad:
        return None
    return {"from": list(v["from"]), "label": v.get("label") or "Drop this revision", "clear": list(v.get("clear") or []),
            "only_by": _only_by_row(v["only_by"]) if v.get("only_by") else None}


def _only_by_row(v: dict) -> dict:
    return {"fields": list(v.get("fields") or []), "roles": list(v.get("roles") or []),
            **({"escalation": True} if v.get("escalation") else {})}


def _only_by_shape(v) -> bool:
    """A move's ``only_by``: ``fields`` and ``roles`` as ``change_by`` has them, and ``escalation = true``, which
    adds the organization's escalation group (its ``escalation_role``) to the roles, whatever the organization calls it.
    At least one of the three."""
    if not isinstance(v, dict) or not set(v) <= {"fields", "roles", "escalation"}:
        return False
    if "escalation" in v and not isinstance(v["escalation"], bool):
        return False
    return (any(v.get(k) for k in ("fields", "roles", "escalation"))
            and all(_strings(v[k]) for k in ("fields", "roles") if k in v))


def _change_by_shape(v) -> bool:
    """A field's ``change_by``: a table with ``fields`` (member fields of the record) and ``roles`` (role ids), at least
    one of them, each a list of strings."""
    return (isinstance(v, dict) and set(v) <= {"fields", "roles"} and any(v.get(k) for k in ("fields", "roles"))
            and all(_strings(v[k]) for k in v))


def _one_field(rt: RecordType, name, what: str, types: tuple, key: str) -> tuple[dict | None, str | None]:
    """The field ``name`` names, when it is one of ``types`` and holds one value per record; else why not."""
    f = rt.field(name) if isinstance(name, str) else None
    if f is None:
        near = difflib.get_close_matches(str(name), [x["name"] for x in rt.fields], n=1)
        return None, f"{key}: there is no field {name!r}" + (f' (did you mean "{near[0]}"?)' if near else "")
    if f["type"] not in types or f.get("list") or "*" in f["path"]:
        return None, f"{key}: {f['name']} is {'a list of ' if f.get('list') else ''}{f['type']}; it is {what}"
    return f, None



HOLDS = ("editable", "locked", "frozen", "let_go")


def _check_package(rt: RecordType, raw) -> list[str]:
    """``[package]``: a folder (a type under the core Folder) that governs the records below it of the ``contents`` types.
    Every lifecycle state is in exactly one of ``editable``, ``locked``, ``frozen`` or ``let_go``; each ``own_workflows``
    state is an editable one; ``signed`` is a
    signature meaning the type carries; each ``sign_before`` state is frozen or let go. The catalog checks the types it
    names (``CatalogMixin._package_problems``). Sets ``rt.package`` (with ``hold``: each state's hold) when sound, and
    locks the package itself (``lifecycle.locked``) in every state but an editable one."""
    where = "package"
    if not isinstance(raw, dict):
        return ['package: an object: {"contents": ["Document"], ...}, then the states of each hold (editable, locked, frozen, let_go)']
    out = _unknown(where, raw, "package")
    if out:
        return out
    if not rt.is_a("Folder"):
        return ["package: only a type under the core Folder is a package (\"extends\": \"Folder\"): the records below it are "
                "its contents"]
    if rt.part_of:
        return ["package: a package is a folder in a tree, never a part of another record"]
    contents = raw.get("contents")
    if not _strings(contents) or not contents or len(set(contents)) != len(contents):
        out.append('package.contents: the record types it governs, each once, e.g. ["Document"]')
    elif rt.id in contents or any(rt.is_a(c) for c in contents):
        out.append("package.contents: a package does not govern its own kind")
    lists: dict[str, list[str]] = {}
    for h in HOLDS:
        v = raw.get(h, [])
        if not _strings(v) or len(set(v)) != len(v):
            out.append(f"package.{h}: a list of lifecycle states, each once")
        else:
            lists[h] = list(v)
    lc = rt.lifecycle
    listed = any(k in raw for k in (*HOLDS, "own_workflows", "sign_before"))
    if not lc and listed:
        out.append("package: a package needs a lifecycle to say by state what is done to what is below it here; a type that lists "
                   "no state leaves that to its workflow's states (contents)")
    if out:
        return out
    states = rt.states() if lc else []
    hold: dict[str, str] = {}
    for h, names in lists.items():
        for st in names:
            if st not in states:
                out.append(f"package.{h}: {st!r} is not a state of the lifecycle ({', '.join(states)})")
            elif st in hold:
                out.append(f"package: the state {st!r} is in both {hold[st]} and {h}: each state has one hold")
            else:
                hold[st] = h
    missing = [st for st in states if st not in hold] if listed else []
    if missing:
        out.append(f"package: every state has a hold (editable, locked, frozen or let_go): "
                   f"{', '.join(repr(m) for m in missing)} has none")
    own = raw.get("own_workflows", [])
    if not _strings(own) or len(set(own)) != len(own):
        out.append("package.own_workflows: a list of lifecycle states, each once")
    else:
        for st in own:
            if hold.get(st) != "editable":
                out.append(f"package.own_workflows: {st!r} is not an editable state: what is below follows its own workflows "
                           f"only where it may be changed")
    signed = raw.get("signed")
    if signed is not None and not isinstance(signed, str):   # (whether it is one of its signatures: ``Catalog.check_type``)
        out.append(f"package.signed: {signed!r} is not a signature's meaning")
    before = raw.get("sign_before", [])
    if not _strings(before) or len(set(before)) != len(before):
        out.append("package.sign_before: a list of lifecycle states, each once")
    else:
        for st in before:
            if hold.get(st) not in ("frozen", "let_go"):
                out.append(f"package.sign_before: {st!r} is not a frozen or let_go state: only a state a package settles "
                           f"into needs the signature")
        if before and signed is None:
            out.append("package.sign_before: name the signature it needs (package.signed)")
    pattern = raw.get("pattern", False)
    if not isinstance(pattern, bool):
        out.append("package.pattern: true or false (true: the package is only a pattern to make others from, and what it "
                   "holds is left out of the lists and views of its contents' types)")
    if out:
        return out
    rt.package = {"contents": list(contents), "editable": lists["editable"], "locked": lists["locked"],
                  "frozen": lists["frozen"], "let_go": lists["let_go"], "own_workflows": list(own), "signed": signed,
                  "sign_before": list(before), "hold": hold, "pattern": pattern}
    # the package itself is edited only while what it holds is: in a state that locks, freezes or lets go of its
    # contents (sent for review, withdrawn, released) its own fields (title, folder, keeper) are written by its
    # workflow alone, as a locked state's are, and a person still moves it on
    if lc:
        lc["locked"] = list(dict.fromkeys([*lc.get("locked", []), *(st for st in states if hold.get(st, "editable") != "editable")]))
    return []


def _scope_of(rt: RecordType, raw: dict, key: str) -> tuple[dict | None, list[str]]:
    if raw.get("scope") is None:
        return None, []
    f, why = _one_field(rt, raw["scope"], "a reference to one record", ("reference",), f"{key}.scope")
    return (None, [why]) if why else (f, [])


def _check_checks(rt: RecordType, raw, where: str, *, parts: bool = False) -> tuple[list[dict], list[str]]:
    """``[[check]]`` (a rule every write of a record keeps) and ``[[lifecycle.transition.check]]`` (one a move
    keeps): what ``must`` hold, a condition over the record (``record.<field>``, by the field's name) and ``today``,
    while ``when`` does (none: always), and the ``message`` that says why not. A move's check may also read its
    record's parts (``parts.<part type>``: a list of ``{record, signed}``, ``signed`` being the meanings of the
    part's current signatures) and the records that point at it (``linked.<type>.<reference field>``, the same);
    a record's check reads only the record, since a part or a record pointing at it is written apart from it.

        [[check]]
        when = "record.status != 'draft'"
        must = "record.total == record.amount + sum(record.lines.*.amount)"
        message = "the total is the amount and its lines"

    A check, a move's or a record's, may instead name code (``code = "<id>"``): a check in the pack.py of a pack or
    module (``CHECKS``), for a rule a condition cannot say, such as one that reads the organization's settings or another
    record. It says what does not hold itself, so it has no ``must`` or ``message``; ``when`` still limits it. A
    record's is given the record as it would be written and, as ``before``, the record as it was (none for a new one),
    so it can judge a change and leave what is already there.

    Returns the checks (``{when, must, message, parts}``: the part types it reads; a move's also ``linked``, the
    ``<type>.<field>`` pairs it reads; one that names code ``{when, code, message, parts, linked}``) and the
    problems."""
    problems: list[str] = []
    out = []
    for i, c in enumerate(_tables({"check": raw}, "check", problems, where)):
        at = f"{where} {i + 1}"
        problems += _unknown(at, c, "check")
        must, when, msg = c.get("must"), c.get("when"), c.get("message")
        if c.get("code") is not None:
            code = c["code"]
            if not isinstance(code, str) or not code.strip():
                problems.append(f"{at}: code names a check in a pack's or module's pack.py (CHECKS), e.g. "
                                f"\"code\": \"<module>.<check>\"")
            elif must is not None or msg is not None:
                problems.append(f"{at}: a check that names code says itself what does not hold: give it code (and "
                                f"when, if wanted), not must or message")
            elif when is not None and not (isinstance(when, str) and when.strip()):
                problems.append(f"{at}: when is a condition, e.g. \"when\": \"record.status != 'draft'\"")
            else:
                read: set[str] = set()
                linked: set[str] = set()
                try:
                    bad = _check_rule_paths(rt, expr.paths(when), parts, read, linked) if when else []
                except expr.ExprError as exc:
                    bad = [str(exc)]
                problems += [f"{at}: when: {p}" for p in bad]
                out.append({"when": when, "code": code.strip(), "message": "", "parts": sorted(read),
                            "linked": sorted(linked)})
            continue
        if not isinstance(msg, str) or not msg.strip():
            problems.append(f"{at}: message says, in words, what does not hold (\"the total is the amount plus "
                            f"its lines\")")
        if not isinstance(must, str) or not must.strip():
            problems.append(f"{at}: must is the condition that holds, e.g. \"must\": \"record.end >= record.start\"")
            continue
        if when is not None and not (isinstance(when, str) and when.strip()):
            problems.append(f"{at}: when is a condition, e.g. \"when\": \"record.status != 'draft'\"")
            continue
        read: set[str] = set()
        linked: set[str] = set()
        for key, src in (("must", must), ("when", when)):
            if src is None:
                continue
            try:
                problems += [f"{at}: {key}: {p}" for p in _check_rule_paths(rt, expr.paths(src), parts, read, linked)]
            except expr.ExprError as exc:
                problems.append(f"{at}: {key}: {exc}")
        out.append({"when": when, "must": must, "message": str(msg or "").strip(), "parts": sorted(read),
                    **({"linked": sorted(linked)} if parts else {})})
    return out, problems


def _check_rule_paths(rt: RecordType, paths: list[str], parts: bool, read: set,
                      linked: set | None = None) -> list[str]:
    """What is wrong with the paths a check reads: ``record.<field>`` (a table's column after ``*``), ``today``, and
    for a move's check ``parts.<part type>.*`` and ``linked.<type>.<reference field>.*``, each with
    ``record.<field>`` or ``signed`` (the catalog checks the types and their fields). ``read`` gathers the part types
    named, ``linked`` the ``<type>.<field>`` pairs."""
    out = []
    names = [f["name"] for f in rt.fields]
    for p in paths:
        bits = p.split(".")
        if p == "today":
            continue
        if bits[0] == "record":
            if len(bits) < 2:
                out.append("record alone is the whole record: read one field of it, record.<field>")
                continue
            f = rt.field(bits[1])
            if f is None:
                near = difflib.get_close_matches(bits[1], names, n=1)
                out.append(f"{p}: there is no field {bits[1]!r}" + (f' (did you mean "{near[0]}"?)' if near else ""))
            elif f["type"] == "table" and len(bits) > 3 and bits[2] == "*":
                cols = [c["name"] for c in f["columns"]]
                if bits[3] not in cols:
                    near = difflib.get_close_matches(bits[3], cols, n=1)
                    out.append(f"{p}: {f['name']} has no column {bits[3]!r}"
                               + (f' (did you mean "{near[0]}"?)' if near else ""))
            continue
        if bits[0] == "parts":
            if not parts:
                out.append(f"{p}: parts are read only by a move's check ([[lifecycle.transition.check]]): a part "
                           f"is written apart from its record")
            elif len(bits) < 3 or bits[2] != "*" or (len(bits) > 3 and bits[3] not in ("record", "signed")) \
                    or (len(bits) > 3 and bits[3] == "record" and len(bits) < 5):
                out.append(f"{p}: a record's parts are read as parts.<part type>.*, each with its record.<field> "
                           f"and signed, e.g. count(parts.Point.*, it.record.status != 'closed')")
            else:
                read.add(bits[1])
            continue
        if bits[0] == "linked":
            if not parts:
                out.append(f"{p}: the records that point at this one are read only by a move's check "
                           f"([[lifecycle.transition.check]]): each is written apart from this record")
            elif len(bits) < 4 or bits[3] != "*" or (len(bits) > 4 and bits[4] not in ("record", "signed")) \
                    or (len(bits) > 4 and bits[4] == "record" and len(bits) < 6):
                out.append(f"{p}: the records that point at this one are read as linked.<type>.<its reference "
                           f"field>.*, each with its record.<field> and signed, e.g. "
                           f"count(linked.Task.project.*, it.record.status != 'done')")
            elif linked is not None:
                linked.add(f"{bits[1]}.{bits[2]}")
            continue
        if p == "me":
            out.append(f"me: {expr.NO_READER}")
            continue
        more = ", and parts.<part type>" if parts else ""
        out.append(f"{p}: a check reads record.<field> and today{more}")
    return out


class Sentence(str):
    """A problem a check that names code says as a whole sentence of its own ("This job can't be closed yet: ..."),
    not as what is wrong to follow a lead ("Can't send it on: ..."): the refusal says it as it is, with nothing put
    before it. A check returns one in place of a plain string; it is a string in every other way."""


def check_holds(c: dict, ctx: dict) -> bool:
    """Whether a check holds of its context: its ``when`` does not, or its ``must`` does. (One that names code is
    run by the hub: ``Hub.move_check_refusal``.)"""
    return not expr.holds(c.get("when"), ctx) or expr.holds(c["must"], ctx)


def check_context(rt: RecordType, rec: dict, today: str, parts: dict | None = None,
                  linked: dict | None = None) -> dict:
    """What a check reads: the record by its field names and as stored, today, and (for a move's) its parts and
    the records that point at it (``linked``: ``{type: {field: [...]}}``)."""
    return {"record": {**_named_values(rt, rec), **rec}, "today": today, **({"parts": parts} if parts else {}),
            **({"linked": linked} if linked else {})}


def sealed(rt: RecordType, st) -> bool:
    """Whether a record in state ``st`` changes for no one, a workflow, a signature and an upgrade included: it is
    final."""
    return rt.is_final(st)


def pins(rt: RecordType) -> list[dict]:
    """Its reference fields that keep the version of the record they point at (``pin = true``)."""
    return [f for f in rt.fields if f["type"] == "reference" and f.get("pin")]


def notes(rt: RecordType) -> list[dict]:
    """Its fields that are a workflow's note on the record (``note = true``), not what the record says, and its
    tables' columns that are (each at its path in the record, ``lines.*.received``): a signature does not cover
    them."""
    return [f for f in rt.fields if f.get("note")] + [c for c in rt.cells() if c.get("note")]


def unnoted(rt: RecordType, rec: dict) -> dict:
    """A copy of ``rec`` with nothing at its notes (``notes``), a column's in each row: what a signature covers."""
    for f in notes(rt):
        rec = put(rec, f["path"], None)
    return rec


def starts_workflow(rt: RecordType, rec: dict) -> str | None:
    """The workflow a new record of ``rt`` starts (its type's ``workflow``, when its ``when`` holds of it). The
    condition reads the record as stored and by its type's field names (``record.category_text`` for a field at
    ``category.0.text``). A record in a final state starts nothing: no work changes it."""
    w = rt.workflow
    if not w or not rt.walks or (w.get("when") and not expr.holds(w["when"], {"record": {**_named_values(rt, rec), **rec}})):
        return None
    if rt.lifecycle and sealed(rt, first(rec, rt.lifecycle["path"])):
        return None
    return w["id"]


def starts_again(rt: RecordType, before: dict, after: dict) -> str | None:
    """The workflow a write of a record that did not move it starts again (its type's ``workflow.again``, which
    holds of the record as written and did not hold of it before), or None."""
    w = rt.workflow or {}
    cond = w.get("again")
    if not cond or before is None or (rt.lifecycle and sealed(rt, first(after, rt.lifecycle["path"]))):
        return None
    ctx = lambda rec: {"record": {**_named_values(rt, rec), **rec}}  # noqa: E731
    if expr.holds(cond, ctx(after)) and not expr.holds(cond, ctx(before)):
        return w["id"]
    return None


def _named_values(rt: RecordType, rec: dict) -> dict:
    """The record's values by its type's field names, for a field whose path is not its name (its first value)."""
    out = {}
    for f in rt.fields:
        path = f.get("path")
        if path and path != f["name"]:
            vals = get(rec, path)
            if vals:
                out[f["name"]] = vals[0]
    return out



def _check_contact(rt: RecordType, c) -> list[str]:
    """``contact``: the field a message to one of its records goes to, for every channel (a field's name) or one per
    channel (a table of channel = field). Each is a string field holding one address. Sets ``rt.contact``."""
    named = {"*": c} if isinstance(c, str) else c
    if not isinstance(named, dict) or not named:
        return ['contact: the field a message to one of its records goes to ("email"), or one per channel '
                '({ fax = "fax", email = "email" })']
    out, paths = [], {}
    for ch, fname in named.items():
        where = "contact" if ch == "*" else f"contact.{ch}"
        if ch != "*" and not (isinstance(ch, str) and ch.replace("-", "").replace("_", "").isalnum()):
            out.append(f"{where}: a channel is a name like fax or email: letters, digits, - and _")
            continue
        f = rt.field(str(fname or "")) if isinstance(fname, str) else None
        if not f or f["type"] not in ("string", "text") or f.get("list") or "*" in f["path"]:
            out.append(f"{where}: name the string field that holds its address ({fname!r} is not one)")
        else:
            paths[ch] = f["path"]
    if not out:
        rt.contact = paths
    return out


def _check_followers(rt: RecordType, names) -> list[str]:
    """``followers``: the member fields whose people follow its records without asking (``nova/following.py``).
    Each entry names a field of type member (one person or a list of them). Sets ``rt.followers`` (their paths)."""
    if not _strings(names) or not isinstance(names, list):
        return ['followers: a list of member fields, as in "followers": ["owner"]: the people in them follow its '
                'records without asking']
    out, paths = [], []
    for n in names:
        f = rt.field(n)
        if f is None:
            near = difflib.get_close_matches(n, [g["name"] for g in rt.fields if g["type"] == "member"], n=1)
            out.append(f"followers: {n!r} is not a field of {rt.label}" + (f" (did you mean {near[0]!r}?)" if near else ""))
        elif f["type"] != "member" or "*" in f["path"]:
            out.append(f"followers: {n!r} is {a_an(f['type'])} field; a follower is named by a member field")
        elif f["path"] not in paths:
            paths.append(f["path"])
    if not out:
        rt.followers = paths
    return out


def _check_totals(rt: RecordType, raw) -> list[str]:
    """``totals``: what a record's page adds up over the records under it (``Hub.under``), each a ``label`` and a ``measure`` as a view
    has it. The field is one of the records under it, whose types may come later, so a name none of them has is no problem here: there
    is nothing to add up. Sets ``rt.totals``."""
    from .views_query import parse_measure
    out, problems = [], []
    for i, x in enumerate(_tables({"totals": raw}, "totals", problems, "totals")):
        at = f"totals {i + 1}"
        problems += _unknown(at, x, "totals")
        if not isinstance(x.get("label"), str) or not x["label"].strip():
            problems.append(f'{at}: label says what the total is, as in "label": "Estimate"')
            continue
        try:
            fn, name = parse_measure(x.get("measure"))
        except ValueError:
            fn, name = "", ""
        if fn not in ("sum", "min", "max") or not re.fullmatch(r"\w+", name):
            problems.append(f'{at}: measure is sum(field), min(field) or max(field) of one field of the records under it, as in '
                            f'"measure": "sum(estimate)"')
            continue
        out.append({"label": x["label"].strip(), "fn": fn, "field": name})
    rt.totals = out
    return problems


def _check_change_kind_by(rt: RecordType, raw) -> list[str]:
    """``change_kind_by``: who changes a record's kind, as a move's ``only_by`` says who makes it: ``fields`` (member
    fields of the record, whoever they name) and ``roles`` (role ids), at least one. Sets ``rt.change_kind_by`` (the
    fields as paths)."""
    if not _change_by_shape(raw):
        return ['change_kind_by: an object of who may change a record\'s kind: { "fields": ["keeper"], "roles": '
                '["admin"] } (fields: member fields of the record, whoever they name; roles: group ids)']
    out, paths = [], []
    for name in raw.get("fields") or []:
        f, why = _one_field(rt, name, "a member field of one value", ("member",), "change_kind_by")
        if why:
            out.append(why)
        elif f["path"] not in paths:
            paths.append(f["path"])
    if not out:
        rt.change_kind_by = {"fields": paths, "roles": list(raw.get("roles") or [])}
    return out


def _check_made_by(rt: RecordType, raw) -> list[str]:
    """``made_by``: the one workflow that makes a record of the type, so no page offers a person New for it (Start, a
    folder's "+", a list's Create) and no person makes one by hand: ``workflow`` (its id) and ``says`` (the words that
    tell a person who makes one, as ``made_only_by_workflow`` gives them). Sets ``rt.made_by``."""
    if not isinstance(raw, dict) or set(raw) - {"workflow", "says"} or not all(
            isinstance(raw.get(k), str) and raw[k].strip() for k in ("workflow", "says")):
        return ['made_by: the workflow that makes it and what to tell a person, as in "made_by": {"workflow": '
                '"monthly-check", "says": "the monthly check makes each month\'s batch"}']
    rt.made_by = {"workflow": raw["workflow"].strip(), "says": raw["says"].strip()}
    return []


def _said_of_field(rt: RecordType, doc: dict, own: dict, mark: str, key: str) -> tuple[str | None, list[str]]:
    """``(the field, problems)`` for what a yes/no mark on one field says (``"<mark>": true``) and a type's ``key``, naming the
    field, said before it. Of a type's own text and a type above, its own holds; of one text's key and mark, they name the same
    field; and a key from above holds over a mark from above."""
    marked = [f for f in rt.fields if f.get(mark)]
    if len(marked) > 1:
        return None, [f"{mark}: one field of a type says it, and {' and '.join(f['name'] for f in marked)} do"]
    mine = {x.get("name") for x in own.get("field") or [] if isinstance(x, dict) and x.get(mark) is True}
    own_marked = next((f for f in marked if f["name"] in mine), None)
    if own.get(key) is not None:
        named = rt.field(doc[key]) if isinstance(doc.get(key), str) else None
        if own_marked is not None and named is not None and own_marked["path"] != named["path"]:
            return None, [f"{mark}: one field of a type says it, and {key} names {named['name']} while {own_marked['name']} is marked"]
        return doc.get(key), []   # (None: refused above as its parent's)
    if own_marked is not None:
        return own_marked["path"], []
    if doc.get(key) is not None:
        return doc[key], []
    return (marked[0]["path"] if marked else None), []


def _check_pattern(rt: RecordType, doc: dict, own: dict) -> list[str]:
    """``"pattern": true`` on a yes/no field: a record of the type with the box ticked is only a pattern to make others from (a
    blank form kept to copy): a broad source of a step (``type:Type``) leaves such a record out, while a source that names it
    still reads it. ``pattern_field = "<field>"`` says the same, as it did before the mark (``_said_of_field``). Sets
    ``rt.pattern_field`` (the field's path)."""
    said, problems = _said_of_field(rt, doc, own, "pattern", "pattern_field")
    rt.pattern_field = None
    if said is None:
        return problems
    f, why = _one_field(rt, said, "a yes/no field of one value", ("boolean",), "pattern_field")
    if why:
        return [why]
    rt.pattern_field = f["path"]
    return []


WORKFLOW_ID = re.compile(r"[a-z0-9][a-z0-9-]*")


def _check_instead_of(rt: RecordType, raw, own) -> list[str]:
    """``instead_of = { <a workflow of a type above it> = <a workflow of its own> }``: for the records of this type and of
    those under it, the first is not started and the second runs in its place. Sets ``rt.instead_of`` (with what the types
    above it say) and ``rt.says_instead_of`` (its own text's, ``own``). That the first starts on an event of a type above
    this one, and the second on the same event of this one, is read where the workflows are (``Hub._instead_of_problems``)."""
    if not isinstance(raw, dict) or not raw or not all(
            isinstance(x, str) and WORKFLOW_ID.fullmatch(x) for kv in raw.items() for x in kv):
        return ['instead_of: a workflow that starts on the events of a type this one extends, and the workflow of its own that '
                'runs in its place, by their ids, as in "instead_of": {"page-changed": "notice-changed"}']
    if same := [k for k, v in raw.items() if k == v]:
        return [f"instead_of: {same[0]!r} cannot run in place of itself"]
    if own and rt.extends is None:
        return ["instead_of: this type extends none, so no workflow of another type starts for its records"]
    rt.instead_of, rt.says_instead_of = dict(raw), dict(own or {})
    return []


def _check_keep(rt: RecordType, raw) -> list[str]:
    """``[keep]``: an agent's answer may be kept as a record of the type (``nova/keep.py``). ``text`` names the
    markdown or text field the answer goes in, ``title`` the string field its first heading goes in, and ``by`` (not
    required) the member field that says who kept it. Each is a field of one value that anyone who may write the
    record may write (not one only a workflow or a move gives), and the type is one a person makes by hand. Sets
    ``rt.keep`` (their paths)."""
    if not isinstance(raw, dict):
        return ['keep: a table, as in [keep] text = "body", title = "title": the fields a kept answer fills in']
    out = _unknown("keep", raw, "keep")
    if out:
        return out
    if rt.abstract:
        out.append(f"keep: {rt.label} is abstract, so nobody makes a record of it; give [keep] to a type under it")
    elif made_only_by_workflow(rt):
        out.append(f"keep: a person makes no {mid_sentence(rt.label)} by hand ({made_only_by_workflow(rt)}); only a workflow does")
    paths = {}
    for key, what, types, need in (("text", "a markdown or text field of one value", ("markdown", "text"), True),
                                   ("title", "a string field of one value", ("string",), True),
                                   ("by", "a member field of one value", ("member",), False)):
        name = raw.get(key)
        if name is None and not need:
            continue
        f, why = _one_field(rt, name, what, types, f"keep.{key}")
        if f is None and name is None:
            why = f'keep: say which field takes the {key}, as in {key} = "{"body" if key == "text" else key}"'
        if why is None and written_by(rt, f) != "anyone":
            why = (f"keep.{key}: {f['name']} is written by {a_an(written_by(rt, f))}, not by whoever makes the "
                   f"{mid_sentence(rt.label)}; name one a person may write")
        if why:
            out.append(why)
        else:
            paths[key] = f["path"]
    if not out:
        rt.keep = paths
    return out


def _inside(path: str, outer: str) -> bool:
    """Whether ``path`` lies within ``outer`` (``reasonCode.0.text`` within ``reasonCode``; ``*`` matches a position)."""
    a, b = path.split("."), outer.split(".")
    return len(a) > len(b) and all(x == y or "*" in (x, y) or (x.isdigit() and y.isdigit() and x == y)
                                   for x, y in zip(a, b))


def _check_field_classes(rt: RecordType, limited: dict[str, str] | None = None) -> list[str]:
    """A field's own data class must make sense in the record: what says which record it is (its state, its owner,
    its parent, its base fields' subject) stays with the type's class, and a field inside another holds no less
    guarded data than the one around it (a reader would see it there). ``limited``: the fields a permission
    specification limits for readers, by name, each with who reads it; only what that asks is said then."""
    if limited is not None:
        return [f"field {f['name']}: it is inside {g['name']}, which is limited: give it the same limit"
                for f in rt.fields for g in rt.fields
                if f is not g and g["name"] in limited and _inside(f["path"], g["path"]) and limited.get(f["name"]) != limited[g["name"]]]
    problems = []
    keep = {(rt.lifecycle or {}).get("path"), (rt.part_of or {}).get("path"), rt.parent}
    subj = (rt.base_map.get("subject") or {}).get("fields") or []
    for f in rt.classed_fields:
        if f["path"] in keep or f["name"] in subj or (f["rel"] == "subject" and f["type"] == "reference"):
            problems.append(f"field {f['name']}: it says which record this is (its state, owner, parent or "
                            f"subject): it keeps the type's data class")
    for f in rt.fields:
        for g in rt.fields:
            if f is not g and _inside(f["path"], g["path"]) and g.get("data_class") \
                    and rt.field_class(f) != rt.field_class(g):
                problems.append(f"field {f['name']}: it is inside {g['name']}, which is {rt.field_class(g)}: give it "
                                f"the same data class")
    return problems


def _own_name(name: str, names, base_map: dict) -> str | None:
    if name in names:
        return name
    m = base_map.get(name) or {}
    return m["fields"][0] if len(m.get("fields", [])) == 1 else None


SCREEN_COLUMNS, SCREEN_ROWS, SCREEN_HEIGHT = 12, 200, 24   # a screen's grid: the one a view's widgets stand on (``nova/views.py``)
ENTRY = 'a name, or {"field": "client", "width": 6}'
# what a page may hold beside single fields: {"widget": "details", "title": "At a glance", "fields": ["client", "due"], "width": 12}
# and a list, a board or a number of other records, said as a view's widget says it (``nova/screen_widgets.py``)
SCREEN_WIDGETS = {"details": "Details", "list": "List", "board": "Board", "number": "Number", "picture": "Picture"}   # name -> what it is called
WIDGET_KEYS = {"widget", "title", "width", "at", "remark", "when"}   # of every widget; ``details`` has ``fields``, the others what they say
# and a file of the record in a part's own viewer (#771): {"widget": "<connector>.viewer", "of": "file"}. The name is that of the connector
# whose viewer it is, installed here or not, so that a screen outlives the connector it names
VIEWER_WIDGET = re.compile(r"([a-z][a-z0-9-]*)\.viewer")


def viewer_part(name) -> str:
    """The connector whose viewer the widget of this name is (``<connector>`` of ``<connector>.viewer``), else ""."""
    got = VIEWER_WIDGET.fullmatch(name) if isinstance(name, str) else None
    return got.group(1) if got else ""


def viewed(tabs) -> set[str]:
    """The names of the file fields that tabs which have been read show in a viewer widget."""
    return {w["of"] for t in tabs for w in (t.get("widgets") or {}).values() if "of" in w}


def entry_name(entry) -> str:
    """The field an entry of a tab's ``fields`` names: a name, or ``{"field", "width"}``, or ``{"field", "at"}`` on a view screen."""
    return str((entry.get("field") if isinstance(entry, dict) else entry) or "")


def entry_names(fields) -> list[str]:
    """The names of the fields a tab holds, as it is written, those in a widget too, each once. Whatever reads a screen's text reads
    them through this."""
    out = []
    for x in fields or []:
        if isinstance(x, dict) and "widget" in x:
            out += [x["of"]] if viewer_part(x["widget"]) and x.get("of") else x.get("fields") or []
        else:
            out.append(entry_name(x))
    return list(dict.fromkeys(str(n) for n in out))


def screen_items(tab: dict) -> list:
    """What a tab that has been read holds, in its order: a field's name, or a widget's dict."""
    widgets = tab.get("widgets") or {}
    return [widgets.get(n, n) for n in tab.get("order") or tab["fields"]]


def tab_names(tab: dict) -> list[str]:
    """Every field a tab that has been read shows, those in a widget too, each once, in its order."""
    return list(dict.fromkeys(n for x in screen_items(tab) for n in (
        [x["of"]] if isinstance(x, dict) and "of" in x else x.get("fields", []) if isinstance(x, dict) else [x])))


def tab_of(tab: dict, names: list, was: dict | None = None, inside=None, file=None) -> dict:
    """A tab that has been read, with these of its fields: its label, and how each of them is laid out (``widths``: name to columns,
    ``at``: name to its place). A field left out takes its layout with it, so a tab never names one its reader does not get.
    ``was``: the name a field has in ``tab``, for one that is renamed. ``inside``: a name in a widget to the name it has here, or
    None to leave it out; a widget with nothing left is not there, and without ``inside`` (a form) none is. ``file``: the same for
    the field a viewer widget shows (else ``inside``)."""
    out = {"label": tab["label"], "fields": names}
    for key in ("widths", "at"):
        if said := tab.get(key):
            if kept := {n: said[(was or {}).get(n, n)] for n in names if (was or {}).get(n, n) in said}:
                out[key] = kept
    if inside is not None and (widgets := tab.get("widgets")):
        left = {k: {**w, "fields": list(dict.fromkeys(m for n in w["fields"] if (m := inside(n)) is not None))} if "fields" in w
                else {**w, "of": (file or inside)(w["of"])} if "of" in w else w for k, w in widgets.items()}
        if left := {k: w for k, w in left.items() if w.get("fields", True) and w.get("of", True)}:
            now = {(was or {}).get(n, n): n for n in names}
            out["widgets"] = left
            out["order"] = [n if n in left else now[n] for n in tab["order"] if n in left or n in now]
    return out


def written_entries(tab: dict) -> list:
    """The entries of a tab that has been read (:func:`screen_tabs`), as they are written."""
    widths, at = tab.get("widths") or {}, tab.get("at") or {}
    return [{"field": n, "at": at[n]} if n in at else {"field": n, "width": widths[n]} if n in widths else n for n in tab.get("fields") or []]


def _span(v, least: int, most: int) -> bool:
    return isinstance(v, int) and not isinstance(v, bool) and least <= v <= most


def _entry(x, where: str, problems: list) -> tuple[str, int | None, dict | None]:
    """One entry of a tab's ``fields`` as ``(name, width, place)``, the name "" when it cannot be read."""
    if isinstance(x, str):
        return x, None, None
    if not (isinstance(x, dict) and isinstance(x.get("field"), str) and set(x) <= {"field", "width", "at", "remark"}):
        problems.append(f"{where}: fields is a list of field names, each {ENTRY}")
        return "", None, None
    name, width, at = x["field"], x.get("width"), x.get("at")
    if "width" in x and "at" in x:
        problems.append(f"{where}: {name}: a field has a width or a place (\"at\", which says how wide it is), not both")
        at = None
    if "width" in x and not _span(width, 1, SCREEN_COLUMNS):
        problems.append(f"{where}: {name}: width is 1 to {SCREEN_COLUMNS} columns, not {width!r}")
        width = None
    if at is not None:
        ok = isinstance(at, dict) and set(at) == {"x", "y", "w", "h"} and _span(at["x"], 0, SCREEN_COLUMNS - 1) \
            and _span(at["w"], 1, SCREEN_COLUMNS) and at["x"] + at["w"] <= SCREEN_COLUMNS and _span(at["y"], 0, SCREEN_ROWS) \
            and _span(at["h"], 1, SCREEN_HEIGHT)
        if not ok:
            problems.append(f"{where}: {name}: at is {{\"x\", \"y\", \"w\", \"h\"}} on the {SCREEN_COLUMNS} columns (x from 0, x + w at most "
                            f"{SCREEN_COLUMNS}), y 0 to {SCREEN_ROWS} and h 1 to {SCREEN_HEIGHT}")
            at = None
    return name, width if at is None else None, at


def _overlaps(a: dict, b: dict) -> bool:
    return a["x"] < b["x"] + b["w"] and b["x"] < a["x"] + a["w"] and a["y"] < b["y"] + b["h"] and b["y"] < a["y"] + a["h"]


def _widget(x: dict, where: str, problems: list, resolve) -> dict | None:
    """One widget of a tab's ``fields``, read: ``{"widget", "title", "fields"}`` with ``width`` or ``at``; None when it cannot be."""
    name = x.get("widget")
    viewer = viewer_part(name)
    if not isinstance(name, str) or name not in SCREEN_WIDGETS and not viewer:
        problems.append(f"{where}: there is no widget {name!r} (a screen has: {', '.join(SCREEN_WIDGETS)}) and no "
                        f"connector's viewer is called so (one is called by its connector, then .viewer)")
        return None
    what = f"{where}: the {name} widget"
    from . import screen_widgets   # it stands on the views, which read this module as they load
    keys = WIDGET_KEYS | set(("of",) if viewer else screen_widgets.SAYS.get(name, ("fields",)))
    problems += [f"{what} has no key {k!r} (it has: {', '.join(sorted(keys))})" for k in x if k not in keys]
    title, said = x.get("title", ""), x.get("fields")
    if not isinstance(title, str):
        problems.append(f"{what}: title is text")
        title = ""
    laid = {k: x[k] for k in ("width", "at") if k in x}
    when = x.get("when")
    if when is not None:
        try:
            expr.check(when if isinstance(when, str) and when.strip() else "(", reader=True)
        except expr.ExprError as exc:
            problems.append(f"{what}: when is a condition over the record, like \"record.done != true\": {exc}")
            when = None
    laid_when = {"when": when} if when else {}
    if name in screen_widgets.KINDS:
        _, width, at = _entry({"field": f"the {name} widget", **laid}, where, problems)
        out = screen_widgets.read(x, what, problems)
        return {**out, **laid_when, **({"width": width} if width else {}), **({"at": at} if at else {})}
    if viewer:
        of = x.get("of")
        if not isinstance(of, str) or not of:
            problems.append(f'{what}: say which field holds the file it shows ("of": "file")')
            return None
        if (r := resolve(of)) is None:
            problems.append(f"{where}: there is no field {of!r}")
            return None
        _, width, at = _entry({"field": f"the {name} widget", **laid}, where, problems)
        return {"widget": name, "title": title.strip(), "of": r, **laid_when, **({"width": width} if width else {}), **({"at": at} if at else {})}
    if not said or not isinstance(said, list) or not all(isinstance(n, str) and n for n in said):
        problems.append(f'{what} shows at least one field: "fields" is a list of field names')
        return None
    problems += [f"{what} has {n} twice: a field is in it once" for n in dict.fromkeys(said) if said.count(n) > 1]
    names = []
    for n in said:
        if (r := resolve(n)) is None:
            problems.append(f"{where}: there is no field {n!r}")
        elif r not in names:
            names.append(r)
    _, width, at = _entry({"field": f"the {name} widget", **laid}, where, problems)
    return {"widget": name, "title": title.strip(), "fields": names, **laid_when, **({"width": width} if width else {}), **({"at": at} if at else {})}


def screen_tabs(said: list[dict], where: str, problems: list, resolve, into: list[dict] | None = None,
                widgets: bool = False) -> list[dict]:
    """The tabs of a screen as written, read: ``[{"label", "fields": [names]}]``, added to ``into``, with ``widths`` and ``at``
    where a tab says how its fields are laid out (:func:`tab_of`). The one reader of a tab, for a type's own screen and for one
    several types share (``nova/screens.py``). Two tabs of the same label are one.
    ``resolve``: the name of the field a tab names, or None when there is none.

    ``widgets``: whether an entry may be a widget, as a screen of its own may; such a tab says ``widgets`` and ``order`` too
    (:func:`screen_items`).

    One writing lays a tab out in order or by position, never both. A field another writing adds to a placed tab (a module's, a
    type under this one) has no place there, or one that is taken: it stands under the placed ones."""
    tabs = [] if into is None else into
    ways: dict = {}   # label -> whether this writing places each of its fields
    mine: dict = {}   # label -> the places this writing has given
    for t in said:
        label, names, widths, places = str(t.get("label") or ""), [], {}, {}
        items: list = []   # the names and widgets, as written
        here = f"{where} tab {label!r}"
        problems += _unknown(here, t, "tab")
        tf = t.get("fields", []) or []
        if not isinstance(tf, list):
            problems.append(f"{here}: fields is a list of field names, each {ENTRY}")
            tf = []
        for x in tf:
            if isinstance(x, dict) and "widget" in x:
                if not widgets:
                    problems.append(f"{here}: a widget is on a screen of its own that is shown, not on one a record type writes")
                    continue
                ways.setdefault(label, set()).add("at" in x)
                if w := _widget(x, here, problems, resolve):
                    if at := w.get("at"):
                        if any(_overlaps(at, other) for other in mine.setdefault(label, [])):
                            problems.append(f"{here}: the {w['widget']} widget is placed on cells something else has")
                        else:
                            mine[label].append(at)
                    items.append(w)
                continue
            n, width, at = _entry(x, here, problems)
            if not n:
                continue
            ways.setdefault(label, set()).add(isinstance(x, dict) and "at" in x)
            r = resolve(n)
            if r is None:
                problems.append(f"{where}: there is no field {n!r}")
            elif r not in names:
                names.append(r)
                items.append(r)
                if width:
                    widths[r] = width
                if at:
                    if any(_overlaps(at, other) for other in mine.setdefault(label, [])):
                        problems.append(f"{here}: {r} is placed on cells another field has")
                    else:
                        mine[label].append(at)
                        places[r] = dict(at)
        tab = next((x for x in tabs if x["label"] == label), None)
        if tab is None:
            tabs.append(tab := {"label": label, "fields": []})
        for n in items:
            if isinstance(n, dict):
                if "widgets" not in tab:
                    tab["widgets"], tab["order"] = {}, list(tab["fields"])
                key = f"#{len(tab['widgets'])}"
                tab["widgets"][key] = n
                tab["order"].append(key)
                continue
            if n in tab["fields"]:
                continue
            tab["fields"].append(n)
            if "order" in tab:
                tab["order"].append(n)
            if n in widths:
                tab.setdefault("widths", {})[n] = widths[n]
            if n in places and not any(_overlaps(places[n], other) for other in tab.get("at", {}).values()):
                tab.setdefault("at", {})[n] = places[n]
    problems += [f"{where} tab {label!r}: fields are either all placed (\"at\") or all in order, never both on one tab"
                 for label, way in ways.items() if len(way) > 1]
    for tab in tabs:
        at = {**tab.get("at", {}), **{k: w["at"] for k, w in tab.get("widgets", {}).items() if "at" in w}}
        if at:   # read top to bottom and then left to right, the unplaced after
            for key in ("fields", "order"):
                if key in tab:
                    tab[key].sort(key=lambda n: (0, at[n]["y"], at[n]["x"]) if n in at else (1, 0, 0))
    return tabs


def placed(tabs: list[dict]) -> bool:
    """Whether a screen places any of its fields, which only a view screen may."""
    return any(t.get("at") or any("at" in w for w in t.get("widgets", {}).values()) for t in tabs)


FILLED_IN = "only a view screen may say (a form is filled in from top to bottom): give them widths instead"


UNASKED = "field {}: \"by\": \"move\" is for a field a lifecycle move asks for (its asks, requires or screen); no move of the type does"


def left_off_create(fields: list[dict], lc: dict | None, shown: set) -> list[str]:
    """The required fields a create screen that shows ``shown`` leaves out, which would make every new record fail: not the
    state, which its lifecycle gives, nor a field given by the ones inside it (given and family fill the name)."""
    paths = [f["path"] for f in fields if f["name"] in shown]
    return [f["name"] for f in fields if f["required"] and f["name"] not in shown and f["name"] != (lc or {}).get("field")
            and not any(q.startswith(f["path"] + ".") for q in paths)]


def _shown_for(sc: dict):
    """The actions a type's own screen is shown for, as written: what ``on`` says, else its id when that is one."""
    on = sc.get("on", [sc.get("id")] if sc.get("id") in OPS else [])
    return [on] if isinstance(on, str) else on


def _shared_screens(doc: dict, screens: dict, problems: list) -> dict[str, str]:
    """``screens``: the names its records have a shared screen under, and which. Whether there is such a screen, and whether the
    type can show it, is the hub's to check (``CatalogMixin._screen_problems``)."""
    said, out = doc.get("screens"), {}
    if said is None:
        return out
    if not isinstance(said, dict):
        problems.append('screens: each name its records have a shared screen under, and the id of that screen, as in "screens": '
                        '{"create": "case-intake"}')
        return out
    for name, sid in said.items():
        own = next((s["id"] for s in screens.values() if name in s["on"] or name == s["id"]), None)
        if not SCREEN_ID.fullmatch(str(name)):
            problems.append(f"screens: {name!r} is not a name for a screen (lower case letters, digits and -)")
        elif not isinstance(sid, str) or not SCREEN_ID.fullmatch(sid):
            problems.append(f"screens: {name}: the id of a shared screen, not {sid!r}")
        elif own is not None:
            problems.append(f"screens: {name} is its own screen {own} already: a name has one screen")
        else:
            out[name] = sid
    return out


def _screens(doc: dict, fields: list[dict], base_map: dict, lc: dict | None, problems: list) -> dict:
    """``[[screen]]``: which fields a form shows, in what tabs and order, for an operation (``on = ["create"]``) or a
    lifecycle move (``screen = "<id>"`` on the transition). The field's own settings (required, help, choices) stay
    with the field. Two screens of the same id are one: a module's ``extends/types/<Type>.json`` adds a tab to the
    organization's screen that way. A screen may name a base field (``subject``) for the field that holds it."""
    byname = {f["name"]: f for f in fields}

    def resolve(n):
        return _own_name(n, byname, base_map)
    out: dict = {}
    for s in _tables(doc, "screen", problems, "screen"):
        sid = str(s.get("id") or "")
        problems += _unknown(f"screen {sid or len(out) + 1}", s, "screen")
        if not SCREEN_ID.fullmatch(sid):
            problems.append(f"screen: {sid!r} is not a screen id (lower case letters, digits and -)")
            continue
        sc = out.setdefault(sid, {"id": sid, "on": [], "tabs": []})
        on = _shown_for(s)
        if not _strings(on):
            problems.append(f"screen {sid}: on is a list of {', '.join(OPS)}")
            on = []
        for op in on:
            if op not in OPS:
                problems.append(f"screen {sid}: on is one of {', '.join(OPS)}, not {op!r}")
            elif op not in sc["on"]:
                sc["on"].append(op)
        tabs = _tables(s, "tab", problems, f"screen {sid} tab")
        if "fields" in s:
            tabs.insert(0, {"label": s.get("label", ""), "fields": s["fields"]})
        screen_tabs(tabs, f"screen {sid}", problems, resolve, sc["tabs"])
        if "on" not in s and not sc["on"]:
            sc["unshown"] = True
    for sid, sc in out.items():
        unshown = sc.pop("unshown", False)   # one no action shows is a move's or a step's: a form, unless it is the "view"
        a_form = set(sc["on"]) & {"create", "edit"} or unshown and sid != "view" \
            or any(t["screen"] == sid for t in (lc or {}).get("transition", []))
        if a_form and placed(sc["tabs"]):
            problems.append(f"screen {sid}: it is a form, and its fields are placed (\"at\"), which {FILLED_IN}")
    for op in OPS:
        owners = [s["id"] for s in out.values() if op in s["on"]]
        if len(owners) > 1:
            problems.append(f"screen: {' and '.join(owners)} are both shown to {op}; one screen per operation")
    create = next((s for s in out.values() if "create" in s["on"]), None)
    if create is not None:
        problems += [f"screen {create['id']}: {n} is required, so the create screen shows it"
                     for n in left_off_create(fields, lc, {n for t in create["tabs"] for n in t["fields"]})]
    for t in (lc or {}).get("transition", []):
        if t["screen"] is not None:
            sc = out.get(str(t["screen"]))
            if sc is not None:
                t["asks"] = [n for tab in sc["tabs"] for n in tab["fields"]] + t["asks"]
            elif not (isinstance(doc.get("screens"), dict) and t["screen"] in doc["screens"]):   # (one it shares: ``CatalogMixin._asking``)
                problems.append(f"lifecycle.transition to {t['to']!r}: there is no screen {t['screen']!r}")
        def ok(names):
            out = []
            for n in names:
                r = resolve(str(n))
                if r is None:
                    problems.append(f"lifecycle.transition to {t['to']!r}: there is no field {n!r}")
                elif r == lc["field"]:
                    problems.append(f"lifecycle.transition to {t['to']!r}: the move itself sets {r}")
                elif r not in out:
                    out.append(r)
            return out
        t["requires"] = ok(t["requires"])
        if t.get("opens") and resolve(t["opens"]["field"]) is None:
            problems.append(f"lifecycle.transition to {t['to']!r}: opens names no field {t['opens']['field']!r}")
        # what a move requires, its screen asks for
        asked = ok(t["asks"])
        if fill := [n for n in t["requires"] if n not in asked]:   # only what is missing: asked for while it is empty
            t["fill"] = fill
        t["asks"] = asked + fill
        t["comment"] = bool(t["comment"])
        if t.get("stamp"):
            t["stamp"] = _stamp_fields(t, ok(t["stamp"]), byname, problems)
        if t.get("today"):
            t["today"] = _today_fields(t, ok(t["today"]), byname, problems)
    return out


STAMPS = ("member", "date", "datetime")


def _stamp_fields(t: dict, names: list[str], byname: dict, problems: list) -> list[str]:
    """``stamp``: fields the move itself sets as it is made, in its own write (so a signature that makes it covers
    them): a member field to who made it (for a workflow's move, whoever did the step), a date to today, a time to
    now. Nothing else writes them, so a reviewer's name is the name of whoever made the move. Each is marked
    ``by = "workflow"``: off every form and every tool's input."""
    out = []
    where = f"lifecycle.transition to {t['to']!r}: stamp"
    for n in names:
        f = byname.get(n)
        if f is None:
            continue
        if f["type"] not in STAMPS or f.get("list") or "*" in f["path"]:
            problems.append(f"{where}: {n} is {'a list' if f.get('list') else f['type']}; a stamp is one "
                            f"{', '.join(STAMPS[:-1])} or {STAMPS[-1]} field")
        elif n in t["asks"]:
            problems.append(f"{where}: {n} is asked for by the move as well; the move sets it, so it is not asked")
        elif f.get("note"):
            problems.append(f"{where}: {n} is a note (\"note\": true), which a signature does not cover; a stamp is "
                            f"covered by the signature that makes the move")
        else:
            f["by"] = "workflow"
            out.append(n)
    return out


def _today_fields(t: dict, names: list[str], byname: dict, problems: list) -> list[str]:
    """``today``: dates the move asks for that its screen starts at the organization's today while the record holds none
    (a meeting recorded as held the day it was). Only the screen's start: the mover may change one, and nothing is
    written unless the move is made. Each is one date field the move asks for."""
    out = []
    where = f"lifecycle.transition to {t['to']!r}: today"
    for n in names:
        f = byname.get(n)
        if f is None:
            continue
        if f["type"] != "date" or f.get("list") or "*" in f["path"]:
            problems.append(f"{where}: {n} is {'a list' if f.get('list') else f['type']}; today starts one date field")
        elif n not in t["asks"]:
            problems.append(f"{where}: {n} is not asked for by the move; today starts a date its screen asks for")
        else:
            out.append(n)
    return out


def stamped(rt: "RecordType") -> set[str]:
    """The fields the type's moves stamp (``stamp``): only a move writes them."""
    return {n for t in (rt.lifecycle or {}).get("transition", []) for n in t.get("stamp", [])}


# ---------------------------------------------------------------------------- a move's time and a state's tone
TONES = ("waiting", "active", "attention", "done", "ended")  # a lifecycle's states, as a page marks them
OPENS = re.compile(r"\s*([A-Za-z_][\w.]*)\s*(?:([+-])\s*(\d{1,4})\s*([mhd]))?\s*")


def _transition_opens(value, where: str, problems: list) -> dict | None:
    """``opens``: a move a person may make only from a time the record keeps, moved on or back by minutes, hours or
    days (``"plannedStartDate - 2h"``: from two hours before it is booked for). As ``{field, minutes}``."""
    if value is None:
        return None
    m = OPENS.fullmatch(value) if isinstance(value, str) else None
    if not m:
        problems.append(f"{where}: opens is a time field, moved by minutes, hours or days (plannedStartDate - 2h)")
        return None
    n = int(m.group(3) or 0) * {"m": 1, "h": 60, "d": 1440}[m.group(4) or "m"]
    return {"field": m.group(1), "minutes": -n if m.group(2) == "-" else n}


def opens_at(rt: "RecordType", t: dict, rec: dict):
    """When a move with ``opens`` opens for this record, as the organization's wall time (None: it does not wait for a
    time, or the record keeps no such time)."""
    from datetime import datetime, timedelta
    o = t.get("opens")
    f = rt.field(o["field"]) if o else None
    v = first(rec, f["path"]) if f else None
    try:
        at = datetime.fromisoformat(str(v)[:19]) if v else None
    except ValueError:
        return None
    return at + timedelta(minutes=o["minutes"]) if at else None


FLAG_TONES = ("critical", "normal", "abnormal")
# how a flag reads when its type does not say: the words any trade uses. Anything else reads as out of the ordinary.
FLAG_WORDS = {"critical": "critical", "high": "critical", "urgent": "critical", "overdue": "critical",
              "normal": "normal", "low": "normal", "routine": "normal"}


def _flag_tones(value, has_flag: bool, problems: list) -> dict:
    """``flag_tones``: how the type's own flag values read at a glance, where they are codes and not the words
    above (``flag_tones = { critical = ["HH", "LL"], normal = ["N"] }``). Case does not matter."""
    if value is None:
        return {}
    if not isinstance(value, dict) or not has_flag:
        problems.append("flag_tones: a table of " + " | ".join(FLAG_TONES) + " = [values], on a type that has a flag")
        return {}
    out = {}
    for tone, values in value.items():
        if tone not in FLAG_TONES:
            problems.append(f"flag_tones: {tone!r} is not one of {', '.join(FLAG_TONES)}")
        elif not isinstance(values, list) or not all(isinstance(v, str) and v for v in values):
            problems.append(f"flag_tones.{tone}: a list of the flag's values")
        else:
            out.update({v.lower(): tone for v in values})
    return out


def flag_tone(rt, value, default: str | None = "abnormal") -> str | None:
    """How a record's flag reads: as its type says, else by the general words, else ``default``."""
    s = str(value).lower()
    return rt.flag_tones.get(s) or FLAG_WORDS.get(s, default)


def _lifecycle_tones(value, states: list, problems: list) -> dict:
    """``tones``: how each state reads at a glance, declared by the type rather than guessed from its words: waiting
    (nobody has to act yet), active (work under way), attention (someone must act), done, ended (stopped, undone)."""
    if value is None:
        return {}
    if not isinstance(value, dict) or not all(isinstance(v, str) for v in value.values()):
        problems.append("lifecycle.tones: a table of state = " + " | ".join(TONES))
        return {}
    for st, tone in value.items():
        if st not in states:
            problems.append(f"lifecycle.tones: {st!r} is not one of its states")
        if tone not in TONES:
            problems.append(f"lifecycle.tones: {st} is {tone!r}, not one of {', '.join(TONES)}")
    return {st: tone for st, tone in value.items() if st in states and tone in TONES}


def _fits(bf: dict, f: dict) -> bool:
    """Whether a pack's field can hold a base field's value (its contract type)."""
    bt, t = bf["type"], f["type"]
    if bt in ("string", "text"):
        return t not in ("attachment", "json")
    if bt in ("date", "datetime"):
        return t in ("date", "datetime")
    if bt == "member":
        return t in ("member", "reference")
    return bt == t


def repeated_base_field(doc: dict, name) -> dict | None:
    """The field of the core base type ``doc`` extends that its field ``name`` repeats, as the base writes it. None when the
    base has no such field, or ``[base]`` holds that one elsewhere (or nowhere): ``name`` is then a field of its own."""
    base = bases().get(doc["extends"]) if isinstance(doc.get("extends"), str) else None
    said = doc["base"].get(name) if isinstance(doc.get("base"), dict) and isinstance(name, str) else None
    if base is None or said not in (None, name, [name]):
        return None
    return next((x for x in base.doc.get("field") or [] if x["name"] == name), None)


def _given(doc: dict, parent: RecordType | None) -> list[tuple[dict, str]]:
    """The fields a type is given, whether it writes something of them or not (``fields_above``, ``field_under``)."""
    base = bases().get(doc["extends"]) if isinstance(doc.get("extends"), str) else None
    if parent is not None:
        theirs = [(f, parent.id) for f in parent.fields]
    else:
        theirs = [(f, base.id) for f in (base.fields if base else []) if repeated_base_field(doc, f["name"])]
    owners = _owner_decl(doc, [])
    if owners and not any(f["name"] == OWNER_FIELD for f, _ in theirs):
        theirs.insert(0, (_spec(_owner_field_raw({}, owners, []), 0)[0], ""))
    return theirs


def fields_above(doc: dict, parent: RecordType | None = None) -> list[tuple[dict, str]]:
    """The fields a type has without writing them, each with the id of the type it comes from, in the order they are read:
    those of ``parent``, the record type it is under, else those of the core base it extends that it keeps under their own name
    (``repeated_base_field``). The reference to its owner, when it says one, comes from the type itself: its id is empty.
    ``doc`` may be a text still being written: what is badly shaped in it gives no field, never an error."""
    said = doc.get("field") if isinstance(doc.get("field"), list) else []
    written = [x.get("name") for x in said if isinstance(x, dict)]
    return [(f, of) for f, of in _given(doc, parent) if f["name"] not in written]


def field_under(doc: dict, fd: dict, parent: RecordType | None = None) -> tuple[dict, str] | None:
    """The field that ``fd``, one the type writes, only changes, with the id of the type it comes from (as ``fields_above``
    says it); None for a field of the type's own, such as one of the core base's that it writes out whole."""
    name = fd.get("name")
    if parent is None and "type" in fd and name != OWNER_FIELD:
        return None
    return next(((f, of) for f, of in _given(doc, parent) if f["name"] == name), None)


def _with_base_fields(doc: dict) -> dict:
    """``doc`` with each field of its core base that it repeats without a type read as the base's, with what it changes:
    the page a task sits under (``{"name": "parent", "target": ["Task"]}``) is a reference, as ``Page`` has it. A field
    that says its type is written out whole, and is its own."""
    if not isinstance(doc.get("field"), list):
        return doc
    theirs = [repeated_base_field(doc, x.get("name")) if isinstance(x, dict) and "type" not in x else None
              for x in doc["field"]]
    if not any(theirs):
        return doc
    return {**doc, "field": [{**bf, **x} if bf else x for bf, x in zip(theirs, doc["field"])]}


def _inherit(base: RecordType, fields: list[dict], spec: dict, after: tuple = ()) -> tuple[list[dict], dict, list[str]]:
    """A pack type's fields with the base's merged in, and where each base field is held. ``after``: the base's fields that stand
    after the type's own (``RecordType.base_last``): one that a type under another changes stays where the type above has it."""
    problems, out, bmap = [], list(fields), {}
    by_name = {f["name"]: f for f in fields}
    for k in spec:
        if not base.field(k):
            near = difflib.get_close_matches(str(k), [f["name"] for f in base.fields], n=1)
            problems.append(f"base.{k}: {base.id} has no field {k!r} (" + (f"did you mean {near[0]!r}? " if near else "")
                            + f"its fields: {', '.join(f['name'] for f in base.fields)})")
    for bf in base.fields:
        name, m = bf["name"], spec.get(bf["name"])
        where = f"base.{name}"
        if m is False:
            if bf["required"]:
                problems.append(f"{where}: {base.id} needs it; name the field that holds it")
            continue
        if isinstance(m, dict):
            if set(m) != {"when"} or bf["type"] != "boolean":
                problems.append(f"{where}: {{ when = ... }} is for a true/false base field: a condition over record")
                continue
            try:
                expr.check(str(m["when"]))
            except expr.ExprError as exc:
                problems.append(f"{where}: {exc}")
                continue
            bmap[name] = {"when": str(m["when"])}
            continue
        if m is None and name not in by_name:
            if any(f["path"].split(".")[0] == bf["path"].split(".")[0] for f in out):
                problems.append(f"{where}: the type keeps something else at {bf['path']!r}; name the field that "
                                f"holds {base.id}'s {name}, or say {name} = false")
                continue
            out.append(dict(bf))
            bmap[name] = {"fields": [name]}
            continue
        names = [name] if m is None else [m] if isinstance(m, str) else list(m) if isinstance(m, list) else None
        if not names or not all(isinstance(n, str) for n in names):
            problems.append(f"{where}: a field name, a list of them, {{ when = ... }} or false")
            continue
        bad = [n for n in names if n not in by_name]
        if bad:
            problems.append(f"{where}: there is no field {bad[0]!r}")
            continue
        if len(names) > 1 and bf["type"] not in ("string", "text"):
            problems.append(f"{where}: only a text base field is made of several fields")
            continue
        if name in after and names == [name]:
            out.append(out.pop(out.index(by_name[name])))
        for n in names:
            if not _fits(bf, by_name[n]):
                problems.append(f"{where}: field {n} is {by_name[n]['type']}; {base.id}'s {name} is {bf['type']}")
            if bf.get("search") is False:  # what the base keeps out of the search stays out, however the type says the field again
                by_name[n]["search"] = False
        bmap[name] = {"fields": names}
    return out, bmap, problems


MAX_CHAIN = 8  # the most types a chain runs through, counting from Record (its depth: ``RecordType.depth``)
# What a type under another says of its own: each of these is its parent's, and it may not say it otherwise.
FIXED_KEYS = ("base", "lifecycle", "number", "package",
              "part_of", "hidden", "parent", "strict", "subject", "space", "active", "date", "flag", "flag_tones",
              "version", "members", "access", "dropped_notes")
NEVER_INHERITED = ("id", "label", "plural", "slug", "abstract")
ADDED_KEYS = ("field", "check", "signature", "link", "unique", "screen")  # the parent's, then its own
# A field it narrows keeps these as its parent's field has them.
FIELD_STAYS = ("type", "path", "list", "data_class",   # (a field's ``scheme``: held in the field as ``data_class``)
               "by", "pin", "note", "rel", "with", "live", "scale", "unit",
               "required_unless", "columns", "from_file", "graph", "identifier", "people", "key_code", "made_from", "rank", "section", "same", "change_by",
               "office", "self_change")


def unsaid_scheme(tid: str) -> str:
    """The access scheme of a type that names none, and is under no type that does: one of its own, with nobody on any of its lists, so
    nobody may see or make its records until a permission specification says who (``nova/permission_lines.py`` keeps it)."""
    return f"type-{tid}"


def parse_all(sources: dict[str, str]) -> dict[str, RecordType]:
    """Record types read together without a hub (a pack's, from its files), by id: one under another of them is
    read under it. A DefinitionError names the type it is about."""
    docs: dict[str, tuple[str, object]] = {}
    for name, src in sources.items():
        try:
            doc = remarks.loads(src)
        except remarks.TextError as exc:
            raise DefinitionError([f"{name}: {exc}"]) from None
        docs[str(doc.get("id", name))] = (src, doc.get("extends"))
    out: dict[str, RecordType] = {}

    def one(tid: str, under: tuple) -> RecordType:
        if tid not in out:
            src, ext = docs[tid]
            if tid in under:
                raise DefinitionError([f"{tid}: extends: it would be under itself ({' → '.join([*under, tid])})"])
            parent = one(ext, (*under, tid)) if isinstance(ext, str) and ext in docs and ext not in bases() else None
            try:
                out[tid] = parse(src, parent=parent)
            except DefinitionError as exc:
                raise DefinitionError([f"{tid}: {p}" for p in exc.problems]) from None
        return out[tid]
    for tid in docs:
        one(tid, ())
    return out


def _dropped_notes(value, fields: list[dict], problems: list[str]) -> tuple:
    """``dropped_notes``: the names of fields that were notes (``note = true``) and the type no longer declares."""
    if value is None:
        return ()
    if not (isinstance(value, list) and all(isinstance(v, str) and v for v in value)):
        problems.append("dropped_notes: a list of the names of notes the type no longer has")
        return ()
    for name in set(value) & {f["name"] for f in fields}:
        problems.append(f"dropped_notes: {name!r} is still a field of the type")
    return tuple(value)


def _signing_moves(lifecycle, meaning) -> list[str]:
    """The labels of the moves of a (raw) lifecycle that sign ``meaning`` (``sign``), as its page names them."""
    if not isinstance(lifecycle, dict):
        return []
    labels = lifecycle.get("labels") if isinstance(lifecycle.get("labels"), dict) else {}
    return [str(t.get("label") or labels.get(t.get("to")) or state_words(t.get("to")))
            for t in lifecycle.get("transition") or [] if isinstance(t, dict) and t.get("sign") == meaning]


def _merge(parent: RecordType, own: dict, catalog=None) -> tuple[dict, list[str]]:
    """A type's definition under ``parent``: its parent's (as merged with its own parents'), with what it says itself
    merged in, and what it says that would change its parent's. ``extends`` becomes the core base at the root, if
    any, which ``_inherit`` reads the base fields of."""
    pdoc, problems = parent.doc, []
    out = {k: v for k, v in pdoc.items() if k not in NEVER_INHERITED and k not in ADDED_KEYS}
    out["key"] = pdoc["key"] if parent.key_from else parent.key  # shared, unless it sets its own
    for k, v in own.items():
        if k == "lifecycle" and v != pdoc.get(k) and _narrows_lifecycle(v) and isinstance(pdoc.get(k), dict):
            out[k], more = _lifecycle_narrowed(parent, pdoc[k], v)  # fewer of its parent's moves: its own
            problems += more
        elif k == "package" and isinstance(v, dict) and set(v) == {"own_workflows"} and isinstance(pdoc.get(k), dict):
            out[k] = {**pdoc[k], **v}  # its parent's holds, and when what is below them is worked on by itself
        elif k == "base" and pdoc.get("extends") == MEMBER_BASE and isinstance(v, dict) and not any(x is not False for x in v.values()):
            out[k] = {**(pdoc.get(k) or {}), **v}  # what a kind of member has nothing of (a person: no owner): ``nova/people.py``
        elif k == "date" and v == parent.date:   # its parent's, which may say it on the field
            out[k] = v
        elif k in FIXED_KEYS:
            if v != pdoc.get(k) \
                    and not (k in ("subject", "strict") and v == getattr(parent, k)) \
                    and not (k == "flag" and v == STATE_KEY and k not in pdoc):   # (the state, which a parent need not name)
                problems.append(f"{k} is {parent.id}'s: a type under it adds to it, never changes it")
        elif k == "one_file":  # a kind may ask for it, never drop it
            if pdoc.get(k) is True and v is not True:
                problems.append(f"one_file is {parent.id}'s: a type under it holds one file too, it cannot say otherwise")
            else:
                out[k] = v
        elif k == "screens" and isinstance(v, dict) and isinstance(pdoc.get(k), dict):  # by name: its own win
            out[k] = {**pdoc[k], **v}
        elif k == "instead_of" and isinstance(v, dict) and isinstance(pdoc.get(k), dict):
            out[k] = _instead_of_merged(pdoc[k], v)
        elif k not in ADDED_KEYS and k != "extends":
            out[k] = v
    mine = own.get("owner")  # a type under one with owners names some of them, never others
    mine = [mine] if isinstance(mine, str) else mine
    if parent.owner and isinstance(mine, list) and all(isinstance(x, str) for x in mine) \
            and not set(mine) <= set(parent.owner["target"]):
        problems.append(f"owner: {parent.id}'s owner is {' or '.join(parent.owner['target'])}: a type under it names "
                        f"some of them, never others ({', '.join(x for x in mine if x not in parent.owner['target'])})")
    for k in ADDED_KEYS:
        mine, theirs = own.get(k), pdoc.get(k)
        if k == "signature" and mine is not None and theirs is None and parent.signatures:
            theirs = []   # (the parent's signatures are a workflow's to say, and count here as its own)
        if mine is None or theirs is None or not isinstance(mine, list) or not isinstance(theirs, list):
            if mine is not None or theirs is not None:
                out[k] = mine if mine is not None else theirs  # a shape of its own is said by the check of it
            continue
        merged = [dict(x) if isinstance(x, dict) else x for x in theirs]
        name = {"field": "name", "signature": "meaning", "link": "rel", "screen": "id"}.get(k)
        at = {x.get(name): i for i, x in enumerate(merged) if name and isinstance(x, dict)}
        for x in mine:
            i = at.get(x.get(name)) if name and isinstance(x, dict) else None
            if (k == "field" and i is None and isinstance(x, dict) and "type" not in x
                    and ((pdoc.get("base") or {}).get(x.get("name")) is False
                         or x.get("name") in (pdoc.get("dropped_notes") or []))):
                continue  # a narrowing of a field the parent has since dropped: never a new field of the kind's own
            if k == "unique" and x in merged:
                continue
            # (a signature the parent's workflow says, not its text: ``workflow_says.signatures_lent``)
            lent = k == "signature" and i is None and isinstance(x, dict) and any(g["meaning"] == x.get(name) for g in parent.signatures)
            drop = k == "signature" and isinstance(x, dict) and x.get("drop")
            if drop and i is None and not lent:
                problems.append(f"signature {x.get(name)!r}: {parent.id} has no signature of that meaning to drop")
            elif i is None and not lent:
                merged.append(x)
            elif k == "field":  # a field it narrows: its parent's, with what it changes
                old, new = merged[i], {**merged[i], **x}
                if x.get("unique") is False and [x.get("name")] in parent.unique:
                    problems.append(f"field {x.get('name')}: unique is {parent.id}'s: a type under it cannot say otherwise")
                for said in ("labels", "tones"):  # its parent's words and tones for the choices it keeps
                    if "choices" in x and said not in x and isinstance(old.get(said), dict) \
                            and isinstance(x["choices"], list):
                        new[said] = {c: w for c, w in old[said].items() if c in x["choices"]}
                merged[i] = new
            elif k == "screen":  # a screen of the same id is its own
                merged[i] = x
            elif k == "signature" and isinstance(x, dict) and x.get("drop") is True:  # a meaning its kind never signs
                if set(x) - {"meaning", "drop"}:
                    problems.append(f"signature {x.get(name)!r}: a type under {parent.id} drops a signature by its meaning "
                                    f"alone ({{\"meaning\": \"...\", \"drop\": true}})")
                for move in _signing_moves(out.get("lifecycle"), x.get(name)):   # a move it still has that signs it
                    problems.append(f"{own.get('id') or 'a type'} drops the signature {x.get(name)!r} that its move {move!r} signs: "
                                    f"drop the move too (a move that signs a meaning its type cannot sign would leave out the "
                                    f"groups and the separation of duties that meaning carries)")
                if i is not None:
                    merged[i] = None
            elif k == "link" and isinstance(x, dict) and isinstance(merged[i], dict):  # a link it narrows
                old, new = merged[i], {**merged[i], **x}
                problems += _link_narrowing(parent, own, old, x, catalog)
                merged[i] = new
            else:
                what = {"signature": "signatures", "link": "links"}[k]
                problems.append(f"{k} {x.get(name)!r} is {parent.id}'s: a type under it adds {what}, never changes one")
        out[k] = [m for m in merged if m is not None]
    tab = _added_tab(parent, own)
    if tab and isinstance(out.get("screen"), list):  # a screen it takes from its parent shows its own fields too
        mine = {x.get("id") for x in own.get("screen") or [] if isinstance(x, dict)}
        out["screen"] = [{**sc, "tab": [*sc.get("tab", []), tab]}
                         if isinstance(sc, dict) and sc.get("id") not in mine and isinstance(sc.get("tab", []), list)
                         else sc for sc in out["screen"]]
    return _one_screen_a_name(out, own), problems


def _added_tab(parent: RecordType, own: dict) -> dict | None:
    """The tab a type's own fields are shown in on a screen it takes from its parent: its label, and the fields it adds."""
    added = [x["name"] for x in own.get("field") or [] if isinstance(x, dict) and isinstance(x.get("name"), str)
             and parent.field(x["name"]) is None and not x.get("advanced")]
    return {"label": str(own.get("label") or default_label(str(own.get("id") or ""))), "fields": added} if added else None


def _dropped_signatures(parent: RecordType | None, own: dict, has: list[dict]) -> tuple:
    """The meanings that a type above this one declares and this one, or one between them, dropped."""
    if parent is None:
        return ()
    mine = [x.get("meaning") for x in own.get("signature") or [] if isinstance(x, dict) and x.get("drop") is True]
    return tuple(m for m in dict.fromkeys([*parent.dropped_signatures, *mine]) if m not in {g["meaning"] for g in has})


def _screen_adds(parent: RecordType | None, own: dict, shared: dict) -> dict[str, list[dict]]:
    """For each shared screen a type takes from its parent under a name, the tabs that end it on this type: its parent's, then
    its own (``_added_tab``). One it names itself shows what it says and no more."""
    if parent is None:
        return {}
    tab, mine = _added_tab(parent, own), own.get("screens") if isinstance(own.get("screens"), dict) else {}
    out = {name: [*parent.screen_adds.get(name, []), *([tab] if tab else [])] for name in shared if name not in mine}
    return {name: tabs for name, tabs in out.items() if tabs}


def _one_screen_a_name(doc: dict, own: dict) -> dict:
    """A merged definition in which the screen a type says for an action, its own or a shared one, takes the place of its
    parent's of the other sort. What the type itself says twice is left, and refused (``_shared_screens``)."""
    drawn = [x for x in own.get("screen") or [] if isinstance(x, dict)] if isinstance(own.get("screen"), list) else []
    ids = {x.get("id") for x in drawn}
    ops = {op for x in drawn for op in (_shown_for(x) if _strings(_shown_for(x)) else [])}
    named = own.get("screens") if isinstance(own.get("screens"), dict) else {}
    if isinstance(doc.get("screens"), dict):
        doc["screens"] = {n: sid for n, sid in doc["screens"].items() if n in named or n not in ops | ids}
    if named and isinstance(doc.get("screen"), list):
        doc["screen"] = [{**x, "on": [op for op in _shown_for(x) if op not in named]}
                         if isinstance(x, dict) and x.get("id") not in ids and _strings(_shown_for(x)) else x for x in doc["screen"]]
    return doc


def _instead_of_merged(theirs: dict, mine: dict) -> dict:
    """``instead_of`` of a type under another that says one too: its parent's, with its own. A workflow that both name runs as
    the type itself says, and what ran in its place for the parent does not start for this type either."""
    out = dict(theirs)
    for old, new in mine.items():
        before = out.get(old)   # what the parent has in its place: it gives way too, wherever it stood in
        out = {k: new if v in (old, before) else v for k, v in out.items()}
        out[old] = new
        if before not in (None, new):
            out[before] = new
    return out


NARROWS_LIFECYCLE = ("transition", "abandoned", "terminal", "progress")  # what a type under another says of its parent's lifecycle
NARROWS_MOVE = ("label", "drop", "by", "from")  # what it says of one of its parent's moves


def _narrows_lifecycle(v) -> bool:
    """Whether a type under another says a lifecycle that narrows its parent's (``_lifecycle_narrowed``), not one of
    its own: only its moves, where cancelled work leaves a record and where the work is finished besides."""
    return isinstance(v, dict) and bool(v) and all(k in NARROWS_LIFECYCLE for k in v)


def _workflow_move_checked(parent: RecordType, where: str, x: dict) -> list[str]:
    """What is wrong with a move a type under ``parent`` says its own workflow makes (``_lifecycle_narrowed``): one in
    the words of an edge of that workflow, between the parent's states, said only so the move carries checks
    (``check``) or fields it requires (``requires``), which hold it back. It is made by the workflow alone, so no
    person makes a move the parent does not have."""
    out, states = [], parent.states()
    other = [k for k in x if k not in ("label", "by", "from", "to", "check", "requires")]
    if other:
        out.append(f"{where}: a move its workflow makes says from, to and what holds it back (check, requires), "
                   f"never {', '.join(other)}")
    frm = [x.get("from")] if isinstance(x.get("from"), str) else x.get("from")
    if not _strings(frm) or not frm or not set(frm) <= set(states) or x.get("to") not in states:
        out.append(f"{where}: a move its workflow makes goes from some of {parent.id}'s states to another "
                   f"({', '.join(states)})")
    if not x.get("check") and not x.get("requires"):
        out.append(f"{where}: {parent.id} has no move of that name: a type under it says a move its workflow makes "
                   f"only for what holds it back (check, requires)")
    return out


def _lifecycle_narrowed(parent: RecordType, theirs: dict, mine: dict) -> tuple[dict, list[str]]:
    """A kind's lifecycle: its parent's (``theirs``, as written), with fewer of the moves in it. Its states, initial
    state, locks and words stay the parent's; of each move it names by its label (as the parent's page says it), it
    may drop it (``drop``: true: a kind whose records never make that move is not offered it), leave it to its
    workflow (``by``: "workflow": no person makes it by hand) or make it from fewer of the states (``from``). It may
    say where cancelled work leaves a record in a state the parent's ``abandoned`` does not name (one only a
    workflow leaves once its moves by hand are dropped); never another place for one the parent names. It may list more
    states in which the work is finished (``terminal``), beside its parent's.

    It may also hold back a move its own workflow makes (``_workflow_move_checked``): a row the parent has no move of,
    ``by``: "workflow", in the words of the workflow's edge, with ``from``, ``to`` and the ``check`` (or ``requires``)
    the move must pass. The edge's move is then that row (``catalog._with_workflow_moves``), so a decision that
    would make it is refused before it is signed, and the record's page says why first."""
    who, problems = parent.id, []
    labels = theirs.get("labels") if isinstance(theirs.get("labels"), dict) else {}
    rows = [dict(t) if isinstance(t, dict) else t for t in theirs.get("transition") or []]

    def named(t) -> str:
        return str(t.get("label") or labels.get(t.get("to")) or state_words(t.get("to"))) if isinstance(t, dict) else ""
    mine_rows = mine.get("transition", [])
    if not isinstance(mine_rows, list):
        problems.append(f"lifecycle.transition: a list of {who}'s moves, each named by its label, that it narrows")
        mine_rows = []
    for x in mine_rows:
        if not isinstance(x, dict) or not isinstance(x.get("label"), str):
            problems.append(f"lifecycle.transition: a type under {who} names each move of {who}'s it narrows by its "
                            f"label, e.g. {{\"label\": \"Revise\", \"drop\": true}}")
            continue
        where = f"lifecycle.transition {x['label']!r}"
        # a label names every move of the parent's that is called so (a move the parent makes from different states
        # in different ways is written once for each). A move's own label is its name; the words a move without one is
        # shown by (its state's) name it only when no move is labelled so, so two unlabelled moves into one state are not
        # taken for one move
        at = [j for j, t in enumerate(rows) if isinstance(t, dict) and t.get("label") == x["label"]]
        derived = not at
        if derived:
            at = [j for j, t in enumerate(rows) if isinstance(t, dict) and not t.get("label") and named(t) == x["label"]]
        i = at[0] if at else None
        if i is None and x.get("by") == "workflow" and "to" in x:  # its workflow's move, with checks of its own
            bad = _workflow_move_checked(parent, where, x)
            problems += bad
            if not bad:
                rows.append(dict(x))
            continue
        if i is None:
            problems.append(f"{where}: {who} has no move of that name "
                            f"({', '.join(repr(named(t)) for t in rows if t is not None) or 'none'})")
            continue
        other = [k for k in x if k not in NARROWS_MOVE]
        if other:
            problems.append(f"{where}: a type under {who} narrows a move (\"drop\", \"by\": \"workflow\", from fewer states), "
                            f"never changes its {', '.join(other)}")
        if "drop" in x and x["drop"] is not True:
            problems.append(f"{where}: drop is true (the move is not made of it), or left out")
        if x.get("drop") is True:
            for j in at:
                rows[j] = None
            continue
        if "by" in x:
            if x["by"] != "workflow":
                problems.append(f"{where}: by is \"workflow\" (a type under {who} leaves a move to its workflow), never "
                                f"a move made by more")
            else:
                for j in at:
                    rows[j]["by"] = "workflow"
        if "from" in x:
            frm = [x["from"]] if isinstance(x["from"], str) else x["from"]
            wases = []
            for j in at:
                w = rows[j].get("from", ["*"])
                wases.append([w] if isinstance(w, str) else w)
            # the moves of that name, together, are made from every state it says (one move need not cover them all)
            if not _strings(frm) or not frm or "*" in frm or not (
                    any("*" in w for w in wases) or set(frm) <= {s for w in wases for s in w}):
                problems.append(f"{where}: from is some of the states {who}'s move is made from "
                                f"({', '.join(dict.fromkeys(str(s) for w in wases for s in w))}), never others")
            else:
                for j, w in zip(at, wases):
                    kept = list(frm) if "*" in w else [s for s in frm if s in w]
                    if kept:
                        rows[j]["from"] = kept
                    elif not derived:
                        rows[j] = None   # the move the parent makes from other states only is not this kind's
    out = {**theirs, "transition": [t for t in rows if t is not None]}
    if "progress" in mine:  # its parent's, and these where it says otherwise
        out["progress"] = {**(theirs.get("progress") or {}), **mine["progress"]} if isinstance(mine["progress"], dict) else mine["progress"]
    ab = mine.get("abandoned")
    if ab is not None:
        had = theirs.get("abandoned") if isinstance(theirs.get("abandoned"), dict) else {}
        if not isinstance(ab, dict):
            problems.append("lifecycle.abandoned: a table of state = the state it goes to")
        else:
            for st, to in ab.items():
                if st in had and had[st] != to:
                    problems.append(f"lifecycle.abandoned: {st!r} is {who}'s ({st!r} = {had[st]!r}): a type under it "
                                    f"names a state it leaves out, never another place for one")
            out["abandoned"] = {**had, **{st: to for st, to in ab.items() if st not in had}}
    if "terminal" in mine:  # its parent's and these: a state it alone leaves no move out of
        had = theirs.get("terminal")
        ok = _strings(mine["terminal"]) and _strings(had or [])
        out["terminal"] = list(dict.fromkeys([*(had or []), *mine["terminal"]])) if ok else mine["terminal"]
    return out, problems


def _link_narrowing(parent: RecordType, own: dict, old: dict, x: dict, catalog) -> list[str]:
    """What a type under ``parent`` says of a link its parent has that would widen it: it may point at fewer of the
    types its parent's does (or at one under them: the type itself, or one the organization has), and may make a link a
    single one, not the other way round. Read without a catalog (a pack's files), a name it cannot place is left to
    the check the hub makes when the type is installed."""
    out, rel = [], old.get("rel")
    to = [x["to"]] if isinstance(x.get("to"), str) else x.get("to")
    was = [old["to"]] if isinstance(old.get("to"), str) else (old.get("to") or [])
    if isinstance(to, list) and catalog is not None and "*" not in was:
        def under(t):
            if t in was:
                return True
            if t == own.get("id"):  # the type itself: under what its parent is
                return any(parent.is_a(w) for w in was)
            return any(catalog.is_a(t, w) for w in was)
        more = [t for t in to if isinstance(t, str) and not under(t)]
        if more:
            out.append(f"link {rel!r} is {parent.id}'s, which points at {', '.join(was)}: a type under it narrows a "
                       f"link to some of those (or to types under them), not to {', '.join(more)}")
    if "many" in x and x["many"] is True and old.get("many") is False:
        out.append(f"link {rel!r} is {parent.id}'s, which makes one: a type under it does not allow more")
    return out


def _narrowed(parent: RecordType, own: dict, fields: list[dict], doc: dict, catalog) -> list[str]:
    """What a type under ``parent`` says of the fields it names again that would widen or change them: it may only
    narrow one (``_narrows``), whether one of its parents wrote it or the core base gives it."""
    raw = own.get("field") if isinstance(own.get("field"), list) else []
    lc = doc.get("lifecycle")
    lf = lc.get("field", "status") if isinstance(lc, dict) else None
    out = []
    for x in raw:
        n = x.get("name") if isinstance(x, dict) else None
        pf, f = parent.field(n) if n else None, next((f for f in fields if f["name"] == n), None)
        if pf is None:
            continue
        if parent.owner and n == parent.owner["field"]:
            continue  # the core's reference to the owner: a type under it narrows it by narrowing its owner
        if f is not None:
            out += _narrows(pf, f, parent, str(own.get("id") or ""), lf, catalog)
    return out


def _narrows(pf: dict, f: dict, parent: RecordType, tid: str, lf: str | None, catalog) -> list[str]:
    """What field ``f`` of the type ``tid`` changes of ``pf``, ``parent``'s field of the same name, beyond narrowing it: required,
    fewer choices or roles, tighter bounds, a target under the parent's (the type itself, where the parent's takes the parent),
    and its own label and help."""
    where, who = f"field {f['name']}", parent.id
    out = [f"{where}: its {'scheme' if k == 'data_class' else k} is {who}'s: a type under it narrows a field, never changes it"
           for k in FIELD_STAYS if pf.get(k) != f.get(k)]
    if pf["required"] and not f["required"]:
        out.append(f"{where}: {who} requires it, and so does every type under it")
    if f["choices"] != pf["choices"]:
        if f["name"] == lf:
            out.append(f"{where}: its choices are the states of {who}'s lifecycle: a type under it keeps them")
        elif not set(f["choices"]) <= set(pf["choices"]):
            out.append(f"{where}: a type under {who} gives fewer of its choices, never others "
                       f"({', '.join(repr(c) for c in f['choices'] if c not in pf['choices'])})")
    for k, tighter in (("min", True), ("above", True), ("max", False), ("max_length", False), ("min_rows", True),
                       ("max_rows", False)):
        old, new = pf.get(k), f.get(k)
        if old is not None and (new is None or (new < old if tighter else new > old)):
            out.append(f"{where}: {k} is {old} at {who}: a type under it keeps it or makes it tighter")
    if pf.get("accept") and not (f.get("accept") and set(f["accept"]) <= set(pf["accept"])):
        out.append(f"{where}: {who} takes files of {', '.join(pf['accept'])}: a type under it takes some of them")
    if pf["roles"] and not (f["roles"] and set(f["roles"]) <= set(pf["roles"])):
        out.append(f"{where}: {who} lets members of {', '.join(pf['roles'])} be picked: a type under it lets some "
                   f"of them")
    if f["target"] != pf["target"] and catalog is not None:
        wider = [t for t in f["target"]
                 if not any(t == o or (parent.is_a(o) if t == tid else catalog.is_a(t, o)) for o in pf["target"])]
        if wider:
            out.append(f"{where}: {who}'s refers to {a_an(' or '.join(pf['target']))}: a type under it refers to the "
                       f"types under that, and {', '.join(wider)} is not one")
    return out


_BASES: dict | None = None


def bases() -> dict[str, RecordType]:
    """The core's base types, by id."""
    global _BASES
    if _BASES is None:
        out, under = {}, []
        for p in definitions.files(BASE_DIR):
            src = remarks.read(p)
            ext = remarks.loads(src).get("extends")
            if ext not in (None, ROOT):  # one base under another (Folder under Page): read once the one it extends is
                under.append((ext, src))
                continue
            rt = parse(src, base_ok=True)
            out[rt.id] = rt
        for ext, src in under:
            if ext not in out:
                raise DefinitionError([f"a core base type extends {ext!r}, which is not one of the core's base types"])
            rt = parse(src, base_ok=True, parent=out[ext])
            out[rt.id] = rt
        _BASES = out
    return _BASES


def tree_base(rt: RecordType) -> RecordType | None:
    """The core base type that makes ``rt``'s records one tree with every other type under it (a base that names a
    ``parent``), or None: a type under no such base keeps its own tree."""
    base = bases().get(rt.base or "")
    if base is None:
        return None
    for up in reversed(base.ancestors):  # a base under another (Folder under Page): the tree is the outermost one's
        top = bases().get(up)
        if top is not None and top.parent:
            return top
    return base if base.parent else None


def provided_problems(rt: RecordType, rec: dict, before: dict | None) -> list[str]:
    """A choice whose list a provider gives (``choices_from``) takes a value from that list when a write gives it one
    it did not have: a value kept from before (a service the organization has since dropped) still saves. With no list
    (its provider not there, or failing), it takes what it is given."""
    out = []

    def values(r, c):
        held = [x for v in (get(r, f["path"]) if r else []) for x in (v if isinstance(v, list) else [v])]
        if c is not f:   # a table's column: its value in each row
            held = [x.get(c["name"]) for x in held if isinstance(x, dict)]
        return [str(x) for x in held if x not in (None, "")]
    for f in rt.fields:
        for c in (f, *f.get("columns", ())):
            if c["type"] != "choice" or not c.get("choices_from") or not c.get("choices"):
                continue
            had, offered = set(values(before, c)), [str(x) for x in c["choices"]]
            for x in dict.fromkeys(values(rec, c)):
                if x not in had and x not in offered:
                    why = " (a hidden type is never listed: it goes with what keeps it)" if c["choices_from"] == "kept-types" else ""
                    out.append(f"{c['label']}: {x[:30]!r} is not one of {', '.join(offered)}{why}")
    return out


def accept_problems(rt: RecordType, rec: dict, before: dict | None) -> list[str]:
    """A file an attachment field names is of a kind the field takes (``accept``, a list of extensions) when a write gives
    the field one it did not have: a file kept from before (a field that came to take fewer kinds) still saves."""
    out = []
    for f in rt.fields:
        if f["type"] != "attachment" or not f.get("accept"):
            continue

        def files(r):
            return [x for v in (get(r, f["path"]) if r else []) for x in (v if isinstance(v, list) else [v])
                    if isinstance(x, dict) and x.get("blob")]
        had = {x["blob"] for x in files(before)}
        for a in files(rec):
            name = str(a.get("name") or "")
            ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
            if a["blob"] not in had and ext not in f["accept"]:
                out.append(f"{f['label']}: {name[:60] or 'this file'} is not a kind of file it takes "
                           f"({', '.join('.' + x for x in f['accept'])})")
    return out


def choice_words(f: dict | None, v) -> str:
    """A field's value in words: a choice's label when the field gives one (AMB: "In office"), else the value."""
    if v is None:
        return ""
    return str(((f or {}).get("labels") or {}).get(str(v)) or v)


def unlabelled(text: str, label: str | None) -> str:
    """A text value without its own field's label leading it: "Still missing: the signed form" under the label
    Still missing reads "The signed form" (the label is said beside it already). Anything else as it is."""
    if not label or not isinstance(text, str):
        return text
    m = re.match(re.escape(label.strip()) + r"\s*:\s+(?=\S)", text, re.IGNORECASE)
    if not m:
        return text
    rest = text[m.end():]
    return rest[:1].upper() + rest[1:]


def state_words(st) -> str:
    """A state's code as words, where it has no label: in-progress, entered_in_error -> In progress, ..."""
    text = str(st).replace("-", " ").replace("_", " ").strip()
    return text[:1].upper() + text[1:] if text and not text.isupper() else text


def human(key) -> str:
    """A key or slug as words: found_in_chart, review-flagged, valueQuantity -> Found in chart, ..."""
    text = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", str(key)).replace("_", " ").replace("-", " ").strip()
    if not text or text.isupper():
        return text
    # a lone capital after the first word is a name's own letter ("Lab A", "Bay B"), not a word to lower
    words = [w if i and len(w) == 1 and w.isupper() else w.lower() for i, w in enumerate(text.split(" "))]
    return " ".join(words)[:1].upper() + " ".join(words)[1:]


def choice_label(f: dict | None, v) -> str:
    """A choice in words: the field's label for it, else the code as words (new-concern -> New concern)."""
    if v is None:
        return ""
    words = choice_words(f, v)
    return human(words) if words == str(v) and re.fullmatch(r"[a-z][a-z0-9_-]*", words) else words


def stage_words(status: str | None, said: str) -> str:
    """Where a record is, in words: its status, then the workflow's words for the stage it is at (``Draft · Deciding on
    the draft``). The status is not said twice: when the stage's words are the status's, or begin with them (``Released``,
    ``Released, to submit``), they stand alone."""
    if not status or said == status:
        return said
    if said.startswith(status) and not said[len(status):len(status) + 1].isalnum():
        return said
    return f"{status} · {said}"


def words(v) -> str:
    """A value as plain words: what a base text field holds, whatever shape the pack keeps it in."""
    if v is None:
        return ""
    if isinstance(v, bool):
        return "yes" if v else "no"
    if isinstance(v, (str, int, float)):
        return str(v)
    if isinstance(v, decimals.Decimal):  # as a person writes it: 200, not 200.000 (an amount keeps its cents)
        return decimals.words(v)
    if isinstance(v, list):
        return " ".join(w for w in (words(x) for x in v) if w)
    if isinstance(v, dict):
        for k in ("text", "display", "value", "name"):
            if isinstance(v.get(k), (str, int, float)) and str(v[k]).strip():
                return str(v[k])
        return " ".join(w for k, x in v.items() if k not in ("system", "use", "id", "extension") for w in [words(x)] if w)
    return str(v)


def _contract(bf: dict, f: dict, item, member_types) -> object:
    bt = bf["type"]
    if bt in ("string", "text"):
        return words(item) or None
    if bt == "member":
        if f["type"] == "member":
            return str(item).removeprefix("member:") if item else None
        ref = ref_of(item)
        return ref.split("/", 1)[1] if ref and ref.split("/", 1)[0] in member_types else None
    if bt == "reference":
        return ref_of(item)
    return item


def project(rt: RecordType | None, rec: dict, member_types=()) -> dict:
    """The record as its base type sees it: ``{base field: value}`` in the base's own types (text is words, a member
    is a member id, a reference is ``Type/id``). The core and modules read a pack's records only this way."""
    base = bases().get(rt.base) if rt is not None and rt.base else None
    if base is None:
        return {}
    out = {}
    for bf in base.fields:
        m = rt.base_map.get(bf["name"])
        if m is None:
            continue
        if "when" in m:
            try:
                out[bf["name"]] = expr.holds(m["when"], {"record": rec})
            except expr.ExprError:
                out[bf["name"]] = False
            continue
        vals = []
        for n in m["fields"]:
            f = rt.field(n)
            for v in get(rec, f["path"]):
                for item in (v if isinstance(v, list) else [v]):
                    c = _contract(bf, f, item, member_types)
                    if c not in (None, ""):
                        vals.append(c)
        if bf["list"]:
            out[bf["name"]] = vals
        elif bf["type"] in ("string", "text") and len(m["fields"]) > 1:
            out[bf["name"]] = " ".join(map(str, vals)) or None
        else:
            out[bf["name"]] = vals[0] if vals else None
    return out


def compose(rt: RecordType, values: dict, member_ref, rec: dict | None = None) -> dict:
    """A record of ``rt`` from base-field values (the inverse of ``project``), on top of ``rec``. A member becomes a
    reference (``member_ref(id)``) where the pack keeps references; a ``*`` path or a list adds an item."""
    base = bases().get(rt.base or "")
    if base is None:
        raise ValueError(f"{rt.label} extends no base type")
    rec = dict(rec or {})
    for bf in base.fields:
        val = values.get(bf["name"])
        if val in (None, "", []):
            continue
        m = rt.base_map.get(bf["name"]) or {}
        if len(m.get("fields") or []) != 1:
            raise ValueError(f"{rt.label} keeps {base.id}'s {bf['name']} in no one field it can be written to")
        f = rt.field(m["fields"][0])
        for item in (val if bf["list"] and isinstance(val, list) else [val]):
            if f["type"] == "reference":
                ref = item if "/" in str(item) else member_ref(item)
                item = {"reference": str(ref)}
            rec = _place(rec, f, item)
    return rec


def place(rec: dict, f: dict, value) -> dict:
    """A copy of ``rec`` with ``value`` written where field ``f`` keeps it (with its siblings; a list field adds it)."""
    return _place(rec, f, value)


def from_paths(rt: RecordType, data: dict) -> dict:
    """``data``, a record of ``rt`` as it is kept, where a value may also be given under its field's dotted path
    (``name.0.family``, as the workflow editor names a field): each put where that field keeps it."""
    nested = {f["path"]: f for f in rt.fields if "." in f["path"] and "*" not in f["path"]}
    out = {k: v for k, v in data.items() if k not in nested}
    for path in sorted((k for k in data if k in nested), key=len):   # (a whole list before a part of it)
        if data[path] not in (None, ""):
            out = place(out, nested[path], data[path])
    return out


def _place(rec: dict, f: dict, value) -> dict:
    parts = f["path"].split(".")
    if "*" in parts:
        i = parts.index("*")
        lst = first(rec, ".".join(parts[:i]))
        new = set_in({}, parts[i + 1:], value, f["with"]) if parts[i + 1:] else value
        return set_in(rec, parts[:i], (lst if isinstance(lst, list) else []) + [new])
    if f.get("list"):
        cur = first(rec, f["path"])
        return set_in(rec, parts, (cur if isinstance(cur, list) else []) + [value], f["with"])
    return set_in(rec, locate(rec, f["path"], f["with"]).split("."), value, f["with"])


TITLE_PART = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}")


def _check_title(t: str) -> list[str]:
    depth = 0
    for ch in t:
        depth += {"[": 1, "]": -1}.get(ch, 0)
        if depth not in (0, 1):
            return ["optional parts [...] do not nest and close what they open"]
    return [] if depth == 0 else ["an optional part [... is not closed"]


def render_title(template: str, values: dict) -> str:
    """``{name}`` is a value's words; ``[ ... ]`` is left out when a value in it is empty."""
    def fill(seg: str, optional: bool) -> str:
        empty = False

        def one(m):
            nonlocal empty
            w = words(values.get(m.group(1)))
            if not w:
                empty = True
            return w
        out = TITLE_PART.sub(one, seg)
        return "" if optional and empty else out
    out, i = [], 0
    for m in re.finditer(r"\[([^\]]*)\]", template):
        out.append(fill(template[i:m.start()], False))
        out.append(fill(m.group(1), True))
        i = m.end()
    out.append(fill(template[i:], False))
    return "".join(out).strip()


def permissive(tid: str, scheme: str, label: str | None = None) -> RecordType:
    """A type with no declared fields, for a pack that names a record type but ships no schema for it."""
    src = f'id = "{tid}"\nlabel = "{label or tid}"\nscheme = "{scheme}"\nstrict = false\n'
    return parse(src)


# --------------------------------------------------------------------------------------------------- paths
def get(rec, path: str):
    """The values at ``path`` (a list: ``*`` may match several)."""
    cur = [rec]
    for part in path.split("."):
        nxt = []
        for c in cur:
            if part == "*":
                if isinstance(c, list):
                    nxt += c
            elif isinstance(c, dict):
                if part in c:
                    nxt.append(c[part])
            elif isinstance(c, list) and part.isdigit():
                if int(part) < len(c):
                    nxt.append(c[int(part)])
        cur = nxt
    return cur


def first(rec, path: str | None):
    if not path:
        return None
    vals = get(rec, path)
    return vals[0] if vals else None


def rows_left_out(rec) -> list[str]:
    """The fields a record was handed out without some rows of (``visibility.redact``): each is about a record its reader may not open."""
    return ((rec or {}).get("meta") or {}).get("rows_left_out") or []


def holds(rec, f: dict) -> bool:
    """Whether a record has something in the field to show its reader: a value, or that rows of it were left out for them."""
    return any(v not in (None, "", [], {}) for v in get(rec, locate(rec, f["path"], f.get("with")))) or f["name"] in rows_left_out(rec)


def locate(rec, path: str, siblings: dict | None = None) -> str:
    """Where a field's value is in this record. A list position beside ``with`` siblings (``telecom.0.value`` with
    ``system = phone``) means the entry that has those siblings, wherever it sits: the phone is the phone even when
    an email came first. With no such entry, the stated position if nothing else claims it, else a new entry."""
    parts = path.split(".")
    pos = next((i for i in range(len(parts) - 1, -1, -1) if parts[i].isdigit()), None)  # the innermost list
    if not siblings or pos is None:
        return path
    lst = rec
    for p in parts[:pos]:
        if p.isdigit():
            lst = lst[int(p)] if isinstance(lst, list) and int(p) < len(lst) else None
        else:
            lst = lst.get(p) if isinstance(lst, dict) else None
    if not isinstance(lst, list):
        return path
    for i, entry in enumerate(lst):
        if isinstance(entry, dict) and all(entry.get(k) == v for k, v in siblings.items()):
            return ".".join([*parts[:pos], str(i), *parts[pos + 1:]])
    i = int(parts[pos])
    entry = lst[i] if i < len(lst) else None
    if i < len(lst) and not (isinstance(entry, dict) and any(k in entry for k in siblings)):
        return path
    return ".".join([*parts[:pos], str(len(lst)), *parts[pos + 1:]])


def put(rec: dict, path: str, value) -> dict:
    """A copy of ``rec`` with ``value`` at a dotted path of plain keys (for a lifecycle's initial state). Through a
    ``*`` (a table's column, ``lines.*.received``) it is put in each row there is: none is made."""
    head, star, rest = path.partition(".*.")
    if star:
        rows = first(rec, head)
        if not isinstance(rows, list):
            return dict(rec)
        return put(rec, head, [put(r, rest, value) if isinstance(r, dict) else r for r in rows])
    out = dict(rec)
    cur = out
    parts = path.split(".")
    for part in parts[:-1]:
        nxt = dict(cur.get(part) or {}) if isinstance(cur.get(part), dict) or cur.get(part) is None else None
        if nxt is None:
            raise ValueError(f"{path}: {part} is not an object")
        cur[part] = nxt
        cur = nxt
    cur[parts[-1]] = value
    return out


def set_in(value, parts: list[str], new, siblings: dict | None = None):
    """A copy of ``value`` with ``new`` at the path ``parts`` (keys and list positions), making the objects and
    lists on the way. ``siblings`` are set beside the new value where absent (a new phone gets ``system = phone``).
    A ``new`` of None removes the key."""
    import copy
    if not parts:
        return new
    head, rest = parts[0], parts[1:]
    if head.isdigit():
        out = copy.deepcopy(value) if isinstance(value, list) else []
        i = int(head)
        if new is None and i >= len(out):
            return out
        while len(out) <= i:
            out.append({} if rest and not rest[0].isdigit() else [] if rest else None)
        out[i] = set_in(out[i], rest, new, siblings)
        return out
    out = copy.deepcopy(value) if isinstance(value, dict) else {}
    if not rest:
        if new is None:
            out.pop(head, None)
        else:
            out[head] = new
            for k, v in (siblings or {}).items():
                out.setdefault(k, v)
        return out
    out[head] = set_in(out.get(head), rest, new, siblings)
    return out


REF_TEXT = re.compile(r"[A-Za-z][A-Za-z0-9_]*/[A-Za-z0-9_.-]+")


def ref_of(v) -> str | None:
    if isinstance(v, dict):
        v = v.get("reference")
    return v if isinstance(v, str) and "/" in v else None


def ref_text(v) -> str:
    """A record named either way, as its text: ``"Type/id"`` or a reference field's value (``{"reference": "Type/id"}``);
    "" when nothing is named. Nothing is checked: ``record_named`` is the reader that refuses what names no record."""
    if isinstance(v, dict):
        v = v.get("reference")
    return v.strip() if isinstance(v, str) else ("" if v is None else str(v).strip())


def record_named(v, who: str, what: str = "ref") -> str:
    """The record an action's parameter names, as ``"Type/id"``: written as text or taken from a reference field (``{{record.owned_by}}``
    holds ``{"reference": ...}``). One reader for every action parameter that names a record. Refused in words, led by
    ``who`` (the action) and ``what`` (the parameter): none named, or something that is not a record's name."""
    text = ref_text(v)
    if not text:
        raise ValueError(f"{who}: no record is named (\"{what}\" is empty)")
    if "/" not in text or text.startswith("/") or text.endswith("/"):
        raise ValueError(f"{who}: {text!r} does not name a record; name it as Type/id, or give a reference field's value")
    return text


# ----------------------------------------------------------------------------------------------- validation
FORMATS = ("web-address",)


def _web_address_problem(label: str, value: str) -> str | None:
    """Why ``value`` is not a plain https web address with a host (no user name, no spaces). An http address is allowed only
    for a test's own local server (``internet._TEST_REACHABLE``), as ``Hub.read_page`` allows it."""
    from urllib.parse import urlsplit
    from . import internet
    addr = value.strip()
    if not addr:
        return None
    try:
        parts = urlsplit(addr)
        host, port = parts.hostname, parts.port
    except ValueError:
        return f"The {label.lower()} is not a web address: write it as https://..."
    plain = bool(host) and not (parts.username or parts.password) and not any(c.isspace() for c in addr)
    if plain and (parts.scheme == "https" or parts.scheme == "http" and (host, port) in internet._TEST_REACHABLE):
        return None
    return f"The {label.lower()} must be an https web address (https://...): Nova reads only public pages, and only over https."


def _check_value(f: dict, v, members=None, is_a=None) -> str | None:
    t, label = f["type"], f["label"]
    if t in ("string", "text", "markdown", "member"):
        if not isinstance(v, str):
            return f"{label}: expected text, got {type(v).__name__}"
        limit = f.get("max_length") or {"text": 20000, "markdown": 200000}.get(t, 2000)
        if len(v) > limit:
            return f"{label} is longer than {limit} characters"
        if f.get("format") == "web-address" and (why := _web_address_problem(label, v)):
            return why
        if t == "member" and members is not None and v.removeprefix("member:") not in members:
            return f"{label}: there is no member {v!r}"
        if f.get("rank") and not ranks.valid(v):
            return (f"{label} is a place in a manual order, which dragging writes (digits and letters, not ending "
                    f"in 0), not {v[:30]!r}")
    elif t == "number":
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            return f"{label}: expected a number"
        if f.get("min") is not None and v < f["min"]:
            return f"{label} is below {f['min']}"
        if f.get("above") is not None and v <= f["above"]:
            return f"{label} must be more than {f['above']:g}"
        if f.get("max") is not None and v > f["max"]:
            return f"{label} is above {f['max']}"
    elif t == "decimal":
        if not isinstance(v, decimals.Decimal) and not isinstance(v, (dict, list)):  # ``exact`` left it: say why
            try:
                decimals.to_decimal(v, f["scale"])
            except ValueError as exc:
                return f"{label}: {exc}"
        if not isinstance(v, decimals.Decimal) or not v.is_finite() or v.as_tuple().exponent != -f["scale"]:
            return f"{label}: expected a number like {decimals.example(f['scale'])}"
        if len(v.as_tuple().digits) > decimals.DIGITS and not v.is_zero():
            return f"{label}: at most {decimals.DIGITS} digits"
        if f.get("min") is not None and v < f["min"]:
            return f"{label} is below {decimals.text(f['min'])}"
        if f.get("above") is not None and v <= f["above"]:
            return f"{label} must be more than {decimals.text(f['above'])}"
        if f.get("max") is not None and v > f["max"]:
            return f"{label} is above {decimals.text(f['max'])}"
    elif t == "table":
        return _check_table(f, v, members, is_a)
    elif t == "boolean":
        if not isinstance(v, bool):
            return f"{label}: expected true or false"
    elif t == "date":
        try:
            if not isinstance(v, str) or not re.fullmatch(r"\d{4}(-\d{2}(-\d{2})?)?", v):
                raise ValueError
            if len(v) == 10:
                date.fromisoformat(v)
        except ValueError:
            return f"{label}: {str(v)[:30]!r} is not a date (YYYY-MM-DD)"
    elif t == "datetime":
        try:
            if not isinstance(v, str):
                raise ValueError
            datetime.fromisoformat(v.replace("Z", "+00:00")) if "T" in v else date.fromisoformat(v)
        except ValueError:
            return f"{label}: {str(v)[:30]!r} is not a date and time"
    elif t == "choice":  # a provided list (choices_from) changes with the organization's settings: a value it no longer
        # gives (a kind of job since dropped) is kept, said as it is; a write adding a new one is held to the list
        # (provided_problems), and a form offers only the list's
        if not f.get("choices_from") and str(v) not in [str(c) for c in f["choices"]]:
            return f"{label}: {str(v)[:30]!r} is not one of {', '.join(map(str, f['choices']))}"
    elif t == "reference":
        ref = ref_of(v)
        if not ref:
            return f"{label}: expected a reference like {f['target'][0]}/<id>"
        t = ref.split("/")[0]
        if f["target"] and "*" not in f["target"] and t not in f["target"] and not (
                is_a and any(is_a(t, x) for x in f["target"])):
            return f"{label}: {ref} is not {a_an(' or '.join(f['target']))}"
    elif t == "attachment":
        if not isinstance(v, dict) or not (v.get("blob") or v.get("url") or v.get("data")):
            return f"{label}: an attachment is {{blob: <sha256>, name, contentType}} or {{url}}"
    elif t == "object":
        if not isinstance(v, dict):
            return f"{label}: expected an object"
    elif t == "list":
        if not isinstance(v, list):
            return f"{label}: expected a list"
    return None


def _check_table(f: dict, rows, members=None, is_a=None) -> str | None:
    """A table's rows: a list of rows, each holding only its columns, each column's value checked as a field's is."""
    label = f["label"]
    if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
        return f"{label}: expected rows (a list of {{column: value}})"
    if f.get("min_rows") and len(rows) < f["min_rows"]:
        return f"{label}: at least {f['min_rows']} row{'s' if f['min_rows'] != 1 else ''}"
    if len(rows) > (f.get("max_rows") or MAX_ROWS):
        return f"{label}: at most {f.get('max_rows') or MAX_ROWS} rows"
    names = {c["name"] for c in f["columns"]}
    for i, row in enumerate(rows, 1):
        extra = sorted(k for k in row if k not in names)
        if extra:
            return f"{label}, row {i}: {', '.join(extra)} {'is not a column' if len(extra) == 1 else 'are not columns'}"
        for c in f["columns"]:
            v = row.get(c["name"])
            if (v.strip() if isinstance(v, str) else v) in (None, ""):
                if c.get("required"):
                    return f"{label}, row {i}: {c['label']} is required"
                continue
            p = _check_value(c, v, members, is_a)
            if p:
                return f"{label}, row {i}: {p}"
    return None


def decimal_paths(rt: RecordType) -> list[dict]:
    """The decimal fields of a type, its tables' decimal columns among them (at their paths in the record)."""
    return [f for f in rt.fields + rt.cells() if f["type"] == "decimal"]


def exact(rt: RecordType | None, rec: dict) -> dict:
    """``rec`` with every decimal value exact and rounded half up to its field's places (12.345 at scale 2 is 12.35;
    "1,234.5" is 1234.50). A value that is not a number is left as it is, for ``validate`` to refuse. A record of a
    type with no decimals is returned as it is; else a copy."""
    fs = decimal_paths(rt) if rt else []
    if not fs or not isinstance(rec, dict):
        return rec
    import copy
    rec = copy.deepcopy(rec)

    def one(scale):
        def fix(v):
            if v is None or v == "" or isinstance(v, bool):
                return v
            try:
                return decimals.to_decimal(v, scale)
            except ValueError:
                return v
        return fix

    for f in fs:
        fix = one(f["scale"])
        _map_at(rec, f["path"].split("."), lambda v, fix=fix, many=f.get("list"):
                [fix(x) for x in v] if many and isinstance(v, list) else fix(v))
    return rec


def with_references_held(rt: RecordType | None, rec: dict) -> dict:
    """``rec`` with every reference held the one way a record keeps it: ``{"reference": "Type/id"}``, for a type that
    says ``object_references = true``. A form, an import, a workflow step and a person's API call may each give
    ``"Type/id"``; the record holds the same shape whichever did, so what reads it (a placeholder's ``.reference``, a
    pre-filled link, a comparison) need not know which. A type that does not say it holds a reference as it was
    given (a pack's code that reads the plain text keeps working). Fields, items of a list of references and table columns alike; a reference that already is an object
    (a pin's version and hash, a display) is kept as it is, and a value that is not a reference is left for
    ``validate`` to refuse. A record of a type with no references is returned as it is; else a copy."""
    fs = [f for f in (rt.fields + rt.cells() if rt and rt.object_references else []) if f["type"] == "reference"]
    if not fs or not isinstance(rec, dict):
        return rec
    import copy
    rec = copy.deepcopy(rec)

    def held(v):
        return {"reference": v.strip()} if isinstance(v, str) and ref_of(v.strip()) else v

    for f in fs:
        _map_at(rec, f["path"].split("."), lambda v: [held(x) for x in v] if isinstance(v, list) else held(v))
    return rec


def with_each_reference(rt: RecordType, rec: dict, named: dict[str, str]) -> dict:
    """``rec``, a copy, with each reference that is one of ``named`` (``Type/id``) replaced by what that says, in the shape it is held in."""
    import copy
    rec = copy.deepcopy(rec)

    def said(v):
        now = named.get(ref_of(v) or "")
        return v if now is None else {**v, "reference": now} if isinstance(v, dict) else now

    for f in rt.references:
        _map_at(rec, f["path"].split("."), lambda v: [said(x) for x in v] if isinstance(v, list) else said(v))
    return rec


def _map_at(obj, parts: list[str], fn) -> None:
    """Replace, in place, each value at a path (``*`` for every item of a list) with ``fn(value)``."""
    head, rest = parts[0], parts[1:]
    if head == "*":
        keys = range(len(obj)) if isinstance(obj, list) else []
    elif isinstance(obj, dict):
        keys = [head] if head in obj else []
    elif isinstance(obj, list) and head.isdigit():
        keys = [int(head)] if int(head) < len(obj) else []
    else:
        keys = []
    for k in keys:
        if rest:
            _map_at(obj[k], rest, fn)
        else:
            obj[k] = fn(obj[k])


def is_required(f: dict, rec: dict | None) -> bool:
    """Whether a field must be filled in on ``rec``: a required field is, except while its ``required_unless`` holds
    of the record (a booking asked for but not yet given a time has none)."""
    if not f.get("required"):
        return False
    unless = f.get("required_unless")
    return not (unless and rec is not None and expr.holds(unless, {"record": rec}))


def _field_problem(rt: RecordType, f: dict, rec: dict, partial_ok: bool, members, is_a) -> str | None:
    """The first problem with field ``f`` of ``rec``: missing when required, or a value its rules refuse."""
    vals = [v for v in get(rec, f["path"]) if (v.strip() if isinstance(v, str) else v) not in (None, "", [], {})]
    if not vals:
        return f"{rt.label}: {f['label']} is required" if is_required(f, rec) and not partial_ok else None
    for v in vals:
        for item in (v if (f.get("list") and isinstance(v, list)) else [v]):
            p = _check_value(f, item, members, is_a)
            if p:
                return f"{rt.label}: {p}"
    return None


def field_problems(rt: RecordType, rec: dict, names, *, members=None, is_a=None) -> list[str]:
    """What the rules of the fields ``names`` (a value's type, bounds, choices, target) refuse of their values in
    ``rec``; one left empty is not checked here (what must be filled is the write's own check)."""
    return [p for f in rt.fields if f["name"] in set(names)
            for p in [_field_problem(rt, f, rec, True, members, is_a)] if p]


def _without_held_cells(rt: RecordType, rec: dict, before: dict) -> dict:
    """``rec`` without what a table's rows hold under a column the type no longer has, where a row held just that before: as a field that has
    gone, it is kept and refuses no save. What is new or changed there stays, and is refused."""
    for f in rt.fields:
        rows = first(rec, f["path"]) if f["type"] == "table" else None
        if not isinstance(rows, list):
            continue
        here = {c["name"] for c in f["columns"]}
        held = [(k, v) for r in first(before, f["path"]) or () if isinstance(r, dict) for k, v in r.items() if k not in here]
        if held:
            rec = put(rec, f["path"], [{k: v for k, v in r.items() if k in here or (k, v) not in held} if isinstance(r, dict) else r
                                       for r in rows])
    return rec


def validate(rt: RecordType, rec: dict, *, partial_ok: bool = False, members=None, is_a=None,
             before: dict | None = None) -> list[str]:
    """Every problem with ``rec`` as a record of type ``rt``. ``is_a(type, target)``: whether a type stands for a
    reference's target (a ``Subject`` target takes a Client when Client extends Subject). ``before``: the record as it
    was held; under ``strict`` a top-level key no field declares that it already held, unchanged, still saves (a type
    that dropped a field keeps what its records held; a new or changed one is refused)."""
    problems = []
    if rt.strict:
        extra = sorted(k for k in rec if k not in rt.top_keys() and not (before and k in before and before[k] == rec[k]))
        if extra:
            problems.append(f"{rt.label}: {', '.join(extra)} {'is not a field' if len(extra) == 1 else 'are not fields'}"
                            f" of this record type")
    if before:
        rec = _without_held_cells(rt, rec, before)
    for f in rt.fields:
        p = _field_problem(rt, f, rec, partial_ok, members, is_a)
        if p:
            problems.append(p)
    if rt.lifecycle:
        st = first(rec, rt.lifecycle["path"])
        if st is not None and st not in rt.lifecycle["states"]:
            problems.append(f"{rt.label}: {st!r} is not one of its states ({', '.join(rt.lifecycle['states'])})")
    return problems


LINK_REL = re.compile(r"[a-z][a-z0-9_-]*")


def fold_links_table(doc: dict, problems: list[str]) -> dict:
    """``[links]`` (``links.blocks = ["Story", "Bug"]``, or ``links.blocks = { to = [...], many = false, back = "..." }``)
    is the short way to write ``[[link]]``: each rel becomes an entry of ``link``, so everything after reads one form.
    Returns the document with ``links`` folded in (the one given is not changed)."""
    if "links" not in doc:
        return doc
    table, doc = doc["links"], {k: v for k, v in doc.items() if k != "links"}
    if not isinstance(table, dict):
        problems.append("links: an object of rel: [the record types it may point at] ({\"<rel>\": [\"<Type>\"]})")
        return doc
    mine = list(doc["link"]) if isinstance(doc.get("link"), list) else []
    have = {x.get("rel") for x in mine if isinstance(x, dict)}
    for rel, v in table.items():
        if rel in have:
            problems.append(f"links.{rel}: the link {rel!r} is written twice (in [links] and as [[link]])")
        elif isinstance(v, dict):
            mine.append({"rel": rel, **v})
        elif isinstance(v, (str, list)):
            mine.append({"rel": rel, "to": v})
        else:
            problems.append(f"links.{rel}: the record types it may point at (a list), or a table with its `to`")
    return {**doc, "link": mine}


def link_rels(doc: dict) -> set[str]:
    """The rels a (raw) type document writes, in either form."""
    out = {str(x.get("rel")) for x in doc.get("link") or [] if isinstance(x, dict) and x.get("rel")} \
        if isinstance(doc.get("link"), list) else set()
    return out | ({str(k) for k in doc["links"]} if isinstance(doc.get("links"), dict) else set())


def _check_links(raw, rt: RecordType) -> tuple[list[dict], list[str]]:
    """``[[link]]``: the links a person may make from a record of this type to another record, by hand (a referral
    letter to its referral, a finding to the complaint that raised it): a rel, a label, the types it may point at, and
    whether more than one may be made. Its rel is never one of its reference fields' (those are made by the field)."""
    problems, out = [], []
    if not isinstance(raw, list) or not all(isinstance(x, dict) for x in raw):
        return [], ["link: a list of tables ([[link]])"]
    field_rels = {f["rel"] for f in rt.references}
    for i, x in enumerate(raw):
        rel = str(x.get("rel") or "")
        where = f"link {rel or i + 1!r}"
        problems += _unknown(where, x, "link")
        to = x.get("to")
        to = [to] if isinstance(to, str) else to
        if not LINK_REL.fullmatch(rel):
            problems.append(f"{where}: rel is lowercase letters, digits, dashes and underscores, starting with a letter")
        elif rel in field_rels:
            problems.append(f"{where}: the field that points with rel {rel!r} makes that link; name this one apart")
        elif rel == "mentions" or any(y["rel"] == rel for y in out):
            problems.append(f"{where}: rel {rel!r} is already a link of this type")
        if not to or not isinstance(to, list) or not all(isinstance(t, str) and t for t in to):
            problems.append(f"{where}: to is the record type (or list of them) it may point at")
            to = []
        for k in ("label", "help", "back"):
            if k in x and not isinstance(x[k], str):
                problems.append(f"{where}: {k} is text")
        for k in ("many", "same_owner"):
            if k in x and not isinstance(x[k], bool):
                problems.append(f"{where}: {k} is true or false")
        refuse = x.get("refuse_states", [])
        if not isinstance(refuse, list) or not all(isinstance(s, str) and s for s in refuse):
            problems.append(f"{where}: refuse_states is the list of states a record it points at may not be in")
            refuse = []
        out.append({"rel": rel, "label": str(x.get("label") or state_words(rel).capitalize()), "to": list(to),
                    "many": bool(x.get("many", True)), "help": str(x.get("help") or ""), "back": str(x.get("back") or ""),
                    "same_owner": x.get("same_owner") is True, "refuse_states": list(refuse), "field": None})
    return out, problems


def links(rt: RecordType, rec: dict) -> list[tuple[str, str]]:
    """(rel, Type/id) for every reference the record holds."""
    out = []
    for f in rt.references:
        for v in get(rec, f["path"]):
            for item in (v if isinstance(v, list) else [v]):
                ref = ref_of(item)
                if ref:
                    out.append((f["rel"], ref))
    return out


FORM_SIMPLE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(\.\*)?")  # a field a form can edit: a top-level key, or a list of them
# or one plain value inside a structure, by keys and list positions (name.0.given.0, telecom.0.value)
FORM_NESTED = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(\.([0-9]+|[A-Za-z_][A-Za-z0-9_]*))+")
SCALAR = ("string", "text", "markdown", "date", "datetime", "choice", "number", "decimal", "boolean")


def row_words(rt: RecordType, cell: dict, holder: dict, target: str) -> list[str]:
    """What else the rows of a graph column's table say beside the record it points at (``target``), in ``holder``
    (one of ``rt``'s records): "Quantity 2", "Designators R1, R2". Used where a graph is drawn or traced."""
    table = rt.field(cell["table"])
    if table is None:
        return []
    def word(v) -> str:
        if isinstance(v, decimals.Decimal):
            return decimals.words(v)
        if isinstance(v, float) and v.is_integer():
            return str(int(v))
        return ref_of(v) or str(v)
    out = []
    for item in first(holder, table["path"]) or []:
        if isinstance(item, dict) and ref_of(item.get(cell["name"])) == target:
            out += [f"{c['label']} {word(item[c['name']])}" for c in table["columns"]
                    if c["name"] != cell["name"] and c.get("show", True) is not False
                    and item.get(c["name"]) not in (None, "", [], {})]
    return out


def written_by(rt: RecordType, f: dict) -> str:
    """Who writes a field: ``workflow`` (it says so, or it lies inside a field that does, as a list's items do: only a
    workflow step changes it), ``move`` (``by = "move"``: only a lifecycle move that asks for it, or a workflow) or
    ``anyone``."""
    if f.get("by") == "workflow" or any(g.get("by") == "workflow" and f["path"].startswith(g["path"] + ".")
                                        for g in rt.fields):
        return "workflow"
    return f.get("by") or "anyone"


def reopened_by(rt: RecordType, st) -> dict[str, list[str]]:
    """How a record locked in state ``st`` comes to be edited again, as the labels of the moves out of it: ``hand``,
    those a person makes to a state that is edited (neither locked nor final: Revise); ``workflow``, those to such a
    state only a workflow makes (a change holding an approved document in draft for its revision); ``on``,
    the rest, which move it on and never reopen it (Make obsolete, Release for use); ``cancelled``, the states its
    work being cancelled part way leaves it in (``abandoned``), when that reopens it. A workflow's entry (where a run
    started again puts it) is no way out, and a decision that moves it on is not named as reopening it where, refused,
    it sends it back (an approval a check refuses). Its page and a refused edit say what really changes it from these."""
    lc = rt.lifecycle or {}
    shut = set(lc.get("locked") or []) | set(lc.get("final") or [])
    out: dict[str, list[str]] = {"hand": [], "workflow": [], "on": [], "cancelled": []}
    for t in lc.get("transition", []):
        if st not in t["from"] or t.get("entry") or t["to"] == st:
            continue
        kind = "on" if t["to"] in shut else "cancelled" if t.get("abandon") else \
            "workflow" if t["by"] == "workflow" else "hand"
        label = rt.state_label(t["to"]) if kind == "cancelled" else t["label"]
        if label not in out[kind]:
            out[kind].append(label)
    out["workflow"] = [w for w in out["workflow"] if w not in out["on"]]
    return out


def reopened_words(rt: RecordType, st) -> str:
    """What changes a record locked in ``st``, in a sentence its page and a refused edit both say: the move a person
    makes back (``Revise to change it.``); else that only the work on it sends it back; else that it only moves on (``reopened_by``)."""
    ways = reopened_by(rt, st)
    cancel = f"once its work is cancelled (back to {' or '.join(ways['cancelled'])})" if ways["cancelled"] else ""
    if ways["hand"]:
        named = " or ".join(ways["hand"])
        return f"Select {named} first." if "change" in named.casefold() else f"{named} to change it."   # (a move called Change it)
    if ways["workflow"]:
        # not the move's name: it is the workflow's, and no one is offered it here, so a page that named it would
        # tell a person of something they cannot do
        return ("It is edited again only if the work on it sends it back" + (f", or {cancel}." if cancel else "."))
    if cancel:
        return f"It changes only {cancel}."
    if ways["on"]:
        return f"It is not reopened: it only moves on ({' or '.join(ways['on'])})."
    return "It is kept as it is."


def filled_in_by_hand(rt: RecordType, f: dict) -> bool:
    """Whether a field left empty is one a person has not filled in yet: not a workflow's (nor a move's stamp), not
    a move's decision (``by = "move"``), not what a move asks for as it is made (why it was cancelled) and not a file
    its workflow makes (``attach = false``). Those are empty until that step or move comes, so a record's page does not
    name them among what is not filled in."""
    return (written_by(rt, f) == "anyone" and f.get("attach", True) is not False
            and not any(f["name"] in t.get("asks", []) for t in (rt.lifecycle or {}).get("transition", [])))


def made_only_by_workflow(rt: RecordType) -> str | None:
    """Why nobody makes a record of the type by hand (a page, the API, a tool), in its check's words, or None. A
    ``[[check]]`` that reads only fields a person never gives (a workflow's or a move's: its stamps and its number
    too) and does not hold of a record without them refuses every record a person could make, so only a workflow or
    another automation makes one, and nothing offers a person New for it. Any other check may hold of what a person
    gives: it is left to the write itself (``Hub._check_record``). A type that names its ``made_by`` workflow is one too."""
    if rt.made_by:
        return rt.made_by["says"]
    def nobodys(p: str) -> bool:  # a path a record made by hand has nothing at
        head = p.split(".")[1] if p.startswith("record.") and p.count(".") else None
        fs = [f for f in rt.fields if head and (f["name"] == head or f["path"].split(".", 1)[0] == head)]
        return bool(fs) and all(written_by(rt, f) != "anyone" for f in fs)
    for c in [*rt.checks, *(rt.making() if rt.making else ())]:
        try:
            read = expr.paths(c["must"]) + (expr.paths(c["when"]) if c.get("when") else [])
            if read and all(nobodys(p) for p in read) and not check_holds(c, check_context(rt, {}, "")):
                return c["message"]
        except (expr.ExprError, KeyError):
            continue
    return None


def decided_by_move(rt: RecordType) -> dict[str, list[str]]:
    """The type's ``by = "move"`` fields, each with the labels of the moves that ask for it: they are given in those
    moves (and by a workflow), never at create or in a plain edit, so what a signed move decided stays as it signed."""
    moves = (rt.lifecycle or {}).get("transition", [])
    return {f["name"]: [t["label"] for t in moves if f["name"] in t["asks"]]
            for f in rt.fields if f.get("by") == "move"}


def form_fields(rt: RecordType, moves: bool = False) -> list[dict]:
    """The fields a person edits in a form: plain values at a path a form can write, not the lifecycle's state, not
    a workflow's (``written_by``), not files, not a list whose items are a field of their own. ``moves``: also those a
    lifecycle move decides (``by = "move"``), for that move's own screen and for reading; the create and edit forms
    leave them out."""
    return [f for f in rt.fields if (FORM_SIMPLE.fullmatch(f["path"]) or (FORM_NESTED.fullmatch(f["path"])
                                                                         and f["type"] in (*SCALAR, "reference")))
            and f.get("show", True) is not False and written_by(rt, f) in (("anyone", "move") if moves else ("anyone",))
            and f["type"] != "attachment" and not (rt.lifecycle and f["path"] == rt.lifecycle["path"])
            and not (f["type"] == "list" and any(g["path"] == f["path"] + ".*" for g in rt.fields))]


# What a value changed where a list shows it may be: one control on one line (a long text, a small box). Formatted text,
# lists, tables, structures and files are changed on the record's own page.
IN_PLACE = ("string", "text", "number", "decimal", "boolean", "date", "datetime", "choice", "member", "reference")


def in_place_fields(rt: RecordType, screen=None) -> list[dict]:
    """The fields a person may change in a list (a view's ``edit``): those its edit form offers (``form_fields``, and only
    those on ``screen``, its records' edit screen, where they have one: ``CatalogMixin.screen_for``) that hold one plain value.
    Never the state (a move changes it), code (its own editor does), nor where a record is kept (its owner, its parent, what it is
    part of) or its place in a manual order."""
    shown = set(screen.fields) if screen is not None else None
    kept = {(rt.owner or {}).get("path"), (rt.part_of or {}).get("path"), rt.parent,
            (rt.field(rt.parent) or {}).get("path") if rt.parent else None}
    return [f for f in form_fields(rt) if f["type"] in IN_PLACE and not f.get("list") and "*" not in f["path"]
            and not f.get("rank") and not f.get("advanced") and not f.get("language") and f["path"] not in kept
            and "*" not in (f.get("target") or ()) and (shown is None or f["name"] in shown)]


def in_place(rt: RecordType, path: str, screen=None) -> dict | None:
    """The field a list's column shows (named by its name or its path), when it is one of ``in_place_fields``."""
    f = rt.field(path) or next((g for g in rt.fields if g["path"] == path), None)
    return next((g for g in in_place_fields(rt, screen) if g is f), None)


def shows_state(rt: RecordType, path: str) -> bool:
    """Whether a list's column (named by its field's name or path) is the state of the type's records: a move changes it."""
    return bool(rt.lifecycle) and path in (rt.lifecycle["path"], rt.lifecycle.get("field"))


def typed_title(rt: RecordType) -> dict | None:
    """The field typed when a record is added where a list shows its like: the one line of text its title is wholly made of
    (``title = "{name}"``, its own or its base type's), where a person fills it in on the create form. None: the title is made of
    several values, or of one that is picked or worked out, so a new record needs its form."""
    base = bases().get(rt.base or "")
    own, theirs = (re.fullmatch(r"\{(\w+)\}", (t or "").strip()) for t in (rt.title, base.title if base is not None else ""))
    f = rt.field(own.group(1)) if own else rt.base_field(theirs.group(1)) if theirs and not rt.title else None
    return next((g for g in form_fields(rt) if g is f and f["type"] == "string" and not f.get("list") and "*" not in f["path"]), None)


def list_columns(rt: RecordType) -> list[dict]:
    """The fields a list of a type's records shows beside its title and status: for a part, its owner first; else the
    one subject it is about (a visit's client: whose it is), else the record a type is keyed from (its keys'
    code); then a few short values. The field a title is wholly made of (``title = "{name}"``) is not repeated: the
    title column shows it. A list's export has the same columns."""
    whole = re.fullmatch(r"\{(\w+)\}", (rt.title or "").strip())
    heads = [f for f in form_fields(rt, moves=True)
             if f["type"] in ("string", "choice", "date", "member", "number", "decimal")
             and not (whole and f["name"] == whole.group(1))][:3]
    if rt.is_a(MEMBER_BASE) and not rt.abstract:   # an agent or a service: who answers for it, and what is said of it alone, before the rest
        own = [f for f in rt.fields if f["by"] == "account" and f["path"] not in ("name", "email", "kind", "status")]
        heads = [*sorted(own, key=lambda f: f["path"] != "sponsor"), *heads][:3]
    owner = rt.field(rt.part_of["field"]) if rt.part_of else None
    if owner is None:
        owner = next((f for f in rt.fields if f["type"] == "reference" and f.get("rel") == "subject"
                      and not f.get("list") and "*" not in f["path"] and f.get("show", True) is not False), None)
    if owner is None and rt.key_from:
        owner = rt.field(rt.key_from["field"])
    if owner:
        heads = [owner] + [f for f in heads if f is not owner][:2]
    return heads


def rank_field(rt: RecordType | None) -> dict | None:
    """The field that keeps the type's manual order (``rank = true``), or None."""
    return next((f for f in rt.fields if f.get("rank")), None) if rt is not None else None


def listed_paths(rt: RecordType | None) -> list[str]:
    """Where a record is listed: its place in its type's manual order (``rank``) and the section it is in (``section``). A write of
    nothing else makes no version (``Hub.update_record``), and no signature covers them (``Hub._own_digest``)."""
    return [f["path"] for f in rt.fields if f.get("rank") or f.get("section")] if rt is not None else []


def place_paths(rt: RecordType) -> set[str]:
    """Where a record is, and nothing of what it says: where it is kept (its owner, its parent) and where it is listed."""
    up = rt.field(rt.parent) if rt.parent else None
    return {p for p in ((rt.owner or {}).get("path"), up and up["path"], *listed_paths(rt)) if p}


def shows(rt: RecordType | None, f: dict, rec: dict) -> bool:
    """Whether a record shows the field: ``show = false`` never; a condition over the record (``show =
    "record.status != 'withdrawn'"``: a due date nobody owes once the work is withdrawn) while it holds; else always.
    The condition reads the record as stored and by its type's field names. Only how it reads: the value is kept."""
    s = f.get("show", True)
    if isinstance(s, str):
        try:
            return expr.holds(s, {"record": {**(_named_values(rt, rec) if rt else {}), **rec}})
        except expr.ExprError:
            return True
    return s is not False


def record_date(rt: RecordType | None, rec: dict) -> str:
    """The record's date (its type's ``date``), or when it last changed where it has none, or its date field is not
    shown on it (``shows``)."""
    v = first(rec, rt.date) if rt else None
    df = next((f for f in rt.fields if f["path"] == rt.date), None) if rt and rt.date and v is not None else None
    if df is not None and not shows(rt, df, rec):
        v = None
    if isinstance(v, dict):  # a period
        v = v.get("start") or v.get("end")
    return str(v or (rec.get("meta") or {}).get("lastUpdated", ""))


def is_active(rt: RecordType | None, rec: dict) -> bool:
    if not rt or not rt.active:
        return True
    try:
        return expr.holds(rt.active, {"record": rec})
    except expr.ExprError:
        return True


# ------------------------------------------------------------------------------------------- module additions
# What a module adds to a type (or view, or workflow) another part of the organization owns is marked ``"added_by":
# "<module>"`` on each table it added (``nova/definitions.py``, which does the work; these are the names the pages use).
# The organization's own text is what has no mark; an organization's change never adds, alters or removes what is marked,
# and the module's tables are put back after its text on save.
def module_additions(source: str) -> list[tuple[str, str]]:
    """``[(module id, the text it added)]``, in the order they stand (a text of the table it added, as JSON)."""
    try:
        return [(m, remarks.dumps(frag)) for m, frag in definitions.additions(source)]
    except remarks.TextError:
        return []


def own_text(source: str) -> str:
    """A definition's text (JSON, its remarks kept) without what modules added to it: what the organization owns and edits.
    A text that does not read is given back as it is."""
    try:
        return remarks.dumps(definitions.own_data(source))
    except remarks.TextError:
        return source or ""


def added_names(doc: dict) -> dict[str, set]:
    """What a type's data (or a module's addition to it) names: its fields, signatures, columns, widgets and links."""
    pick = lambda key, k: {str(x.get(k)) for x in doc.get(key, []) if isinstance(x, dict) and x.get(k)}  # noqa: E731
    return {"field": pick("field", "name"), "signature": pick("signature", "meaning"),
            "column": pick("column", "field"), "widget": pick("widget", "id"), "link": link_rels(doc)}


keep_module_additions = definitions.keep_module_additions
