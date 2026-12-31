"""The upgrade of #791 that leaves a space naming one space specification, which names its record, workflow, screen and permission
specification. Run when a hub opens, after the upgrades of #785 (``specification_pick``, ``specification_split``), so also for an
organization of any age and one that was exported and is imported.

* **One space specification for each combination of the four** that a space follows, deleted spaces too, in force by Nova, named as its
  permission specification; two that would be named alike get the workflow and the screen specification in words. ``Standard`` names the
  four Standards and is always there.
* **A change that waits for approval goes along**: it asks for the space specification of what it would have made of the space, and whoever
  proposed it is still its writer.
* **Nobody may do more or less, or nothing is changed.** ``specification_pick.table`` (who may do what, and for every space the types,
  workflows, screens, left panel and what becomes of records) is worked out before and after, inside the one transaction. Where one answer
  differs, all of it is undone, the policy owners are told, and spaces go on naming the three as before (``specifications.followed``). The
  next start tries again.
* **The fields** that named the three leave the types of spaces, the field for the space specification comes in their place, and each space
  gets a version by Nova.
"""
from __future__ import annotations

import logging

from . import approved, limits, permission_lines, remarks, schema, space_choice, specification_pick, written_for
from . import specifications as specs
from .setup_space import SETUP_REF
from .specification_join import Differs, _spaces, differences, without_refs

log = logging.getLogger(__name__)
WHY = "Upgrade: names one space specification, which names what the space named. Nothing a space follows changes."
CHANGE = "Upgrade: a space names a space specification."
DONE, NOT_DONE = "organization.spaces_name_a_specification", "organization.spaces_not_name_a_specification"
SAID = "spaces_not_linked"   # the setting that keeps what was last said of why not, so that it is said once
SAID_LEFT = "spaces_left_unnamed"
TITLE, NOT_TITLE = "A space now names a space specification", "Spaces could not be given a space specification"
TOLD = ("A space names one space specification, which names its record, workflow, screen and permission specification. Nova wrote one for "
        "each set that spaces used. Nobody may do more, or less, than before.")
FIELD = {"name": "space_specification", "label": specs.KINDS[specs.SPACE].label,
         "type": "reference", "target": [specs.SPACE], "required": True,
         "help": "how the space is set up: the types it holds, their workflows and screens, and who may do what with them"}
OLD = (specs.PERMISSIONS, specs.WORKFLOWS, specs.SCREENS)


def join(hub) -> bool:
    """Upgrade an organization whose spaces still name their specifications one by one. Whether they name a space specification now.
    Idempotent; never raises."""
    try:
        if not hub.pack or specs.linked(hub) or not specs.picks_one(hub) or not specs.split(hub) or hub.db.in_transaction():
            return specs.linked(hub)   # (the upgrades before this one say why they did not happen)
        if why := cannot(hub):
            raise Differs(why)
        with hub._definitions_change():
            _make_type(hub)
            before = specification_pick.table(hub)
            made = _apply(hub)
            hub._defs_reset()
            after = specification_pick.table(hub)
            if differ := differences(before, after):
                raise Differs(differ)
            seq = hub.track.append(approved.HUB, DONE, specification_pick._organization(hub), data={"upgrade": True, **made})
            hub._tell_approvers(approved.HUB, seq, set(), TITLE, TOLD, f"/records/{specs.SPACE}")
            hub.db.del_setting(SAID)
        return True
    except Exception as exc:  # noqa: BLE001 - the hub still opens and reads spaces as before; the next start tries again
        hub._defs_reset()
        lines = exc.lines if isinstance(exc, Differs) else [f"it failed: {type(exc).__name__}: {exc}"]
        _say_why(hub, lines)
        return False


