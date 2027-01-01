"""Every record type has a workflow (#768). A type with no workflow of its own (:func:`own_workflow`), and that no specification names, is given Nova's own ``plain``
(``base/workflows/plain.json``), once, by a line of the workflow specification Standard.

A line Nova wrote goes again when its type gets a workflow or states of its own (:func:`let_go`).

Nothing is written to what is there but which workflow it follows: a record with no state is where the workflow begins. Nobody sees or
does more or less with it by that. Every way of ``plain``, archiving and bringing back too, asks the Move list, which nobody's records of
these types went by until now, so each permission specification's Move list for such a type becomes its Edit list, before the type is
given the workflow; whoever was on the Move list alone is put on View, which being on Move gave them."""
from __future__ import annotations

from pathlib import Path

from . import approved, permission_lines, schema, specifications
from .people import is_member_type

ID = "plain"
TEXT = Path(__file__).parent / "base" / "workflows" / "plain.json"
GIVEN = "types_given_plain"   # setting: the types looked at and given it, once: a line the organization takes out stays out
LINES = "types_with_plain_lines"   # setting: the types Nova said follow it, until they have a workflow of their own
LEAVING = "types_leaving_plain"   # the setting: types whose line is gone and whose records are still going over
PORTION = 200   # records of such a type in one transaction
NAMED = 100     # records that stay on "plain", named on the track
# core types whose records are Nova's own, which no organization's workflow is about
NOVAS = ("Definition", "SetupSpace", "InstalledModule", "Group", "SavedView", "Visualization", "OrganizationMember")


def every_type(hub, wid: str | None) -> bool:
    """Whether the workflow ``wid`` in force is about every record type."""
    wf = hub._active_workflow(wid) if wid else None
    return wf is not None and wf.record == schema.ROOT


def standard(hub) -> str:
    return f"{specifications.kind_of(hub, specifications.WORKFLOWS)}/{specifications.STANDARD}"


def novas(hub, rt) -> bool:
    """Whether ``rt`` is a type of Nova's own or of members: it is never given ``plain``."""
    return rt.id in hub.specification_types() or is_member_type(rt) or any(rt.is_a(x) for x in NOVAS)


def addable(hub) -> list[str]:
    """The types kept in no space that a line of Standard may give ``plain``, by name: their own line is the only way to it, so Standard's page
    offers it though no space holds them."""
    if not every_type(hub, ID):
        return []
    kept = {*hub.kept_in_spaces(), *hub.space_types()}
    out = [t for t, rt in hub.record_types().items() if t not in kept and not rt.abstract and not novas(hub, rt) and not own_workflow(hub, t)
           and not _own_status(rt)]
    return sorted(out, key=lambda t: specifications.label(hub, t).casefold())


def own_workflow(hub, tid: str) -> bool:
    """Whether the type has a workflow or states of its own: the workflow its text names or the one that says it is the usual one of it
    (``Hub._written_type``), states it lists, or a workflow chosen by a scope."""
    written = hub._written_type(tid)
    return written is not None and bool(written.workflow or written.lifecycle or schema.scope_of(written))


def _own_status(rt) -> bool:
    """Whether a field of the type's own stands where a state would be kept."""
    return any(f["path"].split(".")[0] == schema.STATE_KEY for f in (rt.written or rt).fields if not f.get("of_workflow"))


def unlooked(hub) -> list[str]:
    """The types that were never asked whether they want it."""
    looked = set(hub.db.get_setting(GIVEN) or [])
    return sorted(t for t, rt in hub.record_types().items() if t not in looked and not rt.abstract and not novas(hub, rt))


