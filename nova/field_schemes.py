"""A field that a record type keeps in an access list of its own (``scheme``) is moved into the permission specifications, where the
move is clean (#782). Who may do what is said there, and a record type is its fields (``nova/field_lines.py``).

When Nova opens, and in the step of an install or an upgrade, each specification in force that has a line for the type says of the field what
the access list said: the groups on View read it, those on Edit change it. From then on the type's text may still name the list and it is not
read for that field (:func:`as_used`); what was kept in the list's name before (a run's steps, a message) stays behind the list, which nothing
changes for the field any more. It is done only where nobody may see or change more or less for it (:func:`plan`); any other field is read as
before, and Standard's page says which and why."""
from __future__ import annotations

import copy
import logging

from . import approved, field_lines, permission_lines, schema, specifications

SETTING = "field_schemes_said"   # {"<type>.<field>": the list it was in}: what is said in specifications now
KEPT = "field_schemes_kept"   # {"<type>.<field>": why not}, as last logged: it is said once, not at each start
WHY = "Says who reads fields that their record types' own access lists said: nobody may see or change more, or less, than before"
ACTS = (("view", "view"), ("change", "edit"))   # what a line says of a field, and what was asked of the access list for it

log = logging.getLogger(__name__)


def said(hub) -> dict[tuple[str, str], str]:
    """The fields that specifications say now, each by the type that declares it and its name, with the list it was in."""
    return hub._worked_out(("field schemes said",), lambda: {
        tuple(k.rsplit(".", 1)): v for k, v in (hub.db.get_setting(SETTING) or {}).items()})


def _moved(hub, rt) -> dict[str, str]:
    """The fields of ``rt`` that are read by the specifications and no longer by the list their text names."""
    found, ids = said(hub), {rt.id, *rt.ancestors}
    return {name: sid for (t, name), sid in found.items() if t in ids and (rt.field(name) or {}).get("data_class") == sid}


def as_used(hub, rt):
    """``rt`` with each moved field in no list of its own: every reader asks the permission specification about it, as of any field
    with a limit (``nova/field_lines.py``)."""
    moved = _moved(hub, rt) if said(hub) else {}
    if not moved:
        return rt

    def work():   # (the type it was made from is kept beside it: its id is never another's)
        made = copy.copy(rt)
        made.fields = [{**f, "data_class": None} if f["name"] in moved else f for f in rt.fields]
        return rt, made
    return hub._worked_out(("field schemes used", id(rt), tuple(sorted(moved))), work)[1]


def classes_of(hub, scheme: str, rtype: str | None = None) -> set[str]:
    """The access classes that the fields moved out of the list ``scheme`` have now (of ``rtype``'s line of types, where given): what
    read ``record:<scheme>``, or withheld the list's records, goes on reading or withholding them."""
    found = [(t, name) for (t, name), sid in said(hub).items() if sid == scheme]
    if not found:
        return set()
    types = hub.record_types_for_reading()
    mine = types.get(rtype) if rtype else None
    kin = [rt for rt in types.values() if not rtype or mine is not None and (rt.id == rtype or rtype in rt.ancestors or rt.id in mine.ancestors)]
    return {field_lines.class_of(rt.id, name) for rt in kin for t, name in found if (t == rt.id or t in rt.ancestors) and rt.field(name)}


# ------------------------------------------------------------------------------------------------ the upgrade
def _declared(types: dict) -> dict[tuple[str, str], str]:
    """Each field that is in an access list of its own, by the highest type that has it so, with the list."""
    out = {}
    for rt in types.values():
        for f in rt.classed_fields:
            name, sid = f["name"], f["data_class"]
            has = [t for t in (rt.id, *rt.ancestors) if t in types and (types[t].field(name) or {}).get("data_class") == sid]
            out[(min(has, key=lambda t: len(types[t].ancestors)) if has else rt.id, name)] = sid
    return out


def _lists(hub, sid: str) -> tuple[dict[str, list[str]] | None, str]:
    """The groups that view and change what is in the list ``sid``, as a line would say them, or None and why a line can't."""
    subjects = {rel: set() for rel in ("viewer", "editor", "creator", "deleter", "mover", "commenter")}
    for _, rel, sub in hub.authz.read(obj=f"scheme:{sid}"):
        if rel in subjects:
            subjects[rel].add(sub)
    if any(not (s.startswith("group:") and s.endswith("#member")) for on in subjects.values() for s in on):
        return None, "somebody is on the list by name, and a line names groups only"
    groups = lambda rels: sorted({s[6:].partition("#")[0] for r in rels for s in subjects[r]})   # noqa: E731
    return {"view": groups(subjects), "change": groups(("editor",))}, ""


def _same_people(hub, sid: str, entry: dict) -> bool:
    """Whether every member reads and changes by the groups of ``entry`` what they do by the list ``sid``."""
    in_groups = {act: {m["id"] for g in entry[act] for m in hub.group_members(g)} for act in entry}
    in_groups["change"] &= in_groups["view"]
    return all(bool(hub.allowed(m, asked, ("scheme", sid))) == (m["id"] in in_groups[act])
               for m in hub.members() if m.get("status") == "active" and m["kind"] != "automation" for act, asked in ACTS)


