"""What a permission specification says (#682): for each type of record, which groups may view, create, edit, move, comment on, delete
and limit its records. It is one of the specifications of ``nova/specifications.py``: a record that is shared by name and counts once it
is approved.

* **Lines** (the field ``lines``): each names the types it is about and, for each of :data:`ACTS`, the groups on that list, or, in one
  word, the list it goes by (``"comment": "view"``: whoever may view). Types share a line.
* **A field** may be read and changed by fewer (``fields``, ``nova/field_lines.py``).
* **A type that no line names is closed:** nobody may do anything with its records, a policy owner no more than others
  (:data:`NOBODY`). A kind of a type follows the line of the nearest type above it that is named.
* **The lists themselves** are entries of the authorizer (``nova/authz.py``), as every list of groups is; a line says under which id
  (``lists``). They are asked there: ``PermissionsMixin.lists_for`` is where a type's line becomes the lists that hold.

**Standard** is Nova's own first one, for every space and for the records in none. It has a line for each access scheme, with the types that
name it, so it says what the record types and the access lists say, and Nova keeps it in step (:func:`keep_in_step`, at the end of every
change to a definition or a list, in its transaction): who may do what is changed as it was, on a type's Access tab, by a proposal that
a second policy owner approves. Nobody writes it by hand (:func:`problems`).

Records in no space, and whoever makes a space, go by the one the organization chose for them (:func:`usual`), Standard unless it did; a type
that is kept in no space goes by Standard always, as no other one may name it (:func:`held`).

**Any other** is written by a policy owner, on its page (``nova/web/permission_pages.py``), and counts once another approves it, as every
specification does. It is about what a space holds (:func:`in_spaces`). Only policy owners write one, themselves and never a model for them,
and they and the people who manage members read it (:func:`holds`); its name is told to whoever may see a space that follows it, or makes one.

An organization from before it had one goes by its types' schemes until Standard is there. It is made whole or not at all, and only when
it gives the same lists for every type (:func:`_others_than_now`); until then everybody may do what they could, and policy owners are told
(``Hub.permissions_not_said``)."""
from __future__ import annotations

import functools
import logging

from . import acting, approved, field_lines, schema
from .authz import LINE_RELATIONS, SCHEME_RELATIONS

log = logging.getLogger(__name__)

TYPE = "PermissionSpecification"
SCHEME = "permission-specifications"   # who may read and write one is no list of groups: :func:`holds`
OWNERS = f"scheme:{SCHEME}"
WHO_WRITES = "Policy owners write permission specifications, in person, and whoever manages members may read them"
STANDARD = f"{TYPE}/standard"
ACTS = ("view", "create", "edit", "move", "comment", "delete", "limit")
LETS_IN = ACTS[:-1]   # whoever is on one of these lists may view too. Who may limit a record gets nothing else by it
USUAL = "usual_permission_specification"   # the setting that says :func:`usual`
AS_VIEW = "view"    # said of comments: whoever may view
SPACES_LIMIT = "edit"   # who may limit a space or a view, by Standard: whoever may edit it. Any other type's list has nobody on it until somebody is put there
NOBODY = "scheme:no lists"   # what holds for a type that is not named: no id of a scheme has a space in it, so nobody is ever on it
MADE = "What the organization's record types and access lists say: nobody may do more, or less, than before"
KEPT = "Kept in step with the organization's record types and access lists"

FIELDS = ({"name": "lines", "type": "json", "label": "Who may do what", "show": False, "help": "a line for the types that share their lists; "
           "a type that is not named is closed to everybody"},)


# ------------------------------------------------------------------------------------------------ writing one
def holds(hub, member: dict, relation: str) -> bool:
    """Who may read and write the specifications themselves, in place of lists of groups (``Hub.is_listed``): a person who is a policy owner writes
    them, never through a model; the people who manage members read them too, as they read who may do what under Settings."""
    owner = hub.is_listed(member, "policy_owner", "organization:main")
    if relation == "viewer":
        return owner or hub.is_listed(member, "member_admin", "organization:main")
    return owner and member.get("kind") == "person" and not acting.is_model(member) and not acting.cause()


