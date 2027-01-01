"""The upgrade of #785: what the workflow and screen specifications said goes into the record specification, and a space is left naming that
one. Run where a hub opens (``CatalogMixin.keep_own_types``), so also for an organization that was exported and is imported.

* **One record specification for each combination of the three a space uses.** A record specification that is used with one combination takes
  the two others in and keeps its name and key; with several, it stays for one of them and a new one is made for each other, named after it and
  after what differs. Nova's own three first ones become the one Standard.
* **Nothing answers differently, or nothing is changed.** :func:`table` is what holds for every space, and for a record in none: the types
  offered and their order, the workflow and each screen of each type, the left panel, and what becomes of records. It is worked out before and
  after, inside the one transaction. Where one answer differs, all of it is undone, the track says what differed, and the organization goes on
  reading the two kinds as before (``specifications.holding``).
* **No approval is asked**, since nothing that holds changes: each is a version in force, noted in the track as made by the upgrade.
* **A draft** of one of the two goes into a draft of the record specification it belongs to, if there is exactly one, and is its writers' as
  before, so none of them approves it. Else it stays on the old record, which says so.
* **The old records stay**, retired, with their history. The fields that named them are taken out of the types of spaces.
"""
from __future__ import annotations

import logging
import re
from collections import Counter

from . import approved, limits, remarks, schema, space_panel
from . import specification_effects as effects
from . import specifications as specs

log = logging.getLogger(__name__)
WHY = "Upgrade: takes in what the workflow and screen specifications said. Nothing a space follows changes."
RETIRE = "Upgrade: a record specification says this now."
NOT_TAKEN = " A change of it that was not approved was not taken over: it is read here and in the history."
DONE, NOT_DONE = "organization.specifications_joined", "organization.specifications_not_joined"
SAID = "specifications_not_joined"   # the setting that keeps what was last said of why not, so that it is said once
PARTS = (specs.WORKFLOWS, specs.SCREENS)
FIELDS = {specs.WORKFLOWS: ("workflows", "moves"), specs.SCREENS: ("screens", "panel")}
NEW_FIELDS = (*FIELDS[specs.WORKFLOWS], *FIELDS[specs.SCREENS])


class Differs(Exception):
    """Why nothing is changed, each line."""

    def __init__(self, lines: list[str]):
        super().__init__("; ".join(lines))
        self.lines = lines


def join(hub) -> bool:
    """Upgrade an organization whose types of spaces still name a workflow or a screen specification. Whether it says them in its record
    specifications now. Idempotent; never raises."""
    if not specs.unjoined(hub) or hub.db.in_transaction():   # (inside another change it waits for the next start: it is undone by itself or not at all)
        return not specs.unjoined(hub)
    try:
        if why := cannot(hub):
            raise Differs(why)
        with hub._definitions_change():
            before = table(hub)
            made = _apply(hub)
            hub._defs_reset()
            after = table(hub)
            if differ := differences(before, after):
                raise Differs(differ)
            organization = hub.pack.organization or {}
            hub.track.append(approved.HUB, DONE, f"organization:{organization.get('id', hub.pack.id)}", data={"upgrade": True, **made})
            hub.db.del_setting(SAID)
        return True
    except Exception as exc:  # noqa: BLE001 - the hub still opens and reads the two kinds as before; the next start tries again
        hub._defs_reset()
        lines = exc.lines if isinstance(exc, Differs) else [f"it failed: {type(exc).__name__}: {exc}"]
        _say_why(hub, lines)
        return False


def _say_why(hub, lines: list[str]) -> None:
    said = [x[:300] for x in lines[:40]]
    log.warning("The workflow and screen specifications were not put into the record specifications: %s", "; ".join(said))
    if hub.db.get_setting(SAID) != said:
        organization = hub.pack.organization or {}
        hub.track.append(approved.HUB, NOT_DONE, f"organization:{organization.get('id', hub.pack.id)}", data={"differs": without_refs(said)})
        hub.db.set_setting(SAID, said)


def without_refs(lines: list[str]) -> list[str]:
    """The lines for the organization's history, which others read than may open each space: a record is its type there, and lines that are
    then alike are one, with how many. The server's log has the addresses."""
    said = Counter(re.sub(r"\b([A-Z]\w*)/[\w.-]+", r"\1", x) for x in lines)
    return [x if n == 1 else f"{x} ({n})" for x, n in said.items()]


