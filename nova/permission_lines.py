"""What a permission specification says (#682): for each type of record, which groups may view, create, edit, move, comment on, delete
and limit its records. It is one of the specifications of ``nova/specifications.py``: a record that is shared by name and counts once it
is approved.

* **Lines** (the field ``lines``): each names the types it is about and, for each of :data:`ACTS`, the groups on that list, or, in one
  word, the list it goes by (``"comment": "view"``: whoever may view). Types share a line.
* **A specification is written for one record specification** (the field :data:`LINK`, #785): it says which types need a line, and it never
  gives, takes or changes access: nothing that answers who may do what reads it. One that is made or changed names it (:func:`problems`); one
  from before is given it when Nova opens (:func:`name_record_specifications`).
* **A field** may be read and changed by fewer (``fields``, ``nova/field_lines.py``).
* **A type that no line names is closed:** nobody may do anything with its records, a policy owner no more than others
  (:data:`NOBODY`). A kind of a type follows the line of the nearest type above it that is named.
* **The lists themselves** are entries of the authorizer (``nova/authz.py``), as every list of groups is; a line says under which id
  (``lists``). They are asked there: ``PermissionsMixin.lists_for`` is where a type's line becomes the lists that hold.

**Standard** is Nova's own first one, for every space and for the records in none. It is written as any other is: on its page, by a policy
owner, and counts once a second one approves it. Its lists are its own. Nova makes the first one from the access schemes the types name (a
line for each, with the lists as they are then), and from then on a scheme says nothing of a record type: changing a type's scheme, or a
scheme's lists, changes no access to records. What Nova still writes into it, at the end of the change that brings it
(:func:`keep_in_step`):

* **a type that is new** and that no line covers gets a line, with the groups on its scheme's lists at that moment, else closed. One under a type
  that a line names goes by that line only where its scheme is that type's. One made here that names no scheme, with nobody to put on a list, gets
  none (:func:`_left_unnamed`): it is closed until a specification names it;
* **an overlay or a module that changes a scheme's lists** changes the lines made from that scheme (``from``) that the organization has not
  changed since (:func:`followed_by`);
* **a type that was renamed** goes on in its line under the new name.

Each line says from which scheme it was made (``from``, "" for none). Only Standard names types that are kept in no space, and it alone holds
the line of the permission specifications themselves, which nobody changes (``lists``: who writes them is no list of groups).

Records in no space, and whoever makes a space, go by the one the organization chose for them (:func:`usual`), Standard unless it did; a type
that is kept in no space goes by Standard always, as no other one may name it (:func:`held`).

**Any other** is written by a policy owner, on its page (``nova/web/permission_pages.py``), and counts once another approves it, as every
specification does. It is about what a space holds (:func:`in_spaces`). Only policy owners write one, themselves and never a model for them,
and they and the people who manage members read it (:func:`holds`); its name is told to whoever may see a space that follows it, or makes one.

An organization from before goes by its types' schemes until Standard is written: a first one (:func:`_others_than_now`), or one that Nova
kept in step with the schemes until now (a line of it says under which scheme its lists are, ``lists``). It is written whole or not at all,
and only when nobody may do more, or less, with any type than before (:func:`_answers_that_differ`); until then access goes on as it did,
and policy owners are told (``Hub.permissions_not_said``)."""
from __future__ import annotations

import functools
import logging
import threading
from types import SimpleNamespace

from . import acting, approved, field_lines, flows, remarks, schema, written_for
from .authz import LINE_RELATIONS, SCHEME_RELATIONS

log = logging.getLogger(__name__)

TYPE = "PermissionSpecification"
SCHEME = "permission-specifications"   # who may read and write one is no list of groups: :func:`holds`
OWNERS = f"scheme:{SCHEME}"
EVERYONE = "everyone"
WHO_WRITES = "Policy owners write permission specifications, in person, and whoever manages members may read them"
STANDARD = f"{TYPE}/standard"
ACTS = ("view", "create", "edit", "move", "comment", "delete", "limit")
LETS_IN = ACTS[:-1]   # whoever is on one of these lists may view too. Who may limit a record gets nothing else by it
USUAL = "usual_permission_specification"   # the setting that says :func:`usual`
COPIES = "permission_specification_copies"   # the setting that says which was copied from which (:func:`alike`)
AS_VIEW = "view"    # said of comments: whoever may view
SPACES_LIMIT = "edit"   # who may limit a space or a view, by Standard: whoever may edit it. Any other type's list has nobody on it until somebody is put there
NOBODY = "scheme:no lists"   # what holds for a type that is not named: no id of a scheme has a space in it, so nobody is ever on it
MADE = "What the organization's record types and access lists say: nobody may do more, or less, than before"
WRITTEN = "Who may do what in the spaces that follow it, and with records in no space"
WROTE = "Its lists are its own from now on: nobody may do more, or less, than before"
CHOSEN = "What was chosen for the new types when they were put in"
CHANGED_IN_PLACE = "A type is new, or has a new name, or what it was made from changed"
CHANGE_THERE = f"Who may do what with records is changed in the permission specification Standard now: /records/{STANDARD}"
KEPT = "Kept in step with the organization's record types and access lists"

