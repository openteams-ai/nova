"""The upgrade of #785 that leaves a space naming its permission specification alone, which is written for a record specification. Run when a hub
opens, after permission specifications were given their record specification (``permission_lines.name_record_specifications``), so also for an
organization that was exported and is imported.

* **One permission specification for each pair** of permission and record specification that spaces use, deleted ones too, where the first
  does not name the second: "<its name> for <record specification's name>", with all its lines as they are (none for one that is not in force,
  by which nobody may do anything), in force by Nova. Standard keeps the record specification Standard, so its lines are copied too.
* **Nobody may do more or less, or nothing is changed.** :func:`table` is who is on each list that holds in each space and for a record in
  none, for every type and act and every field that has lists of its own, beside what ``specification_join.table`` says of types, workflows,
  screens and the left panel. It is worked out before and after, inside the one transaction. Where one answer differs, all of it is undone,
  the policy owners are told, and spaces go on naming both as before (``specifications.followed``). The next start tries again.
* **The field** that named a record specification is taken out of the types of spaces, and each space gets a version by Nova. A type of
  spaces with no field for a permission specification keeps it: its spaces go on following what they named, and the usual permission
  specification says who may do what in them.
"""
from __future__ import annotations

import logging

from . import approved, field_lines, permission_lines, permissions, remarks, schema, specification_join
from . import specifications as specs
from .specification_join import Differs

log = logging.getLogger(__name__)
WHY = "Upgrade: names one specification, the permission specification, which is written for the record specification. Nothing it holds changes."
TAKE_OUT = "Upgrade: a space names its permission specification alone."
DONE, NOT_DONE = "organization.spaces_name_one", "organization.spaces_not_one"
SAID = "spaces_not_one"   # the setting that keeps what was last said of why not, so that it is said once
TITLE, NOT_TITLE = "A space now names one specification", "Spaces could not be upgraded to name one specification"
ENDED = ("A space names a permission specification, which says its record specification too. Until now whoever edits a space could give it "
         "another record specification: that ends. A policy owner proposes another permission specification for the space, and another one "
         "approves it. Nobody may do more, or less, than before.")


def join(hub) -> bool:
    """Upgrade an organization whose types of spaces still name a record specification. Whether a space names one specification now.
    Idempotent; never raises."""
    try:
        if not hub.pack or specs.picks_one(hub) or specs.unjoined(hub) or hub.db.in_transaction():
            return specs.picks_one(hub)   # (before the two others are read into record specifications, that says why not)
        if why := cannot(hub):
            raise Differs(why)
        with hub._definitions_change():
            before = table(hub)
            made = _apply(hub)
            hub._defs_reset()
            permission_lines._keep_lists(hub)   # the lists of the new ones, which the table asks
            after = table(hub)
            if differ := differences(before, after):
                raise Differs(differ)
            seq = hub.track.append(approved.HUB, DONE, _organization(hub), data={"upgrade": True, **made})
            hub._tell_approvers(approved.HUB, seq, set(), TITLE, ENDED, f"/records/{permission_lines.TYPE}")
            hub.db.del_setting(SAID)
        return True
    except Exception as exc:  # noqa: BLE001 - the hub still opens and reads both as before; the next start tries again
        hub._defs_reset()
        lines = exc.lines if isinstance(exc, Differs) else [f"it failed: {type(exc).__name__}: {exc}"]
        _say_why(hub, lines)
        return False


def _organization(hub) -> str:
    return f"organization:{(hub.pack.organization or {}).get('id', hub.pack.id)}"


def _say_why(hub, lines: list[str]) -> None:
    said = [x[:300] for x in lines[:40]]
    log.warning("Spaces still name a record specification beside their permission specification: %s", "; ".join(said))

    def tell():
        if hub.db.get_setting(SAID) == said:
            return
        bare = specification_join.without_refs(said)
        seq = hub.track.append(approved.HUB, NOT_DONE, _organization(hub), data={"differs": bare})
        hub._tell_approvers(approved.HUB, seq, set(), NOT_TITLE,
                            f"Nothing was changed, and everything works as before. Nova tries again when it next opens. Why: {'; '.join(bare[:10])}",
                            f"/records/{permission_lines.TYPE}")
        hub.db.set_setting(SAID, said)
    try:
        hub.db.atomic(tell)
    except Exception:  # noqa: BLE001 - it is in the server's log
        log.exception("why spaces were not upgraded could not be told")


def cannot(hub) -> list[str]:
    """Why the upgrade is not tried, or nothing."""
    if not permission_lines.linkable(hub):
        return ["the type of the permission specifications has no field for the record specification: the organization changed it"]
    return []


