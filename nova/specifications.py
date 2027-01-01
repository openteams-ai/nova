"""Specifications: what a space is set up by, as records that spaces share (#577). Jira's schemes, as records.

A specification says one thing about how a space works, for as many spaces as point at it: which types of record it holds (a
``RecordSpecification``), which workflow each type follows in it (a ``WorkflowSpecification``), which shared screens each type is shown
on and what the left panel lists (a ``ScreenSpecification``), who may do what with each type (a ``PermissionSpecification``,
``nova/permission_lines.py``). Each kind is a type of its own and a row of :data:`KINDS`. A space points at the three that are written for a
record specification (``nova/written_for.py``; #785), and the record specification is the one its permission specification names. A workflow
or screen specification it names none of means the usual: every type on its usual workflow, on its usual screens, the usual left panel.
A kind that is added is a row there and a field on the space's type: nothing else here names one.

* **An organization is in one of three states** while it has not been upgraded. :func:`unjoined`: a type of spaces names a record specification
  beside a workflow and a screen specification (``nova/specification_join.py`` reads those two into the first). :func:`joined`: record
  specifications say workflows, screens and the left panel (``nova/specification_split.py`` writes them out again). :func:`split`: as
  above, and as every organization that begins now. :func:`holding` says which record says it for a space, and :func:`said_for` what
  that record says, in each of the three.

* **Which one a space uses** is answered in one place: :func:`followed`, for a space, for a record kept anywhere in one
  (:func:`space_of`), and for a record in no space, which follows the kind's default (:func:`default`). What that one says now is
  :func:`says`: the version that was approved, or None, and then whoever asks refuses rather than guesses.

* **They are kept in Setup** (``nova/setup_space.py``), as every other definition is, so nothing the organization automates writes one. One
  from before there was that space says so from its next change on: what was approved stays as it was signed.
* **It counts once it is approved** (``nova/approved.py``): written by anyone, put into force by a policy owner who did not write it,
  and a change is a new version beside the one in force. Changing one changes every space that uses it, from its approval on.
* **A space names one specification**, its permission specification, which is written for a record specification (:func:`followed`).
  It is a required reference field of the space's own type (:func:`fields_of`): the core finds such a field by what it points at, never
  by its name. Only one in force is chosen, and one a space uses is not retired or deleted.
* **Standard** (:data:`STANDARD`) is Nova's own first one of each kind. It says that a space works as the organization works without
  any: every type a space may hold, each on its usual workflow and screens. A space made before there were specifications of the kind is given it
  (:func:`keep`), so nothing changes for it, and the form for a new space starts with it. It says so by rule and lists no types, so a
  module that is installed later is in it already.

The types are Nova's own, made once a type of spaces points at one (:func:`keep`).
"""
from __future__ import annotations

import contextlib
import threading
from collections.abc import Callable
from contextvars import ContextVar
from dataclasses import dataclass

from . import approved, permission_lines, plain, remarks, schema, setup_space, space_panel, written_for
from . import screens as screensmod

SCHEME = "specifications"
OPEN = approved.opened(SCHEME)
APPROVED = "I approve this specification for the spaces that use it"
STANDARD = "standard"   # the id of Nova's own first one of each kind
EVERY, LISTED = "every", "listed"
MAX_ROWS = 200
RECORDS, WORKFLOWS, SCREENS = "RecordSpecification", "WorkflowSpecification", "ScreenSpecification"
PERMISSIONS = permission_lines.TYPE
SPACE = "SpaceSpecification"
FORM_DRAFT = "space_specification_draft:"   # the setting that keeps what a person typed in a space specification's form (#791)
# the field in which a space specification names each of the four (#791); the first and the last two are what spaces themselves called them
NAMES = {RECORDS: "record_specification", PERMISSIONS: "permission_specification", WORKFLOWS: "workflow_specification",
         SCREENS: "screen_specification"}
NEEDED = (RECORDS, PERMISSIONS)   # a space specification always names these; a workflow or screen specification left out means the usual
NONE = "-none"   # the id that no record has: what is followed where nothing can be, so that it gives nobody anything
REPLACED = (WORKFLOWS, SCREENS)   # the two that, where an organization is :func:`joined`, a record specification says in their place
REPLACED_WHY = "a record specification says this here until the organization is upgraded"
OWN_FIELDS = ("workflows", "moves", "screens", "panel")   # what a record specification says where it says the two
SAID_ELSEWHERE = ("A record specification says only which types a space holds. Workflows are said by a workflow specification written for "
                  "it, screens and the left panel by a screen specification written for it")


@dataclass(frozen=True)
class Kind:
    """A kind of specification. ``keys``: what its records are keyed by, the first no other type here has. ``fields``: what one says,
    beside its name and what it is for. ``problems``: what is wrong with one as it would be written, in words. ``standard``: what
    Nova's own first one says, worked out when it is made (``standard(hub)``)."""
    type: str
    keys: tuple[str, ...]
    label: str
    summary: str
    fields: tuple
    problems: Callable
    standard: Callable
    order: int
    usual: str = ""   # what one says whose first field lists nothing, in words
    icon: str = "sliders"   # its entry in Settings (``ICONS`` in nova/web/assets.py), no other entry's
    scheme: str = SCHEME
    kept: bool = False   # every organization has it, and Nova keeps its Standard; the others are a policy owner's (``nova/permission_lines.py``)
    told: bool = False   # what is wrong with one depends on what its writer may open: ``problems`` takes them too, while it is being written
    asked: bool = True   # whoever edits a space may give it another; else its choice is settled when it is made, and no edit changes it
    powers: bool = False   # it decides who may do what, so only a policy owner writes one, in person, and it is told by name as ``kept``

    def source(self, key: str | None = None, in_setup: bool = True, flow=None, without: tuple = ()) -> str:
        """The text of the type, in the one layout every definition is written in. ``in_setup``: its records are kept in the space Setup
        (``nova/setup_space.py``), unless the organization has none; ``flow``: the workflow they go by there."""
        return remarks.dumps({
            "remark": ["What spaces are set up by (``nova/specifications.py``). A space follows the version that was approved, which Nova reads",
                       "from the signature on the track, whatever this text says."],
            "id": self.type, "label": self.label, "plural": f"{self.label}s", "extends": "Record", "scheme": self.scheme, "title": "{name}",
            **(setup_space.KEPT if in_setup else {}),
            "key": key or self.keys[0], "summary": self.summary, "order": self.order,
            "field": [
                *([setup_space.KEPT_FIELD] if in_setup else []),
                {"name": approved.STATUS, "type": "string", "label": "Status"},
                {"name": "name", "type": "string", "label": "Name", "required": True, "max_length": 100},
                {"name": "about", "type": "text", "label": "What it is for", "max_length": 1000},
                *(f for f in self.fields if f["name"] not in without)],
            "lifecycle": approved.lifecycle(APPROVED, flow=flow),
            "signature": approved.signature(APPROVED, flow),
        })


# ------------------------------------------------------------------------------------------------ what each kind says
def _rows(rec: dict, name: str) -> list[dict]:
    return [r for r in rec.get(name) or [] if isinstance(r, dict) and r.get("type")]


def _twice(hub, rows: list[dict]) -> list[str]:
    ids = [r["type"] for r in rows]
    return [f"{label(hub, t)} is listed twice" for t in dict.fromkeys(ids) if ids.count(t) > 1]


EVERY_RECORD = "Every record"   # the line of a screen specification for ``schema.ROOT``, which is no type that is read


def label(hub, tid: str) -> str:
    if tid == schema.ROOT:
        return EVERY_RECORD
    rt = hub.record_type(tid)
    return rt.label if rt is not None else tid


def _records_standard(hub) -> dict:
    """What Nova's own first record specification says."""
    out = {"about": "Every type of record a space may hold.", "offers": EVERY}
    return {**out, "panel": [dict(r) for r in space_panel.STANDARD]} if joined(hub) else out


def _for_types(hub, kind: str, rec: dict, fields: tuple, rows_problems) -> list[str]:
    """What is wrong with a workflow or screen specification beside what its rows say (``rows_problems``): the record specification it is
    written for, and a row for a type that one doesn't list and no version of it named before."""
    if not split(hub):
        return rows_problems
    out = written_for.problems(hub, kind, rec) or written_for.settled_problems(hub, kind, rec)
    out += rows_problems
    records = written_for.linked(rec)
    if not out and records and written_for.linkable(hub, kind):
        ref = f"{kind}/{rec.get('id')}"
        stored = hub.records.read(*ref.split("/", 1)) if rec.get("id") else None
        had = {r["type"] for x in (stored, says(hub, ref) if stored else None) if x for f in fields for r in _rows(x, f)}
        named_ = [r["type"] for f in fields for r in _rows(rec, f)]
        out += [f"{label(hub, t)}: the record specification doesn't list this type"
                for t in written_for.newly_unlisted(hub, records, named_, had)]
    return out