LINK, RECORD_SPECS, STANDARD_RECORDS = written_for.LINK, written_for.RECORD_SPECS, written_for.STANDARD_RECORDS   # (shared with the two other kinds)
linked, types_of, unlisted = written_for.linked, written_for.types_of, written_for.unlisted
NAMED = "Upgrade: names the record specification whose types its lines are for. Who may do what does not change."
FIELDS = (written_for.FIELD,
          {"name": "lines", "type": "json", "label": "Who may do what", "show": False, "help": "a line for the types that share their lists; "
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
    """Whether ``where`` (a record or its ``Type/id``) is Standard itself, which nobody deletes; nor edits or moves it while Nova keeps it in step."""
    return STANDARD == (where if isinstance(where, str) else f"{where.get('resourceType')}/{where.get('id')}" if isinstance(where, dict) else None)


def in_spaces(hub) -> list:
    """Those types (:func:`held`) of which there are records: what a specification is about, by label."""
    types = hub.record_types()
    return sorted((types[t] for t in held(hub) if t in types and not types[t].abstract), key=lambda rt: (rt.label.casefold(), rt.id))


def nameable(hub, ref: str | None = None) -> dict:
    """The types a line may name: those (:func:`in_spaces`), and the ones above them, which stand for every kind of theirs. Of Standard, every
    type, the retired ones too: the records that are kept in no space go by it."""
    if ref == STANDARD:
        return {t: rt for t, rt in hub.record_types_for_reading().items() if t != TYPE}
    types = hub.record_types()
    return {t: types[t] for rt in in_spaces(hub) for t in (rt.id, *rt.ancestors) if t in types}


def scope(hub, ref: str | None = None) -> list:
    """The types whose records a specification is about, by label: what a space holds, and for Standard every type."""
    if ref != STANDARD:
        return in_spaces(hub)
    return sorted((rt for t, rt in nameable(hub, ref).items() if not rt.abstract), key=lambda rt: (rt.label.casefold(), rt.id))


def copy_of(hub, ref: str, records: str | None = None) -> list[dict]:
    """The lines of the specification ``ref`` as it is in force, to begin another with: of what a space holds, and no more. ``records``: the
    record specification the other is written for, whose types alone are taken, with what comes along with them (:func:`unlisted`)."""
    from . import specifications
    said = written_for.said(hub, records)
    left = unlisted(hub, said) if said else lambda t: False
    may = {t for t in nameable(hub) if not left(t)}
    out = []
    for line in (specifications.says(hub, ref) or {}).get("lines") or []:
        line = {**{k: v for k, v in line.items() if k in ("types", "fields", *ACTS)}, "types": [t for t in line["types"] if t in may]}
        if "fields" in line:
            line["fields"] = {t: f for t, f in line["fields"].items() if not left(t)}
        if line["types"]:
            out.append(line)
    return out


# ------------------------------------------------------------------------------------------------ the record specification it is written for
def linkable(hub) -> bool:
    return written_for.linkable(hub, TYPE)


def records_named(hub) -> dict[str, str]:
    """The record specification that each specification in force names, by reference. Read once until a definition or a list changes, as its
    lines are (:func:`said`), so that asking it of every record costs no more."""
    from . import specifications
    return hub._worked_out(("records named",), lambda: {ref: to for ref in (STANDARD, *said(hub))
                                                        if (to := linked(specifications.says(hub, ref)))})


def written_against(hub, records: str) -> list[str]:
    """The permission specifications in force that name the record specification ``records``."""
    return written_for.written_against(hub, TYPE, records)


def name_record_specifications(hub) -> None:
    """When Nova opens: a specification from before it named a record specification is given one, as its next version and nothing else
    changed. Standard gets Nova's own first; any other the one that every space using it names, and none where they name none or several:
    it goes on as it did. Idempotent; never raises."""
    try:
        if not hub.pack or hub.db.in_transaction() or not linkable(hub):
            return
        for row in list(hub.db.records.find({"type": TYPE}, fields=["_id"])):
            ref = row["_id"]
            got = approved.in_force(hub, ref)
            if got is None or linked(got[0]["data"]) or not (to := _to_name(hub, ref)) or approved.in_force(hub, to) is None:
                continue
            with hub._definitions_change():
                _name(hub, ref, got[0]["data"], to)
    except Exception:  # noqa: BLE001 - the hub still opens; the next start tries again
        log.exception("permission specifications were not given their record specification")


def _to_name(hub, ref: str) -> str | None:
    from . import specifications
    if ref == STANDARD:
        return STANDARD_RECORDS
    if specifications.unjoined(hub):   # what spaces name is still to change (nova/specification_join.py)
        return None
    named_ = set()
    for space in specifications.spaces_using(hub, ref, gone_too=True):   # (a deleted one may come back)
        tid, _, rid = space.partition("/")
        rec = hub.records.read(tid, rid)
        if rec is not None:
            named_.add(specifications.named(hub.record_type(tid), rec, RECORD_SPECS) or STANDARD_RECORDS)
    return named_.pop() if len(named_) == 1 else None


def _name(hub, ref: str, said: dict, to: str) -> None:
    """``ref`` in force names ``to``, and so does a next version that somebody is writing, which stays as far from approval as it was."""
    tid, _, rid = ref.partition("/")
    value, now = {"reference": to}, hub.records.read(tid, rid)
    waits = now.get(approved.STATUS) != approved.IN_FORCE
    authors = sorted(hub.revision_authors(ref)) if waits else None

    def write(data: dict, *, put: bool, authors=None) -> None:
        rec = hub.records.update(tid, rid, data)
        hub._write_version(hub.record_type(tid), rec, approved.HUB, None, comment=NAMED, authors=authors)
        hub.track.append(approved.HUB, "record.updated", ref, data={"changed": [LINK], "upgrade": True,
                                                                    **({approved.PUT: hub._record_digest(rec)} if put else {})})
    write({**{k: v for k, v in {**said, LINK: value}.items() if v is not None}, "meta": now["meta"], approved.STATUS: approved.IN_FORCE}, put=True)
    if waits:
        again = hub.records.read(tid, rid)
        write({**now, **({} if linked(now) else {LINK: value}), "meta": again["meta"]}, put=False, authors=authors or None)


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
    """What is wrong with one that somebody writes, in words. What each line says is checked whole, however it came here: it may have been
    sent and not filled in on the page."""
    ref = f"{TYPE}/{rec.get('id')}"
    standard_ = ref == STANDARD
    if standard_ and not written(hub):
        return ["Nova keeps it in step with the access lists: it is not written by hand until then"]
    lines = rec.get("lines") or []
    if not isinstance(lines, list) or any(not isinstance(x, dict) or not isinstance(x.get("types"), list) or not x["types"] for x in lines):
        return ["each line names the types it is about"]
    may, groups, out = nameable(hub, ref), set(hub.group_names()), []
    records = linked(rec)
    out += written_for.problems(hub, TYPE, rec)
    held_ = in_force(hub, ref) if standard_ else []
    if standard_:   # what it names already stays sayable: a type or a group that is gone since
        groups |= {g for line in held_ for a in ACTS if isinstance(line.get(a), list) for g in line[a]}
        may |= {t: None for line in held_ for t in line["types"] if t != TYPE}
    types = hub.record_types_for_reading()
    label = lambda t: types[t].label if t in types else str(t)   # noqa: E731
    fixed = [line for line in held_ if line.get("lists") == SCHEME]
    if standard_ and [line for line in lines if "lists" in line or TYPE in line["types"]] != fixed:
        return ["who may read and write permission specifications is not changed"]
    lines = [line for line in lines if line not in fixed]
    named_ = [t for line in lines for t in line["types"]]
    out += [f"{label(t)} is not a type of record that is kept in a space" for t in dict.fromkeys(map(str, named_)) if t not in may]
    if not standard_ and records and linkable(hub) and written_for.said(hub, records) is not None:
        out += [f"{label(t)}: the record specification doesn't list this type" for t in _newly_unlisted(hub, ref, records, named_)]
    out += [f"{label(t)} is named twice" for t in dict.fromkeys(map(str, named_)) if named_.count(t) > 1]
    for line in lines:
        what = " and ".join(label(t) for t in line["types"][:2])
        out += [f"{what}: {k!r} is nothing a line says" for k in line if k not in ("types", "fields", *ACTS, *(("from",) if standard_ else ()))]
        if standard_ and line.get("from", "") not in {"", *(x.get("from", "") for x in held_)}:
            out.append(f"{what}: what a line was made from is not written by hand")
        for a in ACTS:
            said = line.get(a, [])
            if a == "comment" and said == AS_VIEW or a == "limit" and said == "edit":
                continue
            if not isinstance(said, list):
                out.append(f"{what}: say which groups may {VERBS[a]} them")
            else:
                out += [f"{what}: there is no group {g}" for g in said if g not in groups]
    out += field_lines.problems(hub, lines, held_ if standard_ else [])
    if not out and standard_:
        out += _closed_to_everyone(hub, held_, rec.get("lines") or [])
    if not out and rec.get(approved.STATUS) not in (None, approved.DRAFT, approved.RETIRED):   # (whoever looks at it, in whatever state)
        named_by = by_type_of(rec.get("lines") or [])
        opens = lambda said: any(reads(line) for t in hub.space_types() if (line := said(hub.record_type(t))) is not None)   # noqa: E731
        if not opens(named_by) and (not standard_ or opens(by_type_of(held_))):   # (Standard may have been written with nobody on it)
            spaces = " or ".join(schema.a_an(schema.mid_sentence(label(t))) for t in hub.space_types())
            out.append(f"say who may view {spaces}: nobody could open one that follows it")
    return out


def _newly_unlisted(hub, ref: str, records: str, named_: list) -> list[str]:
    """Of the types a draft names, those its record specification doesn't list and no version of it named before: a line that is there for
    one stays."""
    stored = hub.records.read(*ref.split("/", 1))
    before = [(stored or {}).get("lines") or [], in_force(hub, ref), *(x["lines"] for x in earlier(hub, ref, []).values())]
    had = {t for lines in before for line in lines for t in line.get("types") or []}
    return written_for.newly_unlisted(hub, records, named_, had)


def _closed_to_everyone(hub, was: list[dict], now: list[dict]) -> list[str]:
    """What Nova itself keeps for everyone to view (the groups, the members, Setup) stays so: without it, those who change how the
    organization works could lock themselves out of it. Record specifications too: a permission specification can't be written
    without one. Only closing them is refused: where not everyone views them, nothing is opened."""
    from .groups import GROUP_BASE
    before, after = by_type_of(was), by_type_of(now)
    setup = hub.setup_type()
    kept = [rt for t, rt in hub.record_types().items()
            if rt.is_a(GROUP_BASE) or rt.is_a(schema.MEMBER_BASE) or t == RECORD_SPECS or setup is not None and t == setup.id]
    return [f"everyone views {schema.mid_sentence(rt.plural)}: that is not changed"
            for rt in kept if EVERYONE in on(before(rt), "view") and EVERYONE not in on(after(rt), "view")][:FEW]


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
    lines, ref = rec.get("lines") or [], f"{TYPE}/{rec.get('id')}"
    closed = [schema.mid_sentence(rt.plural) for rt in unnamed(hub, lines, ref)]
    said = schema.counted(len(scope(hub, ref)) - len(closed), "type") + " of record"
    return [f"It says who may do what with {said}", *([f"closed to everybody: {', '.join(closed[:FEW])}" + (f" and {len(closed) - FEW} more" if len(closed) > FEW else "")]
                                                     if closed else []),
            *(x.removesuffix(".") for x in field_lines.left_open(hub, ref, lines))]


FEW = 6   # the types a line of words names

# ------------------------------------------------------------------------------------------------ comparing two
def compare(hub, was: list[dict], now: list[dict], ref: str | None = None) -> list[tuple[str, tuple, tuple, list]]:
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
    for rt in scope(hub, ref):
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


def unnamed(hub, lines: list[dict], ref: str | None = None) -> list:
    """The types (:func:`scope`) that no line is about: closed to everybody."""
    of = by_type_of(lines)
    return [rt for rt in scope(hub, ref) if of(rt) is None]


# ------------------------------------------------------------------------------------------------ what holds
def named(hub) -> dict[str, str] | None:
    """Each type that Standard names, and the lists its line gives (as the lists name themselves). None: there is no Standard yet, so a type
    goes by its scheme; none named: what there is of it is not in force."""
    from . import specifications
    said = specifications.says(hub, STANDARD)
    if said is None:
        return None if hub.records.read(*STANDARD.split("/")) is None else {}
    return by_type(said["lines"]) if in_step(said["lines"]) else _own(STANDARD, said["lines"])


def in_step(lines: list[dict]) -> bool:
    """Whether these lines of Standard are as Nova kept them in step with the schemes: they say under which scheme their lists are."""
    return any(line.get("lists") not in (None, SCHEME) for line in lines)


def written(hub) -> bool:
    """Whether Standard has lists of its own. Not before there is one, nor where it could not be written yet: a type goes by its scheme then.
    One that is not in force is as it was last written: nothing opens by it, and Nova writes nothing over it."""
    def work():
        if got := approved.in_force(hub, STANDARD):
            return not in_step(got[0]["data"]["lines"])
        return bool((hub.db.data_classes.get(SCHEME) or {}).get("written"))
    return hub.record_type_for_reading(TYPE) is not None and hub._worked_out(("standard written",), work)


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


def alike(hub, one: str | None, other: str | None, types) -> bool:
    """Whether the specifications ``one`` and ``other`` hold as one for records of ``types``: they are the same one, or copies that the
    upgrade made of one (``nova/specification_pick.py``) or one and its copy, and they still say the same about each of these types."""
    from . import specifications
    if one == other:
        return True
    copies = hub.db.get_setting(COPIES) or {}
    if not one or not other or copies.get(one, one) != copies.get(other, other):
        return False

    def says(ref: str, t: str) -> list[dict]:
        lines = (specifications.says(hub, ref) or {}).get("lines") or []
        return [{k: v for k, v in line.items() if k in ("fields", *ACTS)} for line in lines if t in line["types"]]
    return all(says(one, t) == says(other, t) for t in set(types))


def relation_in(hub, act: str, lists: str, rtype: str) -> str:
    """Under which relation the authorizer has the list for ``act`` on records of the type ``rtype``, among ``lists`` (``scheme:<id>``): its own,
    or that of the list which the line names in a word. A line that says nothing of it, and the access lists, let whoever may view comment,
    whoever may edit a space or a view limit it, and nobody limit anything else."""
    said = hub._worked_out(("lists said in a word",), lambda: _in_a_word(named_lists(hub)))
    word = said.get(lists, {}).get(act, AS_VIEW if act == "comment" else SPACES_LIMIT if act == "limit" and limited_by_editors(hub, rtype) else act)
    return LINE_RELATIONS[word if isinstance(word, str) else act]


def _in_a_word(named_: dict[str, tuple[str, dict]]) -> dict[str, dict]:
    return {f"scheme:{sid}": {a: line[a] for a in ("comment", "limit") if a in line} for sid, (_, line) in named_.items()}


def _own(ref: str, lines: list[dict]) -> dict[str, str]:
    fixed = lambda line: ref == STANDARD and line.get("lists") == SCHEME   # noqa: E731
    return {t: f"scheme:{SCHEME if fixed(line) else lists_id(ref, n)}" for n, line in enumerate(lines) for t in line["types"]}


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
    # what a space specification names, and nobody's lists for a space that follows none (#791), however many specifications there are
    out = {ref: to for ref, rt, data in specifications.linked_spaces(hub) if (to := specifications.through(hub, rt, data, TYPE)) != usual(hub)}
    refs = [r for r in (STANDARD, *others(hub)) if r != usual(hub)] if others(hub) else []
    if not refs:
        return out
    rels = {t: f["rel"] for t in space_types(hub) if (f := specifications.fields_of(hub.record_type_for_reading(t)).get(TYPE))
            and specifications.SPACE not in specifications.fields_of(hub.record_type_for_reading(t))}
    if not rels:
        return out
    return {**out, **{r["from_ref"]: r["to_ref"] for r in hub.db.links.find({"to_ref": {"$in": refs}, "hand": {"$ne": True}}, fields=["from_ref", "to_ref", "rel"])
                      if rels.get(r["from_ref"].partition("/")[0]) == r["rel"]}}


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
    """The lists of every specification, by their id: which specification each is of, and its line. None of Standard while Nova keeps it in
    step: its lists are the schemes' then."""
    from . import specifications
    return {lists_id(ref, n): (ref, line) for ref in (*others(hub), STANDARD)
            for n, line in enumerate((specifications.says(hub, ref) or {}).get("lines") or []) if "lists" not in line}


def moot(hub) -> set[str]:
    """The schemes whose lists decide nothing: those of record types, which Standard says by its own lists. Not one that a field names."""
    if not written(hub):
        return set()
    types, fields, made = hub._worked_out(("classes in use",), hub._classes_in_use)
    return (set(types) | set(made)) - fields - {SCHEME}


def open_lines(hub, open_: set[str]) -> set[str]:
    """The lists of Standard that are as little restricted as the scheme they were made from: one that is open, and every type they are about
    still says it."""
    types = hub.record_types_for_reading()
    return {sid for sid, (ref, line) in named_lists(hub).items() if ref == STANDARD and line.get("from") in open_
            and all(t in types and types[t].data_class == line["from"] for t in line["types"])}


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


def of_their_own(hub, lines: list[dict]) -> list[dict]:
    """The lines of :func:`standard` with lists of their own, saying the same groups: each says from which scheme it was made, and keeps the order
    in which the organization wrote its Move list, by which work is taken. The line of the specifications themselves stays as it is."""
    movers = hub._taker_lists()[1]
    return [{**line, "from": SCHEME} if line["lists"] == SCHEME else
            {**{k: v for k, v in line.items() if k != "lists"}, "move": list(movers.get(line["lists"], [])), "from": line["lists"]} for line in lines]


def _answers_that_differ(hub, lines: list[dict]) -> list[str]:
    """The types with which somebody could do more, or less, by ``lines`` than by their schemes: for each type and each thing done with a record,
    who is on the list that holds now and who would be on the one that would hold. Everybody who is on one counts, however they were put there."""
    on_now: dict[tuple[str, str], set[str]] = {}
    for obj, rel, sub in hub.authz.read():
        if obj.startswith("scheme:"):
            on_now.setdefault((obj, rel), set()).add(sub)
    of, out = by_type_of(lines), []
    for t, rt in hub.record_types_for_reading().items():
        line, editors = of(rt), limited_by_editors(hub, t)
        for act in ACTS:
            word = AS_VIEW if act == "comment" else SPACES_LIMIT if act == "limit" and editors else act
            now = on_now.get((f"scheme:{rt.data_class}", LINE_RELATIONS[word]), set()) if rt.data_class else set()
            if line is None:
                then = set()
            elif line.get("lists") == SCHEME:
                then = on_now.get((OWNERS, LINE_RELATIONS[word]), set()) if rt.data_class == SCHEME else {""}
            else:
                said = line.get(act, AS_VIEW if act == "comment" else [])
                then = {f"group:{g}#member" for g in (line.get(said) if isinstance(said, str) else said) or []}
            if now != then:
                out.append(t)
                break
    return sorted(out)


def not_said(hub) -> list[str]:
    """The types for which Standard can't be written here, by their labels (:func:`keep_in_step`): none, once it is."""
    if not hub.pack or hub.record_type(TYPE) is None or written(hub):
        return []
    types, lines = hub.record_types_for_reading(), standard(hub)
    return sorted(types[t].label for t in {*_others_than_now(hub, lines), *_answers_that_differ(hub, of_their_own(hub, lines))})


def keep(hub, actor: dict | None = None) -> None:
    """The type of permission specifications and Standard, in every organization, in one transaction. When the hub opens, and after an
    install or an upgrade. Idempotent."""
    from . import specifications
    if not hub.pack:
        return
    kind, actor = specifications.KINDS[TYPE], approved.by_nova(actor)
    with hub._definitions_change():   # which ends by writing what is Nova's to write in Standard
        if hub.setup_type() is None:
            hub._setup_space_ready(actor)
        approved.keep_types(hub, actor, [(TYPE, specifications.source_here(hub, kind, specifications.free_key(hub, kind)), {
            "id": SCHEME, "name": "Permission specifications", "description": "Who may do what with each type of record. Nova keeps them."})],
            lists=lambda scheme: ())


# ------------------------------------------------------------------------------------------------ what Nova writes in it, at the end of a change
_local = threading.local()   # what there was when this thread's change to the definitions began


def _scheme_subjects(hub) -> dict[str, dict[str, set[str]]]:
    """Every access scheme's lists, as the authorizer has them: the groups on each."""
    out: dict[str, dict[str, set[str]]] = {}
    for obj, rel, sub in hub.authz.read():
        if obj.startswith("scheme:") and not obj.startswith(f"scheme:{TYPE}/") and sub.startswith("group:"):
            out.setdefault(obj[7:], {}).setdefault(rel, set()).add(sub[6:].partition("#")[0])
    return out


def before_change(hub) -> None:
    """Notes the types there are and what the schemes' lists say, as a change to the definitions begins."""
    _local.was = {"types": set(hub.record_types_for_reading()), "schemes": _scheme_subjects(hub)} if written(hub) else None


def changed_by_hand(hub, sid: str) -> None:
    """A person's own change to the lists of a scheme, which are about fields: no line of Standard follows it."""
    if was := getattr(_local, "was", None):
        was["schemes"][sid] = _scheme_subjects(hub).get(sid, {})


def _list_of(lists: dict[str, set[str]], act: str, editors: bool):
    if act == "comment":
        return AS_VIEW
    if act == "limit" and editors:
        return SPACES_LIMIT
    return sorted(lists.get(LINE_RELATIONS[act], ()))


def line_from(hub, types: list[str], sid: str, lists: dict[str, set[str]]) -> dict:
    """A line for ``types``, with the groups that ``lists`` (by relation) have: closed where the scheme names nobody, or there is none."""
    editors = limited_by_editors(hub, types[0])
    return {"types": sorted(types), **{a: _list_of(lists, a, editors and bool(sid)) for a in ACTS}, "from": sid}


def new_lines(hub, lines: list[dict], types: dict, lists: dict[str, dict[str, set[str]]]) -> list[dict]:
    """The lines that the new types ``types`` (by id) need: for each that no line covers, its own, by the lists of its scheme. A type under
    one that a line names goes by that line where its scheme is that of the type it is under (one it does not name is); one whose scheme is
    another never does, whatever the line says. Types that share a scheme share the line that is made for them."""
    out, made = [*lines], {}
    for t, rt in sorted(types.items(), key=lambda kv: (len(kv[1].ancestors), kv[0])):
        named_ = {x for line in out for x in line["types"]}
        above = next((a for a in (t, *rt.ancestors) if a in named_), None)
        if above == t or rt.abstract and not rt.data_class or above is not None and rt.data_class in (
                over.data_class for a in (above, *rt.ancestors[:1]) if (over := types.get(a) or hub.record_type_for_reading(a)) is not None):
            continue
        if above is None and _left_unnamed(hub, t, rt, lists):
            continue
        at = (rt.data_class or "", limited_by_editors(hub, t))
        if at in made:
            out[made[at]] = {**out[made[at]], "types": sorted([*out[made[at]]["types"], t])}
        else:
            made[at] = len(out)
            out.append(line_from(hub, [t], at[0], lists.get(at[0], {})))
    return out


def _left_unnamed(hub, tid: str, rt, lists: dict) -> bool:
    """Whether a new type is in no line: it names no scheme, nobody is on the lists of the one it has for that, and it was made here, on the
    organization's own pages. What a module or an organization's pack brings has its line as it is put in."""
    if rt.data_class not in {schema.unsaid_scheme(t) for t in (tid, *rt.ancestors)} or any((lists.get(rt.data_class) or {}).values()):
        return False
    versions = hub.db.type_versions.find({"type_id": tid}, fields=["module"])
    return bool(versions) and not any(x.get("module") for x in versions) and not hub.db.events.exists({"subject": f"type:{tid}", "action": "type.installed"})


def _only_proposed(hub, tid: str) -> bool:
    """Whether no version of the type ever came into force. One that is tried out with the others of a change (``Hub._as_if_in_force``) is as if in
    force then, and nobody approved it."""
    return not hub.db.type_versions.exists({"type_id": tid, "status": {"$in": ["active", "retired"]}, "approved_at": {"$ne": None}})


def on_coming(hub, tid: str | None, act: str) -> set[str]:
    """The groups that may ``act`` on records of the type ``tid`` once it is in force, while it is only proposed: Standard then gets a line for it
    (:func:`new_lines`). Said beforehand, never asked of what somebody may do: nobody for a type that is in force, whose lines say it."""
    rt = hub.record_type(tid) if tid else None
    if rt is None or not written(hub) or not _only_proposed(hub, tid):
        return set()
    return on(by_type_of(new_lines(hub, in_force(hub, STANDARD), {tid: rt}, _scheme_subjects(hub)))(rt), act)


def followed_by(lines: list[dict], was: dict, now: dict, under: dict | None = None) -> tuple[list[dict], list[tuple[dict, bool]]]:
    """``lines`` once the lists of the schemes are ``now`` and no longer ``was``: a line made from a scheme whose lists changed takes them, unless the
    organization changed the line since, when it stays. ``under``: what the lists were before under the schemes' names of now, where one was
    given another's lists with its name (:func:`_keep_written`): a line made from either had not been changed. Returns the lines, and each line
    it was about with whether it changed."""
    out, about = [], []
    for line in lines:
        sid = line.get("from")
        b = now.get(sid, {})
        had = [x.get(sid, {}) for x in (was, was if under is None else under)]
        if not sid or sid == SCHEME or all(a == b for a in had):
            out.append(line)
            continue
        said = [act for act in ACTS if isinstance(line.get(act), list)]
        takes = any(all(set(line[act]) == a.get(LINE_RELATIONS[act], set()) for act in said) for a in had)
        if takes:
            line = {**line, **{act: [*(g for g in line[act] if g in b.get(LINE_RELATIONS[act], set())),
                                     *sorted(b.get(LINE_RELATIONS[act], set()) - set(line[act]))] for act in said}}
        out.append(line)
        about.append((line, takes))
    return out, about


def _renamed(hub, lines: list[dict]) -> list[dict]:
    """A type that has another name now is named by it, beside the old one while there is still a type by that. The line that named it by the old
    name is the one that holds: one that the new name got in the meantime names it no more."""
    types = hub.record_types_for_reading()
    come = {now for line in lines for t in line["types"] if (now := hub.renamed_type(t)) != t}

    def names(line):
        out, carried = [], {hub.renamed_type(t) for t in line["types"] if hub.renamed_type(t) != t}
        for t in line["types"]:
            now = hub.renamed_type(t)
            if now == t and t in come - carried:
                continue
            out += [x for x in ((t, now) if now != t and t in types else (now,)) if x not in out]
        return out
    out, moved = [], []
    for line in lines:
        new = {**line, "types": names(line), **({"from": hub.renamed_scheme(line["from"])} if line.get("from") else {})}
        stays = {}
        for t, said in (new.pop("fields", None) or {}).items():   # what is said of a type's fields goes where the type goes
            now = hub.renamed_type(t)
            if now == t and (t in new["types"] or t not in line["types"]):
                stays[t] = said
            else:
                moved += [(x, said) for x in dict.fromkeys((t, now) if now != t and t in types else (now,))]
        out.append({**new, **({"fields": stays} if stays else {})})
    return _saying(hub, [line for line in out if line["types"]], moved)


def _saying(hub, lines: list[dict], fields: list[tuple[str, dict]]) -> list[dict]:
    """``lines`` saying ``fields`` (``(type, {name: entry})``) too, each on the line that holds for its type: where a field is said twice, only
    the groups both say. What is said of a type that no line holds, as one that is gone, goes with it."""
    types, out = hub.record_types_for_reading(), [dict(x) for x in lines]
    for t, said in fields:
        at = next((x for x in out if t in x["types"]), None) or (by_type_of(out)(types[t]) if t in types else None)
        if at is None:
            continue
        mine = dict((at.get("fields") or {}).get(t) or {})
        for name, entry in said.items():
            was = mine.get(name) or {}
            mine[name] = {**was, **{k: [g for g in v if g in was[k]] if k in was else v for k, v in entry.items()}}
        at["fields"] = {**(at.get("fields") or {}), t: mine}
    return out


def _said_of_fields(lines: list[dict]) -> list[tuple[str, dict]]:
    return [(t, said) for line in lines for t, said in (line.get("fields") or {}).items()]


def _write(hub, lines_of, why: str) -> list[dict]:
    """Standard's lines in force are ``lines_of`` them from now on, and so are those of a next version that somebody is writing, which stays as
    far from approval as it was. The lines that held until now, where there are others; else none."""
    got = approved.in_force(hub, STANDARD)
    if got is None or (lines := lines_of(got[0]["data"]["lines"])) == got[0]["data"]["lines"]:
        return []
    tid, _, rid = STANDARD.partition("/")
    draft = hub.records.read(tid, rid)
    draft = None if draft.get(approved.STATUS) == approved.IN_FORCE else draft
    # what is in force says what it said, whatever the version being written says by now: only its lines are other ones
    said = {f["name"]: got[0]["data"].get(f["name"]) for f in hub.record_type(tid).fields
            if f["name"] != approved.STATUS and (f["name"] in got[0]["data"] or f["name"] in draft)} if draft else {}
    approved.put_again(hub, STANDARD, {**said, "lines": lines}, why)
    if draft:
        with hub.db:
            rec = hub.records.update(tid, rid, {**hub.records.read(tid, rid), **draft, "lines": lines_of(draft.get("lines") or [])})
            hub._write_version(hub.record_type(tid), rec, approved.HUB, None, comment=why)
            hub.track.append(approved.HUB, "record.updated", STANDARD, data={"changed": ["lines"]})
    return got[0]["data"]["lines"]


def standard_link(hub) -> dict:
    """What Standard says of its record specification, where there is one to name."""
    return {LINK: {"reference": STANDARD_RECORDS}} if linkable(hub) else {}


def keep_in_step(hub, exits: dict[str, list[str]] | None = None, ended: bool = False) -> None:
    """What Nova writes in Standard, at the end of a change and in its transaction (the module says what). One that is not written yet is kept in
    step with the types and the lists, and written as soon as nobody would do more, or less, by it; what stops that stops neither the change
    nor the start of Nova.

    ``exits``: the own lists of the exits as they were before the change (``Hub.exit_lists``), at the change's end. The open work goes by them as by
    Standard's lines, and whoever has some of both is told once. ``ended``: this is the end of the change that :func:`before_change` noted."""
    was = []
    if hub.pack and hub.record_type(TYPE) is not None:
        was = _put_in_step(hub, getattr(_local, "was", None) if ended else None)
    if ended:
        _local.was = None
    _new_version(hub, STANDARD, was, hub.exits_changed(exits) if exits is not None else {})


def say_what_came(hub) -> None:
    """:func:`keep_in_step` in the middle of a change to the definitions, before the records that its parts ship are written: each is asked
    who may read it, so Standard has its line for a type that came with the change. What comes after is noted from here."""
    if not hub.pack or hub.record_type(TYPE) is None:
        return
    change = getattr(_local, "was", None)
    _new_version(hub, STANDARD, _put_in_step(hub, change))
    if change is not None:
        before_change(hub)


def _forget(hub) -> None:
    for kept in ("permission lines", "standard written", "permission specifications", "classes in use", "exit takers"):
        hub._defs.pop((kept,), None)


def _noted(hub) -> None:
    """Another process reads Standard anew."""
    _forget(hub)
    if now := hub.records.read(*STANDARD.split("/")):
        hub.db.data_classes.update({"_id": SCHEME}, {"$set": {"in_step": now["meta"]["versionId"], "written": written(hub)}})


def _put_in_step(hub, change: dict | None) -> list[dict]:
    """What :func:`keep_in_step` writes. The lines that held until now, where there are others now; else none."""
    from . import specifications
    _keep_unsaid(hub)
    _forget(hub)
    if written(hub):
        return _keep_written(hub, change)
    _keep_lists(hub)
    record = hub.records.read(*STANDARD.split("/"))
    got = approved.in_force(hub, STANDARD)
    had = got[0]["data"]["lines"] if got else (record or {}).get("lines") or []
    lines = _saying(hub, standard(hub), _said_of_fields(had))   # nothing Nova writes takes a limit off a field
    other = _others_than_now(hub, lines)
    own = of_their_own(hub, lines)
    if not other and not (other := _answers_that_differ(hub, own)):
        if record is None:
            approved.put(hub, [(TYPE, STANDARD.split("/")[1], {"name": "Standard", "about": WRITTEN, **standard_link(hub), "lines": own})])
        else:
            approved.put_again(hub, STANDARD, {"about": WRITTEN, "lines": own}, WROTE)
        _noted(hub)
        _keep_lists(hub)
        _forget(hub)
        return []   # nobody may do more, or less: no work changes hands
    log.error("the permission specification %s was not written: it would not say who may do what as it is now, for %s", STANDARD, ", ".join(other))
    if record is None:
        return []
    said = approved.in_force(hub, STANDARD)
    if said is not None and said[0]["data"]["lines"] == lines:
        return []
    held = in_force(hub, STANDARD)
    approved.put_again(hub, STANDARD, {"lines": lines}, KEPT)
    _noted(hub)
    _keep_lists(hub)
    if hub.records.read(*STANDARD.split("/")) is None:   # (gone where another process has ended the upgrade this is part of: its end says so)
        return []
    return held


def _keep_unsaid(hub) -> None:
    """The scheme of each type that names none (``schema.unsaid_scheme``), made with nobody on its lists: Standard has its line,
    which is changed there, and an agent is put on it as on any restricted one."""
    for t, rt in hub.record_types_for_reading().items():
        if rt.data_class == schema.unsaid_scheme(t) and hub.db.data_classes.get(rt.data_class) is None:
            hub.db.data_classes.insert({"_id": rt.data_class, "id": rt.data_class, "name": rt.plural,   # (``made_by``: no overlay declares it)
                                        "description": f"The {rt.label} records.", "module": "", "made_by": ""})


def _keep_written(hub, change: dict | None) -> list[dict]:
    """:func:`_put_in_step`, of a Standard with lists of its own."""
    types = hub.record_types_for_reading()
    new, lists, about = {}, {}, []
    if change is not None:
        lists = _scheme_subjects(hub)
        had = change["types"] | {hub.renamed_type(t) for t in change["types"]}
        new = {t: rt for t, rt in types.items() if t not in had}

    def lines_of(lines):
        lines = _renamed(hub, lines)
        if change is None:
            return lines
        schemes = {**change["schemes"], **{hub.renamed_scheme(sid): got for sid, got in change["schemes"].items()}}
        lines, found = followed_by(lines, schemes, lists, change["schemes"])
        about.extend(found)
        return new_lines(hub, lines, new, lists)
    held = _write(hub, lines_of, CHANGED_IN_PLACE)
    if stands := sorted({t for line, takes in about if not takes for t in line["types"]}):
        hub.track.append(approved.HUB, "access.warned", STANDARD, data={"warnings": [_stands(hub, stands)]})
    if held:
        _noted(hub)
    _keep_lists(hub)
    _forget(hub)
    return held


def _stands(hub, types: list[str]) -> str:
    names = hub._review_labels()
    said = ", ".join(sorted((names.get(t, t) for t in types), key=str.casefold))
    return f"Standard's line for {said} was changed here, so it stays as it is"


def line_words(hub, line: dict) -> str:
    """What a line says, in a sentence."""
    groups = hub.group_names()
    said = [f"{a} {', '.join(groups.get(g, g) for g in line[a])}" for a in ACTS if a != "comment" and isinstance(line.get(a), list) and line[a]]
    return "; ".join(said) or "closed to everybody"


def would(hub, sources: list[str], added=(), removed=()) -> list[str]:
    """What Standard would say once the record types of ``sources`` (their texts) are in force and the schemes' lists have the entries ``added`` and
    no longer ``removed``, in sentences for whoever approves that. Nothing while Nova keeps it in step."""
    if not written(hub):
        return []
    lines, about, new, raws, after = _coming(hub, sources, added, removed)
    names = hub._review_labels()
    out = []
    for line, takes in about:
        of = ", ".join(sorted((names.get(t, t) for t in line["types"]), key=str.casefold))
        out.append(f"Standard's line for {of} takes the change: {line_words(hub, line)}" if takes else _stands(hub, line["types"]))
    for tid, rt in sorted(new.items()):
        line = by_type_of(after)(rt)
        if line is None:
            continue
        label = raws[tid].get("label") or tid
        if tid in line["types"]:
            out.append(f"Standard gets a line for {label}: {line_words(hub, line)}")
        else:
            of = ", ".join(sorted((names.get(t) or raws.get(t, {}).get("label") or t for t in line["types"]), key=str.casefold))
            out.append(f"{label} goes by Standard's line for {of}: {line_words(hub, line)}")
    return out


SUGGESTED = tuple(a for a in ACTS if a != "comment")   # what a suggested line says: who comments is whoever may view


def suggested(hub, sources: list[str], added=()) -> dict[str, dict]:
    """The line suggested for each new record type of ``sources`` (their texts), by id, as whoever puts them in is shown it to take, change
    or leave out: ``{"label", "lists": {act: [groups]}}``. From the lists as they would be with the entries ``added``. None while Nova keeps
    Standard in step, nor for a type without records."""
    if not written(hub):
        return {}
    _, _, new, raws, after = _coming(hub, sources, added, ())
    out = {}
    for tid, rt in sorted(new.items()):
        if rt.abstract or raws[tid].get("part_of") or (line := by_type_of(after)(rt)) is None:
            continue
        out[tid] = {"label": raws[tid].get("label") or tid,
                    "lists": {a: sorted(got) if isinstance(got := line.get(a), list) else [] for a in SUGGESTED}}
    return out


def say_new(hub, actor: dict, chosen: dict[str, dict[str, list[str]]], cause: int) -> None:
    """Writes in Standard, within the change that brings them, the lines ``chosen`` (``{type: {act: [groups]}}``) for new types that are not to go by
    the lists that were suggested: a line of each one's own, made from no scheme. One with no group on any list is closed."""
    if not chosen:
        return
    say_what_came(hub)
    if found := new_problems(hub, chosen):
        from .hub import Invalid
        raise Invalid("; ".join(found), found)
    lines = _with_chosen(hub, chosen)
    was = in_force(hub, STANDARD)
    approved.put_again(hub, STANDARD, {"lines": lines}, CHOSEN)
    _noted(hub)
    _keep_lists(hub)
    _forget(hub)
    before_change(hub)
    hub.track.append(actor, "access.changed", f"policy:access:{STANDARD}", cause=cause,
                     data={"target": "lines", "id": STANDARD, "after": {t: {a: sorted(set(g)) for a, g in got.items()} for t, got in chosen.items()}})
    _new_version(hub, STANDARD, was)


def _with_chosen(hub, chosen: dict) -> list[dict]:
    """Standard's lines with one of its own for each type of ``chosen``. A space or a view whose Limit list names nobody is limited by
    whoever may edit it, as ever."""
    lines = []
    for line in in_force(hub, STANDARD):
        if types := [t for t in line["types"] if t not in chosen]:
            lines.append({**line, "types": types})

    def said(t: str, a: str, got: dict):
        if a == "comment":
            return AS_VIEW
        return SPACES_LIMIT if a == "limit" and not got.get(a) and limited_by_editors(hub, t) else sorted(set(got.get(a) or []))
    return lines + [{"types": [t], **{a: said(t, a, got) for a in ACTS}, "from": ""} for t, got in sorted(chosen.items())]


def new_problems(hub, chosen: dict) -> list[str]:
    """What Standard's own form would refuse of the lines ``chosen`` for new types, which are in force by now (or as if)."""
    return problems(hub, {**hub.records.read(*STANDARD.split("/", 1)), "lines": _with_chosen(hub, chosen)})


def _coming(hub, sources, added, removed) -> tuple:
    """For :func:`would` and :func:`suggested`: Standard's lines as they will be, what takes a change of a scheme's lists, the new types as far as
    lines ask of them, their texts, and the lines with theirs."""
    was = _scheme_subjects(hub)
    now = {sid: {rel: set(groups) for rel, groups in by.items()} for sid, by in was.items()}
    for entries, put in ((added, True), (removed, False)):
        for obj, rel, sub in entries:
            if obj.startswith("scheme:") and sub.startswith("group:"):
                groups = now.setdefault(obj[7:], {}).setdefault(rel, set())
                (groups.add if put else groups.discard)(sub[6:].partition("#")[0])
    lines = in_force(hub, STANDARD)
    types = hub.record_types_for_reading()
    lines, about = followed_by(lines, was, now)   # as they will be
    raws = {raw["id"]: raw for raw in (remarks.raw(s) for s in sources)
            if raw.get("id") not in types or lines and raw["id"] not in {t for x in lines for t in x["types"]} and _only_proposed(hub, raw["id"])}
    new = {}

    def read(tid: str):
        """A new type as far as :func:`new_lines` asks: what it is under, and its scheme."""
        if tid not in new:
            raw = raws[tid]
            up = raw.get("extends")
            over = read(up) if up in raws else types.get(up)
            new[tid] = SimpleNamespace(id=tid, abstract=raw.get("abstract"), ancestors=(over.id, *over.ancestors) if over else (),
                                       data_class=raw.get("scheme") or (over.data_class if over else schema.unsaid_scheme(tid)))
        return new[tid]

    for tid in raws:
        read(tid)
    return lines, about, new, raws, new_lines(hub, lines, new, now)


def _new_version(hub, ref: str, was: list[dict], exits: dict[str, list[str]] | None = None) -> None:
    """Another version of ``ref`` is in force, whose lines were ``was`` (none: the one that was), or, with Standard's, ``exits`` have other lists
    of their own than these: the open work of whoever may not finish it by what holds now goes to others."""
    from .reach import Reach
    if (was or exits) and getattr(hub, "engine", None) is not None:   # (none yet: the hub is opening)
        hub._request_forgets()
        now = in_force(hub, ref)
        hub.lists_changed(Reach(hub, None).going_by(ref), was or now, now, exits=exits)


def _space_counts(hub, move, actor: dict, ref: str, to: str, *args, **how):
    """A space specification that moves: where a space follows another permission specification from then on, the open work there of whoever
    may not finish it goes to others, and credentials that reach further than who gave them end."""
    from . import specifications
    with hub._definitions_change(), flows.watched(hub, actor):
        was = specifications.permissions_of(hub, ref)
        out = move(hub, actor, ref, to, *args, **how)
        if to in (approved.IN_FORCE, approved.RETIRED):
            hub._request_forgets()
            hub.reach_sweep(actor, "who may do what was changed")
            now = specifications.permissions_of(hub, ref)
            for space, old in was.items():
                if now.get(space) != old and getattr(hub, "engine", None) is not None:
                    hub.lists_changed(hub.kept_there(space), in_force(hub, old), in_force(hub, now[space]))
        return out


def counts_whole(move):
    """``Hub._move_record``, where the record is a specification: approved or retired, its lists are written in the same transaction, as those of
    a change to a definition are, and whoever's credentials reach further than who gave them loses them. A space specification says which
    permission specification its spaces follow, so it counts the same way."""
    @functools.wraps(move)
    def made(hub, actor: dict, ref: str, to: str, *args, **how):
        if ref.partition("/")[0] == "SpaceSpecification":   # (``specifications.SPACE``)
            return _space_counts(hub, move, actor, ref, to, *args, **how)
        if ref.partition("/")[0] != TYPE:
            return move(hub, actor, ref, to, *args, **how)
        with hub._definitions_change(), flows.watched(hub, actor):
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


def _keep_lists(hub) -> None:
    """The lists of every specification are, with the authorizer, what its lines say now: where who is on one is asked. Those of a line
    that is no longer there are taken away."""
    from . import specifications
    for kept in ("specification lines", "permission specifications", "lists said in a word", "field lines", "records named"):
        hub._defs.pop((kept,), None)
    for write in (False, True):
        hub._defs.pop(("fields limited", write), None)
    found = field_lines.naming_fields({STANDARD: specifications.says(hub, STANDARD), **{ref: {"lines": x} for ref, x in said(hub).items()}})
    hub._defs[("field lines",)], hub._defs[("fields somewhere",)] = found, bool(found)
    row = hub.db.data_classes.get(SCHEME)
    if row is not None and bool(row.get("has_fields")) != bool(found):
        hub.db.data_classes.update({"_id": SCHEME}, {"$set": {"has_fields": bool(found)}})
    named_ = named_lists(hub)
    hub._defs[("lists said in a word",)] = _in_a_word(named_)   # (read here already: whoever asks next reads nothing)
    want = {(f"scheme:{sid}", rel, f"group:{g}#member") for sid, (_, line) in named_.items()
            for a, rel in LINE_RELATIONS.items() if isinstance(line.get(a), list) for g in line[a]}
    want |= field_lines.lists(hub)
    have = {tuple(t) for t in hub.authz.read() if t[0].startswith(f"scheme:{TYPE}/")}
    if want != have:
        hub.authz.delete(sorted(have - want))
        hub.authz.write(sorted(want - have))
        hub._defs.pop(("exit takers",), None)   # (the Move lists among them: ``Hub._taker_lists``)
