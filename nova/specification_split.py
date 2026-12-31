"""The upgrade of #785 that writes what record specifications said of workflows, screens and the left panel into a workflow and a screen
specification written for each. Run when a hub opens, after spaces were left naming their permission specification (``specification_pick``),
so also for an organization of any age and one that was exported and is imported.

* **For each record specification that says any of it**, a workflow specification and a screen specification with its name, written for it,
  holding exactly those rows, in force by Nova; the record specification gets a version without them, and each space that follows it a
  version that names the two. The record specification Standard always gets Standard of each kind. One that says none of it gets none.
* **A change that waits is split the same way**, and whoever wrote it stays its writer, so none of them approves it.
* **Old workflow and screen specifications stay retired.** Only the two named Standard are written again: records in no space follow them.
* **Nothing answers differently, or nothing is changed.** ``specification_pick.table`` (who may do what, and for every space the types,
  workflows, screens, left panel and what becomes of records) is worked out before and after, inside the one transaction. Where one answer
  differs, all of it is undone, the policy owners are told, and record specifications go on saying it (``specifications.holding``). The next
  start tries again.
"""
from __future__ import annotations

import logging

from . import approved, limits, remarks, schema, specification_pick, written_for
from . import specifications as specs
from .specification_join import FIELDS, NEW_FIELDS, Differs, _save, _spaces, _written, differences, without_refs

log = logging.getLogger(__name__)
WHY = "Upgrade: workflows, screens and the left panel are said by specifications written for the record specification. Nothing a space follows changes."
DONE, NOT_DONE = "organization.specifications_split", "organization.specifications_not_split"
SAID = "specifications_not_split"   # the setting that keeps what was last said of why not, so that it is said once
NOT_TITLE = "Workflows and screens could not be given specifications of their own"
PARTS = specs.REPLACED
PICKS = {   # what a type of spaces declares for each, as modules/spaces does
    specs.WORKFLOWS: {"name": "workflow_specification", "label": "Workflow specification",
                      "help": "which workflow each type follows in the space; none: every type on its usual workflow"},
    specs.SCREENS: {"name": "screen_specification", "label": "Screen specification",
                    "help": "which screens each type is shown on in the space, and its left panel; none: the usual ones"}}


def split_out(hub) -> bool:
    """Upgrade an organization whose record specifications say workflows and screens. Whether they are said by specifications of their own
    now. Idempotent; never raises."""
    try:
        if not hub.pack or specs.split(hub) or specs.unjoined(hub) or not specs.picks_one(hub) or hub.db.in_transaction():
            return specs.split(hub)   # (the upgrades before this one say why they did not happen)
        if why := cannot(hub):
            raise Differs(why)
        with hub._definitions_change():
            before = specification_pick.table(hub)
            made = _apply(hub)
            hub._defs_reset()
            after = specification_pick.table(hub)
            if differ := differences(before, after):
                raise Differs(differ)
            hub.track.append(approved.HUB, DONE, specification_pick._organization(hub), data={"upgrade": True, **made})
            hub.db.del_setting(SAID)
        return True
    except Exception as exc:  # noqa: BLE001 - the hub still opens and reads the record specifications as before; the next start tries again
        hub._defs_reset()
        lines = exc.lines if isinstance(exc, Differs) else [f"it failed: {type(exc).__name__}: {exc}"]
        _say_why(hub, lines)
        return False


def _say_why(hub, lines: list[str]) -> None:
    said = [x[:300] for x in lines[:40]]
    log.warning("Workflows and screens stay said by the record specifications: %s", "; ".join(said))

    def tell():
        if hub.db.get_setting(SAID) == said:
            return
        bare = without_refs(said)
        seq = hub.track.append(approved.HUB, NOT_DONE, specification_pick._organization(hub), data={"differs": bare})
        hub._tell_approvers(approved.HUB, seq, set(), NOT_TITLE,
                            f"Nothing was changed, and everything works as before. Nova tries again when it next opens. Why: {'; '.join(bare[:10])}",
                            f"/records/{specs.RECORDS}")
        hub.db.set_setting(SAID, said)
    try:
        hub.db.atomic(tell)
    except Exception:  # noqa: BLE001 - it is in the server's log
        log.exception("why workflows and screens were not given specifications of their own could not be told")