def of_group(powers: dict[str, list[str]], gid: str, agents: bool) -> dict[str, bool]:
    """:func:`holds`, of a group: what the people in it may do with the specifications themselves, by the organization's powers it holds
    (``AccessMixin.organization_lists``). ``agents``: nobody in it is a person."""
    owners = gid in powers["policy_owner"]
    return {a: owners and not agents or a == "view" and (owners or gid in powers["member_admin"]) for a in SCHEME_RELATIONS}


def is_standard(where) -> bool:
    """Whether ``where`` (a record or its ``Type/id``) is Standard itself, which nobody edits, moves or deletes: Nova keeps it in step."""
    return STANDARD == (where if isinstance(where, str) else f"{where.get('resourceType')}/{where.get('id')}" if isinstance(where, dict) else None)


def in_spaces(hub) -> list:
    """Those types (:func:`held`) of which there are records: what a specification is about, by label."""
    types = hub.record_types()
    return sorted((types[t] for t in held(hub) if t in types and not types[t].abstract), key=lambda rt: (rt.label.casefold(), rt.id))


def nameable(hub) -> dict:
    """The types a line may name: those (:func:`in_spaces`), and the ones above them, which stand for every kind of theirs."""
    types = hub.record_types()
    return {t: types[t] for rt in in_spaces(hub) for t in (rt.id, *rt.ancestors) if t in types}


def copy_of(hub, ref: str) -> list[dict]:
    """The lines of the specification ``ref`` as it is in force, to begin another with: of what a space holds, and no more."""
    from . import specifications
    may = nameable(hub)
    lines = [{**{k: v for k, v in line.items() if k in ("types", "fields", *ACTS)}, "types": [t for t in line["types"] if t in may]}
             for line in (specifications.says(hub, ref) or {}).get("lines") or []]
    return [line for line in lines if line["types"]]


def earlier(hub, ref: str, now: list[dict]) -> dict[int, dict]:
    """What the specification ``ref`` said each time it was approved, by the number of the version, the last first: for the earlier ones
    that say something else than ``now``, and each once."""
    tid, _, rid = ref.partition("/")
    out, seen = {}, [now]
    for row in hub.db.record_versions.find({"type": tid, "id": rid, f"data.{approved.STATUS}": approved.IN_FORCE}, sort=[("version", -1)]):
        if (lines := row["data"].get("lines") or []) not in seen:
            seen.append(lines)
            out[row["version"]] = {"lines": lines, "at": row["at"]}
    return out


def problems(hub, rec: dict) -> list[str]:
    """What is wrong with one that somebody writes, in words. ``standard`` is Nova's to write. What each line says is checked whole, however
    it came here: it may have been sent and not filled in on the page."""
    if f"{TYPE}/{rec.get('id')}" == STANDARD:
        return ["Nova keeps it in step with the access lists: who may do what is changed on the Access tab of a record type"]
    lines = rec.get("lines") or []
    if not isinstance(lines, list) or any(not isinstance(x, dict) or not isinstance(x.get("types"), list) or not x["types"] for x in lines):
        return ["each line names the types it is about"]
    may, groups, out = nameable(hub), set(hub.group_names()), []
    label = lambda t: hub.record_type(t).label if hub.record_type(t) is not None else str(t)   # noqa: E731
    named_ = [t for line in lines for t in line["types"]]
    out += [f"{label(t)} is not a type of record that is kept in a space" for t in dict.fromkeys(map(str, named_)) if t not in may]
    out += [f"{label(t)} is named twice" for t in dict.fromkeys(map(str, named_)) if named_.count(t) > 1]
    for line in lines:
        what = " and ".join(label(t) for t in line["types"][:2])
        out += [f"{what}: {k!r} is nothing a line says" for k in line if k not in ("types", "fields", *ACTS)]
        for a in ACTS:
            said = line.get(a, [])
            if a == "comment" and said == AS_VIEW or a == "limit" and said == "edit":
                continue
            if not isinstance(said, list):
                out.append(f"{what}: say which groups may {VERBS[a]} them")
            else:
                out += [f"{what}: there is no group {g}" for g in said if g not in groups]
    out += field_lines.problems(hub, lines)
    if not out and rec.get(approved.STATUS) not in (None, approved.DRAFT, approved.RETIRED):   # (whoever looks at it, in whatever state)
        named_by = by_type_of(lines)
        if not any(reads(line) for t in hub.space_types() if (line := named_by(hub.record_type(t))) is not None):
            spaces = " or ".join(schema.a_an(schema.mid_sentence(label(t))) for t in hub.space_types())
            out.append(f"say who may view {spaces}: nobody could open one that follows it")
    return out