def keep(hub, actor: dict | None = None) -> None:
    """Give it to each type that has no workflow and has not been looked at. Idempotent, and where every type has been looked at it asks
    nothing of the database but that. Where Standard's permission lines are still the access schemes' (they could not be written), nothing
    is done: it is tried again."""
    if not (unseen := unlooked(hub)):
        return
    looked = hub.db.get_setting(GIVEN)
    ref = standard(hub)
    tid = ref.partition("/")[0]
    if hub.record_type(tid) is None or approved.in_force(hub, ref) is None \
            or hub.record_type(permission_lines.TYPE) is not None and not permission_lines.written(hub):
        return
    first = looked is None   # who may move is taken from who may edit once: what is said of a later type was chosen
    seen = sorted({*(looked or []), *unseen})
    new, left = _wanting(hub, unseen)
    if not new:
        hub.db.set_setting(GIVEN, seen)
        if left:
            hub.track.append(approved.HUB, "organization.types_given_a_workflow", f"workflow:{ID}", data={"types": "", "left": "; ".join(left)})
        return
    with hub._definitions_change():
        writer, src, row = approved.by_nova(actor), TEXT.read_text(), hub._active_row("workflow", ID)
        if row is None:
            hub._install_put(writer, "", None, "workflow", ID, src, ID)
            hub._defs_reset()
        elif row["source"] != src and not row.get("module") and row.get("author") == writer["id"]:   # an older text of Nova's own
            hub._put_version(writer, "workflow", ID, src, "Kept in step with Nova", "", None, "workflow.upgraded")
            hub._defs_reset()
        if not every_type(hub, ID):   # the organization has a workflow of its own by that id
            return
        replaced = _move_as_edit(hub, new) if first and hub.record_type(permission_lines.TYPE) is not None else []
        _change_lines(hub, ref, lambda rows: [*rows, *({"type": t, "workflow": ID} for t in new)],
                      "Says which workflow the types that had none follow")
        hub.db.set_setting(LINES, sorted({*(hub.db.get_setting(LINES) or []), *new}))
        idle = [f"{r['type']}: {r.get('workflow')}" for r in _rows_of(hub, ref) if r["type"] not in hub.kept_in_spaces()
                and r["type"] not in new and not every_type(hub, r.get("workflow"))]
        hub.db.set_setting(GIVEN, seen)
        hub.track.append(approved.HUB, "organization.types_given_a_workflow", f"workflow:{ID}",
                         data={"types": ", ".join(new), "move_replaced": "; ".join(replaced), "left": "; ".join(left), "without_effect": "; ".join(idle)})
    if hasattr(hub.records, "give_workflow"):
        for t in new:
            hub.records.give_workflow(t, ID)


def _wanting(hub, unseen: list[str]) -> tuple[list[str], list[str]]:
    """Which of the types ``unseen`` to give it, and those that are left without it, in words: a type with a field of its own where a
    state would be kept, and one a workflow in force is about, or about one above it, whose work may go by the Move list."""
    named = {g["type"] for g in specifications.workflows_given(hub)}
    about = _about(hub)
    own = set(hub.space_types())
    kinds = hub.record_types()
    rows = {r["type_id"]: r["author"] for r in hub.db.type_versions.find({"type_id": {"$in": unseen}, "status": "active"},
                                                                        fields=["type_id", "author"])}
    out, left = [], []
    for t in unseen:
        rt = kinds[t]
        if t in own or t in named:
            continue
        if own_workflow(hub, t) or rows.get(t) in (None, approved.HUB["id"]):
            continue
        if _own_status(rt):
            left.append(f"{t}: it has a field of its own named {schema.STATE_KEY}, so it is given no workflow")
            continue
        if flows := [title for x in (t, *rt.ancestors) for title in about.get(x, ())]:
            left.append(f"{t}: a workflow is about it already ({', '.join(flows)}), so its Move list is left as it is and it is given no "
                        f"workflow: give it a line if you want")
            continue
        out.append(t)
    return out, left


def _about(hub) -> dict[str, list[str]]:
    """The titles of the workflows in force, by the type each is about; not of those about every type."""
    out: dict[str, list[str]] = {}
    for wid in sorted(hub.db.workflow_versions.distinct("workflow_id", {"status": "active"})):
        wf = hub._active_workflow(wid)
        if wf is not None and wf.record and wf.record != schema.ROOT:
            out.setdefault(wf.record, []).append(wf.title)
    return out


def _rows_of(hub, ref: str) -> list[dict]:
    return (approved.in_force(hub, ref)[0]["data"].get("workflows")) or []