def cannot(hub) -> list[str]:
    """Why the upgrade is not tried, or nothing."""
    records = hub.record_type(specs.RECORDS)
    if records is None or any(records.field(n) is None for n in NEW_FIELDS):
        return ["the type of the record specifications has not all the fields for workflows and screens: the organization changed it"]
    refs = [r["_id"] for k in (specs.RECORDS, *PARTS) if hub.record_type(k) is not None
            for r in hub.db.records.find({"type": k}, fields=["_id"])]
    return [f"{ref} is limited to some people, and what it says would be said in another record" for ref in sorted(limits.limited(hub, refs))]


# ------------------------------------------------------------------------------------------------ doing it
def _apply(hub) -> dict:
    old = []   # each record specification: its address, what is in force of it, what is stored, and who wrote a change that waits
    for row in sorted(hub.db.records.find({"type": specs.RECORDS}, fields=["_id", "data"]), key=lambda r: r["_id"]):
        ref, stored = row["_id"], row["data"]
        got = approved.in_force(hub, ref)
        said = got[0]["data"] if got else None
        waits = stored.get(approved.STATUS) in (approved.DRAFT, approved.REVIEW) and (said is None or _written(stored) != _written(said))
        old.append((ref, said, stored, sorted(hub.revision_authors(ref)) if waits else None, waits))
    _types(hub)
    of: dict[tuple, str] = {}   # (record specification in force, kind) -> the specification of that kind made for it
    made: list[str] = []
    for ref, said, stored, authors, waits in old:
        standard = ref == written_for.STANDARD_RECORDS
        for kind in PARTS:
            whole = said is not None and (standard or _says(said))
            differs = waits and _content(kind, stored) != _content(kind, said or {}) or waits and said is None and _says(stored)
            if not whole and not differs:
                continue
            to = f"{kind}/{specs.STANDARD}" if standard else _free(hub, kind, ref.partition("/")[2], made)
            made.append(to)
            if whole:
                _in_force(hub, to, _data(ref, kind, said))
                of[ref, kind] = to
            if differs:
                _draft(hub, to, _data(ref, kind, stored), authors)
        _strip(hub, ref, said, stored, authors, waits)
    _point(hub, of)
    return {"specifications": sorted(made)}


def _says(data: dict) -> bool:
    return any(data.get(n) for n in NEW_FIELDS)


def _content(kind: str, data: dict) -> dict:
    return {f: data[f] for f in FIELDS[kind] if data.get(f)}


def _data(ref: str, kind: str, source: dict) -> dict:
    """What the specification of ``kind`` for the record specification ``ref`` says, from what ``source`` said."""
    name = str(source.get("name") or ref.partition("/")[2])
    if ref == written_for.STANDARD_RECORDS:
        name = "Standard"
    return {"name": name, "about": f"Written by the upgrade from the record specification {name}."[:1000],
            written_for.LINK: {"reference": ref}, **_content(kind, source)}


def _free(hub, kind: str, rid: str, taken: list[str]) -> str:
    """An address for a new one: the record specification's own id, but where an old one has it."""
    ref, n = f"{kind}/{rid}", 2
    while ref in taken or hub.records.read(*ref.split("/", 1)) is not None:
        ref, n = f"{kind}/{rid}-{n}", n + 1
    return ref


def _rewritten(now: dict, data: dict, status: str) -> dict:
    """The record ``now`` saying ``data`` and nothing else of what a specification says."""
    own = {"name", "about", written_for.LINK, *NEW_FIELDS}
    return {**{k: v for k, v in now.items() if k not in own}, **data, approved.STATUS: status}


def _in_force(hub, ref: str, data: dict) -> None:
    tid, _, rid = ref.partition("/")
    now = hub.records.read(tid, rid)
    if now is None:
        approved.put(hub, [(tid, rid, data)])
    else:
        _save(hub, tid, rid, _rewritten(now, data, approved.IN_FORCE), WHY, put=True)


def _draft(hub, ref: str, data: dict, authors: list[str] | None) -> None:
    """A change that waits, written as one of ``ref``; whoever wrote it is its writer."""
    tid, _, rid = ref.partition("/")
    if hub.records.read(tid, rid) is None:
        approved.put(hub, [(tid, rid, {"name": data["name"]})], status=approved.DRAFT)
    _save(hub, tid, rid, _rewritten(hub.records.read(tid, rid), data, approved.DRAFT),
          "Upgrade: a change written in a record specification that was not approved.", authors=authors or None)