# ------------------------------------------------------------------------------------------------ what holds
def _types(hub) -> list:
    """The types whose records can be in a space: those that are in use, and those that there are records of."""
    live, known = hub.record_types(), hub.record_types_for_reading()
    there = set(hub.db.records.distinct("type"))
    return [known[t] for t in sorted(permission_lines.held(hub)) if t in known and not known[t].abstract and (t in live or t in there)]


def table(hub) -> dict[tuple, object]:
    """``specification_join.table``, and who may do what: by space (or ``"no space"``), type and act, and field with lists of its own, the
    members who may and whoever is on the list."""
    out = specification_join.table(hub)   # (which forgets what the request kept)
    members = [m for m in hub.members() if m.get("status") == "active" and m["kind"] != "automation"]
    on: dict[tuple[str, str], set[str]] = {}
    for obj, rel, sub in hub.authz.read():
        on.setdefault((obj, rel), set()).add(sub)
    held: dict[tuple, tuple] = {}

    def answer(lists: str, relation: str) -> tuple:
        if (lists, relation) not in held:
            held[lists, relation] = (frozenset(m["id"] for m in members if hub.can(m, relation, lists)), frozenset(on.get((lists, relation), ())))
        return held[lists, relation]

    types = _types(hub)
    limited = sorted({(t, name) for found in field_lines.lines(hub).values() for line in found for t, name, _ in field_lines.said_fields(line)})
    known = hub.record_types_for_reading()
    fields: dict[tuple, tuple] = {}
    for ref, space in [*specification_join._spaces(hub), ("no space", None)]:
        spec = specs.followed(hub, specs.PERMISSIONS, space) if space is not None else None
        for rt in types:
            of = spec or permission_lines.usual_for(hub, rt.id)
            lists = hub.lists_in(rt, of)
            for act in permission_lines.ACTS:
                out[ref, rt.id, act] = tuple(answer(lists, permission_lines.relation_in(hub, a, lists, rt.id))
                                             for a in (act, *permissions.ALSO.get(act, ())))
            for t, name in limited:
                if t in known and rt.is_a(t) and rt.field(name) is not None:
                    if (of, rt.id, name) not in fields:
                        groups = tuple((act, tuple(sorted(entry[act]))) for _, _, entry in field_lines.entries(hub, of, rt, name)
                                       for act in ("view", "change") if act in entry)
                        fields[of, rt.id, name] = (groups, *(frozenset(m["id"] for m in members if field_lines.admits(hub, m, of, rt, name, write))
                                                             for write in (False, True)))
                    out[ref, rt.id, "field", name] = fields[of, rt.id, name]
    return out


def differences(before: dict, after: dict) -> list[str]:
    """Where two tables answer otherwise, each in a line: what is asked of, never who or a name."""
    return specification_join.differences(before, after)


# ------------------------------------------------------------------------------------------------ doing it
def _apply(hub) -> dict:
    spaces = specification_join._spaces(hub)
    plan = _plan(hub, spaces)
    if plan.new:
        approved.put(hub, [(permission_lines.TYPE, ref.partition("/")[2], data) for ref, data in plan.new.items()])
        hub.db.set_setting(permission_lines.COPIES, {**(hub.db.get_setting(permission_lines.COPIES) or {}), **plan.copies})
    had = _take_out_fields(hub)
    _point(hub, spaces, plan, had)
    return {"permission_specifications": sorted(plan.new)}


class _Plan:
    def __init__(self):
        self.new: dict[str, dict] = {}   # permission specification to make -> what it says
        self.copies: dict[str, str] = {}   # permission specification to make -> the one it is copied from
        self.of: dict[str, str] = {}   # space -> the permission specification it follows from then on, where that is another one


def _plan(hub, spaces) -> _Plan:
    plan, made = _Plan(), {}
    names = {str(r["data"].get("name")) for r in hub.db.records.find({"type": permission_lines.TYPE}, fields=["data"])}
    for space_ref, space in spaces:
        rt = hub.record_type(space["resourceType"])
        if specs.PERMISSIONS not in specs.fields_of(rt):   # it can name none: it goes on naming its record specification
            continue
        permission = specs.followed(hub, specs.PERMISSIONS, space)
        record = specs.named(rt, space, specs.RECORDS) or specs.default(hub, specs.RECORDS)
        if permission_lines.linked(specs.says(hub, permission)) == record:
            continue
        if (permission, record) not in made:
            made[permission, record] = _new(hub, plan, names, permission, record)
        plan.of[space_ref] = made[permission, record]
    return plan