def _records_problems(hub, rec: dict, writer: dict | None = None) -> list[str]:
    """Each type is one a space may hold, and each workflow, screen and line of the left panel is one that can be followed there."""
    out = _types_problems(hub, rec)
    if not joined(hub):
        return out + ([SAID_ELSEWHERE] if any(rec.get(n) for n in OWN_FIELDS) else [])
    return out + _not_offered(hub, rec) + _workflows_problems(hub, rec) + _screens_problems(hub, rec, writer)


def offers_of(hub, rec: dict) -> set[str]:
    """The types a record specification that says ``rec`` offers."""
    listed = {r["type"] for r in _rows(rec, "types")}
    return listed if rec.get("offers") == LISTED else listed | set(hub.kept_in_spaces())


def _not_offered(hub, rec: dict) -> list[str]:
    """A workflow or a screen is named for a type the specification offers. A line for another stays as it is where the version in force has
    it for a type it does not offer either: the upgrade brought it, and records of that type that are there are shown by it."""
    was = says(hub, f"{RECORDS}/{rec['id']}") if rec.get("id") else None
    offered, before, kept = offers_of(hub, rec), offers_of(hub, was) if was else set(), set(hub.kept_in_spaces())
    out = []
    for field, what, keys in (("workflows", "a workflow", ("type", "workflow")), ("screens", "a screen", ("type", "action", "screen"))):
        held = {tuple(r.get(k) for k in keys) for r in _rows(was or {}, field)}
        out += [f"{label(hub, r['type'])}: it is given {what} here, but the specification does not offer it: add it to the types, "
                f"or take that line out" for r in _rows(rec, field)
                if r["type"] in kept and r["type"] not in offered and (r["type"] in before or tuple(r.get(k) for k in keys) not in held)]
    return list(dict.fromkeys(out))


def _types_problems(hub, rec: dict) -> list[str]:
    """Each type is one a space may hold, and each can be kept somewhere: right in a space, or in a record of a type that is offered."""
    rows = _rows(rec, "types")
    out, kept = _twice(hub, rows), set(hub.kept_in_spaces())
    out += [f"{label(hub, r['type'])} is not a type of record a space may hold" for r in rows if r["type"] not in kept]
    if rec.get("offers") != LISTED or out:
        return out
    if not rows:
        return ["say which types a space offers: list one at least"]
    spaces, listed = hub.space_types(), [r["type"] for r in rows]
    placed = {t for t in listed if _held_by(hub, t, spaces)}
    while more := {t for t in listed if t not in placed and _held_by(hub, t, placed)}:
        placed |= more
    for t in listed:
        if t not in placed:
            homes = [x for x in hub.concrete(hub.record_type(t).owner["target"]) if x in kept and x != t]
            out.append(f"{label(hub, t)} is kept in {schema.a_an(schema.mid_sentence(' or '.join(label(hub, x) for x in homes)))}, "
                       f"which it does not list: list that too, or leave {label(hub, t)} out")
    return out


def _held_by(hub, tid: str, holders) -> bool:
    return any(hub.is_a(h, x) for h in holders for x in hub.record_type(tid).owner["target"])


def _workflows_problems(hub, rec: dict) -> list[str]:
    """Each row gives a type a space may hold a workflow in force that is about that type and fits it, as the type's own does."""
    rows = _rows(rec, "workflows")
    out, kept = _twice(hub, rows), set(hub.kept_in_spaces())
    for r in rows:
        t, wid = r["type"], r.get("workflow")
        # (Standard holds where no space does: a workflow about every type may be named there for any type)
        if t not in kept and not (rec.get("id") == STANDARD and hub.record_type(t) is not None and plain.every_type(hub, wid)):
            out.append(f"{label(hub, t)} is not a type of record a space may hold")
        elif schema.scope_of(hub.record_type(t)):
            out.append(f"{label(hub, t)} takes its workflow from the record that owns it, so a specification does not say one for it")
        else:
            out += [f"{label(hub, t)}: {p}" for p in hub.other_workflow_problems(t, wid)]
    return out


def screened(hub):
    """Asks of a type whether a screen specification of spaces may have a line for it: one a space may hold, or that only a workflow makes,
    which is held in spaces too though no space is set up with it; and every record. Standard also holds where no space does, and may have
    one for any."""
    kept = set(hub.kept_in_spaces())
    return lambda t: t == schema.ROOT or t in kept or bool(getattr(hub.record_type(t), "made_by", None))


def _screens_problems(hub, rec: dict, writer: dict | None = None) -> list[str]:
    """Each row gives a type a space may hold a shared screen in force that the type can show for that action, or under a name the type
    has one by, and then whatever asks for that name there gets what it needs (``CatalogMixin.given_screen_problems``). And what the left
    panel lists in a space can be drawn (``nova/space_panel.py``)."""
    from . import screen_widgets   # (which reads views, and those what a specification says)
    rows = _rows(rec, "screens")
    pairs, may = [(r["type"], r.get("action")) for r in rows], screened(hub)
    out = [f"{label(hub, t)} is listed twice for {ACTIONS.get(op, op)}" for t, op in dict.fromkeys(pairs) if pairs.count((t, op)) > 1]
    for r in rows:
        t, sc = r["type"], hub.screen(r["screen"]) if r.get("screen") else None
        if not may(t) and not (rec.get("id") == STANDARD and hub.record_type(t) is not None):
            out.append(f"{label(hub, t)} is not a type of record a space may hold")
        elif sc is None:
            out.append(f"{label(hub, t)}: there is no screen {r.get('screen')!r} in force")
        elif t == schema.ROOT:
            if r.get("action") != schema.BESIDE or not screen_widgets.any_record(sc):
                out.append(f"{label(hub, t)}: only beside its page, and only a screen made to stand beside any record, not {sc.title}")
        elif (name := r.get("action")) not in (*schema.OPS, schema.BESIDE) and name not in (names := hub.screen_names(hub.record_type(t))):
            named = [n for n in names if n not in schema.OPS]
            out.append(f"{label(hub, t)} has no screen named {name!r}" + (f", only {_and(named)}" if named else ""))
        else:
            out += screensmod.misfits(hub.record_type(t), name, sc)
            if name == "view" and sc.shows is None and not hub.can_be_page(sc):   # (one that says it is filled in: ``misfits``)
                out.append(f"{label(hub, t)}: the screen {sc.title} is not one that is shown, so it cannot be a record's page: "
                           f"set it to Shown")
    return (out or hub.given_screen_problems(rows)) + space_panel.problems(hub, rec, writer)


ACTIONS = {"create": "a new one", "edit": "a change", "view": "its page", schema.BESIDE: "beside its page"}   # what a screen is shown for
WORKFLOW_FIELDS = (
    {"name": "workflows", "type": "table", "label": "Workflows", "max_rows": MAX_ROWS,
     "help": "a type that is not listed follows its usual workflow",
     "column": [{"name": "type", "type": "choice", "label": "Type", "choices_from": "kept-types", "required": True, "row_key": True},
                {"name": "workflow", "type": "choice", "label": "Workflow", "choices_from": "kept-workflows", "required": True}]},
    # what becomes of the records that are there, said by whoever changes a line (``nova/state_moves.py``)
    {"name": "moves", "type": "table", "label": "Records that are there", "max_rows": MAX_ROWS,
     "column": [{"name": "type", "type": "choice", "label": "Type", "choices_from": "kept-types", "required": True},
                {"name": "from", "type": "string", "label": "From", "required": True, "max_length": 200},
                {"name": "to", "type": "string", "label": "To", "max_length": 100}]},
)
SCREEN_FIELDS = (
    {"name": "screens", "type": "table", "label": "Screens", "max_rows": MAX_ROWS,
     "help": "what is not listed is shown on the type's usual screen",
     "column": [{"name": "type", "type": "choice", "label": "Type", "choices_from": "screen-types", "required": True, "row_key": True},
                {"name": "action", "type": "choice", "label": "For", "required": True, "choices_from": "kept-screen-names"},
                {"name": "screen", "type": "choice", "label": "Screen", "choices_from": "kept-screens", "required": True}]},
    space_panel.FIELD,
)
def _space_standard(hub) -> dict:
    """What Nova's own first space specification says: the four first ones."""
    return {"about": "A space that holds every type, on its usual workflows and screens.",
            **{name: {"reference": f"{k}/{STANDARD}"} for k, name in NAMES.items()}}


def space_problems(hub, rec: dict, writer: dict | None = None) -> list[str]:
    """What is wrong with a space specification: each of the four it names is in force, and the permission, workflow and screen
    specification are written for its record specification. ``writer``: who is told the names they may open."""
    if rec.get("id") == STANDARD and any(schema.ref_of(rec.get(name)) != f"{k}/{STANDARD}" for k, name in NAMES.items()):
        return ["Standard names the four Standards: write another space specification to name others"]
    records, out = written_for.linked(rec), []
    for k, name in NAMES.items():
        ref, what = schema.ref_of(rec.get(name)), KINDS[k].label
        if not ref:
            if k in NEEDED:
                out.append(f"say which {schema.mid_sentence(what)} it names")
            continue
        if ref.partition("/")[0] != k:
            out.append(f"{what}: that is not one")
        elif to_come(hub, ref):
            continue
        elif (said := says(hub, ref) or (written_for.said(hub, ref) if written_for.takes(hub, ref, rec) else None)) is None:
            out.append(f"{what}: it is not in force: name one that was approved")
        elif k != RECORDS and records and (written_for.linked(said) or written_for.STANDARD_RECORDS) != records:
            out.append(f"{what}: {called(hub, ref, writer)} is written for another record specification than the one named here")
    return out