def with_line(lines: list[dict], n: int | None, line: dict | None) -> list[dict]:
    """``lines`` with the ``n``th (None: one more, at the end) saying ``line`` instead (None: taken out). A type that another line names moves here, and
    a line that is left with no type goes."""
    out, taken = [dict(x) for x in lines], set((line or {}).get("types") or [])
    if n is None:
        out.append(dict(line or {"types": []}))
    else:
        out[n] = {**out[n], **line} if line is not None else {"types": []}
    at = len(out) - 1 if n is None else n
    gone = {t for i, x in enumerate(lines) if i == n for t in x["types"]} - taken if line is not None and "types" in line else set()
    moved: dict = {}
    for i, x in enumerate(out):
        if i != at:
            moved |= {t: v for t, v in (x.get("fields") or {}).items() if t in taken}
            out[i] = _without({**x, "types": [t for t in x["types"] if t not in taken]}, taken)
    out[at] = _without(out[at], gone)
    if moved:   # what was said of a type's fields goes with it
        out[at] = {**out[at], "fields": {**moved, **(out[at].get("fields") or {})}}
    return [x for x in out if x["types"]]


def _without(line: dict, types: set) -> dict:
    """``line`` without what it says of the fields of ``types``."""
    if not types & (line.get("fields") or {}).keys():
        return line
    left = {t: v for t, v in line["fields"].items() if t not in types}
    return {**{k: v for k, v in line.items() if k != "fields"}, **({"fields": left} if left else {})}


VERBS = {"view": "view", "create": "create", "edit": "edit", "move": "move", "comment": "comment on", "delete": "delete", "limit": "limit"}


def by_type_of(lines: list[dict]):
    """The line that holds for a type, as a question: the one that names it, or the nearest type above it; None, no line does."""
    at = {t: line for line in lines for t in line["types"]}
    return lambda rt: next((at[t] for t in (rt.id, *rt.ancestors) if t in at), None)


def on(line: dict | None, act: str, editors: bool = False) -> set[str]:
    """The groups that a line lets do ``act``: whoever is on another of its lists may view, by :data:`AS_VIEW` whoever may view comments, and by
    :data:`SPACES_LIMIT` whoever may edit limits. ``editors``: where the line says nothing of that, they do (:func:`limited_by_editors`)."""
    if line is None:
        return set()
    if act == "limit" and line.get("limit", SPACES_LIMIT if editors else []) == SPACES_LIMIT:
        return set(line.get("edit") or [])
    if act == "view" or act == "comment" and line.get("comment", AS_VIEW) == AS_VIEW:
        return reads(line)
    return set(line.get(act) or [])


def reads(line: dict) -> set[str]:
    return {g for a in LETS_IN if isinstance(line.get(a), list) for g in line[a]}


def opens(hub, ref: str, rt) -> bool:
    """Whether the specification ``ref`` lets anybody view records of ``rt``: a space nobody can open is not made."""
    from . import specifications
    return bool(on(by_type_of((specifications.says(hub, ref) or {}).get("lines") or [])(rt), "view"))


