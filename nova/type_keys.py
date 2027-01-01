"""Where each key of a record type stands (#783): a record type is its fields.

What a record is made of is on the type. What happens to it is the workflow's; who may do what, and how it looks, are said
by the space it is in. This table holds every key of ``schema.KEYS``, by the table of a type that may hold it, each with why
it stands where it does. The type's form reads it to say where what it does not ask is said from now on, and
``tests/test_type_keys.py`` holds it. A type that still says a key which is now said elsewhere is read as before.

    stays      the record type: its name, its fields, and what each field is
    workflow   the workflow applied to the record (#768)
    space      a specification of the space (#782, #577)
    screen     a screen (#766)
    waits      the record type for now: the reason says what would have to exist first
    goes       nothing takes its place, or a mark on a field does (``GOES``)
"""

from . import remarks

PLACES = ("stays", "workflow", "space", "screen", "waits", "goes")

WHERE = {   # a table of ``schema.KEYS`` -> a place -> why -> the keys that stand there
    "": {
        "stays": {
            "what the type is called, its key and what it is for": "id label plural summary key title short_title slug",
            "what its fields are": "field strict object_references base one_file",
            "what it builds on, and how a module adds to another's type": "extends abstract also",
            "where its records are kept, and what they are part of": "parent owner hidden space",
            "what its fields name and how the record is numbered": "link links number",
            "a fact about one field, which no version of a workflow may change": "contact followers version",
            "what work is about, and the class its records go by: who may do what with a class is said elsewhere": "subject scheme",
            "names fields the type no longer has, so that old signatures still verify": "dropped_notes",
        },
        "workflow": {
            "states, moves and what is locked in them": "lifecycle",
            "a check is a gate on a move": "check",
            "a state names who signs; a type keeps what holds old signatures and its readers' own": "signature",
            "the workflow says it for the records it walks": "agent_drafts change_kind_by",
            "the workflow says which records only it makes, and which other it stands in for": "made_by instead_of",
        },
        "screen": {"a screen says which fields are asked and shown, and in which order": "screen screens"},
        "waits": {
            "needs a place that orders kinds of record organization-wide": "order",
            "needs a page property of a screen: this text is the page": "layout",
            "needs a side column of a screen specification": "navigator",
            "needs a view to say which column marks a row out, and in which tones": "flag flag_tones",
            "needs a screen to add up what is under a record": "totals",
            "needs a screen to say what stands as a banner": "alert",
            "needs a screen specification to say what a record is offered first": "adds adds_when",
            "needs a record specification to hold a condition on the space": "offered_in",
            "needs a line of a permission specification that names the people of a record": "members access",
            "needs the workflow to say what a folder holds and when it is locked or let go": "package",
            "needs a step of a workflow that keeps an agent's answer": "keep",
            "needs a workflow to say which records count as current, states or none": "active",
        },
        "goes": {
            "owner says it (GOES)": "part_of",
            "a mark on the field says it (GOES)": "unique pattern_field due assignee date",
            "the workflow says it is the usual one of the type (GOES)": "workflow",
        },
    },
    "field": {
        "stays": {
            "what the field is called and what it says of itself": "name label help",
            "what it holds, and the limits on that": "path type required target rel choices choices_from labels max_length format min "
                "max above with scale unit min_rows max_rows column from_file accept language required_unless",
            "what a value means: matched, unique, numbered, ranked or made": "identifier match unique same default made_from key_code "
                "rank row_key back",
            "a mark that says what the field is to the record": "pattern assignee due date",
            "who can be chosen or named in it": "agents people roles",
            "who writes it (no version of a workflow may open it), and what a signature covers": "by note attach pin",
            "the kind of text or file it is, and how that is edited": "live office",
            "where the record is kept, and what of it a search or a row shows": "section search row_link",
        },
        "space": {"a line of a permission specification limits who reads and changes the field": "scheme"},
        "screen": {"a screen says which fields are asked and shown; a view, its columns": "list show advanced"},
        "waits": {
            "needs a permission line that names the people of the record, not only groups": "change_by self_change",
            "needs a screen to say how a value looks": "tones fact graph empty",
        },
    },
    "lifecycle": {"workflow": {"the workflow says the states and what each is": "field states initial starts transition locked final "
                               "terminal gone abandoned in_use labels tones progress uncounted edit_by comment_by obsolete drop_revision"}},
    "transition": {"workflow": {"a move is an edge of the workflow": "from to by label screen comment asks requires sign opens confirm "
                                "check stamp today writes only_by main drop"}},
    "check": {"workflow": {"a check is a gate on a move": "when must message code"}},
    "signature": {
        "workflow": {"a state names its signatures and who gives them": "meaning roles power moves_to not_by"},
        "stays": {"what holds old signatures, and the readers' own, which no workflow may change": "states readers drop"},
    },
    "keep": {"waits": {"needs a step of a workflow that keeps an agent's answer": "text title by"}},
    "package": {
        "workflow": {"a state's signature says that it covers what a folder holds": "signed"},
        "waits": {"needs the workflow to say what a folder holds and when it is locked or let go":
                  "contents editable locked frozen let_go own_workflows sign_before pattern"},
    },
    "members": {"waits": {"needs a line of a permission specification that names the people of a record":
                          "field override restricted roles"}},
    "access": {"waits": {"needs a line of a permission specification that names the people of a record": "scope"}},
    "screen": {"screen": {"a screen is a definition of its own": "id on tab fields label"}},
    "tab": {"screen": {"a screen is a definition of its own": "label fields"}},
    "totals": {"waits": {"needs a screen to add up what is under a record": "label measure"}},
    "navigator": {"waits": {"needs a side column of a screen specification": "tops hide"}},
    "link": {
        "stays": {"what a record of it may be linked to": "rel label to many help back same_owner"},
        "waits": {"needs a check of a workflow that refuses a link by the other record's state": "refuse_states"},
    },
    "number": {
        "stays": {"how the record is numbered": "field pattern date scope"},
        "waits": {"needs a workflow to say which move numbers a record": "when"},
    },
    "key": {"stays": {"where a record's key comes from": "from"}},
}