def cannot(hub) -> list[str]:
    """Why the upgrade is not tried, or nothing."""
    records = hub.record_type(specs.RECORDS)
    if records is None or any(records.field(n) is None for n in NEW_FIELDS):
        return ["the type of the record specifications has not the fields for workflows and screens: the organization changed it"]
    kinds = [k for k in (specs.RECORDS, *PARTS) if hub.record_type(k) is not None]
    out = []
    lists = {k: hub.scheme_lists(hub.record_type(k).data_class) for k in kinds}
    if any(lists[k] != lists[specs.RECORDS] for k in kinds):
        out.append("not the same groups may see and write the three kinds of specification")
    refs = [f"{k}/{r['_id'].partition('/')[2]}" for k in kinds for r in hub.db.records.find({"type": k}, fields=["_id"])]
    out += [f"{ref} is limited to some people, and what it says would be said in another record" for ref in sorted(limits.limited(hub, refs))]
    return out


# ------------------------------------------------------------------------------------------------ what answers
def _spaces(hub) -> list[tuple[str, dict]]:
    """Every space there is, those deleted or put aside too, since they may come back."""
    rows = hub.db.records.find({"type": {"$in": sorted(hub.space_types())}}, fields=["_id", "data"])
    return sorted(((r["_id"], r["data"]) for r in rows), key=lambda x: x[0])


def table(hub) -> dict[tuple, object]:
    """What holds for every space, and for a record in no space (``"no space"``): each answer by what it is asked of."""
    hub._request_forgets()
    out: dict[tuple, object] = {}
    kept = list(hub.kept_in_spaces())
    given: dict[str, set[str]] = {}
    for g in specs.screens_given(hub):
        given.setdefault(g["type"], set()).add(g["action"])
    for ref, space in [*_spaces(hub), ("no space", None)]:
        if space is not None:
            said = specs.says(hub, specs.followed(hub, specs.RECORDS, space))
            out[ref, "offered"] = None if said is None else tuple(effects.offered(hub, said))
            out[ref, "left panel"] = space_panel.structure(hub, space)
        for t in kept:
            rt = hub.record_type(t)
            at = space if space is not None else {"resourceType": t}
            out[ref, t, "workflow"] = specs.workflow_of(hub, rt, at) or effects.usual_workflow(rt)
            for name in {*effects.names(hub, rt), *given.get(t, ())}:
                if sid := specs.screen_of(hub, rt, name, at):
                    out[ref, t, "screen", name] = sid
        moves = specs.said_for(hub, specs.WORKFLOWS, space).get("moves") or []
        if moves:
            out[ref, "records that are there"] = tuple(sorted((str(r.get("type")), str(r.get("from")), str(r.get("to") or "")) for r in moves))
    return out


def differences(before: dict, after: dict) -> list[str]:
    """Where two tables answer otherwise, each in a line: what is asked of, never a name."""
    return [f"{' '.join(map(str, k))} would be answered otherwise" for k in sorted({*before, *after}, key=str) if before.get(k) != after.get(k)]


# ------------------------------------------------------------------------------------------------ doing it
def _apply(hub) -> dict:
    spaces = _spaces(hub)
    plan = _plan(hub, spaces)
    old = {f"{k}/{r['_id'].partition('/')[2]}": r["data"] for k in PARTS if hub.record_type(k) is not None
           for r in hub.db.records.find({"type": k}, fields=["_id", "data"])}
    waiting = {ref: (data, sorted(hub.revision_authors(ref))) for ref, data in sorted(old.items()) if _waits(hub, ref, data)}
    for ref in sorted(plan.contents):
        _write(hub, ref, plan.contents[ref], plan.new.get(ref))
    fields = _take_out_fields(hub)
    _point(hub, spaces, plan, fields)
    taken = {ref for ref, (data, authors) in waiting.items() if _draft(hub, ref, data, authors, plan.took.get(ref, []))}
    for ref in sorted(old):
        _retire(hub, ref, NOT_TAKEN if ref in waiting and ref not in taken else "")
    return {"record_specifications": sorted(plan.contents), "new": sorted(plan.new), "retired": sorted(old), "drafts": sorted(taken),
            "drafts_left": sorted(set(waiting) - taken)}


class _Plan:
    def __init__(self):
        self.contents: dict[str, dict] = {}   # record specification -> what it takes in
        self.new: dict[str, dict] = {}   # those to be made -> what they say beside that
        self.of: dict[tuple, str] = {}   # (record, workflow, screen) a space uses -> the record specification for it
        self.took: dict[str, list[str]] = {}   # an old specification -> those that took it in


def _named(hub, space: dict, kind: str) -> str:
    """The specification of a kind that holds in the space now."""
    return specs.named(hub.record_type(space["resourceType"]), space, kind) or specs.default(hub, kind)