def _say_why(hub, lines: list[str]) -> None:
    said = [x[:300] for x in lines[:40]]
    log.warning("Spaces were not given a space specification: %s", "; ".join(said))

    def tell():
        if hub.db.get_setting(SAID) == said:
            return
        bare = without_refs(said)
        seq = hub.track.append(approved.HUB, NOT_DONE, specification_pick._organization(hub), data={"differs": bare})
        hub._tell_approvers(approved.HUB, seq, set(), NOT_TITLE,
                            f"Nothing was changed, and everything works as before. Nova tries again when it next opens. Why: {'; '.join(bare[:10])}",
                            f"/records/{specs.PERMISSIONS}")
        hub.db.set_setting(SAID, said)
    try:
        hub.db.atomic(tell)
    except Exception:  # noqa: BLE001 - it is in the server's log
        log.exception("why spaces were not given a space specification could not be told")


def cannot(hub) -> list[str]:
    """Why the upgrade is not tried, or nothing: a space specification is named after what it names, so none of that is kept to some."""
    refs = [r["_id"] for k in specs.NAMES if hub.record_type(k) is not None for r in hub.db.records.find({"type": k}, fields=["_id"])]
    return [f"{ref} is limited to some people, and its name would be said in another record" for ref in sorted(limits.limited(hub, refs))]


# ------------------------------------------------------------------------------------------------ spaces that never named one
def mend(hub) -> None:
    """:func:`name_unnamed` as a change of its own, for an organization whose spaces were left without one. Never raises."""
    try:
        if not hub.pack or hub.db.in_transaction() or not specs.linked(hub) or not _unnamed(hub):
            return
        with hub._definitions_change():
            name_unnamed(hub)
    except Exception as exc:  # noqa: BLE001 - those spaces stay closed; the next start tries again, and Setup says which they are
        hub._defs_reset()
        log.exception("spaces that name no space specification were not given one")



def name_unnamed(hub) -> None:
    """A space from before spaces named any specification (#577) has no space specification once its module has the field, so nobody may
    open it. It followed what a space without such a field follows: the usual permission specification and the standard record
    specification. It is given the space specification that names those, if who may do what there is then what it was, for every member,
    act and type. Otherwise, or where the space ever named one, nothing is changed and it stays closed until a policy owner chooses
    (``nova/closed_spaces.py``). Inside a change to the definitions. Idempotent."""
    if not specs.linked(hub) or not (unnamed := _unnamed(hub)):
        return
    was = {ref: {specs.RECORDS: specs.default(hub, specs.RECORDS),
                 specs.PERMISSIONS: permission_lines.usual_for(hub, space["resourceType"]),
                 specs.WORKFLOWS: "" if specs.split(hub) else specs.default(hub, specs.WORKFLOWS),
                 specs.SCREENS: "" if specs.split(hub) else specs.default(hub, specs.SCREENS)}
           for ref, space in unnamed if _never_named(hub, ref, space)}
    left = [ref for ref, _ in unnamed if ref not in was]
    spaces = [(ref, s) for ref, s in unnamed if ref in was]
    found: dict[str, str] = {}
    if spaces:
        before = _answers(hub, was)
        for candidate in (_standard_for, _in_force_for, _write_for):
            wanting = [ref for ref, _ in spaces if ref not in found]
            tried = {ref: to for ref in wanting if (to := candidate(hub, was[ref]))}
            if not tried:
                continue
            after = _answers(hub, {**was, **{ref: {k: schema.ref_of((specs.says(hub, to) or {}).get(n)) or "" for k, n in specs.NAMES.items()}
                                             for ref, to in tried.items()}})
            differ = {k[0] for k in {*before, *after} if before.get(k) != after.get(k)}
            found.update({ref: to for ref, to in tried.items() if ref not in differ})
    if found:
        _point(hub, [(ref, s) for ref, s in spaces if ref in found], found)
        hub._defs_reset()
        seq = hub.track.append(approved.HUB, DONE, specification_pick._organization(hub),
                               data={"upgrade": True, "space_specifications": sorted(set(found.values()))})
        hub._tell_approvers(approved.HUB, seq, set(), TITLE, TOLD, f"/records/{specs.SPACE}")
    if left := sorted([*left, *(ref for ref, _ in spaces if ref not in found)]):
        _say_left(hub, left)
    else:
        hub.db.del_setting(SAID_LEFT)


