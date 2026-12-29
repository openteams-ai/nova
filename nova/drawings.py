"""A drawing: a record that holds the code a picture is drawn with, read and approved like an action of the organization's own.

A picture (a record under ``Visualization``) keeps what it asks for and points at a drawing; a drawing keeps JavaScript, which runs in
the sealed frame (``nova/web/viewport.py``) of whoever looks at the picture. One drawing serves many pictures, each with its own data:
it says which columns it needs (``needs``), and a picture whose request lacks one is refused with the reason (:func:`lacking`).

Its lifecycle is draft, in review, in force, retired. A policy owner who did not write it reads the code and approves it with a
signature (the signature's ``power``: ``Hub.power_refusal``). A change is a new version, and the one in force goes on being
drawn until the new one is approved.

Which code runs is decided here and nowhere else, from the track and not from the record: :func:`in_force` is the newest version that
was put into force, if a power's signature covers exactly what it says, and none once the drawing is retired; :func:`draft` is the code
as it stands, for whoever wrote it last and nobody else.

The type is Nova's own, made in an organization once a type of its records points at a drawing (:func:`keep`), and it is everyone's to
read and to write: what keeps code from running is the approval. An agent is not in ``everyone``, so it writes none.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from . import remarks, schema, visibility

DRAWING_TYPE = "Drawing"
DRAWING_SCHEME = "drawings"
DRAFT, REVIEW, IN_FORCE, RETIRED = "draft", "review", "in-force", "retired"
APPROVED = "I have read this code and approve it to run"
MAX_CODE = 64 * 1024
KINDS = {"text": ("text",), "number": ("number",), "date": ("date", "time"), "yes or no": ("yes or no",)}   # a need's kind: the kinds of column that meet it
# Nova's own entries, which no overlay gives or takes away; an organization changes the lists under Settings, as any other's
DRAWINGS_OPEN = tuple((f"scheme:{DRAWING_SCHEME}", rel, "group:everyone#member") for rel in ("viewer", "creator", "editor", "mover"))
HUB = {"id": "hub", "kind": "automation", "name": "Nova"}


def type_source() -> str:
    """The text of the type, in the one layout every definition is written in."""
    return remarks.dumps({
        "remark": ["The code pictures are drawn with (``nova/drawings.py``). Only a version a policy owner approved, who did not write it, runs for",
                   "anyone but its writer: Nova reads that from the signature on the track, whatever this text says."],
        "id": DRAWING_TYPE, "label": "Drawing", "plural": "Drawings", "extends": "Record", "scheme": DRAWING_SCHEME, "title": "{name}", "key": "DRW",
        "summary": "Code that draws a picture of data. It is approved before it runs for anyone but its writer.",
        "order": 910,
        "field": [
            {"name": "status", "type": "string", "label": "Status"},
            {"name": "name", "type": "string", "label": "Name", "required": True, "max_length": 120},
            {"name": "about", "type": "text", "label": "What it draws", "max_length": 2000},
            {"name": "needs", "type": "table", "label": "Columns it needs", "help": "the names the code reads; each picture gives them from its own data",
             "column": [
                 {"name": "column", "type": "string", "label": "Column", "required": True, "max_length": 81,
                  "help": "a column's name, or request.column where a picture has several requests"},
                 {"name": "kind", "type": "choice", "label": "Kind", "choices": list(KINDS)},
                 {"name": "about", "type": "string", "label": "What for", "max_length": 200}]},
            {"name": "code", "type": "text", "label": "Code", "max_length": MAX_CODE, "language": "javascript",
             "help": "JavaScript that defines draw({rows, data, width, rowOf}) and returns an SVG; D3 is there as d3, Observable Plot as Plot"},
        ],
        "lifecycle": {
            "field": "status", "states": [DRAFT, REVIEW, IN_FORCE, RETIRED], "initial": DRAFT, "in_use": IN_FORCE,
            "locked": [REVIEW, IN_FORCE, RETIRED],
            "labels": {DRAFT: "Draft", REVIEW: "In review", IN_FORCE: "In force", RETIRED: "Retired"},
            "transition": [
                {"from": DRAFT, "to": REVIEW, "label": "Send for review", "requires": ["code"]},
                {"from": REVIEW, "to": IN_FORCE, "label": "Approve", "sign": APPROVED, "comment": True},
                {"from": REVIEW, "to": DRAFT, "label": "Send back", "comment": True},
                {"from": IN_FORCE, "to": DRAFT, "label": "Change it"},
                {"from": IN_FORCE, "to": RETIRED, "label": "Retire", "comment": True},
                {"from": RETIRED, "to": DRAFT, "label": "Bring back"},
            ]},
        "signature": [{"meaning": APPROVED, "power": "policy_owner", "states": [REVIEW]}],
    })


def keep(hub, actor: dict | None = None) -> bool:
    """The type, its access scheme and who may read and write it, in force: made once a type in force points at a drawing, and its text
    kept in step with Nova's own until the organization changes it. Idempotent; True when there are drawings here."""
    with hub.db:   # in one transaction, so each type, and each workflow and list it names, is read once
        types = hub.record_types()
    if not hub.pack or not any(DRAWING_TYPE in f["target"] for t, rt in types.items() if t != DRAWING_TYPE for f in rt.references):
        return DRAWING_TYPE in types
    actor = actor if actor and actor.get("kind") == "automation" else HUB
    table, col = hub.KINDS["type"]
    row, src = hub._active_row("type", DRAWING_TYPE), type_source()
    if row is None and hub.db[table].exists({col: DRAWING_TYPE}):
        return False   # two policy owners retired it: Nova does not bring it back
    ours = row is not None and not row.get("module") and row["source"] != src and row.get("author") == actor["id"]   # an older text of Nova's own
    scheme = hub.db.data_classes.get(DRAWING_SCHEME)
    if row is not None and scheme is not None and not ours:
        return True
    with hub._definitions_change():
        if scheme is None:
            hub.db.data_classes.insert({"_id": DRAWING_SCHEME, "id": DRAWING_SCHEME, "name": "Drawings", "module": "", "made_by": None,
                                        "description": "The code pictures are drawn with. Whoever may write it, only an approved version runs for others."})
            hub.authz.write(list(DRAWINGS_OPEN))
        if row is None:
            hub._install_put(actor, "", None, "type", DRAWING_TYPE, src, DRAWING_TYPE)
        elif ours:
            hub._put_version(actor, "type", DRAWING_TYPE, src, "Kept in step with Nova", "", None, "type.upgraded")
    return True