def in_words(hub, rec: dict) -> list[str]:
    """What one says, in a line: how much of what a space holds it is about."""
    lines = rec.get("lines") or []
    closed = [schema.mid_sentence(rt.plural) for rt in unnamed(hub, lines)]
    said = schema.counted(len(in_spaces(hub)) - len(closed), "type") + " of record"
    return [f"It says who may do what with {said}", *([f"closed to everybody: {', '.join(closed[:FEW])}" + (f" and {len(closed) - FEW} more" if len(closed) > FEW else "")]
                                                     if closed else [])]


FEW = 6   # the types a line of words names

# ------------------------------------------------------------------------------------------------ comparing two
def compare(hub, was: list[dict], now: list[dict]) -> list[tuple[str, tuple, tuple, list]]:
    """Who may do more, and who less, by the lines ``now`` than by ``was``: ``(act, who gains, who loses, the types it is so for)``, members by
    id. Of each active member, as the lists let them (``Hub.can``). Who may limit a record is a person who may edit it too (``Hub.may``)."""
    before, after, out = by_type_of(was), by_type_of(now), {}
    gone = hub.undefined_role_ids()
    members = {m["id"]: m for m in hub.members() if m.get("status") == "active" and m["kind"] != "automation"}
    ours: dict[str, set[str]] = {}

    def asked(line: dict | None, act: str, rt) -> list[set[str]]:   # a group of each of these
        return [on(line, act, limited_by_editors(hub, rt.id)), *([on(line, "edit")] if act == "limit" else [])]

    def who(lists: list[set[str]], act: str) -> set[str]:
        for g in set().union(*lists) - ours.keys():
            ours[g] = set() if g in gone else {m["id"] for m in hub.group_members(g)} & members.keys()
        found = set.intersection(*(set().union(*(ours[g] for g in groups)) for groups in lists))
        if act == "limit":
            return {m for m in found if members[m]["kind"] == "person"}
        return found if act in ("view", "comment") else {m for m in found if not hub.is_answer_only(members[m])}
    for rt in in_spaces(hub):
        for act in ACTS:
            old, new = asked(before(rt), act, rt), asked(after(rt), act, rt)
            if old != new and (a := who(old, act)) != (b := who(new, act)):
                out.setdefault((act, tuple(sorted(b - a)), tuple(sorted(a - b))), []).append(rt)
    return [(*k, rts) for k, rts in sorted(out.items(), key=lambda kv: (ACTS.index(kv[0][0]), kv[1][0].label))]


def differ(hub, was: list[dict], now: list[dict]) -> tuple[list[str], set[str]]:
    """What the lines ``now`` take away that ``was`` gave: the types whose records fewer groups may view, or other groups move, with every type
    under one of those; and the people and agents, by id, who are off one of these lists."""
    before, after, gone = by_type_of(was), by_type_of(now), hub.undefined_role_ids()
    ours: dict[str, set[str]] = {}

    def who(groups: set[str]) -> set[str]:
        for g in groups - gone - ours.keys():
            ours[g] = {m["id"] for m in hub.group_members(g)}
        return set().union(*(ours[g] for g in groups - gone))
    types, found, off = hub.record_types_for_reading(), set(), set()
    for t, rt in types.items():
        for act in ("view", "move"):
            old, new = on(before(rt), act), on(after(rt), act)
            if old - new or act == "move" and old != new:
                found.add(t)
                off |= who(old) - who(new)
    return sorted(t for t, rt in types.items() if found & {t, *rt.ancestors}), off


def in_force(hub, ref: str) -> list[dict]:
    """The lines of the specification ``ref`` as they are in force; none where it isn't."""
    from . import specifications
    return (specifications.says(hub, ref) or {}).get("lines") or []


def unnamed(hub, lines: list[dict]) -> list:
    """The types of what a space holds that no line is about: closed to everybody."""
    of = by_type_of(lines)
    return [rt for rt in in_spaces(hub) if of(rt) is None]