def _change_lines(hub, ref: str, change, why: str) -> None:
    """The workflow lines of Standard as ``change`` makes them, in force and in a next version somebody is writing."""
    tid, _, rid = ref.partition("/")
    said = approved.in_force(hub, ref)[0]["data"]
    now = hub.records.read(tid, rid)
    draft = None if now.get(approved.STATUS) == approved.IN_FORCE else now
    approved.put_again(hub, ref, {**{k: v for k, v in said.items() if k not in ("meta", approved.STATUS)},
                                  "workflows": change(said.get("workflows") or [])}, why)
    if draft:
        with hub.db:
            rec = hub.records.update(tid, rid, {**draft, "meta": hub.records.read(tid, rid)["meta"],
                                                "workflows": change(draft.get("workflows") or [])})
            hub._write_version(hub.record_type(tid), rec, approved.HUB, None, comment=why)
            hub.track.append(approved.HUB, "record.updated", ref, data={"changed": ["workflows"]})


def outgrown(hub) -> list[str]:
    """The types Nova gave ``plain`` that have a workflow or states of their own by now, and those whose records are still going over."""
    kinds = hub.record_types()
    return sorted({*(t for t in hub.db.get_setting(LINES) or [] if t in kinds and own_workflow(hub, t)), *(hub.db.get_setting(LEAVING) or [])})


def follow(hub) -> None:
    """:func:`let_go` of whatever has a workflow of its own by now: asked where one comes into force, and where the hub opens. What was
    approved stands: a failure is written on the track, and the next of these goes on with what is left."""
    try:
        if grown := outgrown(hub):
            let_go(hub, grown)
    except Exception as exc:  # noqa: BLE001
        if hub.db.in_transaction():
            raise
        hub.track.append(approved.HUB, "organization.upgrade_failed", f"workflow:{ID}", data={"error": str(exc)[:500]})


def let_go(hub, types: list[str]) -> None:
    """The types ``types`` have a workflow of their own: the line of each that is as Nova wrote it goes, and then its active records go on
    as records with no state do; drafts and archived ones stay on ``plain``, and are named on the track. A line the organization changed
    is its own, and nothing is done. The lines go in one change; the records follow a portion at a time, each portion in a transaction of
    its own (a type may have more of them than one transaction holds), and a later start goes on with what a failure left."""
    ref = standard(hub)
    if approved.in_force(hub, ref) is None:
        return
    mine = [r["type"] for r in _rows_of(hub, ref) if r["type"] in types and r.get("workflow") == ID]
    lines = set(hub.db.get_setting(LINES) or [])
    if mine or lines & set(types):
        with hub._definitions_change():
            if mine:
                _change_lines(hub, ref, lambda rows: [r for r in rows if not (r.get("type") in mine and r.get("workflow") == ID)],
                              "A type has a workflow of its own")
                hub.db.set_setting(LEAVING, sorted({*(hub.db.get_setting(LEAVING) or []), *mine}))
                hub.track.append(approved.HUB, "organization.types_left_plain", f"workflow:{ID}", data={"types": ", ".join(mine)})
            hub.db.set_setting(LINES, sorted(lines - set(types)))
    for t in hub.db.get_setting(LEAVING) or []:
        rt = hub.record_types().get(t)
        if rt is not None and (rt.workflow or {}).get("id") != ID:
            _take_up(hub, rt)
        hub.db.set_setting(LEAVING, [x for x in hub.db.get_setting(LEAVING) or [] if x != t])


def _take_up(hub, rt) -> None:
    """The active records of ``rt`` that follow ``plain`` are left as records made before their type had a workflow: they say no state and
    take the type's. One that says "active" is written once more, so that its history says why it no longer does; one that says no state is
    not. The others stay as they are."""
    on = {"type": rt.id, "workflow": ID}
    active = {**on, f"data.{schema.STATE_KEY}": {"$in": [None, "active"]}}
    moved = versions = 0
    while rows := hub.db.records.find(active, fields=["_id", "data"], limit=PORTION):
        with hub.db:
            for row in rows:
                if row["data"].get(schema.STATE_KEY):
                    tid, _, rid = row["_id"].partition("/")
                    rec = hub.records.update(tid, rid, {k: v for k, v in hub.records.read(tid, rid).items() if k != schema.STATE_KEY})
                    hub._write_version(rt, rec, approved.HUB, None, comment="Its type has a workflow of its own")
                    versions += 1
            hub.db.records.update({"_id": {"$in": [r["_id"] for r in rows]}},
                                  {"$set": {"workflow": None}, "$unset": {"data.meta.workflow": ""}}, many=True)
            if rt.workflow:
                hub.records.give_workflow(rt.id, rt.workflow["id"])
        moved += len(rows)
    left = hub.db.records.find(on, fields=["_id", "data"])
    kept = [f"{hub.key_of(r['_id']) or r['_id']} ({r['data'].get(schema.STATE_KEY)})" for r in left[:NAMED]]
    if len(left) > NAMED:
        kept.append(f"and {len(left) - NAMED} more")
    hub.track.append(approved.HUB, "organization.records_left_plain", f"workflow:{ID}",
                     data={"type": rt.id, "records": moved, "versions": versions, "kept": "; ".join(kept)})


