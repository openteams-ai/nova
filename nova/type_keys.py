"""Where each key of a record type goes (#783): a record type is its fields.

What a record is made of ``stays`` on the type. What happens to it is the workflow's; who may do what, and how it
looks, are said by the space it is in. This table holds every key of ``schema.KEYS``, by the table of a type that may
hold it. The type's form reads it to say where what it does not ask is said from now on, and ``tests/test_type_keys.py``
holds it; a key is still read where it always was until its part is built.

    stays      the record type
    workflow   the workflow applied to the record (#768)
    space      a specification of the space (#782, #577)
    screen     a screen (#766)
    goes       nothing takes its place
    decide     not settled: ``DECIDE`` says why
"""

from . import remarks

# ``dropped_notes`` stays: it names fields the type no longer has, so that old signatures still verify, and must not depend on
# which workflow is in force.
#
# A type's ``scheme`` stays, as decided: it names the class the type's records go by. Who may do what with a class is a
# permission specification's to say (#782). A field's own ``scheme`` is not part of that: it is still listed under space.

PLACES = ("stays", "workflow", "space", "screen", "goes", "decide")

WHERE = {   # a table of ``schema.KEYS`` -> a place -> the keys that go there
    "": {
        "stays": "id label plural summary key field extends base abstract title short_title slug version strict "
                 "object_references parent owner link links number one_file dropped_notes scheme",
        "workflow": "lifecycle check signature agent_drafts made_by instead_of change_kind_by package keep "
                    "active",
        "space": "access members space",
        "screen": "screen screens layout order flag flag_tones navigator hidden totals alert adds adds_when",
        "goes": "part_of unique pattern_field due assignee date workflow",
        "decide": "subject contact followers also offered_in",
    },
    "field": {
        "stays": "name path type label required help target rel choices choices_from labels max_length format min max above "
                 "with scale unit min_rows max_rows from_file identifier agents people key_code made_from rank same "
                 "default back row_key accept language match unique pattern assignee due date",
        "workflow": "by note attach",
        "space": "scheme roles change_by self_change",
        "screen": "list show advanced tones fact graph empty",
        "decide": "required_unless column pin section live office search row_link",
    },
    "lifecycle": {"workflow": "field states initial starts transition locked final terminal gone abandoned in_use "
                              "labels tones progress uncounted edit_by comment_by obsolete drop_revision"},
    "transition": {"workflow": "from to by label screen comment asks requires sign opens confirm check stamp today "
                               "writes only_by main drop"},
    "check": {"workflow": "when must message code"},
    "signature": {"workflow": "meaning roles power states moves_to readers not_by drop"},
    "keep": {"workflow": "text title by"},
    "package": {"workflow": "contents editable locked frozen let_go own_workflows signed sign_before",
                "decide": "pattern"},
    "members": {"space": "field override restricted roles"},
    "access": {"space": "scope"},
    "screen": {"screen": "id on tab fields label"},
    "tab": {"screen": "label fields"},
    "totals": {"screen": "label measure"},
    "navigator": {"screen": "tops hide"},
    "link": {"stays": "rel label to many help back same_owner", "workflow": "refuse_states"},
    "number": {"stays": "field pattern date scope", "workflow": "when"},
    "key": {"stays": "from"},
}

DECIDE = {   # (table, key) -> why it is not settled
    ("", "subject"): "marks what work is about: a kind of record, or a choice of the space",
    ("", "contact"): "names the field a message goes to: a fact about that field, or the sending step's to say",
    ("", "followers"): "who is told of a record: the workflow's (what happens) or the space's (who)",
    ("", "offered_in"): "a condition on the space, and a record specification lists types only, which no module can add to",
    ("", "also"): "how a module adds keys to another's type; what it may add mostly leaves the type",
    ("field", "required_unless"): "part of required, but its condition may read the state, as a gate does",
    ("field", "column"): "#783 puts it on screens, but it is the columns of a table field: what a record is made of",
    ("field", "pin"): "#783 puts it on screens, but it keeps a referred record's version, which a signature covers",
    ("field", "section"): "#783 puts it on screens, but it is a reference that says where the record is kept",
    ("field", "live"): "several people write the text at once: the field's kind, or how a screen edits it",
    ("field", "office"): "the file is edited in the office suite: the field's kind, a screen's widget or the workflow's",
    ("field", "search"): "keeps the field's words out of every search: about what it holds, or who may find it",
    ("field", "row_link"): "says the row only links to a record, which changes who is shown the row",
    ("package", "pattern"): "leaves what the folder holds out of lists and views: the workflow's hold, or a view's",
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
    """Each key of one table of a record type -> where it goes."""
    return {k: place for place, keys in WHERE[table].items() for k in keys.split()}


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