# ------------------------------------------------------------------------------------------------ what holds
def named(hub) -> dict[str, str] | None:
    """Each type that Standard names, and the lists its line gives (as the lists name themselves). None: there is no Standard yet, so a type
    goes by its scheme; none named: what there is of it is not in force."""
    from . import specifications
    said = specifications.says(hub, STANDARD)
    if said is None:
        return None if hub.records.read(*STANDARD.split("/")) is None else {}
    return by_type(said["lines"])


def by_type(lines: list[dict]) -> dict[str, str]:
    return {t: f"scheme:{line['lists']}" for line in lines for t in line["types"]}


def said(hub) -> dict[str, list[dict]]:
    """The lines of every other specification there ever was, by reference, as they are in force; none for one that is not. Read once until a
    definition or a list changes."""
    from . import specifications

    def work():   # (every one that ever was: a space whose own is gone goes by nobody's lists, not by Standard's)
        refs = [f"{TYPE}/{rid}" for rid in hub.db.record_versions.distinct("id", {"type": TYPE})]
        return {ref: (specifications.says(hub, ref) or {}).get("lines") or [] for ref in sorted(refs) if ref != STANDARD}
    return hub._worked_out(("specification lines",), work)


def others(hub) -> dict[str, dict[str, str]]:
    """The other specifications there are, by reference, each with the types it names and the lists it gives (none for one that is not in
    force: whoever goes by it goes by nobody's). Worked out once until a definition or a list changes, which putting one into force is
    (:func:`keep_in_step`)."""
    return hub._worked_out(("permission specifications",), lambda: {ref: _own(ref, lines) for ref, lines in said(hub).items()})


def relation_in(hub, act: str, lists: str, rtype: str) -> str:
    """Under which relation the authorizer has the list for ``act`` on records of the type ``rtype``, among ``lists`` (``scheme:<id>``): its own,
    or that of the list which the line names in a word. A line that says nothing of it, and the access lists, let whoever may view comment,
    whoever may edit a space or a view limit it, and nobody limit anything else."""
    said = hub._worked_out(("lists said in a word",), lambda: {
        f"scheme:{sid}": {a: line[a] for a in ("comment", "limit") if a in line} for sid, (_, line) in named_lists(hub).items()})
    word = said.get(lists, {}).get(act, AS_VIEW if act == "comment" else SPACES_LIMIT if act == "limit" and limited_by_editors(hub, rtype) else act)
    return LINE_RELATIONS[word if isinstance(word, str) else act]


def _own(ref: str, lines: list[dict]) -> dict[str, str]:
    return {t: f"scheme:{lists_id(ref, n)}" for n, line in enumerate(lines) for t in line["types"]}


def lists_id(ref: str, n: int) -> str:
    """The id under which the lists of the ``n``th line of a specification are kept with the authorizer, beside the access schemes'."""
    return f"{ref}/{n}"


def usual(hub) -> str:
    """The specification that records in no space go by, by reference: who may make a space is said there too. The one the organization chose
    (``Hub.propose_space_permissions``), or Standard. One that is no longer in force lets nobody do anything, as for a space."""
    return hub._worked_out(("usual permission specification",), lambda: hub.db.get_setting(USUAL) or STANDARD)


def usual_for(hub, t: str) -> str:
    """The one that a record of the type ``t`` goes by in no space: Standard for a type that is kept in none (:func:`held`)."""
    return chosen if (chosen := usual(hub)) == STANDARD or t in held(hub) else STANDARD