def _standard_of(hub, about: str) -> dict:
    """What Nova's own first workflow or screen specification says: nothing for any type, written for the record specification Standard."""
    return {"about": about, **({written_for.LINK: {"reference": written_for.STANDARD_RECORDS}} if split(hub) else {})}


def _named_field(kind: str, help_: str, required: bool = False) -> dict:
    return {"name": NAMES[kind], "type": "reference", "target": [kind], "label": f"{kind.removesuffix('Specification')} specification",
            "help": help_, **({"required": True} if required else {})}


KINDS: dict[str, Kind] = {k.type: k for k in (
    Kind(SPACE, ("SPEC", "SPCE", "SPCX"), "Space specification",
         "How a space is set up: which types it holds, their workflows and screens, and who may do what with them.", (
        _named_field(RECORDS, "which types of record a space holds", True),
        _named_field(PERMISSIONS, "who may do what with each type", True),
        _named_field(WORKFLOWS, "which workflow each type follows; none: every type on its usual workflow"),
        _named_field(SCREENS, "which screens each type is shown on, and the left panel; none: the usual ones"),
        {**WORKFLOW_FIELDS[1], "show": False},   # no form has it: it is said on the page (``state_move_pages``)
    ), space_problems, _space_standard, 919, icon="linked", asked=False, told=True, powers=True),
    Kind(RECORDS, ("RSPEC", "RSPC", "RSPX"), "Record specification",
         "Which types of record a space holds.", (
        {"name": "offers", "type": "choice", "label": "Offers", "required": True, "choices": [EVERY, LISTED], "default": LISTED,
         "labels": {EVERY: "Every type a space may hold", LISTED: "Only the types listed"}},
        {"name": "types", "type": "table", "label": "Types", "max_rows": MAX_ROWS,
         "help": "in the order they are offered; where it offers every type, those listed come first",
         "column": [{"name": "type", "type": "choice", "label": "Type", "choices_from": "kept-types", "required": True, "row_key": True}]},
        *WORKFLOW_FIELDS,
        *SCREEN_FIELDS,
    ), _records_problems, lambda hub: _records_standard(hub), 920, icon="offered", told=True),
    Kind(WORKFLOWS, ("WSPEC", "WSPC", "WSPX"), "Workflow specification", "Which workflow each type of record follows in a space.", (
        written_for.FIELD,
        *WORKFLOW_FIELDS,
    ), lambda hub, rec: _for_types(hub, WORKFLOWS, rec, ("workflows",), _workflows_problems(hub, rec)),
         lambda hub: _standard_of(hub, "Every type of record on its usual workflow."), 921, "Every type on its usual workflow",
         "followed"),
    Kind(SCREENS, ("SSPEC", "SSPC", "SSPX"), "Screen specification",
         "Which screens each type of record is shown on in a space, and what the left panel lists inside it.", (
        written_for.FIELD,
        *SCREEN_FIELDS,
    ), lambda hub, rec, writer=None: _for_types(hub, SCREENS, rec, ("screens",), _screens_problems(hub, rec, writer)),
         lambda hub: {**_standard_of(hub, "Every type of record on its usual screens."), "panel": [dict(r) for r in space_panel.STANDARD]}, 922,
         "Every type on its usual screens", "shown", told=True),
    Kind(PERMISSIONS, ("PSPEC", "PSPC", "PSPX"), "Permission specification", "Who may do what with each type of record.",
         permission_lines.FIELDS, permission_lines.problems, lambda hub: {"about": permission_lines.MADE, "lines": permission_lines.standard(hub)},
         923, "No type: nobody may do anything", "permitted", permission_lines.SCHEME, kept=True, asked=False),
)}


# ------------------------------------------------------------------------------------------------ what finds one
def without_unread(hub, member: dict, rec: dict) -> dict:
    """``rec`` as a search looks in it for ``member``: a specification without its lines about a type they may not read, which is to them
    no type. Its page says them all the same (``nova/definition_records.py``: what a definition says is no secret). Any other record as
    it is."""
    if rec.get("resourceType") not in KINDS:
        return rec
    known: dict[str, bool] = {}

    def knows(t) -> bool:
        if t not in known:
            known[t] = t == schema.ROOT or hub.record_type_for_reading(t) is None or hub.may_read(member, t)
        return known[t]

    def lines(rows) -> list:
        out = []
        for row in rows:
            if not isinstance(row, dict):
                out.append(row)
            elif "types" in row:   # a permission line, about each of several
                if of := [t for t in row["types"] or [] if knows(t)]:
                    fields = {t: v for t, v in (row.get("fields") or {}).items() if knows(t)}
                    out.append({**{k: v for k, v in row.items() if k != "fields"}, "types": of, **({"fields": fields} if fields else {})})
            elif not row.get("type") or knows(row["type"]):
                out.append(row)
        return out
    return {k: lines(v) if isinstance(v, list) else v for k, v in rec.items()}


# ------------------------------------------------------------------------------------------------ a space and its specifications
def fields_of(rt) -> dict[str, dict]:
    """The fields in which a record of ``rt`` names its specifications, by kind: none for a type whose records are no spaces."""
    if rt is None or not rt.space:
        return {}
    return {k: f for f in rt.references for k in KINDS if f["target"] == [k]}


def set_up_by(fields: dict) -> bool:
    """Whether a type of spaces with these fields (:func:`fields_of`) says who may do what in its spaces: by a space specification, or,
    from before there was one, by naming a permission specification."""
    return SPACE in fields or PERMISSIONS in fields


def closed(kind: str) -> str:
    """What is followed where nothing can be: a reference no record has, so that nothing is in force by it. "" for a kind that may be
    left out, which means the usual."""
    return "" if kind in (*REPLACED, SPACE) else f"{kind}/{NONE}"


def through(hub, rt, space: dict, kind: str) -> str:
    """The specification of a kind for a space of ``rt``, a type whose spaces name a space specification: the one that the version of it
    in force names. One that is missing, retired or not covered by its signature says nothing, and then nothing is followed (:func:`closed`)."""
    if (assumed := getattr(ASSUMED, "of", None)) is not None and (then := assumed.get(f"{space['resourceType']}/{space.get('id')}")):
        return then.get(kind, "")
    ref = named(rt, space, SPACE)
    if kind == SPACE:
        return ref or closed(kind)
    said = says(hub, ref) if ref and ref.partition("/")[0] == SPACE else None
    got = schema.ref_of((said or {}).get(NAMES[kind]))
    return got if got and got.partition("/")[0] == kind else closed(kind)


# What a space that names no space specification is taken to follow while an upgrade works out who may do what there
# (``specification_link.name_unnamed``): by the space, then by kind. Of this thread alone: no request sees it.
ASSUMED = threading.local()


def linking_types(hub) -> list[str]:
    """The types of space, those there were too, whose spaces name a space specification."""
    return sorted(t for t in permission_lines.space_types(hub) if SPACE in fields_of(hub.record_type_for_reading(t)))


def linked_spaces(hub) -> list[tuple[str, object, dict]]:
    """Every space that is set up by a space specification, the deleted ones too: its reference, its type and what it says. One read of
    the records, however many there are; in a request that only reads, once for all of it (never one that writes, where a space made or
    changed meanwhile has to count)."""
    if hub.db.only_reads():
        return hub._row_once(("linked spaces",), lambda: _linked_spaces(hub))
    return _linked_spaces(hub)


def _linked_spaces(hub) -> list[tuple[str, object, dict]]:
    types = linking_types(hub)
    rows = hub.db.records.find({"type": {"$in": types}}, fields=["_id", "data"]) if types else []
    of = {t: hub.record_type_for_reading(t) for t in types}
    return [(r["_id"], of[t], r["data"]) for r in rows if (t := r["_id"].partition("/")[0]) in of]


def permissions_of(hub, ref: str) -> dict[str, str]:
    """The permission specification of each space that names the space specification ``ref``, by the space."""
    return {s: through(hub, rt, data, PERMISSIONS) for s, rt, data in linked_spaces(hub) if named(rt, data, SPACE) == ref}


def named(rt, rec: dict | None, kind: str) -> str | None:
    """The specification of a kind that the space ``rec`` names, or None."""
    f = fields_of(rt).get(kind)
    return schema.ref_of(schema.first(rec, f["path"])) if f else None