def _strip(hub, ref: str, said: dict | None, stored: dict, authors: list[str] | None, waits: bool) -> None:
    """The record specification without what it said of workflows and screens: in force, or as it stands, and a change that waits goes on
    waiting where it still says something else."""
    tid, _, rid = ref.partition("/")
    without = lambda d: {k: v for k, v in d.items() if k not in NEW_FIELDS}   # noqa: E731
    if said is not None and _says(said):
        _save(hub, tid, rid, {**without(said), "meta": hub.records.read(tid, rid)["meta"]}, WHY, put=True)
        if waits and _written(without(stored)) != _written(without(said)):
            _save(hub, tid, rid, {**without(stored), "meta": hub.records.read(tid, rid)["meta"]}, WHY, authors=authors or None)
    elif _says(stored):
        _save(hub, tid, rid, without(stored), WHY, authors=authors or None)


def _types(hub) -> None:
    """The types as they are from now on: the record specifications' without the four fields, the two others' with the record
    specification, and each type of spaces with the two picks."""
    hub._request_forgets()
    _edit(hub, specs.RECORDS, lambda fields: [f for f in fields if f["name"] not in NEW_FIELDS])
    if not specs.split(hub):
        raise Differs(["the record specifications would still have fields for workflows and screens"])
    specs.keep(hub)
    for kind in PARTS:
        if hub.record_type(kind).field(written_for.LINK) is None:   # (one the organization changed, which Nova does not write anew)
            _edit(hub, kind, lambda fields: [dict(written_for.FIELD), *fields])
    lists = {k: hub.scheme_lists(hub.record_type(k).data_class) for k in (specs.RECORDS, *PARTS)}
    if any(v != lists[specs.RECORDS] for v in lists.values()):
        raise Differs(["not the same groups may see and write the three kinds of specification"])
    broken = set(hub.broken_types)
    for t in sorted(hub.space_types()):
        rt = hub.record_type(t)
        have = specs.fields_of(rt)
        more = [{**PICKS[k], "type": "reference", "target": [k]} for k in PARTS if k not in have]
        if not more:
            continue
        if taken := [f["name"] for f in more if rt.field(f["name"]) is not None]:
            raise Differs([f"the type {t} has a field {taken[0]} that names something else"])
        _edit(hub, _declaring(hub, rt), lambda fields: [*fields, *(f for f in more if f["name"] not in {x["name"] for x in fields})])
    if bad := sorted(t for t in hub.space_types() if set(PARTS) - set(specs.fields_of(hub.record_type(t))) or t in hub.broken_types and t not in broken):
        raise Differs([f"the type {t} would not be read with the fields for the two" for t in bad])


def _declaring(hub, rt) -> str:
    """The type whose text declares the pick of the permission specification of a space of ``rt``: it, or one above it."""
    table, col = hub.KINDS["type"]
    for t in (rt.id, *rt.ancestors):
        row = hub.db[table].find_one({col: t, "status": "active"})
        if row and any(f.get("type") == "reference" and specs.PERMISSIONS in (f.get("target") if isinstance(f.get("target"), list) else [f.get("target")])
                       for f in remarks.raw(row["source"]).get("field") or []):
            return t
    return rt.id


def _edit(hub, tid: str, change) -> None:
    """The fields of the type ``tid`` changed by ``change``, as Nova's version of it; the rest is still whose it was."""
    table, col = hub.KINDS["type"]
    row = hub.db[table].find_one({col: tid, "status": "active"})
    if row is None:
        raise Differs([f"the type {tid} is not in force"])
    doc = remarks.raw(row["source"])
    fields = change(doc.get("field") or [])
    if fields == (doc.get("field") or []):
        return
    doc["field"] = fields
    n = hub._put_version(approved.HUB, "type", tid, remarks.dumps(doc), "Upgrade: workflows and screens have specifications of their own.",
                         row.get("module") or "", None, "type.upgraded")
    hub.db.type_versions.set(f"{tid}@{n}", {"author": row["author"]})
    hub._defs_reset()


def _point(hub, of: dict) -> None:
    """Each space names the two that were written for the record specification it follows, and none where none was."""
    hub._defs_reset()
    for ref, space in _spaces(hub):
        tid, _, rid = ref.partition("/")
        rt = hub.record_type(tid)
        record = specs.followed(hub, specs.RECORDS, space)
        data = space
        for kind in PARTS:
            path = specs.fields_of(rt)[kind]["path"]
            if (to := of.get((record, kind))) is not None:
                data = schema.put(data, path, {"reference": to})
            else:
                data = {k: v for k, v in data.items() if k != path.split(".")[0]}
        if data == space:
            continue
        rec = hub.records.update(tid, rid, data)
        hub._write_version(rt, rec, approved.HUB, None, comment=WHY)
        hub.track.append(approved.HUB, "record.updated", ref, data={
            "changed": sorted(k for k in {*data, *space} if data.get(k) != space.get(k)), "upgrade": True})