def with_move_as_edit(hub, lines: list[dict], types: list[str]) -> tuple[list[dict], list[tuple[str, list[str]]]]:
    """``lines`` with the Move list of each of ``types`` being its Edit list, and whoever was on Move alone on View; each type whose Move
    list somebody loses or gains, with those who were on it. A kind of one of them that goes by its line keeps the line it had."""
    out = [dict(x) for x in lines]
    said = []
    kinds = hub.record_types()
    for t in types:
        rt = kinds[t]
        line = permission_lines.by_type_of(out)(rt)
        if line is None:
            continue
        edit, move = permission_lines.on(line, "edit"), permission_lines.on(line, "move")
        if edit == move:
            continue
        at = next(n for n, x in enumerate(out) if x is line)
        named = {x for one in out for x in one["types"]}
        keep_ = sorted(k for k, kt in kinds.items() if k not in named and k not in types and t in kt.ancestors
                       and permission_lines.by_type_of(out)(kt) is line)
        mine = {**{k: v for k, v in line.items() if k not in ("types", "lists", "fields")}, "types": [t], "move": sorted(edit),
                "view": sorted(set(line.get("view") or []) | (move - edit))}
        if line["types"] == [t] and not keep_:
            out[at] = {**line, "move": mine["move"], "view": mine["view"]}
        else:
            fields = (line.get("fields") or {}).get(t)
            rest = {**line, "types": sorted(({*line["types"]} - {t}) | set(keep_))}
            if fields:
                mine["fields"] = {t: fields}
                rest["fields"] = {k: v for k, v in line["fields"].items() if k != t}
                if not rest["fields"]:
                    del rest["fields"]
            if rest["types"]:
                out[at] = rest
                out.append(mine)
            else:
                out[at] = mine
        said.append((t, sorted(move)))
    return out, said


def _move_as_edit(hub, new: list[str]) -> list[str]:
    """:func:`with_move_as_edit` of every permission specification, in force or being written; the Move lists that were replaced, in
    words."""
    words, changed = [], False
    for row in list(hub.db.records.find({"type": permission_lines.TYPE}, fields=["_id"])):
        ref = row["_id"]
        tid, _, rid = ref.partition("/")
        now = hub.records.read(tid, rid)
        if now is None:
            continue
        got = approved.in_force(hub, ref)
        why = "The Move list of a type that had no states is its Edit list"
        replaced: dict = {}
        if got:
            lines, said = with_move_as_edit(hub, got[0]["data"].get("lines") or [], new)
            if said:
                replaced.update(said)
                changed = True
                approved.put_again(hub, ref, {**{k: v for k, v in got[0]["data"].items() if k not in ("meta", approved.STATUS)},
                                              "lines": lines}, why)
        if not got or now.get(approved.STATUS) != approved.IN_FORCE:
            lines, said = with_move_as_edit(hub, now.get("lines") or [], new)
            if said:
                replaced.update(said)
                changed = True
                with hub.db:
                    rec = hub.records.update(tid, rid, {**now, "meta": hub.records.read(tid, rid)["meta"], "lines": lines})
                    hub._write_version(hub.record_type(tid), rec, approved.HUB, None, comment=why)
                    hub.track.append(approved.HUB, "record.updated", ref, data={"changed": ["lines"]})
        words += [f"{ref}, {t}: Move was {', '.join(hub.role_name([g]) for g in groups) or 'nobody'}" for t, groups in replaced.items()
                  if groups]
    if changed:
        permission_lines._forget(hub)
        permission_lines._keep_lists(hub)
    return words