def _plan(hub, spaces) -> _Plan:
    standard = tuple(f"{k}/{specs.STANDARD}" for k in (specs.RECORDS, *PARTS))
    used: dict[str, dict[tuple, int]] = {standard[0]: {standard[1:]: 0}}
    for _, space in spaces:
        record, *rest = (_named(hub, space, k) for k in (specs.RECORDS, *PARTS))
        combos = used.setdefault(record, {})
        combos[tuple(rest)] = combos.get(tuple(rest), 0) + 1
    plan = _Plan()
    names = {str(said.get("name")) for ref in specs.in_force_of(hub, specs.RECORDS) if (said := specs.says(hub, ref))}
    for record in sorted(used):
        said = specs.says(hub, record)
        if said is None:
            raise Differs([f"{record} is not in force"])
        combos = used[record]
        first = standard[1:] if record == standard[0] else min(combos, key=lambda c: (c != standard[1:], -combos[c], c))
        for n, combo in enumerate(sorted(combos, key=lambda c: (c != first, c))):
            ref = record if n == 0 else f"{record}-{n + 1}"
            while n and (hub.records.read(*ref.split("/", 1)) is not None or ref in plan.contents):
                ref += "x"
            if n:
                differs = [str((specs.says(hub, r) or {}).get("name") or r) for r, was in zip(combo, first) if r != was]
                name = base = ", ".join([str(said.get("name")), *differs])[:96]
                i = 2
                while name in names:
                    name, i = f"{base} {i}", i + 1
                names.add(name)
                plan.new[ref] = {**{f: said.get(f) for f in ("about", "offers", "types") if said.get(f) is not None}, "name": name}
            plan.contents[ref] = _content(hub, ref, combo)
            plan.of[(record, *combo)] = ref
            for old in combo:
                plan.took.setdefault(old, []).append(ref)
    return plan


def _content(hub, ref: str, combo: tuple) -> dict:
    """What the record specification ``ref`` takes in from the workflow and screen specification of ``combo``."""
    flows, screens = (specs.says(hub, r) or {} for r in combo)
    out = {"workflows": flows.get("workflows") or [], "moves": flows.get("moves") or [], "screens": screens.get("screens") or [],
           "panel": screens.get("panel") or []}
    if ref == f"{specs.RECORDS}/{specs.STANDARD}":
        out["panel"] = out["panel"] or [dict(r) for r in space_panel.STANDARD]
    elif combo[1] == f"{specs.SCREENS}/{specs.STANDARD}":
        out["panel"] = []   # as Standard has it, also when that changes
    if ref != f"{specs.RECORDS}/{specs.STANDARD}":   # only Standard may have a line for a type that no space holds: with one, another
        may = specs.screened(hub)                    # could not be changed
        out["screens"] = [r for r in out["screens"] if may(r["type"])]
    return {k: v for k, v in out.items() if v}


def _save(hub, tid: str, rid: str, data: dict, why: str, *, put: bool = False, authors: list[str] | None = None) -> dict:
    """``data`` as the next version of a record, with its event; ``put``: in force by Nova's own write (``approved.put``)."""
    ref = f"{tid}/{rid}"
    rec = hub.records.update(tid, rid, data)
    hub._write_version(hub.record_type(tid), rec, approved.HUB, None, comment=why, authors=authors)
    hub.track.append(approved.HUB, "record.updated", ref, data={
        "changed": sorted(k for k in NEW_FIELDS if k in data) or [approved.STATUS], "upgrade": True,
        **({approved.PUT: hub._record_digest(rec)} if put else {})})
    return rec


def _write(hub, ref: str, content: dict, new: dict | None) -> None:
    """The record specification with what it takes in, in force: made, or the next version of what is in force. A change of it that waits
    goes on waiting, with the same taken in."""
    tid, _, rid = ref.partition("/")
    if new is not None:
        approved.put(hub, [(tid, rid, {**new, **content})])
        return
    if not content:
        return
    now = hub.records.read(tid, rid)
    said = approved.in_force(hub, ref)[0]["data"]
    waits = now.get(approved.STATUS) != approved.IN_FORCE
    authors = sorted(hub.revision_authors(ref)) if waits else None
    full = {k: v for k, v in {**said, **content, "meta": now["meta"], approved.STATUS: approved.IN_FORCE}.items() if v is not None}
    _save(hub, tid, rid, full, WHY, put=True)
    if waits:
        again = hub.records.read(tid, rid)
        draft = {**now, **_without(hub, content, said, now), "meta": again["meta"]}
        _save(hub, tid, rid, draft, WHY, authors=authors or None)


def _without(hub, content: dict, said: dict, draft: dict) -> dict:
    """``content`` for a change of one that offers fewer types than what is in force: no lines for those it takes out."""
    out = specs.offers_of(hub, said) - specs.offers_of(hub, draft)
    return {k: [r for r in v if r.get("type") not in out] if k in ("workflows", "screens") else v for k, v in content.items()}


