"""Specifications: what a space is set up by, as records that spaces share (#577). Jira's schemes, as records.

A specification says one thing about how a space works, for as many spaces as point at it: which types of record it offers, say, or
which workflow each type follows in it. Each kind is a type of its own and a row of :data:`KINDS`, and a space points at
one of each, so a space may share one and differ in another. A kind that is added is a row there and a field on the space's type:
nothing else here names one, and :func:`keep` gives it to the spaces there are.

* **Which one a space uses** is answered in one place: :func:`followed`, for a space, for a record kept anywhere in one
  (:func:`space_of`), and for a record in no space, which follows the kind's default (:func:`default`). What that one says now is
  :func:`says`: the version that was approved, or None, and then whoever asks refuses rather than guesses.

* **It counts once it is approved** (``nova/approved.py``): written by anyone, put into force by a policy owner who did not write it,
  and a change is a new version beside the one in force. Changing one changes every space that uses it, from its approval on.
* **A space names its specifications** in reference fields of its own type, required, one for each kind it has (:func:`fields_of`): the
  core finds them by what they point at, never by their name. Only one in force is chosen, and one a space uses is not retired
  or deleted.
* **Standard** (:data:`STANDARD`) is Nova's own first one of each kind. It says that a space works as the organization works without
  any. A space made before there were specifications of the kind is given it (:func:`keep`), so nothing changes for it, and the form
  for a new space starts with it.

The types are Nova's own, made once a type of spaces points at one (:func:`keep`).
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from . import approved, remarks, schema

SCHEME = "specifications"
OPEN = approved.opened(SCHEME)
APPROVED = "I approve this specification for the spaces that use it"
STANDARD = "standard"   # the id of Nova's own first one of each kind


@dataclass(frozen=True)
class Kind:
    """A kind of specification. ``keys``: what its records are keyed by, the first no other type here has. ``fields``: what one says,
    beside its name and what it is for. ``problems``: what is wrong with one as it would be written, in words. ``standard``: what Nova's own first one says, worked out when it is made (``standard(hub)``)."""
    type: str
    keys: tuple[str, ...]
    label: str
    summary: str
    fields: tuple
    problems: Callable
    standard: Callable
    order: int

    def source(self, key: str | None = None) -> str:
        """The text of the type, in the one layout every definition is written in."""
        return remarks.dumps({
            "remark": ["What spaces are set up by (``nova/specifications.py``). A space follows the version that was approved, which Nova reads",
                       "from the signature on the track, whatever this text says."],
            "id": self.type, "label": self.label, "plural": f"{self.label}s", "extends": "Record", "scheme": SCHEME, "title": "{name}",
            "key": key or self.keys[0], "summary": self.summary, "order": self.order,
            "field": [
                {"name": approved.STATUS, "type": "string", "label": "Status"},
                {"name": "name", "type": "string", "label": "Name", "required": True, "max_length": 100},
                {"name": "about", "type": "text", "label": "What it is for", "max_length": 1000},
                *self.fields],
            "lifecycle": approved.lifecycle(APPROVED),
            "signature": approved.signature(APPROVED),
        })


KINDS: dict[str, Kind] = {}   # by the id of its type


# ------------------------------------------------------------------------------------------------ a space and its specifications
def fields_of(rt) -> dict[str, dict]:
    """The fields in which a record of ``rt`` names its specifications, by kind: none for a type whose records are no spaces."""
    if rt is None or not rt.space:
        return {}
    return {k: f for f in rt.references for k in KINDS if f["target"] == [k]}


def named(rt, rec: dict | None, kind: str) -> str | None:
    """The specification of a kind that the space ``rec`` names, or None."""
    f = fields_of(rt).get(kind)
    return schema.ref_of(schema.first(rec, f["path"])) if f else None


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
    """The specification of a kind that a record in no space follows, and a space that names none: Nova's own first one."""
    return f"{kind}/{STANDARD}"


def followed(hub, kind: str, rec: dict | None) -> str:
    """The specification of a kind that holds for ``rec``, a space or a record of any type, by reference: the one the space it is kept
    in names, else the kind's default. The one place that says which; :func:`says` gives what it says now."""
    space = space_of(hub, rec)
    return (space is not None and named(hub.record_type(space["resourceType"]), space, kind)) or default(hub, kind)


def says(hub, ref: str) -> dict | None:
    """What the specification ``ref`` says now: the record as it was last approved, never a draft of its next version, or None when none
    of it is in force. Read once for a request."""
    def read():
        got = approved.in_force(hub, ref)
        return got[0]["data"] if got else None
    return hub._row_once(("specification", ref), read)