def _unnamed(hub) -> list[tuple[str, dict]]:
    return [(ref, s) for ref, s in _spaces(hub)
            if (rt := hub.record_type(s["resourceType"])) is not None and specs.SPACE in specs.fields_of(rt) and not specs.named(rt, s, specs.SPACE)]


def _never_named(hub, ref: str, space: dict) -> bool:
    """Whether no version of the space, this one too, ever named a specification: what one that did followed is not known now."""
    names = {FIELD["name"], *specs.NAMES.values()}
    rtype, _, rid = ref.partition("/")
    return not any(names & set(data) for data in (space, *(v["data"] for v in hub.db.record_versions.find({"type": rtype, "id": rid}, fields=["data"]))))


def _answers(hub, assumed: dict) -> dict:
    specs.ASSUMED.of = assumed
    try:
        hub._request_forgets()
        return specification_pick.table(hub)
    finally:
        specs.ASSUMED.of = None
        hub._request_forgets()


def _standard_for(hub, was: dict) -> str:
    """Standard, where it names the record and permission specification followed."""
    ref = f"{specs.SPACE}/{specs.STANDARD}"
    said = specs.says(hub, ref) or {}
    return ref if all(schema.ref_of(said.get(specs.NAMES[k])) == was[k] for k in specs.NEEDED) else ""


def _in_force_for(hub, was: dict) -> str:
    """One in force that names exactly what was followed."""
    return next((ref for ref in sorted(specs.in_force_of(hub, specs.SPACE))
                 if all((schema.ref_of((specs.says(hub, ref) or {}).get(n)) or "") == was[k] for k, n in specs.NAMES.items())), "")


def _write_for(hub, was: dict) -> str:
    if found := _in_force_for(hub, was):   # (one was just written for another space)
        return found
    said = specs.says(hub, was[specs.PERMISSIONS])
    if said is None or specs.says(hub, was[specs.RECORDS]) is None:
        return ""
    taken = {str((specs.says(hub, r) or {}).get("name")) for r in specs.in_force_of(hub, specs.SPACE)}
    name = base = f"{said.get('name') or 'Standard'}, as it was"[:96]
    n = 2
    while name in taken:
        name, n = f"{base} {n}", n + 1
    rid = root = f"{was[specs.PERMISSIONS].partition('/')[2]}-as-it-was"
    n = 2
    while hub.records.read(specs.SPACE, rid) is not None:
        rid, n = f"{root}-{n}", n + 1
    approved.put(hub, [(specs.SPACE, rid, {"name": name, "about": "Written by the upgrade, from what spaces followed.",
                                           **{specs.NAMES[k]: {"reference": ref} for k, ref in was.items() if ref}})])
    hub._request_forgets()
    return f"{specs.SPACE}/{rid}"


def _say_left(hub, left: list[str]) -> None:
    """Tell the policy owners, once, which spaces stay closed, each by its key, and where to choose."""
    keys = [hub.key_of(ref) or ref.partition("/")[0] for ref in left]
    log.warning("Spaces left without a space specification: %s", "; ".join(left))
    if hub.db.get_setting(SAID_LEFT) == keys:
        return
    seq = hub.track.append(approved.HUB, NOT_DONE, specification_pick._organization(hub), data={"left": keys})
    hub._tell_approvers(approved.HUB, seq, set(), NOT_TITLE,
                        f"Nobody can open {', '.join(keys[:20])}: who could open it before could not be kept as it was. Setup says what to choose.",
                        f"/records/{SETUP_REF}")
    hub.db.set_setting(SAID_LEFT, keys)