def elsewhere(hub) -> dict[str, str]:
    """The spaces that follow another specification than records in no space do, each with it. Read once for a request, and not at all while
    there is only one."""
    from . import specifications
    refs = [r for r in (STANDARD, *others(hub)) if r != usual(hub)] if others(hub) else []
    if not refs:
        return {}
    rels = {t: f["rel"] for t in space_types(hub) if (f := specifications.fields_of(hub.record_type_for_reading(t)).get(TYPE))}
    return {r["from_ref"]: r["to_ref"] for r in hub.db.links.find({"to_ref": {"$in": refs}, "hand": {"$ne": True}}, fields=["from_ref", "to_ref", "rel"])
            if rels.get(r["from_ref"].partition("/")[0]) == r["rel"]}


def space_types(hub) -> frozenset[str]:
    """The types of space there are, and those there were: a space goes by its own specification also once its type is retired."""
    from .setup_space import is_setup_type
    return hub._worked_out(("types of space",), lambda: frozenset({
        *hub.space_types(), *(t for t, rt in hub.record_types_for_reading().items() if rt.space and not rt.abstract and not is_setup_type(rt))}))


def held(hub) -> frozenset[str]:
    """The types whose records can be in a space, at any depth, and the spaces themselves, by id: what a space's own specification holds for. Any
    other goes by Standard, wherever it is: a view of a space is seen by who sees the space, and its type's lists are the organization's."""
    def work():
        types, found = hub.record_types_for_reading(), set(space_types(hub))
        while more := {t for t, rt in types.items() if t not in found and rt.owner and any(types[s].is_a(x) for s in found if s in types for x in rt.owner["target"])}:
            found |= more
        return frozenset(found)
    return hub._worked_out(("held in spaces",), work)


def named_lists(hub) -> dict[str, tuple[str, dict]]:
    """The lists of every specification but Standard, by their id: which specification each is of, and its line."""
    from . import specifications
    return {lists_id(ref, n): (ref, line) for ref in others(hub)
            for n, line in enumerate((specifications.says(hub, ref) or {}).get("lines") or [])}


def line_for(named_: dict[str, str], rt) -> str:
    """The lists that hold for the records of ``rt``: those of the line that names it, or the nearest type above it; else nobody's."""
    return next((named_[t] for t in (rt.id, *rt.ancestors) if t in named_), NOBODY)


def limited_by_editors(hub, rtype: str) -> bool:
    """Whether whoever may edit a record of the type may limit it, where nothing else is said: a space, and a view, whose editors have always said
    which groups it is for (who edits one is its own answer: ``Hub.may_change_view``). Of any other, those on its Limit list may."""
    return rtype in space_types(hub) or rtype == hub.view_type()


def limit_said(hub, types) -> str:
    """Why the Limit list of an access scheme says nothing of ``types``, in a sentence; nothing, where it says who may limit them."""
    types = [rt for t in types if (rt := hub.record_type(t)) is not None]
    if not types or not all(limited_by_editors(hub, rt.id) or hub.never_limited(rt) for rt in types):
        return ""
    return "Whoever may edit it." if any(limited_by_editors(hub, rt.id) for rt in types) else "Nobody: Nova keeps these records itself, or they are in Setup, which everybody may read."


# ------------------------------------------------------------------------------------------------ Standard
def standard(hub) -> list[dict]:
    """The lines of Standard as the types and the lists are now: one for each scheme, with the types that name it and no kind that would follow
    the type above it anyway. Spaces, and views, have a line of their own: whoever may edit one may limit it."""
    types, groups = hub.record_types_for_reading(), {rel: {} for rel in LINE_RELATIONS.values()}
    for obj, rel, sub in hub.authz.read():
        if rel in groups and obj.startswith("scheme:") and sub.startswith("group:"):
            groups[rel].setdefault(obj[7:], set()).add(sub[6:].partition("#")[0])
    where = {t: (rt.data_class, limited_by_editors(hub, t)) for t, rt in types.items() if rt.data_class}
    lines: dict[tuple, list[str]] = {}
    for t, at in where.items():
        if at != next((where[a] for a in types[t].ancestors if a in where), None):
            lines.setdefault(at, []).append(t)
    return [{"types": sorted(ts), "lists": sid, **{a: sorted(groups[r].get(sid, ())) for a, r in SCHEME_RELATIONS.items()},
             "comment": "view", "limit": SPACES_LIMIT if editors else sorted(groups[LINE_RELATIONS["limit"]].get(sid, ()))} for (sid, editors), ts in sorted(lines.items())]