def settled(hub, rt, f: dict, rec: dict | None) -> str:
    """Why no edit of the space ``rec`` changes what its field ``f`` says, or "": who may do what there is chosen when it is made, and
    changing it is for a policy owner, with the approval of another (``Kind.asked``)."""
    kind = KINDS.get(f["target"][0]) if rt.space and f["type"] == "reference" and len(f["target"]) == 1 else None
    if kind is None or not rec:
        return ""
    if kind.type in REPLACED and split(hub):   # one that names none is on the usual, and naming one changes that
        return f"{f['label']}: what a space is set up by is not changed by editing the space"
    if kind.asked or not schema.ref_of(schema.first(rec, f["path"])):
        return ""
    return f"{f['label']}: who may do what in a space is not changed by editing the space"


def choice(hub, member: dict, ref: str) -> str:
    """A specification of a kind that the member may not open, as a form that offers it, or a space that follows it, says it: one they may
    choose by its name."""
    limited = KINDS[ref.partition("/")[0]].powers and hub.kept_from(member, ref)   # a space specification kept to some people
    return (says(hub, ref) or {}).get("name") if offered(hub, ref) and not limited else schema.sentence(called(hub, ref, member))


def offered(hub, ref: str) -> bool:
    """Whether a specification is told by its name to whoever makes a space, also where they may not open it: one that says who may do what,
    and was approved."""
    kind = KINDS.get(ref.partition("/")[0])
    return kind is not None and (kind.kept or kind.powers) and says(hub, ref) is not None


def in_force_of(hub, kind: str) -> list[str]:
    """The specifications of a kind that a space may follow, by name: those in force."""
    refs = [f"{kind}/{r['id']}" for r in hub.records.search(kind, limit=None, aside=True)] if hub.record_type(kind) else []
    return sorted((r for r in refs if says(hub, r)), key=lambda r: (r != default(hub, kind), str(says(hub, r).get("name")).casefold(), r))


def space_of(hub, rec: dict | None) -> dict | None:
    """The space ``rec`` is kept in, at any depth: the record itself where it is one, or None. ``rec`` may be a record that is not made
    yet: what it says it is owned by."""
    if rec is None:
        return None
    spaces = hub.space_types()
    if rec.get("resourceType") in spaces:
        return rec
    return next((owner for ref, owner in hub.owners_up(rec) if owner is not None and ref.partition("/")[0] in spaces), None)


def default(hub, kind: str) -> str:
    """The specification of a kind that a record in no space follows, and a space that names none: Nova's own first one, but where the
    organization chose another to say who may do what (``permission_lines.usual``)."""
    return permission_lines.usual(hub) if kind == PERMISSIONS else f"{kind}/{STANDARD}"


# the workflows never in force that are proposed with a specification that names one (``nova/workflow_naming.py``), each its text, for the
# length of the one write of that specification: its checks read them as they will be once both are approved
_PROPOSED: ContextVar[dict] = ContextVar("nova_workflows_proposed_with_a_specification", default={})


@contextlib.contextmanager
def proposing(flows: dict[str, str]):
    token = _PROPOSED.set(flows)
    try:
        yield
    finally:
        _PROPOSED.reset(token)


def proposed() -> dict[str, str]:
    return _PROPOSED.get()


def followed(hub, kind: str, rec: dict | None) -> str:
    """The specification of a kind that holds for ``rec``, a space or a record of any type, by reference. A space names a space
    specification, and what that one names in force is followed (:func:`through`; #791), also by what is kept in the space. From before
    there was one, the one the space it is kept in names, else the kind's default. A space that names a permission specification and no record specification follows the one that
    the permission specification is written for (#785). "" for a space that names no workflow or screen specification: it is on the
    usual. The one place that says which; :func:`says` gives what it says now."""
    space = space_of(hub, rec)
    if space is not None and SPACE in fields_of(hub.record_type(space["resourceType"])):
        return through(hub, hub.record_type(space["resourceType"]), space, kind)
    if kind == RECORDS and space is not None and through_permissions(fields_of(hub.record_type(space["resourceType"]))):
        return permission_lines.records_named(hub).get(followed(hub, PERMISSIONS, space)) or default(hub, kind)
    if space is not None:
        if ref := named(hub.record_type(space["resourceType"]), space, kind):
            return ref
        if kind in REPLACED and split(hub):
            return ""
    return permission_lines.usual_for(hub, rec["resourceType"]) if rec and kind == PERMISSIONS else default(hub, kind)


def through_permissions(fields: dict) -> bool:
    """Whether a type of spaces with these fields (:func:`fields_of`) says its record specification by its permission specification."""
    return PERMISSIONS in fields and RECORDS not in fields


def picks_one(hub) -> bool:
    """Whether a space here names one specification, the permission specification: no type of spaces names a record specification beside it.
    Not so in an organization that is not upgraded (``nova/specification_pick.py``), which reads the space's own field as before. A type
    with no field for a permission specification names its record specification, and keeps it."""
    return not any({RECORDS, PERMISSIONS} <= set(fields_of(hub.record_type(t))) for t in hub.space_types())


OLD_FIELD = "record_specification"   # the field in which a space named one


def picked(hub, rt, data: dict, space: dict | None = None) -> dict:
    """What a write of a space says in place of naming a record specification, for code from before a space named one specification (an
    older module, an action, a chat). ``space``: the one that is changed; None: a new one. A new space is given the one permission
    specification in force that is written for that record specification."""
    from .hub import Invalid
    fields = fields_of(rt)
    if SPACE in fields:
        return _picked_one(hub, rt, data, fields[SPACE], space)
    if OLD_FIELD not in data or rt.field(OLD_FIELD) is not None or not through_permissions(fields):
        return data
    data = dict(data)
    records = schema.ref_of(data.pop(OLD_FIELD))
    f = fields[PERMISSIONS]
    named_ = schema.ref_of(schema.first(data, f["path"]))
    said = f"{rt.label}: a space names a permission specification, and the record specification is the one that is written for. "
    if not records:
        return data
    if space is not None:
        if followed(hub, RECORDS, space) != records:
            raise Invalid(said + "This space follows another one: a policy owner proposes another permission specification for it")
    elif named_:
        if (permission_lines.linked(says(hub, named_)) or default(hub, RECORDS)) != records:
            raise Invalid(said + "The one named here is written for another: name one that is written for it, or leave the record "
                          "specification out")
    else:
        fits = permission_lines.written_against(hub, records)
        if len(fits) != 1:
            how = "none in force is" if not fits else "several in force are"
            raise Invalid(said + f"Name the permission specification: {how} written for that record specification")
        data = schema.put(data, f["path"], {"reference": fits[0]})
    return data


def old_names(rt, data: dict) -> dict[str, str]:
    """The fields of ``data`` in which a space named its specifications one by one, by kind: those ``rt`` no longer has."""
    return {k: name for k, name in NAMES.items() if name in data and rt.field(name) is None}


def _picked_one(hub, rt, data: dict, f: dict, space: dict | None) -> dict:
    """:func:`picked` where a space names a space specification: what is named one by one is taken where exactly one in force names all
    of it, else refused in words."""
    from .hub import Invalid
    old = old_names(rt, data)
    if not old:
        return data
    data = dict(data)
    asked = {k: ref for k, name in old.items() if (ref := schema.ref_of(data.pop(name)))}
    if not asked:
        return data
    said = f"{rt.label}: a space names a space specification, which names its record, workflow, screen and permission specification. "
    if space is not None:
        if any(followed(hub, k, space) != ref for k, ref in asked.items()):
            raise Invalid(said + "This space follows another: a policy owner proposes another space specification for it")
        return data
    fits_ = [s for s in in_force_of(hub, SPACE) if all(schema.ref_of(says(hub, s).get(NAMES[k])) == ref for k, ref in asked.items())]
    named_ = schema.ref_of(schema.first(data, f["path"]))
    if named_:
        if named_ not in fits_:
            raise Invalid(said + "The one named here does not name all that is named beside it: name one that does, and that alone")
        return data
    if len(fits_) != 1:
        how = "None in force names" if not fits_ else "Several in force name"
        raise Invalid(said + f"{how} all that is named here: name the space specification")
    return schema.put(data, f["path"], {"reference": fits_[0]})


def linked(hub) -> bool:
    """Whether no type of spaces here names a permission specification of its own: each names a space specification, or neither."""
    return not any(PERMISSIONS in (fields := fields_of(hub.record_type(t))) and SPACE not in fields for t in hub.space_types())


def unjoined(hub) -> bool:
    """Whether a type of spaces here names a record specification beside a workflow or a screen specification: the organization is from
    before record specifications said those two (``nova/specification_join.py``)."""
    return any(RECORDS in (fields := fields_of(hub.record_type(t))) and any(k in fields for k in REPLACED) for t in hub.space_types())


def split(hub) -> bool:
    """Whether workflows, screens and the left panel are said by specifications of their own here, each written for a record specification:
    the type of the record specifications has no field for them."""
    if unjoined(hub):
        return False
    rt = hub.record_type(RECORDS)
    return rt is None or not any(rt.field(n) for n in OWN_FIELDS)


def joined(hub) -> bool:
    """Whether record specifications say workflows, screens and the left panel here (``nova/specification_split.py`` writes them out)."""
    return not unjoined(hub) and not split(hub)


