"""Every record type has a workflow (#768). A type that says no states, and that no specification names, is given Nova's own ``plain``
(``base/workflows/plain.json``), once, by a line of the workflow specification Standard.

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
# core types whose records are Nova's own, which no organization's workflow is about
NOVAS = ("Definition", "SetupSpace", "InstalledModule", "Group", "SavedView", "Visualization", "OrganizationMember")


def every_type(hub, wid: str | None) -> bool:
    """Whether the workflow ``wid`` in force is about every record type."""
    wf = hub._active_workflow(wid) if wid else None
    return wf is not None and wf.record == schema.ROOT


def standard(hub) -> str:
    return f"{specifications.kind_of(hub, specifications.WORKFLOWS)}/{specifications.STANDARD}"


def unlooked(hub) -> list[str]:
    """The types that were never asked whether they want it. Nova's own and the members' types never are."""
    looked = {*(hub.db.get_setting(GIVEN) or []), *hub.specification_types()}
    return sorted(t for t, rt in hub.record_types().items() if t not in looked and not rt.abstract and not is_member_type(rt)
                  and not any(rt.is_a(x) for x in NOVAS))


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
    new, own_status = _wanting(hub, unseen)
    if not new:
        hub.db.set_setting(GIVEN, seen)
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
        _say_lines(hub, ref, new)
        idle = [f"{r['type']}: {r.get('workflow')}" for r in _rows_of(hub, ref) if r["type"] not in hub.kept_in_spaces()
                and r["type"] not in new and not every_type(hub, r.get("workflow"))]
        hub.db.set_setting(GIVEN, seen)
        hub.track.append(approved.HUB, "organization.types_given_a_workflow", f"workflow:{ID}",
                         data={"types": ", ".join(new), "move_replaced": "; ".join(replaced), "left": "; ".join(own_status), "without_effect": "; ".join(idle)})
    if hasattr(hub.records, "give_workflow"):
        for t in new:
            hub.records.give_workflow(t, ID)


def _wanting(hub, unseen: list[str]) -> tuple[list[str], list[str]]:
    """Which of the types ``unseen`` to give it, and those that cannot take it, in words: a type with a field of its own where a state
    would be kept."""
    named = {g["type"] for g in specifications.workflows_given(hub)}
    own = set(hub.space_types())
    kinds = hub.record_types()
    rows = {r["type_id"]: r["author"] for r in hub.db.type_versions.find({"type_id": {"$in": unseen}, "status": "active"},
                                                                        fields=["type_id", "author"])}
    out, left = [], []
    for t in unseen:
        rt = kinds[t]
        if t in own or t in named:
            continue
        written = rt.written or rt
        if written.workflow or written.lifecycle or schema.scope_of(written) or rows.get(t) in (None, approved.HUB["id"]):
            continue
        if any(f["path"].split(".")[0] == schema.STATE_KEY for f in written.fields if not f.get("of_workflow")):
            left.append(f"{t}: it has a field of its own named {schema.STATE_KEY}, so it is given no workflow")
            continue
        out.append(t)
    return out, left


def _rows_of(hub, ref: str) -> list[dict]:
    return (approved.in_force(hub, ref)[0]["data"].get("workflows")) or []


def _say_lines(hub, ref: str, new: list[str]) -> None:
    """A line for each in Standard, in force and in a next version somebody is writing."""
    tid, _, rid = ref.partition("/")
    said = approved.in_force(hub, ref)[0]["data"]
    now = hub.records.read(tid, rid)
    lines = [{"type": t, "workflow": ID} for t in new]
    draft = None if now.get(approved.STATUS) == approved.IN_FORCE else now
    approved.put_again(hub, ref, {**{k: v for k, v in said.items() if k not in ("meta", approved.STATUS)},
                                  "workflows": [*(said.get("workflows") or []), *lines]}, "Says which workflow the types that had none follow")
    if draft:
        with hub.db:
            rec = hub.records.update(tid, rid, {**draft, "meta": hub.records.read(tid, rid)["meta"],
                                                "workflows": [*(draft.get("workflows") or []), *lines]})
            hub._write_version(hub.record_type(tid), rec, approved.HUB, None, comment="Says which workflow the types that had none follow")
            hub.track.append(approved.HUB, "record.updated", ref, data={"changed": ["workflows"]})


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