# ------------------------------------------------------------------------------------------------ doing it
def _make_type(hub) -> None:
    """The type of space specifications, and Standard's line for it, before what holds is worked out: it is in both tables then."""
    kind = specs.KINDS[specs.SPACE]
    approved.keep_types(hub, approved.HUB, [(specs.SPACE, specs.source_here(hub, kind, specs.free_key(hub, kind)), {
        "id": specs.SCHEME, "name": "Specifications",
        "description": "What spaces are set up by. Whoever may write one, only an approved version counts."})])
    if hub.record_type(specs.SPACE) is None or any(hub.record_type(specs.SPACE).field(n) is None for n in specs.NAMES.values()):
        raise Differs(["the type of the space specifications could not be made"])
    permission_lines.say_what_came(hub)


def _combo(hub, space: dict) -> tuple:
    """What a space follows, by kind, as ``specifications.NAMES`` orders them; "" for what it leaves to the usual."""
    return tuple(specs.followed(hub, k, space) for k in specs.NAMES)


def _apply(hub) -> dict:
    spaces = [(ref, s) for ref, s in _spaces(hub) if specs.PERMISSIONS in specs.fields_of(hub.record_type(s["resourceType"]))]
    of = {ref: _combo(hub, s) for ref, s in spaces}
    waiting = _waiting(hub, dict(spaces))
    made = _write(hub, sorted({*of.values(), *(combo for _, _, combo in waiting)}))
    _types(hub)
    _point(hub, spaces, {ref: made[combo] for ref, combo in of.items()})
    for ref, row, combo in waiting:
        _carry(hub, ref, row, made[combo], made[of[ref]])
    return {"space_specifications": sorted(set(made.values())), "carried": sorted(ref for ref, _, _ in waiting)}


def _waiting(hub, spaces: dict) -> list[tuple[str, dict, tuple]]:
    """Each change of a space that waits for approval, with what it would make the space follow."""
    out = []
    for row in hub.policy_waiting(space_choice.KIND):
        ref, payload = row["key"], row["payload"]
        if ref not in spaces:
            continue
        also = {k: v[0] for k, v in (payload.get("also") or {}).items()}
        _, after = hub.space_setup(ref, payload["to"], also)
        out.append((ref, row, _combo(hub, after)))
    return out


def _write(hub, combos: list[tuple]) -> dict[tuple, str]:
    """A space specification in force for each combination: Standard for the four Standards."""
    kinds = list(specs.NAMES)
    standard = tuple(f"{k}/{specs.STANDARD}" for k in kinds)

    def name_of(ref: str) -> str:
        rec = specs.says(hub, ref) or (hub.records.read(*ref.split("/", 1)) if ref else None)
        return str((rec or {}).get("name") or ref.partition("/")[2])
    say = lambda c: c[kinds.index(specs.PERMISSIONS)]   # noqa: E731
    alike = {}
    for c in {standard, *combos}:
        alike.setdefault(name_of(say(c)), set()).add(c)
    out, brought, names, ids = {}, [], {"Standard"}, {specs.STANDARD}
    brought.append((specs.SPACE, specs.STANDARD, {"name": "Standard", **specs.KINDS[specs.SPACE].standard(hub)}))
    out[standard] = f"{specs.SPACE}/{specs.STANDARD}"
    for combo in combos:
        if combo == standard:
            continue
        first = name_of(say(combo))
        name = first
        if len(alike[first]) > 1 or name in names:
            flows, screens = (combo[kinds.index(k)] for k in (specs.WORKFLOWS, specs.SCREENS))
            name = (f"{first}, with {'the workflows of ' + name_of(flows) if flows else 'the usual workflows'} and "
                    f"{'the screens of ' + name_of(screens) if screens else 'the usual screens'}")
        name, base, n = name[:96], name[:96], 2
        while name in names:
            name, n = f"{base} {n}", n + 1
        names.add(name)
        rid, root, n = say(combo).partition("/")[2], say(combo).partition("/")[2], 2
        while rid in ids or hub.records.read(specs.SPACE, rid) is not None:
            rid, n = f"{root}-{n}", n + 1
        ids.add(rid)
        data = {"name": name, "about": "Written by the upgrade, from what spaces named."}
        data.update({specs.NAMES[k]: {"reference": ref} for k, ref in zip(kinds, combo) if ref})
        brought.append((specs.SPACE, rid, data))
        out[combo] = f"{specs.SPACE}/{rid}"
    approved.put(hub, brought)
    return out