def replaced(hub) -> frozenset[str]:
    """The kinds of specification that are kept for their history alone: nobody lists them as something to choose from or to make."""
    return frozenset(REPLACED) if joined(hub) else frozenset()


def kind_of(hub, part: str) -> str:
    """The kind of specification that says ``part``, :data:`WORKFLOWS` (workflows, and what becomes of records) or :data:`SCREENS`
    (screens and the left panel)."""
    return RECORDS if joined(hub) else part


def holding(hub, part: str, rec: dict | None) -> str:
    """The specification that says ``part`` for ``rec``, by reference."""
    return followed(hub, kind_of(hub, part), rec)


def said_for(hub, part: str, rec: dict | None) -> dict:
    """What holds for ``rec`` of ``part``: the rows ``workflows`` and ``moves``, or ``screens`` and ``panel``, of the record that says them."""
    return says(hub, holding(hub, part, rec)) or {}


def _spaces_said(hub) -> dict | None:
    """What each space specification says, by reference, read all at once and kept for the request: however many there are, they are asked
    for in one go. None outside a request."""
    rows = getattr(hub.__dict__.get("_once"), "rows", None)
    if rows is None:
        return None
    if (key := ("specifications", SPACE)) not in rows:
        ids = [r["_id"].partition("/")[2] for r in hub.db.records.find({"type": SPACE}, fields=["_id"])]
        rows[key] = {ref: got[0]["data"] if got else None for ref, got in approved.in_force_all(hub, SPACE, ids).items()}
    return rows[key]


def says(hub, ref: str) -> dict | None:
    """What the specification ``ref`` says now: the record as it was last approved, never a draft of its next version, or None when none
    of it is in force, or there is none (""). Read once for a request."""
    if not ref:
        return None
    if ref.startswith(SPACE + "/") and (every := _spaces_said(hub)) is not None and ref in every:
        return None if every[ref] is None else dict(every[ref])

    def read():
        got = approved.in_force(hub, ref)
        return got[0]["data"] if got else None
    return hub._row_once(("specification", ref), read)


def standards(hub, rt) -> dict:
    """What a new space of ``rt`` starts with: Nova's own first specification of each kind it names, by field. For a form, which a person
    may change, and for code that makes a space. Not a workflow or screen specification: that goes by the space's record specification
    (:func:`filled`)."""
    return {f["name"]: {"reference": f"{k}/{STANDARD}"} for k, f in fields_of(rt).items() if k not in REPLACED or unjoined(hub)}


def for_code(hub, rt, data: dict) -> dict:
    """:func:`standards`, and for a space whose record specification is the standard one, the standard workflow and screen specification
    too, where they are in force and written for it: code has nobody to ask which of several it means. Who may do what is as
    :func:`standards` has it. A space of another record specification is given the one written for it where there is exactly one
    (:func:`filled`), and refused where there are several."""
    out = standards(hub, rt)
    fields = fields_of(rt)
    if SPACE in fields and old_names(rt, data):   # which say what the space is to follow: :func:`picked` finds the one that names them
        out.pop(fields[SPACE]["name"], None)
    if PERMISSIONS not in fields or not split(hub):
        return out
    said = dict(data)
    for name, value in out.items():
        if not schema.ref_of(schema.first(said, name)):
            said[name] = value
    records = _records_of(hub, rt, said)
    if records != written_for.STANDARD_RECORDS:
        return out
    for k in REPLACED:
        if (f := fields.get(k)) is not None and (ref := f"{k}/{STANDARD}") in written_for.written_against(hub, k, records):
            out[f["name"]] = {"reference": ref}
    return out


def to_come(hub, ref: str) -> bool:
    """Whether ``ref`` is Nova's own first specification of a kind that every organization has, and it could not be made yet
    (``permission_lines.keep_in_step``). A space names it all the same and follows it once it is there, so spaces are made meanwhile."""
    return ref in {default(hub, k.type) for k in KINDS.values() if k.kept or k.type == SPACE} and hub.records.read(*ref.split("/", 1)) is None


def names_what_is_to_come(hub, rt, data: dict) -> dict:
    """A new space of ``rt``, with the first specification that is :func:`to_come` where it names none of its kind: no form can offer it."""
    for k, f in fields_of(rt).items():
        if not schema.ref_of(schema.first(data, f["path"])) and to_come(hub, ref := default(hub, k)):
            data = schema.put(data, f["path"], {"reference": ref})
    return data


def spaces_using(hub, ref: str, gone_too: bool = False) -> list[str]:
    """The spaces that name the specification ``ref``, by reference: for a count, whoever may open them. ``gone_too``: the deleted ones."""
    kind = ref.partition("/")[0]
    if kind == RECORDS:   # said by the permission specification each space follows
        rows = [r["_id"] for r in hub.db.records.find({"type": {"$in": sorted(hub.space_types())}}, fields=["_id", "data"])
                if followed(hub, kind, r["data"]) == ref]
    else:
        rels = {t: f["rel"] for t in hub.space_types() if (f := fields_of(hub.record_type(t)).get(kind))}
        rows = [r["from_ref"] for r in hub.db.links.find({"to_ref": ref, "hand": {"$ne": True}}, fields=["from_ref", "rel"])
                if rels.get(r["from_ref"].partition("/")[0]) == r["rel"]]
        if kind != SPACE:   # and those whose space specification names it
            rows += [x for x, rt, data in linked_spaces(hub) if through(hub, rt, data, kind) == ref]
    gone = hub.gone_among(rows) if rows and not gone_too else set()
    return sorted(set(rows) - gone)


def reach_in_words(hub, ref: str, seen: int, hidden: int) -> str:
    """How many spaces use a specification, and what else follows it: those not open to the reader counted, never named."""
    kind, _, rid = ref.partition("/")
    also = ["records in no space follow it too"] * (ref == default(hub, kind)) + ["a new space starts with it"] * (rid == STANDARD)
    return (f"It sets up {spaces_in_words(seen, hidden)}." if seen or hidden else "No space uses it yet.") + (f" {schema.sentence(', and '.join(also))}." if also else "")


def spaces_in_words(seen: int, hidden: int) -> str:
    """How many spaces: those the reader may open, and those they may not, which are counted and never named."""
    return ", and ".join([*([schema.counted(seen, "space")] if seen else []), *([f"{schema.counted(hidden, 'space')} you may not open"] if hidden else [])])


def in_words(hub, kind: str, rec: dict) -> list[str]:
    """What a specification says, a line for each of its fields: the words of a choice, and a table's rows. Of any kind."""
    if kind == PERMISSIONS:
        return permission_lines.in_words(hub, rec)
    if kind == SPACE:   # (no names: whoever reads this may not be told of each)
        out = ["It names the types a space holds and who may do what with them"]
        return out + [KINDS[k].usual for k in REPLACED if not schema.ref_of(rec.get(NAMES[k]))]
    out, usual = [], KINDS[kind].usual
    for n, f in enumerate(_own_fields(hub, kind)):
        rows = _said(f, rec)
        if not rows and not n and usual:
            out.append(usual)
        elif rows:
            out.append(rows[0] if f["type"] != "table" else f"{f['label']}: {'; '.join(rows[:MANY])}"
                       + (f"; and {len(rows) - MANY} more" if len(rows) > MANY else ""))
    return out or [usual]


MANY = 12   # the rows a line of words names


def changes(hub, kind: str, was: dict, now: dict) -> tuple[list[str], list[str]]:
    """What ``now`` no longer says of what ``was`` said, and what it says that is new, in words."""
    old, new = ([x for f in _own_fields(hub, kind) for x in _said(f, rec)] for rec in (was, now))
    return [x for x in old if x not in new], [x for x in new if x not in old]


def _own_fields(hub, kind: str) -> list[dict]:
    names = [f["name"] for f in KINDS[kind].fields if f["name"] != written_for.LINK or kind == SPACE]   # (which the page names by itself)
    return [f for f in hub.record_type(kind).fields if f["name"] in names]


def _said(f: dict, rec: dict) -> list[str]:
    """What a field of a specification says, each part in the words its form shows: a table's rows, the first column and then the rest."""
    word = lambda c, v: str(schema.ref_of(v) or (c.get("labels") or {}).get(v) or v)   # noqa: E731  (a link is no key of the labels)
    if f["type"] != "table":
        return [word(f, v)] if (v := rec.get(f["name"])) not in (None, "") else []
    out = []
    for r in rec.get(f["name"]) or []:
        first, *rest = [word(c, r[c["name"]]) for c in f["columns"] if r.get(c["name"]) not in (None, "")] or [""]
        out.append(f"{first}: {', '.join(rest)}" if rest else first)
    return out


def naming(hub, ref: str) -> list[str]:
    """The space specifications in force that name ``ref``."""
    kind = ref.partition("/")[0]
    if kind not in NAMES or hub.record_type(SPACE) is None:
        return []
    return [s for s in in_force_of(hub, SPACE) if schema.ref_of(says(hub, s).get(NAMES[kind])) == ref]