# The keys of a type that go: what uses each, counted on 2026-12-30. No shipped module, base type or overlay says any
# of them but ``unique``; the keys of their tables go with them.
GOES = {
    "part_of": "read into owner with hidden, over the type's own field, whose records hold it: no shipped type says it and Nova "
               "writes it only where such a field is already there; tests: the workshop, sailing school and neutral test "
               "organizations; docs: overlays, README",
    "pattern_field": "a yes/no field says \"pattern\": true in its place. shipped types say the mark; tests and older types say "
                     "the key",
    "assignee": "a member field says \"assignee\": true in its place. shipped types say the mark; tests and older types say the key",
    "due": "a date field says \"due\": true in its place. shipped types say the mark; tests and older types say the key",
    "date": "a date field says \"date\": true in its place. shipped types say the mark; tests and older types say the key, which "
            "also names a date inside an object or a list",
    "workflow": "the workflow says it is the usual one of its type (\"usual\"), and which records start a run (start.when). "
                "shipped types name none; tests, and organizations' own types, say the key",
    "unique": "a field says \"unique\": true in its place; keys of several fields together have nothing yet. code: schema, the "
              "type form; shipped types and tests say it",
}


def places(table: str) -> dict:
    """Each key of one table of a record type -> where it stands."""
    return {k: place for place, why in WHERE[table].items() for keys in why.values() for k in keys.split()}


def why(table: str, key: str) -> str:
    """Why ``key`` of ``table`` stands where it does, in one line."""
    return next(said for at in WHERE[table].values() for said, keys in at.items() if key in keys.split())


GONE: tuple[str, ...] = ("reverses", "consent", "period", "closing", "covers", "booking")   # entries a record type had and has no more. One that says one is refused, never read
                             # as if it didn't: an entry may limit what is done with its records


def gone_in(doc: dict) -> list[str]:
    """The entries of ``GONE`` a type's document says, itself or in what a module adds to it (``also``)."""
    also = doc.get("also")
    tables = [doc, *(t for t in also.values() if isinstance(t, dict))] if isinstance(also, dict) else [doc]
    return [k for k in GONE if any(k in t for t in tables)]


def gone_said(key: str) -> str:
    return f'{key}: a record type has none any more; take "{key}" out of it'


def gone_in_force(rows) -> str | None:
    """Why this Nova does not open an organization with these rows of ``type_versions``, or None. Of each type the
    version that is read: the one in force, else the newest it had."""
    read: dict = {}
    for row in rows:
        if row.get("status") not in ("active", "retired"):
            continue
        rank = (row["status"] == "active", row.get("version") or 0)
        if row["type_id"] not in read or rank > read[row["type_id"]][0]:
            read[row["type_id"]] = (rank, row.get("source") or "")
    said = []
    for tid, (_, source) in sorted(read.items()):
        try:
            doc = remarks.loads(source)
        except remarks.TextError:
            continue
        said += [f'the type {tid} says "{k}"' for k in gone_in(doc)]
    if not said:
        return None
    return (f"This Nova reads no such entry on a record type any more, and {', '.join(said)}: with the Nova that ran "
            f"before, take what is named out of the type, then upgrade")