def _targets(f: dict) -> list:
    target = f.get("target")
    return target if isinstance(target, list) else [target]


def _names(f: dict, kinds) -> bool:
    return f.get("type") == "reference" and any(k in _targets(f) for k in kinds)


def _types(hub) -> None:
    """The fields that name the three leave the types of spaces and those above them that declare one, and the field for the space
    specification takes the place of the one for the permission specification."""
    spaces = sorted(hub.space_types())
    ours = [t for t in spaces if specs.PERMISSIONS in specs.fields_of(hub.record_type(t))]
    lines_of = lambda types: {*types, *(a for t in types for a in hub.record_type(t).ancestors)}   # noqa: E731
    above = lines_of(ours) - lines_of([t for t in spaces if t not in ours])
    broken = set(hub.broken_types)
    table_, col = hub.KINDS["type"]
    for row in list(hub.db[table_].find({"status": "active"})):
        if row[col] not in above:
            continue
        doc = remarks.raw(row["source"])
        fields, kept = doc.get("field") or [], []
        for f in fields:
            if _names(f, (specs.PERMISSIONS,)):
                kept.append(dict(FIELD))
            elif not _names(f, OLD):
                kept.append(f)
        if kept == fields:
            continue
        if any(f.get("name") == FIELD["name"] and not _names(f, (specs.SPACE,)) for f in kept):
            raise Differs([f"the type {row[col]} has a field {FIELD['name']} that names something else"])
        doc["field"] = kept
        n = hub._put_version(approved.HUB, "type", row[col], remarks.dumps(doc), CHANGE, row.get("module") or "", None, "type.upgraded")
        hub.db.type_versions.set(f"{row[col]}@{n}", {"author": row["author"]})   # the rest is still theirs
    hub._defs_reset()
    if not specs.linked(hub):
        raise Differs(["a type of spaces would still name a permission specification of its own"])
    if bad := sorted(t for t in spaces if hub.record_type(t) is None or t in hub.broken_types and t not in broken):
        raise Differs([f"the type {t} would not be read with a space specification" for t in bad])


def _point(hub, spaces, to: dict[str, str]) -> None:
    """Each space names its space specification, and none of the three."""
    paths = {t: {f["path"].split(".")[0] for f in specs.fields_of(hub.record_type_for_reading(t)).values()} for t in {s.partition("/")[0] for s, _ in spaces}}
    for ref, space in spaces:
        tid, _, rid = ref.partition("/")
        rt = hub.record_type(tid)
        data = {k: v for k, v in space.items() if k not in {*(specs.NAMES[k] for k in OLD), *paths[tid]}}
        data = schema.put(data, specs.fields_of(rt)[specs.SPACE]["path"], {"reference": to[ref]})
        rec = hub.records.update(tid, rid, data)
        hub._write_version(rt, rec, approved.HUB, None, comment=WHY)
        hub.track.append(approved.HUB, "record.updated", ref, data={
            "changed": sorted(k for k in {*data, *space} if data.get(k) != space.get(k)), "upgrade": True})


def _carry(hub, ref: str, row: dict, to: str, was: str) -> None:
    """A change that waits asks for the space specification ``to`` from now on: its writer, its note and what it says of records stay."""
    payload = {k: v for k, v in row["payload"].items() if k != "also"}
    hub._request_forgets()   # (the space specifications were just written)
    named = [hub.named_by_choice(to), hub.named_by_choice(was)]
    hub.db.policy_changes.update({"_id": row["_id"]}, {"$set": {"payload": {**payload, "to": to, "was": was, "named": named}}})
    hub.track.append(approved.HUB, "record.updated", ref, data={"changed": [], "waiting_change": to, "upgrade": True})