def _new(hub, plan: _Plan, names: set[str], permission: str, record: str) -> str:
    """The permission specification for the spaces that named this pair, added to the plan."""
    tid, _, rid = permission.partition("/")
    said = specs.says(hub, permission)

    def name_of(ref: str, data: dict | None) -> str:
        stored = data or hub.records.read(*ref.split("/", 1))
        return str((stored or {}).get("name") or ref.partition("/")[2])
    first, second = name_of(permission, said), name_of(record, specs.says(hub, record))
    name = base = f"{first} for {second}"[:96]
    n = 2
    while name in names:
        name, n = f"{base} {n}", n + 1
    names.add(name)
    ref, n = f"{tid}/{rid}-2", 3
    while ref in plan.new or hub.records.read(*ref.split("/", 1)) is not None:
        ref, n = f"{tid}/{rid}-{n}", n + 1
    lines = [] if said is None else _lines(hub, permission, said.get("lines") or [])
    about = f"Made by the upgrade from {first}, for spaces that used it with the record specification {second}."
    if said is None:
        about += " That one was not in force, so this one lets nobody do anything."
    plan.copies[ref] = permission
    plan.new[ref] = {"name": name, "about": about, permission_lines.LINK: {"reference": record}, "lines": lines}
    return ref


def _lines(hub, ref: str, lines: list[dict]) -> list[dict]:
    """The lines of ``ref`` as another specification says them. Standard also says what no other may: what holds for the specifications
    themselves and for types that no space holds, and what a line was made from."""
    if ref != permission_lines.STANDARD:
        return [dict(line) for line in lines]
    if not permission_lines.written(hub):
        raise Differs(["Standard is still kept in step with the access lists, and has no lists of its own to copy"])
    may = set(permission_lines.nameable(hub)) | {rt.id for rt in _types(hub)}
    out = []
    for line in lines:
        if line.get("lists") or permission_lines.TYPE in line["types"]:
            continue
        kept = {**{k: v for k, v in line.items() if k in ("fields", *permission_lines.ACTS)}, "types": [t for t in line["types"] if t in may]}
        if kept["types"]:
            out.append(kept)
    return out


def _named_in(f: dict) -> bool:
    target = f.get("target")
    return f.get("type") == "reference" and specs.RECORDS in (target if isinstance(target, list) else [target])


def _take_out_fields(hub) -> dict[str, list[dict]]:
    """The fields that name a record specification leave the types of spaces, and those above them that declare one. Returns, by type of
    spaces, those it had."""
    spaces = sorted(hub.space_types())
    stay = {t for t in spaces if specs.PERMISSIONS not in specs.fields_of(hub.record_type(t))}   # (they can name no other)
    had = {t: [f for k, f in specs.fields_of(hub.record_type(t)).items() if k == specs.RECORDS and t not in stay] for t in spaces}
    lines_of = lambda types: {*types, *(a for t in types for a in hub.record_type(t).ancestors)}   # noqa: E731
    above = lines_of([t for t in spaces if t not in stay]) - lines_of(stay)
    broken = set(hub.broken_types)
    table_, col = hub.KINDS["type"]
    for row in list(hub.db[table_].find({"status": "active"})):
        if row[col] not in above:
            continue
        doc = remarks.raw(row["source"])
        fields = doc.get("field") or []
        kept = [f for f in fields if not _named_in(f)]
        if len(kept) == len(fields):
            continue
        doc["field"] = kept
        n = hub._put_version(approved.HUB, "type", row[col], remarks.dumps(doc), TAKE_OUT, row.get("module") or "", None, "type.upgraded")
        hub.db.type_versions.set(f"{row[col]}@{n}", {"author": row["author"]})   # the rest is still theirs
    hub._defs_reset()
    if not specs.picks_one(hub):
        raise Differs(["a type of spaces would still name a record specification"])
    if bad := sorted(t for t in spaces if hub.record_type(t) is None or t in hub.broken_types and t not in broken):
        raise Differs([f"the type {t} would not be read without that field" for t in bad])
    return had


def _point(hub, spaces, plan: _Plan, had: dict) -> None:
    """Each space names the permission specification for its pair, and no record specification."""
    for ref, space in spaces:
        tid, _, rid = ref.partition("/")
        rt = hub.record_type(tid)
        gone = {f["path"].split(".")[0] for f in had[tid]}
        data = {k: v for k, v in space.items() if k not in gone}
        changed = sorted(gone & set(space))
        if ref in plan.of:
            f = specs.fields_of(rt)[specs.PERMISSIONS]
            data = schema.put(data, f["path"], {"reference": plan.of[ref]})
            changed.append(f["path"].split(".")[0])
        if data == space:
            continue
        rec = hub.records.update(tid, rid, data)
        hub._write_version(rt, rec, approved.HUB, None, comment=WHY)
        hub.track.append(approved.HUB, "record.updated", ref, data={"changed": sorted(changed), "upgrade": True})