def _naming_words(hub, found: list[str], member: dict | None) -> str:
    """"the space specification Sales names it", each that ``member`` may open by its name."""
    names = list(dict.fromkeys(called(hub, s, member) for s in found))
    return f"{_and(names)} {'names' if len(found) == 1 else 'name'} it"


def in_use_words(hub, ref: str, member: dict | None = None) -> str:
    """Why a specification stays in force, or "": it is what a record in no space follows, or spaces use it. They are counted, never
    named: some may be out of the reader's reach."""
    if ref.partition("/")[2] == STANDARD:
        return "a new space starts with it, and records in no space follow it: change it, or give the spaces another one"
    if ref == default(hub, ref.partition("/")[0]):
        return "records in no space follow it: choose another one for them first"
    if found := naming(hub, ref):
        return f"{_naming_words(hub, found, member)}: name another one there first"
    records = ref.partition("/")[0] == RECORDS
    named_ = len(permission_lines.written_against(hub, ref)) if records else 0
    names = (f"{schema.counted(named_, 'permission specification')} {'names' if named_ == 1 else 'name'} it: give "
             f"{'it' if named_ == 1 else 'them'} another one first") if named_ else ""
    if names and picks_one(hub):   # which is how spaces come to follow it
        return names
    n = len(spaces_using(hub, ref))
    if n:
        return f"{schema.counted(n, 'space')} {'uses' if n == 1 else 'use'} it: give {'it' if n == 1 else 'them'} another one first"
    return names


def problems(hub, rt, rec: dict, before: dict | None = None, member: dict | None = None) -> list[str]:
    """What is wrong with a specification, or with the ones a space names, as ``member`` would write it. A specification is judged when what
    it says changes, and when it goes for review or into force: what the organization has may have changed since. A space is judged on
    what it names anew."""
    kind = KINDS.get(rt.id)
    if kind is not None:
        # whoever else could write a record
        if (kind.kept or kind.powers) and member is not None and not permission_lines.holds(hub, member, "editor"):
            return ["only a policy owner says who may do what, in person"]
        if kind.type in REPLACED and joined(hub):
            return [f"{REPLACED_WHY}: this one is kept for its history"]
        state = rec.get(approved.STATUS)
        if state == approved.RETIRED and before and before.get(approved.STATUS) != state:
            why = in_use_words(hub, f"{rt.id}/{rec['id']}", member)
            return [why] if why else []
        if kind.kept and rec.get("id") == STANDARD:
            return kind.problems(hub, rec)
        same = before is not None and all(rec.get(f["name"]) == before.get(f["name"]) for f in kind.fields)
        if same and state in (None, approved.DRAFT, approved.RETIRED):
            return []
        out = kind.problems(hub, rec, *([member] if kind.told and state in (None, approved.DRAFT) else []))
        return out or (_parted(hub, f"{rt.id}/{rec['id']}", rec, member) if kind.type == PERMISSIONS and rec.get("id") else [])
    out, anew, split_ = [], False, split(hub)
    for k, f in fields_of(rt).items():
        ref, was = (schema.ref_of(schema.first(r, f["path"])) if r is not None else None for r in (rec, before))
        anew = anew or ref != was and k in (PERMISSIONS, *REPLACED)
        if ref != was and (why := settled(hub, rt, f, before)):
            out.append(why)
        elif ref and ref != was and k in REPLACED and joined(hub):
            out.append(f"{f['label']}: {REPLACED_WHY}")
        elif not ref or ref == was or to_come(hub, ref):
            continue
        elif approved.in_force(hub, ref) is None:
            out.append(f"{f['label']}: it is not in force: a space follows one that was approved")
        elif k == SPACE and member is not None and member.get("kind") == "person" and hub.kept_from(member, ref):
            out.append(f"{f['label']}: it is not one you may choose")
        elif (k == PERMISSIONS and not permission_lines.opens(hub, ref, rt)
              or k == SPACE and not to_come(hub, then := through(hub, rt, rec, PERMISSIONS)) and not permission_lines.opens(hub, then, rt)):
            out.append(f"{f['label']}: it lets nobody view {schema.a_an(schema.mid_sentence(rt.label))}, so nobody could open this one")
    return out + (fits(hub, rt, rec) if anew and split_ and not out else [])


def _parted(hub, ref: str, rec: dict, member: dict | None) -> list[str]:
    """Why a permission specification does not name another record specification than a space specification in force names beside it."""
    records = written_for.linked(rec) or written_for.STANDARD_RECORDS
    found = [s for s in naming(hub, ref) if written_for.linked(says(hub, s)) != records]
    return [f"Record specification: {_naming_words(hub, found, member)} beside another one: name another permission specification "
            "there first"] if found else []


def refuse_said_elsewhere(hub, rt, data: dict) -> None:
    """A write of a record specification that says a workflow, a screen or the left panel where other specifications say them, from code of
    before (an action, a chat, an overlay, an import file): refused, in words that say which says it."""
    from .hub import Invalid
    if rt.id == RECORDS and split(hub) and any(data.get(n) for n in OWN_FIELDS):
        raise Invalid(SAID_ELSEWHERE)


# ------------------------------------------------------------------------------------------------ the three of a space
def _records_of(hub, rt, data: dict) -> str:
    """The record specification of a space of ``rt`` that says ``data``."""
    return followed(hub, RECORDS, {**data, "resourceType": rt.id})


def fits(hub, rt, data: dict) -> list[str]:
    """Why the workflow or screen specification that a space names doesn't fit it, or nothing: each is written for the record specification
    of the space, which is the one its permission specification names."""
    out, fields = [], fields_of(rt)
    for k in REPLACED:
        ref = named(rt, data, k)
        if ref and written_for.linked(says(hub, ref)) != _records_of(hub, rt, data):
            out.append(f"{fields[k]['label']}: it is not written for the record specification that the permission specification names")
    return out


def only_one(hub, rt, data: dict, ref: str) -> bool:
    """Whether ``ref`` is what Nova writes into a new space of ``rt`` that says ``data`` and names none of its kind: the one workflow or
    screen specification in force that is written for its record specification."""
    kind = ref.partition("/")[0]
    return rt.space and kind in REPLACED and kind in fields_of(rt) and split(hub) \
        and written_for.written_against(hub, kind, _records_of(hub, rt, data)) == [ref]


def filled(hub, rt, data: dict, member: dict | None = None) -> dict:
    """A new space of ``rt``, with the workflow and the screen specification where it names none and exactly one in force is written for
    its record specification. Several: refused, for only whoever makes the space says which, naming those ``member`` may read. None: it
    stays on the usual."""
    from .hub import Invalid
    fields = fields_of(rt)
    if PERMISSIONS not in fields or not split(hub):
        return data
    for k in REPLACED:
        if (f := fields.get(k)) is None or schema.ref_of(schema.first(data, f["path"])):
            continue
        found = written_for.written_against(hub, k, _records_of(hub, rt, data))
        if len(found) > 1:
            seen = sorted(f"{(says(hub, r) or {}).get('name')} ({r})" for r in found if member is not None and hub.may(member, "view", r))
            raise Invalid(f"{rt.label}: name the {schema.mid_sentence(KINDS[k].label)}: several in force are written for its record specification"
                          + (f": {', '.join(seen)}" if seen else ""))
        if found:
            data = schema.put(data, f["path"], {"reference": found[0]})
    return data


def takes_on(hub, ref: str, data: dict) -> list[str]:
    """The spaces that come to use the workflow or screen specification ``ref`` when it, saying ``data``, is put into force: where it is the
    first of its kind for its record specification, those of that record specification that name none, deleted ones too."""
    kind = ref.partition("/")[0]
    records = written_for.linked(data)
    if kind not in REPLACED or not records or not split(hub) or approved.in_force(hub, ref) is not None \
            or any(r != ref for r in written_for.written_against(hub, kind, records)):
        return []
    out = []
    for row in hub.db.records.find({"type": {"$in": sorted(hub.space_types())}}, fields=["_id", "data"]):
        rt = hub.record_type(row["data"]["resourceType"])
        if kind in fields_of(rt) and not named(rt, row["data"], kind) and _records_of(hub, rt, row["data"]) == records:
            out.append(row["_id"])
    return sorted(out)


def take_on(hub, actor: dict, ref: str, spaces: list[str]) -> None:
    """``ref`` written into each of the spaces of :func:`takes_on`, in the transaction that puts it into force."""
    kind = ref.partition("/")[0]
    for space_ref in spaces:
        tid, _, rid = space_ref.partition("/")
        rt = hub.record_type(tid)
        f = fields_of(rt)[kind]
        now = hub.records.update(tid, rid, schema.put(hub.records.read(tid, rid), f["path"], {"reference": ref}))
        hub._write_version(rt, now, approved.HUB, None, comment=f"The first {schema.mid_sentence(KINDS[kind].label)} for its record specification was approved")
        hub.track.append(approved.HUB, "record.updated", space_ref, data={"changed": [f["path"].split(".")[0]], "approved_by": actor["id"]})