# ------------------------------------------------------------------------------------------------ which code runs
@dataclass(frozen=True)
class Code:
    """Code that may run for whoever asked: ``version`` of the drawing ``ref``. ``approved``: it is in force; else it is a draft, for its
    writer. ``by_model``: a model wrote this code for a person (``nova/acting.py``), which every page that shows it or its picture says."""
    ref: str
    version: int
    code: str
    needs: list[dict] = field(default_factory=list)
    approved: bool = False
    by_model: bool = False


def _readable(hub, member: dict, ref: str) -> dict | None:
    from .hub import HubError
    if ref.partition("/")[0] != DRAWING_TYPE:
        return None
    try:
        rec = hub.read_record(member, ref, raw=True)
    except HubError:
        return None   # one that is not there and one they may not read are the same
    return None if hub.deleted_mark(rec) else rec


def _code(hub, ref: str, row: dict, signed: int | None = None) -> Code | None:
    """``signed``: the event that put it into force, none for a draft."""
    data = row["data"]
    if not data.get("code"):
        return None
    return Code(ref, row["version"], data["code"], [n for n in data.get("needs") or [] if n.get("column")], signed is not None, by_model(hub, ref, signed))


def by_model(hub, ref: str, before: int | None = None) -> bool:
    """Whether a model wrote the code as it is, or as it was at the event ``before``: the change that last touched it says so."""
    row = hub.db.events.find_one({"subject": {"$in": hub.refs_of(ref)}, "$or": [{"action": "record.created"}, {"action": "record.updated", "data.changed": "code"}],
                                  **({"seq": {"$lt": before}} if before else {})}, sort=[("seq", -1)])
    return ((row or {}).get("data") or {}).get("via") == "model"