def _others_than_now(hub, lines: list[dict]) -> list[str]:
    """The types that ``lines`` would give other lists than they have now: with none, nobody may do more, or less, once they hold, for each
    type has the very lists it had, and so the same people on them.

    There are none, by how :func:`standard` makes them. A type under another has its scheme, or one of its own, and is read with that type as it
    is in force (``CatalogMixin._parent_read``), so what is above it is that type and what is above that one. So a type that is left out has the
    lists of the nearest one above it that has any, which is named, or was left out in the same way. It is looked at all the same, as this is
    who may do what: nothing is taken for granted here, and nothing stops for it."""
    named_ = by_type(lines)
    return sorted(t for t, rt in hub.record_types_for_reading().items() if line_for(named_, rt) != (f"scheme:{rt.data_class}" if rt.data_class else NOBODY))


def not_said(hub) -> list[str]:
    """The types for which Standard can't be made here, by their labels (:func:`keep_in_step`): none, once it is there."""
    if not hub.pack or hub.record_type(TYPE) is None or hub.records.read(*STANDARD.split("/")) is not None:
        return []
    return sorted(hub.record_types_for_reading()[t].label for t in _others_than_now(hub, standard(hub)))


def keep(hub, actor: dict | None = None) -> None:
    """The type of permission specifications and Standard, in every organization, in one transaction. When the hub opens, and after an
    install or an upgrade. Idempotent."""
    from . import specifications
    if not hub.pack:
        return
    kind, actor = specifications.KINDS[TYPE], approved.by_nova(actor)
    with hub._definitions_change():   # which ends by putting Standard in step
        if hub.setup_type() is None:
            hub._setup_space_ready(actor)
        approved.keep_types(hub, actor, [(TYPE, specifications.source_here(hub, kind, specifications.free_key(hub, kind)), {
            "id": SCHEME, "name": "Permission specifications", "description": "Who may do what with each type of record. Nova keeps them."})],
            lists=lambda scheme: ())


def keep_in_step(hub, exits: dict[str, list[str]] | None = None) -> None:
    """Standard says what the types and the lists say, at the end of a change to them and in its transaction. Nova writes it: what it says
    was approved where it was changed. A first one that would say anything else is not made, and that stops neither the change nor the start of
    Nova: a type goes on by its scheme, and it is tried again at the next change and the next start.

    ``exits``: the own lists of the exits as they were before the change (``Hub.exit_lists``), at the change's end. The open work goes by them as by
    Standard's lines, and whoever has some of both is told once."""
    was = _put_in_step(hub) if hub.pack and hub.record_type(TYPE) is not None else []
    _new_version(hub, STANDARD, was, hub.exits_changed(exits) if exits is not None else {})


def _put_in_step(hub) -> list[dict]:
    """What :func:`keep_in_step` writes. The lines that held until now, where there are others now; else none."""
    from . import specifications
    _keep_unsaid(hub)
    before = specifications.says(hub, STANDARD)
    _keep_lists(hub, before)
    lines = standard(hub)
    if before is not None and before["lines"] == lines:
        return []
    held = in_force(hub, STANDARD)
    if hub.records.read(*STANDARD.split("/")) is None:
        if other := _others_than_now(hub, lines):
            log.error("the permission specification %s was not made: it would not say who may do what as it is now, for %s", STANDARD, ", ".join(other))
            return []
        approved.put(hub, [(TYPE, STANDARD.split("/")[1], {"name": "Standard", "about": MADE, "lines": lines})])
    else:
        approved.put_again(hub, STANDARD, {"lines": lines}, KEPT)
    hub._defs.pop(("permission lines",), None)
    if (now := hub.records.read(*STANDARD.split("/"))) is None:   # (gone where another process has ended the upgrade this is part of: its end says so)
        return []
    hub.db.data_classes.update({"_id": SCHEME}, {"$set": {"in_step": now["meta"]["versionId"]}})   # (another process reads it anew)
    return held