# ------------------------------------------------------------------------------------------------ what a space follows
def refusal(hub, rt, space: dict | None, held=(), member: dict | None = None) -> str:
    """Why a space does not take a record of ``rt`` that is new to it, holding the records ``held`` (references), in words, or "": its
    record specification does not list one of the types. Not asked of a type that is not chosen for a space (``Hub.kept_in_spaces``: a
    part of a record, what only a workflow makes), nor in a space whose type names no specification that says it. ``member``: who is told. The
    words name the space, its specification and what the record holds only as far as they may read each (``_told``)."""
    if space is None or not {RECORDS, PERMISSIONS, SPACE} & set(fields_of(hub.record_type(space["resourceType"]))) or hub.record_type(RECORDS) is None:
        return ""
    spec = followed(hub, RECORDS, space)
    said = says(hub, spec)
    if said is not None and said.get("offers") != LISTED:
        return ""
    told = _told(hub, member)
    name = hub.title(space) if told(f"{space['resourceType']}/{space['id']}") else "that space"
    first = lambda text: f"{text[0].upper()}{text[1:]}"   # noqa: E731
    if said is None:
        return first(f"{name} takes nothing new: its record specification is not in force.")
    listed, asked = [r["type"] for r in _rows(said, "types")], set(hub.kept_in_spaces())
    many = lambda t: schema.mid_sentence((hub.record_type(t).plural if hub.record_type(t) else None) or label(hub, t))   # noqa: E731
    short = lambda t: t in asked and t not in listed   # noqa: E731
    if short(rt.id):
        what = f"{name} does not offer {many(rt.id)}"
    elif kept := [r for r in held if short(r.partition("/")[0])]:
        known = next((r.partition("/")[0] for r in kept if told(r)), None)   # of a type they may not read, or all of it kept from them: not named
        what = f"it holds {many(known)}, which {name} does not offer" if known else f"it holds something {name} does not offer"
    else:
        return ""
    why = f": its record specification, {said.get('name')}, lists {_and([many(x) for x in listed])}" if spec and told(spec) else ""
    return first(f"{what}{why}.")


def _told(hub, member: dict | None):
    """Asks of a reference whether ``member`` may be told of the record: its type is one they read, and it is in their reach. Nova itself
    (no member) and an automation may be told of all."""
    if member is None or member.get("kind") == "automation":
        return lambda ref: True
    reach = hub.reach(member)
    return lambda ref: hub.may_read(member, ref.partition("/")[0]) and not hub.kept_from(member, ref, reach=reach)


def _and(words: list[str]) -> str:
    few = words[:12]
    more = [f"{len(words) - len(few)} more"] if len(words) > len(few) else []
    *most, last = [*few, *more]
    return f"{', '.join(most)} and {last}" if most else f"only {last}"


def not_taken(hub, rt, rec: dict, before: dict | None = None, member: dict | None = None) -> str:
    """``refusal`` for a record as ``member`` would write it: a new one, one of another type before, or one that comes from another space
    (with all it holds, at any depth). One that stays in its space is not asked about, whatever its specification says since."""
    owner = hub.direct_owner(rec, rt)
    if before is not None and before.get("resourceType") != rt.id:
        before = None
    if not owner or before is not None and hub.direct_owner(before, rt) == owner:
        return ""
    space, was = space_of(hub, rec), space_of(hub, before)
    if space is None or was is not None and (was["resourceType"], was["id"]) == (space["resourceType"], space["id"]):
        return ""
    return refusal(hub, rt, space, hub.owned_below(f"{rt.id}/{before['id']}") if before is not None else (), member)


def in_order(hub, space: dict | None, kinds: list[str]) -> list[str]:
    """``kinds`` in the order a space offers them: those its record specification lists first, in its order."""
    said = says(hub, followed(hub, RECORDS, space)) if space is not None else None
    listed = [r["type"] for r in _rows(said or {}, "types")]
    return sorted(kinds, key=lambda t: listed.index(t) if t in listed else len(listed))


def workflow_of(hub, rt, rec: dict) -> str | None:
    """The workflow the specification that holds for ``rec`` gives a new record of ``rt``, or None: its usual one. A type whose workflow
    a scope record chooses keeps to that choice."""
    if schema.scope_of(rt):
        return None
    of = lambda said: next((r.get("workflow") for r in _rows(said, "workflows") if r["type"] == rt.id), None)   # noqa: E731
    given = of(said_for(hub, WORKFLOWS, rec)) if rt.owner else None   # (a record in no space goes by no specification of one)
    if not given and not plain.novas(hub, rt) and not plain.own_workflow(hub, rt.id):   # a type with no workflow of its own, in any space: Standard's line, if about every type
        given = of(says(hub, plain.standard(hub)) or {})
        given = given if plain.every_type(hub, given) else None
    return given if given and hub._active_workflow(given) is not None else None


def screen_of(hub, rt, name: str, rec: dict | None) -> str | None:
    """The shared screen that the specification that holds for ``rec`` gives its type ``rt`` for the action ``name``, or under any other
    name (a move's, a piece of work's), or None: it names none. A record in no space, a space that names no specification, and a question
    that is about no record go by Nova's own Standard (#766). So does a name a move or a piece of work asks for, where the space's
    specification names none for it; for a new one, a change and the page, naming none means the type's fields in their order."""
    # (what stands beside a page holds for the kinds under a type too, until one of their own line says otherwise)
    kinds = (rt.id, *rt.ancestors, schema.ROOT) if name == schema.BESIDE else (rt.id,)
    if not any(g["type"] in kinds and g["action"] == name for g in screens_given(hub)):   # (asked for every row of a list)
        return None
    standard = f"{kind_of(hub, SCREENS)}/{STANDARD}"
    for ref in dict.fromkeys([holding(hub, SCREENS, rec) or standard, *([] if name in (*schema.OPS, schema.BESIDE) else [standard])]):
        lines = {r["type"]: r.get("screen") for r in _rows(says(hub, ref) or {}, "screens") if r.get("action") == name}
        given = next((lines[k] for k in kinds if lines.get(k)), None)
        if given and hub.screen(given) is not None:
            return given
    return None


def names_given(hub, tid: str) -> dict[str, dict[str, str]]:
    """What the specifications in force give a type under a name other than an action's: ``{by: {name: screen}}``. A move, a piece
    of work and an automation ask for those (``CatalogMixin.flow_screen_problems``)."""
    out: dict[str, dict[str, str]] = {}
    for g in screens_given(hub):
        if g["type"] == tid and g["action"] not in schema.OPS:
            out.setdefault(g["by"], {})[g["action"]] = g["screen"]
    return out


def named_in(hub, kind: str, did: str) -> list[str]:
    """The specifications in force that name a definition: a record type, a workflow or a shared screen."""
    rows = {"type": lambda: _given(hub, RECORDS, "types", ()), "workflow": lambda: workflows_given(hub), "screen": lambda: screens_given(hub)}
    return list(dict.fromkeys(g["by"] for g in rows[kind]() if g[kind] == did)) if kind in rows else []


def lists(kind: str, says: dict | None) -> dict:
    """What a specification that says ``says`` sets, each of its kind's own fields: neither its name nor what it is for."""
    return {f["name"]: (says or {}).get(f["name"]) or None for f in KINDS[kind].fields}


def called(hub, ref: str, member: dict | None = None) -> str:
    """A specification as a sentence names it to ``member``: "the workflow specification Yard work", by the name it was last approved with.
    "a workflow specification" to who may not open it, and where nobody in particular is told."""
    what = schema.mid_sentence(KINDS[ref.partition("/")[0]].label)
    name = (says(hub, ref) or {}).get("name") if member is not None and _told(hub, member)(ref) else None
    return f"the {what} {name}" if name else schema.a_an(what)


@dataclass(frozen=True)
class Of:
    """The specification ``ref`` in the words of a ``reason``."""
    ref: str


class Reason(str):
    """Words that speak of specifications. As text it names none ("a workflow specification gives it ..."), so whatever becomes of it (a
    note, a proposal, the track, a message, a log) tells nobody a name. ``told`` names them, to one member. ``parts``: its text, and an
    ``Of`` where a specification is meant. Two that speak of different ones are different, though they read the same."""
    parts: tuple = ()

    def __eq__(self, other) -> bool:
        return str.__eq__(self, other) and (not isinstance(other, Reason) or self.parts == other.parts)

    def __ne__(self, other) -> bool:
        return not self == other

    __hash__ = str.__hash__


def reason(*parts) -> str:
    """The parts as one text, each a text, a ``Reason`` or an ``Of``: a ``Reason`` when it speaks of a specification. What is put together
    another way (an f-string, a join) still reads right, and can no longer be named."""
    flat = tuple(x for p in parts for x in (p.parts if isinstance(p, Reason) else (p,)))
    text = "".join(called(None, x.ref) if isinstance(x, Of) else x for x in flat)
    if not any(isinstance(x, Of) for x in flat):
        return text
    out = Reason(text)
    out.parts = flat
    return out


def between(mark: str, words) -> list[str]:
    """``words`` with ``mark`` between them, as parts of a ``reason``."""
    return [x for w in words for x in (mark, w)][1:]