def plan(hub) -> tuple[dict, dict, dict]:
    """What the upgrade would do with the fields that are still in lists of their own: ``(moved, lines, kept)``. ``moved``: ``{(type,
    field): list}``; ``lines``: the new lines of each specification that says them, by its reference; ``kept``: ``{(type, field): why}``."""
    types = hub.record_types_for_reading()
    found = _declared(types)
    if not found:
        return {}, {}, {}
    if not permission_lines.written(hub):
        return {}, {}, {k: "the permission specification Standard is not written yet" for k in found}
    in_force = {ref: (specifications.says(hub, ref) or {}).get("lines") or []
                for ref in (permission_lines.STANDARD, *permission_lines.said(hub))}
    lines = {ref: x for ref, x in in_force.items() if x}
    of_types = {rt.data_class for rt in types.values()}
    moved, changed, kept = {}, {}, {}
    for (t, name), sid in sorted(found.items()):
        rt = types[t]
        if sid in of_types:
            kept[(t, name)] = "the list also guards whole records of a type, so what was kept in its name could not be told from theirs"
            continue
        if not field_lines.may_limit(rt, rt.field(name)):
            kept[(t, name)] = field_lines.FIXED
            continue
        entry, why = _lists(hub, sid)
        if entry is not None and not _same_people(hub, sid, entry):
            why = "not everybody on the list is in a group that could be named, or the list does not let in who its groups hold"
        if why:
            kept[(t, name)] = why
            continue
        new = {}
        for ref, now in lines.items():
            of = permission_lines.by_type_of(now)
            line = of(rt)
            if line is None:
                if any(of(x) is not None for x in types.values() if t in x.ancestors):
                    why = f"a specification has a line for a kind of {rt.label} and none for {rt.label}"
                    break
                continue
            was = ((line.get("fields") or {}).get(t) or {}).get(name)
            if was is not None and {k: sorted(v) for k, v in was.items()} != entry:
                why = "a permission specification already limits it with other groups"
                break
            new[ref] = (t, name, entry)
        if not why:
            tried = {ref: _saying(hub, changed.get(ref, lines[ref]), [said_]) for ref, said_ in new.items()}
            why = next((p for ref, x in tried.items() for p in field_lines.problems(hub, x, lines[ref])), "")
        if why:
            kept[(t, name)] = why
            continue
        moved[(t, name)] = sid
        changed.update(tried)
    return moved, changed, kept


def _saying(hub, lines: list[dict], fields: list[tuple[str, str, dict]]) -> list[dict]:
    """``lines`` saying each of ``fields`` on the line of its type, where one has it."""
    types = hub.record_types_for_reading()
    for t, name, entry in fields:
        line = permission_lines.by_type_of(lines)(types[t])
        if line is not None and name not in ((line.get("fields") or {}).get(t) or {}):
            lines = [field_lines.with_field(x, t, name, entry) if x is line else x for x in lines]
    return lines


def _write(hub, ref: str, lines: list[dict], fields: list) -> None:
    """``ref`` in force says ``lines``, and so does a next version that somebody is writing, which stays as far from approval as it was
    and says ``fields`` too: approving it must not open them."""
    tid, _, rid = ref.partition("/")
    standing, now = specifications.says(hub, ref), hub.records.read(tid, rid)
    waits = now.get(approved.STATUS) != approved.IN_FORCE
    authors = sorted(hub.revision_authors(ref)) if waits else None

    def write(data: dict, *, put: bool, authors=None) -> None:
        rec = hub.records.update(tid, rid, data)
        hub._write_version(hub.record_type(tid), rec, approved.HUB, None, comment=WHY, authors=authors)
        hub.track.append(approved.HUB, "record.updated", ref, data={"changed": ["lines"], "upgrade": True,
                                                                    **({approved.PUT: hub._record_digest(rec)} if put else {})})
    write({**{k: v for k, v in {**standing, "lines": lines}.items() if v is not None}, "meta": now["meta"], approved.STATUS: approved.IN_FORCE},
          put=True)
    if waits:
        again = hub.records.read(tid, rid)
        write({**now, "lines": _saying(hub, now.get("lines") or [], fields), "meta": again["meta"]}, put=False, authors=authors or None)


def convert(hub) -> None:
    """Moves each field that can be moved cleanly, in one transaction, and says once of each other why it was left. Idempotent."""
    if not hub.pack or hub.record_type(permission_lines.TYPE) is None:
        return
    moved, changed, kept = plan(hub)
    if moved:
        types = hub.record_types_for_reading()
        with hub._definitions_change():
            fields = [(t, name, _lists(hub, sid)[0]) for (t, name), sid in moved.items()]
            for ref, lines in changed.items():
                _write(hub, ref, lines, fields)
            hub.db.set_setting(SETTING, {**(hub.db.get_setting(SETTING) or {}), **{f"{t}.{name}": sid for (t, name), sid in moved.items()}})
            for key in ("field schemes said", "classes in use"):
                hub._defs.pop((key,), None)
        for t, name in moved:
            log.info("who reads %s of %s is said in permission specifications now", name, types[t].label)
    words = {f"{t}.{name}": why for (t, name), why in kept.items()}
    if words != (hub.db.get_setting(KEPT) or {}):
        for sentence in in_words(hub, kept):
            log.warning(sentence)
        hub.db.set_setting(KEPT, words)


def in_words(hub, kept: dict) -> list[str]:
    """What is said of each field that stays in its list."""
    types = hub.record_types_for_reading()
    return [f"{types[t].field(name)['label']} of {schema.mid_sentence(types[t].plural)} is still read by the access list its type names: "
            f"{why}. To have a permission specification say it, limit the field on the type's line there, then take \"scheme\" off the "
            f"field in the type's text." for (t, name), why in sorted(kept.items()) if t in types]