def in_force(hub, member: dict, ref: str) -> Code | None:
    """The version that runs for everyone who may read the drawing, or None: never put into force, retired since, or not covered by
    the signature that is said to have put it there."""
    if _readable(hub, member, ref) is None:
        return None
    rid = ref.split("/", 1)[1]
    row = hub.db.record_versions.find_one({"type": DRAWING_TYPE, "id": rid, "data.status": {"$in": [IN_FORCE, RETIRED]}}, sort=[("version", -1)])
    if row is None or row["data"]["status"] != IN_FORCE:
        return None
    digest, named = hub._record_digest(row["data"]), hub.refs_of(ref)
    for ev in hub.track.trusted({"action": "record.signed", "subject": {"$in": named}}, sort=[("seq", -1)]):
        said = ev["data"].get("signed") or {}
        if said.get("power") == "policy_owner" and said.get("record_sha256") == digest and said.get("record") in named and hub.track.verify_signature(ev):
            return _code(hub, ref, row, ev["seq"])
    return None


def draft(hub, member: dict, ref: str) -> Code | None:
    """The code as it stands, for whoever wrote it last; None for anyone else, and where it is what is in force."""
    rec = _readable(hub, member, ref)
    if rec is None or rec.get("status") not in (DRAFT, REVIEW):
        return None
    wrote = None   # the version that gave the code as it is now
    for row in hub.db.record_versions.find({"type": DRAWING_TYPE, "id": rec["id"]}, sort=[("version", -1)]):
        if row["data"].get("code") != rec.get("code"):
            break
        wrote = row
    if wrote is None or member["id"] not in hub.writers_of(wrote):
        return None
    return _code(hub, ref, {"version": hub.record_version(ref), "data": rec})


def runs(hub, member: dict, ref: str) -> Code | None:
    """The code a picture is drawn with for ``member``: what is in force, else their own draft, else none (they get the table)."""
    return in_force(hub, member, ref) or draft(hub, member, ref)


def why_not(hub, member: dict, ref: str) -> str:
    """Why a drawing with no code to run for ``member`` has none, in words."""
    rec = _readable(hub, member, ref)
    if rec is None:
        return "Its drawing is not there, or is not one you may open."
    if rec.get("status") == RETIRED:
        return "Its drawing is retired, so it is not drawn."
    return "Its drawing is not approved yet. Until it is, it is drawn only for the one who wrote the code."


# ------------------------------------------------------------------------------------------------ what it needs, and what it reaches
def lacking(needs: list[dict], columns: dict[str, list]) -> list[str]:
    """Each column a drawing needs that a picture's data does not give, in words. ``columns``: the columns of each request, by the
    request's name, the first being the one a plain name means (``data_request.shape``)."""
    out, first = [], next(iter(columns), "")
    for n in needs:
        asked = str(n["column"]).strip()
        req, _, name = asked.rpartition(".")
        have = next((c for c in columns.get(req or first, []) if c.name == name), None)
        kind = n.get("kind")
        if have is None:
            out.append(f"the drawing needs a column called {asked!r}" + (f" ({n['about']})" if n.get("about") else ""))
        elif kind in KINDS and have.kind not in KINDS[kind]:
            out.append(f"the drawing needs {asked!r} to be a {kind}, and it is a {have.kind}")
    return out


def pictures(hub, member: dict, ref: str) -> tuple[list[dict], int]:
    """The records drawn with a drawing (those that name it in a reference field): the ones ``member`` may open, as they see them, and
    how many more there are, never named."""
    rows = [r["from_ref"] for r in hub.db.links.find({"to_ref": ref, "hand": {"$ne": True}}, sort=[("from_ref", 1), ("rel", 1)])
            if any(f["rel"] == r["rel"] and DRAWING_TYPE in f["target"] for f in _references(hub, r["from_ref"]))]
    refs = [r for r in dict.fromkeys(rows) if r not in hub.gone_among(rows)]
    seen, reach = [], hub.reach(member)
    for r in refs:
        t, _, rid = r.partition("/")
        if hub.may_read(member, t):
            red = hub.face_of(member, hub.records.read(t, rid), reach=reach)
            if red and not (visibility.withheld(red) or {}).get("whole"):
                seen.append(red)
    return seen, len(refs) - len(seen)


def _references(hub, ref: str) -> list[dict]:
    rt = hub.record_type(ref.partition("/")[0])
    return [] if rt is None else rt.references


def reach_in_words(seen: list, hidden: int) -> str:
    """How many pictures an approval reaches: those not open to the reader counted, never named."""
    if not seen and not hidden:
        return "No picture is drawn with it yet."
    more = f"{schema.counted(hidden, 'picture')} you may not open" if hidden else ""
    return (f"It draws {schema.counted(len(seen), 'picture')}" + (f", and {more}" if more else "") if seen else f"It draws {more}") + "."