def told(hub, reasons, member: dict | None) -> list[str]:
    """``reasons`` as ``member`` is told them, once each: a specification they may open by its name. Asked where the answer goes to that
    member and is not kept."""
    return list(dict.fromkeys("".join(called(hub, x.ref, member) if isinstance(x, Of) else x for x in r.parts) if isinstance(r, Reason) else r
                              for r in reasons))


def workflows_given(hub) -> list[dict]:
    """Every workflow row of the specifications in force, whether or not a space uses one: ``{type, workflow, by}``, ``by`` its reference.
    A workflow, and a type, stay such that the two fit."""
    return _from_each(hub, WORKFLOWS, "workflows", ("workflow",))


def screens_given(hub) -> list[dict]:
    """Every screen row of the specifications in force, as ``workflows_given``: ``{type, action, screen, by}``. A screen, and a type, stay
    such that the type can show it."""
    return _from_each(hub, SCREENS, "screens", ("action", "screen"))


def _from_each(hub, part: str, field: str, keys: tuple[str, ...]) -> list[dict]:
    """The rows of a field in the record specifications, and in those of ``part`` where they are read."""
    key, kept = (id(hub), part, field), getattr(_GIVEN, "rows", None)
    if kept is not None and key in kept:
        return kept[key]
    got = [*_given(hub, RECORDS, field, keys), *([] if joined(hub) else _given(hub, part, field, keys))]
    if kept is not None:
        kept[key] = got
    return got


def _given(hub, kind: str, field: str, keys: tuple[str, ...]) -> list[dict]:
    def read():
        refs = [f"{kind}/{r['id']}" for r in hub.records.search(kind, limit=None, aside=True)] if hub.record_type(kind) else []
        return [{"type": r["type"], **{k: r.get(k) for k in keys}, "by": ref} for ref in refs for r in _rows(says(hub, ref) or {}, field)]
    return hub._row_once(("given", kind, field), read)


_GIVEN = threading.local()


@contextlib.contextmanager
def given_once():
    """What the specifications in force give (:func:`_given`) is read once in this thread, until one of them is written
    (:func:`written`). Standard's is one thing for every type, and a walk of the types asks it of each, also where the
    definitions are read anew in between, which says nothing of a specification's rows."""
    around = getattr(_GIVEN, "rows", None)
    _GIVEN.rows = {} if around is None else around
    try:
        yield
    finally:
        _GIVEN.rows = around


def written(tid: str) -> None:
    """A record of the type ``tid`` was written: where it is a specification, what they give is read anew."""
    if tid in KINDS and (kept := getattr(_GIVEN, "rows", None)):
        kept.clear()


def tell(hub, exc: Exception, member: dict | None) -> None:
    """The refusal ``exc`` as ``member`` is ``told`` it, its message and its reasons: at the edge where it is answered to them, after
    whatever is kept of it."""
    for name in ("args", "problems"):
        said = getattr(exc, name, None) or ()
        if any(isinstance(x, Reason) for x in said):
            setattr(exc, name, told(hub, said, member))


# ------------------------------------------------------------------------------------------------ what Nova keeps
def used(hub) -> list[Kind]:
    """The kinds that spaces here are set up by."""
    have = {k for t in hub.space_types() for k in fields_of(hub.record_type(t))}
    if SPACE in have:   # (which names the four)
        have |= {RECORDS, PERMISSIONS, *REPLACED}
    if PERMISSIONS in have:   # (which the permission specification of a space names, and what is written for that one)
        have |= {RECORDS, *(REPLACED if split(hub) else ())}
    return [k for k in KINDS.values() if k.type in have]


def keep(hub, actor: dict | None = None) -> tuple[list[Kind], list[str]]:
    """The types of the specifications that spaces here name, and Nova's own first one of each, in the transaction of the change they are
    part of (``Hub.keep_own_types``). Returns those kinds, and the types of the spaces, which :func:`give` then looks at. Idempotent."""
    if not hub.pack or not KINDS:
        return [], []
    spaces = hub.space_types()
    actor = approved.by_nova(actor)
    if any(fields_of(hub.record_type(t)) for t in spaces) and hub.setup_type() is None:   # an organization that begins, or one from before
        hub._setup_space_ready(actor)   # they are kept in it: made before the kinds are asked, so that what that reads is read once
    kinds = used(hub)
    ours = [k for k in kinds if not k.kept]   # (every organization has the others already)
    scheme = {"id": SCHEME, "name": "Specifications",
              "description": "What spaces are set up by. Whoever may write one, only an approved version counts."}
    wanted, taken = [], set()   # each key first, then the types together: once one is written, all that is in force is read again
    for k in ours:
        key = free_key(hub, k, taken)
        taken.add(key)
        wanted.append((k.type, source_here(hub, k, key), scheme))
    there = approved.keep_types(hub, actor, wanted)
    made = approved.put(hub, [(k.type, STANDARD, {"name": "Standard", **k.standard(hub)}) for k in ours if k.type in there])
    if SCREENS in there and f"{SCREENS}/{STANDARD}" not in made:
        _say_the_panel(hub)
    return kinds, spaces


def _say_the_panel(hub) -> None:
    """Nova's own first screen specification from before there was a structure of the left panel says it, so that it is there to be changed. It
    is what holds where nothing is said, so nothing changes for a space. Not one that the organization changed, or is changing."""
    ref, name = f"{SCREENS}/{STANDARD}", space_panel.FIELD["name"]
    said, now = says(hub, ref), hub.records.read(SCREENS, STANDARD)
    if said is None or now.get(approved.STATUS) != approved.IN_FORCE or said.get("screens") or said.get(name) or hub.record_type(SCREENS).field(name) is None:
        return
    approved.put_again(hub, ref, {name: KINDS[SCREENS].standard(hub)[name]}, "Says what the left panel lists in a space, as it did")
    hub._request_forgets()


def follow_flow(hub) -> None:
    """Setup's workflow is another one now (``nova/setup_flow.py``): the types of the specifications have its states and moves, in place of
    those they had, whatever else their text says."""
    flow = hub.setup_flow()
    for tid in hub.specification_types():
        row = hub._active_row("type", tid)
        doc = remarks.raw(row["source"])
        doc.update(lifecycle=approved.lifecycle(APPROVED, flow=flow), signature=approved.signature(APPROVED, flow))
        if (src := remarks.dumps(doc)) != row["source"]:
            n = hub._put_version(approved.HUB, "type", tid, src, "Setup's workflow changed", "", None, "type.upgraded")
            hub.db.type_versions.set(f"{tid}@{n}", {"author": row["author"]})   # the rest is still theirs: ``keep_types`` leaves it to them
    hub._defs_reset()


def source_here(hub, k: Kind, key: str) -> str:
    """The text of a kind's type for this organization, by its workflow for what is kept in Setup: with the fields it has in the state the
    organization is in, until it is upgraded."""
    split_ = split(hub)
    without = OWN_FIELDS if k.type == RECORDS and split_ else (written_for.LINK,) if k.type in REPLACED and not split_ else ()
    return k.source(key, hub.setup_type() is not None, hub.setup_flow(), without)


def free_key(hub, k: Kind, taken=()) -> str | None:
    """What the records of a kind are keyed by: as they are, or the first of its keys that no other type here has, nor is about to have (``taken``)."""
    have = hub.record_type(k.type)
    return have.key if have else next((x for x in k.keys if x not in taken and not hub._key_problems(schema.parse(source_here(hub, k, x)))), None)


def give(hub, rt, old: bool) -> None:
    """Every space of ``rt`` that names no specification of a kind is given Nova's own first one, as when it was made before its type
    asked for one: a version and an event, as any change is, and no work begins on it: nothing it does changes. The one that changed
    longest ago comes first, so a list, which has the newest on top, keeps its order. When the hub opens, and after an install, an upgrade
    or an approval. Idempotent. ``old``: :func:`unjoined`, asked by the caller where what is in force is read once."""
    # never a space specification: a space without one gives nobody anything, and giving it one is who may do what there
    fields = {k: f for k, f in fields_of(rt).items() if k != SPACE and (k not in REPLACED or old) and hub.records.read(k, STANDARD) is not None}
    lacking = lambda r: {k: f for k, f in fields.items() if not schema.first(r, f["path"])}   # noqa: E731
    for rec in reversed(hub.records.search(rt.id, limit=None, aside=True)) if fields else ():
        if not lacking(rec):
            continue
        ref = f"{rt.id}/{rec['id']}"
        with hub.db:
            before = hub.records.read(rt.id, rec["id"])   # read again in the transaction that writes
            after, given = before, lacking(before)
            for k, f in given.items():
                after = schema.put(after, f["path"], {"reference": f"{k}/{STANDARD}"})
            if not given:
                continue
            now = hub.records.update(rt.id, rec["id"], after)
            hub._write_version(rt, now, approved.HUB, None, comment="Given the standard specifications: it works as it did")
            hub.track.append(approved.HUB, "record.updated", ref, data={"changed": sorted(f["path"].split(".")[0] for f in given.values())})