def standards(rt) -> dict:
    """What a new space of ``rt`` starts with: Nova's own first specification of each kind it names, by field. For a form, which a person
    may change, and for code that makes a space."""
    return {f["name"]: {"reference": f"{k}/{STANDARD}"} for k, f in fields_of(rt).items()}


def spaces_using(hub, ref: str) -> list[str]:
    """The spaces that name the specification ``ref``, by reference: for a count, whoever may open them."""
    kind = ref.partition("/")[0]
    rels = {t: f["rel"] for t in hub.space_types() if (f := fields_of(hub.record_type(t)).get(kind))}
    rows = [r["from_ref"] for r in hub.db.links.find({"to_ref": ref, "hand": {"$ne": True}}, fields=["from_ref", "rel"])
            if rels.get(r["from_ref"].partition("/")[0]) == r["rel"]]
    gone = hub.gone_among(rows) if rows else set()
    return sorted(set(rows) - gone)


def in_use_words(hub, ref: str) -> str:
    """Why a specification stays in force, or "": it is what a record in no space follows, or spaces use it. They are counted, never
    named: some may be out of the reader's reach."""
    if ref == default(hub, ref.partition("/")[0]):
        return "a new space starts with it, and records in no space follow it: change it, or give the spaces another one"
    n = len(spaces_using(hub, ref))
    return f"{schema.counted(n, 'space')} {'uses' if n == 1 else 'use'} it: give {'it' if n == 1 else 'them'} another one first" if n else ""


def problems(hub, rt, rec: dict, before: dict | None = None) -> list[str]:
    """What is wrong with a specification, or with the ones a space names, as it would be written. A specification is judged when what
    it says changes, and when it goes for review or into force: what the organization has may have changed since. A space is judged on
    what it names anew."""
    kind = KINDS.get(rt.id)
    if kind is not None:
        state = rec.get(approved.STATUS)
        if state == approved.RETIRED and before and before.get(approved.STATUS) != state:
            why = in_use_words(hub, f"{rt.id}/{rec['id']}")
            return [why] if why else []
        same = before is not None and all(rec.get(f["name"]) == before.get(f["name"]) for f in kind.fields)
        return [] if same and state not in (approved.REVIEW, approved.IN_FORCE) else kind.problems(hub, rec)
    out = []
    for k, f in fields_of(rt).items():
        ref = schema.ref_of(schema.first(rec, f["path"]))
        if ref and (before is None or ref != schema.ref_of(schema.first(before, f["path"]))) and approved.in_force(hub, ref) is None:
            out.append(f"{f['label']}: it is not in force: a space follows one that was approved")
    return out


# ------------------------------------------------------------------------------------------------ what Nova keeps
def used(hub) -> list[Kind]:
    """The kinds that spaces here are set up by."""
    have = {k for t in hub.space_types() for k in fields_of(hub.record_type(t))}
    return [k for k in KINDS.values() if k.type in have]


def keep(hub, actor: dict | None = None) -> None:
    """The types of the specifications that spaces here name, Nova's own first one of each, and that one on every space that names none:
    made before its type asked for one, it goes on as it did. When the hub opens, and after an install, an upgrade or an approval.
    Idempotent."""
    if not hub.pack or not KINDS:
        return
    with hub.db:   # in one transaction, so each type, and each workflow and list it names, is read once
        kinds, spaces = used(hub), hub.space_types()
    actor = approved.by_nova(actor)
    for k in kinds:
        have = hub.record_type(k.type)
        key = have.key if have else next((x for x in k.keys if not hub._key_problems(schema.parse(k.source(x)))), None)
        if approved.keep_type(hub, actor, k.type, k.source(key), {
                "id": SCHEME, "name": "Specifications", "description": "What spaces are set up by. Whoever may write one, only an approved "
                                                                       "version counts."}):
            approved.put(hub, k.type, STANDARD, {"name": "Standard", **k.standard(hub)})
    for t in spaces if kinds else ():
        _give(hub, hub.record_type(t))


def _give(hub, rt) -> None:
    """Every space of ``rt`` that names no specification of a kind is given Nova's own first one: a version and an event, as any change
    is, and no work begins on it: nothing it does changes. The one that changed longest ago comes first, so a list, which has the newest
    on top, keeps its order."""
    fields = {k: f for k, f in fields_of(rt).items() if hub.records.read(k, STANDARD) is not None}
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