def _keep_unsaid(hub) -> None:
    """The scheme of each type that names none (``schema.unsaid_scheme``), made with nobody on its lists: Standard has its line, the
    type's Access tab changes it, and an agent is put on it as on any restricted one."""
    for t, rt in hub.record_types_for_reading().items():
        if rt.data_class == schema.unsaid_scheme(t) and hub.db.data_classes.get(rt.data_class) is None:
            hub.db.data_classes.insert({"_id": rt.data_class, "id": rt.data_class, "name": rt.plural,   # (``made_by``: no overlay declares it)
                                        "description": f"The {rt.label} records.", "module": "", "made_by": ""})


def _new_version(hub, ref: str, was: list[dict], exits: dict[str, list[str]] | None = None) -> None:
    """Another version of ``ref`` is in force, whose lines were ``was`` (none: the one that was), or, with Standard's, ``exits`` have other lists
    of their own than these: the open work of whoever may not finish it by what holds now goes to others."""
    from .reach import Reach
    if (was or exits) and getattr(hub, "engine", None) is not None:   # (none yet: the hub is opening)
        hub._request_forgets()
        now = in_force(hub, ref)
        hub.lists_changed(Reach(hub, None).going_by(ref), was or now, now, exits=exits)


def counts_whole(move):
    """``Hub._move_record``, where the record is a specification: approved or retired, its lists are written in the same transaction, as those of
    a change to a definition are, and whoever's credentials reach further than who gave them loses them."""
    @functools.wraps(move)
    def made(hub, actor: dict, ref: str, to: str, *args, **how):
        if ref.partition("/")[0] != TYPE:
            return move(hub, actor, ref, to, *args, **how)
        with hub._definitions_change():
            was = in_force(hub, ref)
            out = move(hub, actor, ref, to, *args, **how)
            if to in (approved.IN_FORCE, approved.RETIRED):
                hub._request_forgets()   # (what was in force was read to check the move)
                keep_in_step(hub)
                hub.reach_sweep(actor, "who may do what was changed")
            if to == approved.IN_FORCE:   # (one that a space follows is not retired)
                _new_version(hub, ref, was)
            return out
    return made


def _keep_lists(hub, standard_says: dict | None) -> None:
    """The lists of every other specification are, with the authorizer, what its lines say now: where who is on one is asked. Those of a line
    that is no longer there are taken away."""
    for kept in ("specification lines", "permission specifications", "lists said in a word", "field lines"):
        hub._defs.pop((kept,), None)
    for write in (False, True):
        hub._defs.pop(("fields limited", write), None)
    found = field_lines.naming_fields({STANDARD: standard_says, **{ref: {"lines": x} for ref, x in said(hub).items()}})
    hub._defs[("field lines",)], hub._defs[("fields somewhere",)] = found, bool(found)
    row = hub.db.data_classes.get(SCHEME)
    if row is not None and bool(row.get("has_fields")) != bool(found):
        hub.db.data_classes.update({"_id": SCHEME}, {"$set": {"has_fields": bool(found)}})
    if not found and not others(hub):
        return
    want = {(f"scheme:{sid}", rel, f"group:{g}#member") for sid, (_, line) in named_lists(hub).items()
            for a, rel in LINE_RELATIONS.items() if isinstance(line.get(a), list) for g in line[a]}
    want |= field_lines.lists(hub)
    have = {tuple(t) for t in hub.authz.read() if t[0].startswith(f"scheme:{TYPE}/")}
    if want != have:
        hub.authz.delete(sorted(have - want))
        hub.authz.write(sorted(want - have))
        hub._defs.pop(("exit takers",), None)   # (the Move lists among them: ``Hub._taker_lists``)
