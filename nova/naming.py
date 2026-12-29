"""Plain names (#510): which person or record someone means by what they call it, for a caller with no picker in front of
them (a chat over MCP: ``nova/mcp_names.py``). Nothing here guesses between two: every one that fits is given back, for
the caller to ask which. Nor does it tell of anyone, or anything, the reader is not shown: a person is looked for among
those a form offers for the same field (:func:`people_offered`, what a page's picker lists too), a record among those the
reader may read, and one out of their sight is answered as a name nobody has."""

from __future__ import annotations

import re

from . import schema, visibility
from .records import fold

_WORD = re.compile(r"\w+")
MOST = 200  # the records whose words fit that are read to find the one meant: past it, the caller is asked for a key


def words(text) -> set[str]:
    """The words of a name, as two are compared: case and accents aside."""
    return set(_WORD.findall(fold(text)))


def _called(said: str, names) -> int:
    """How well ``said`` names what is called ``names`` (any of them): 2 it is one of them whole, 1 every word of it is a
    word of one ("Sarah" of "Sarah Martin"), 0 it does not. A part of a word names nothing: a write is never made on it."""
    whole, asked = fold(said).strip(), words(said)
    if any(whole == fold(n).strip() for n in names if n):
        return 2
    return 1 if asked and any(asked <= words(n) for n in names if n) else 0


def _best(said: str, rows: list, names_of) -> list:
    """The rows called ``said``: those it names whole, else those that have all its words."""
    ranked = [(r, _called(said, names_of(r))) for r in rows]
    return [r for r, n in ranked if n == 2] or [r for r, n in ranked if n == 1]


# ------------------------------------------------------------------------------------------------ people
def people_offered(hub, f: dict, current=None) -> list[dict]:
    """Whom a member field, or a table's member column, offers: the active people, and the active agents too
    when the field says an agent may be chosen (``agents = true``); of those, only who holds one of its ``roles``
    when it has them; with whoever it names now kept, so a form saved again keeps them. A save that adds anyone
    else is refused (``Hub._check_people_named``, ``Hub._role_problems``; a step's, ``Engine._pick_problems``).
    A step's answer field may carry ``_agents``, the ids of the agents that could take the work it names
    (``Engine.answer_agents``): no other agent is offered. ``_about``: the record the step's work is about, from
    ``Engine.fields_for``: only those who may be given work about it (``Engine.may_be_given``) are offered.
    ``_team_of``: the scope record a record's own field falls under, when it lists its members or is limited
    (``Hub.scope_to_name_in``): only those it may name are offered, whoever is named now kept and shown;
    ``_reach_of``: the same for a field that stamps who raised the record, bound by who reaches the scope alone.
    ``_opens``: the record a field is of, where anything here is limited: only those who may open it are offered.
    ``_preview``: a type's preview (``type_preview.py``) offers nobody."""
    if f.get("_preview"):
        return []
    kinds = ("person", "agent") if f.get("agents") else ("person",)
    out = [m for k in kinds for m in hub.members(k) if m["status"] == "active"]
    if "_agents" in f:
        out = [m for m in out if m["kind"] != "agent" or m["id"] in f["_agents"]]
    if f.get("roles"):
        held = {m["id"] for r in f["roles"] for m in hub.active_holders(r)}
        out = [m for m in out if m["id"] in held]
    if f.get("_about"):  # a step's answer about a record: only those it may be given to (its scope's members)
        out = [m for m in out if hub.engine.may_be_given(m, f["_about"])]
    if f.get("_team_of"):  # a record's own field, its scope listing members: only those (``Hub.may_be_named_in``)
        out = [m for m in out if hub.may_be_named_in(m, f["_team_of"])]
    if f.get("_reach_of"):  # a stamp field (who raised it): not the team, but those who reach the scope
        out = [m for m in out if hub.reach(m).reaches(f["_reach_of"])]
    if f.get("_opens"):  # a field of a record that may be limited: only who may open it (``nova/limits.py``)
        out = [m for m in out if not hub.reach(m).limit_kept_from(f["_opens"])]
    have = {m["id"] for m in out}
    for v in current if isinstance(current, list) else [current]:
        mid = v.removeprefix("member:") if isinstance(v, str) and v else None
        if mid and mid not in have and hub.db.members.exists({"_id": mid}) and (
                not f.get("_about") or hub.engine.may_be_given(hub.member(mid), f["_about"])):
            out.append(hub.member(mid))
            have.add(mid)
    return sorted(out, key=lambda m: m["name"].lower())


def people_called(said: str, among: list[dict]) -> list[dict]:
    """Those ``among`` these members that ``said`` may mean: the one whose id it is written as (``member:<id>``, which is
    never read any other way), else whoever has it as their id, their whole name or words of their name. An id is a name
    too: where ``sam`` is one person's id and another's first name, both are given back."""
    said = str(said).strip()
    if said.startswith("member:"):
        return [m for m in among if m["id"] == said.removeprefix("member:")]
    named = _best(said, among, lambda m: [m.get("name")])
    return [m for m in among if m["id"] == said and m not in named] + named


def people_near(said: str, among: list[dict]) -> list[dict]:
    """Those ``among`` these members one of whose names starts as ``said`` does ("Sar"): to ask about, never to take."""
    asked = words(said)
    return [m for m in among if asked and all(any(w.startswith(a) for w in words(m.get("name"))) for a in asked)]


# ------------------------------------------------------------------------------------------------ records
def may_be_told(hub, member: dict, ref: str, reach=None) -> bool:
    """Whether the reader may be told there is such a record: it is one they may read, and it is not kept from them. ``reach``:
    theirs, when the caller has it."""
    return bool(hub.may(member, "view", ref, reach=reach)) and not hub.kept_from(member, ref, reach=reach)


def told(hub, member: dict, ref: str) -> dict | None:
    """The record ``ref`` as the reader sees it, or None: there is none, or it is not theirs to be told of. Every record looked up
    for a name is read here, so what a name finds never depends on one the reader may not see."""
    rec = hub.records.read(*ref.split("/", 1)) if may_be_told(hub, member, ref) else None
    return hub.face_of(member, rec) if rec else None


def records_called(hub, member: dict, said: str, types: list[str] | None = None) -> tuple[list[dict], bool]:
    """The records ``said`` may mean, of ``types`` (None: of any), as the reader sees them: the one with that key, number
    or identifier (ENG-12), else those with that title, else those whose title has all its words. The second value: there
    may be more than were read (``MOST``), so one found is not known to be the only one. None that is put aside, and none the
    reader may not be told of."""
    said = str(said).strip()
    hit = hub.find_listed(member, said)
    ref = (hit or {}).get("ref")
    if ref and (types is None or ref.split("/", 1)[0] in types) and (rec := told(hub, member, ref)):
        return [rec], False
    if not words(said):
        return [], False
    with hub.reading_as(member):  # a title may name other records: only what this reader is told of them is matched
        rows = hub.search_records(member, None if types is None else sorted(types), text=" ".join(_WORD.findall(said)),
                                  limit=MOST, as_seen=True)
        full = len(rows) >= MOST
        rows = [r for r in rows if (types is None or r["resourceType"] in types) and not (visibility.withheld(r) or {}).get("whole")
                and may_be_told(hub, member, f"{r['resourceType']}/{r['id']}")]
        return _best(said, rows, lambda r: _titles(hub, r)), full


def _titles(hub, rec: dict) -> list[str]:
    rt = hub.record_type(rec["resourceType"])
    code = schema.first(rec, rt.code_field["path"]) if rt is not None and rt.code_field else None
    return [hub.title(rec), hub.short_title(rec), str(code or "")]