def _take_out_fields(hub) -> dict[str, list[dict]]:
    """The fields that name a workflow or screen specification leave the types that declare them. Returns, by type of spaces, those it had."""
    spaces = sorted(hub.space_types())
    had = {t: [f for k, f in specs.fields_of(hub.record_type(t)).items() if k in specs.REPLACED] for t in spaces}
    broken = set(hub.broken_types)
    table_, col = hub.KINDS["type"]
    for row in list(hub.db[table_].find({"status": "active"})):
        doc = remarks.raw(row["source"])
        fields = doc.get("field") or []
        stay = [f for f in fields if not (f.get("type") == "reference" and set(_targets(f)) & set(specs.REPLACED))]
        if len(stay) == len(fields):
            continue
        doc["field"] = stay
        n = hub._put_version(approved.HUB, "type", row[col], remarks.dumps(doc), RETIRE, row.get("module") or "", None, "type.upgraded")
        hub.db.type_versions.set(f"{row[col]}@{n}", {"author": row["author"]})   # the rest is still theirs
    hub._defs_reset()
    if not specs.joined(hub):
        raise Differs(["a type of spaces would still name a workflow or a screen specification"])
    if bad := sorted(t for t in spaces if hub.record_type(t) is None or t in hub.broken_types and t not in broken):
        raise Differs([f"the type {t} would not be read without those fields" for t in bad])
    return had


def _targets(f: dict) -> list:
    target = f.get("target")
    return target if isinstance(target, list) else [target]


def _point(hub, spaces, plan: _Plan, fields: dict) -> None:
    """Each space names the record specification for what it used, and no longer the two."""
    for ref, space in spaces:
        tid, _, rid = ref.partition("/")
        rt = hub.record_type(tid)
        had = {f["target"][0]: f for f in fields[tid]}
        record = specs.named(rt, space, specs.RECORDS) or specs.default(hub, specs.RECORDS)
        combo = tuple(schema.ref_of(schema.first(space, had[k]["path"])) if k in had else None for k in PARTS)
        to = plan.of[(record, *(c or f"{k}/{specs.STANDARD}" for c, k in zip(combo, PARTS)))]
        data = {k: v for k, v in space.items() if k not in {f["path"].split(".")[0] for f in had.values()}}
        f = specs.fields_of(rt).get(specs.RECORDS)
        if to != record and f is not None:
            data = schema.put(data, f["path"], {"reference": to})
        if data != space:
            _save(hub, tid, rid, data, WHY)


def _written(data: dict) -> dict:
    """What somebody wrote of a specification: the record but for its state and Nova's own notes of it."""
    return {k: v for k, v in data.items() if k not in ("meta", approved.STATUS) and v not in (None, "", [])}


def _waits(hub, ref: str, data: dict) -> bool:
    """Whether an old specification holds a change that is written and not in force."""
    if data.get(approved.STATUS) not in (approved.DRAFT, approved.REVIEW):
        return False
    said = approved.in_force(hub, ref)
    return said is None or _written(data) != _written(said[0]["data"])


def _draft(hub, ref: str, data: dict, authors: list[str], takers: list[str]) -> bool:
    """What a change of the old specification ``ref`` says, written as a change of the one record specification that took it in; False where
    there is none, or more than one, or where it changes nothing that one says (its name, say)."""
    kind = ref.partition("/")[0]
    was = approved.in_force(hub, ref)
    if len(takers) != 1 or was is not None and specs.lists(kind, data) == specs.lists(kind, was[0]["data"]):
        return False
    tid, _, rid = takers[0].partition("/")
    now = hub.records.read(tid, rid)
    mine = FIELDS[kind]
    said = approved.in_force(hub, takers[0])[0]["data"]
    draft = {**now, **{k: data.get(k) or [] for k in mine}}
    draft = {**draft, **_without(hub, {k: draft[k] for k in mine}, said, draft), approved.STATUS: approved.DRAFT}
    if now.get(approved.STATUS) != approved.IN_FORCE:
        authors = sorted({*authors, *hub.revision_authors(takers[0])})
    _save(hub, tid, rid, {k: v for k, v in draft.items() if v not in (None, [])},
          f"Upgrade: a change written in {ref} that was not approved.", authors=authors or None)
    return True


def _retire(hub, ref: str, more: str) -> None:
    tid, _, rid = ref.partition("/")
    now = hub.records.read(tid, rid)
    if now is None or now.get(approved.STATUS) == approved.RETIRED and not more:
        return
    _save(hub, tid, rid, {**now, approved.STATUS: approved.RETIRED}, RETIRE + more)
