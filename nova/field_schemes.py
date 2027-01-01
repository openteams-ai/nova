"""A field that a record type keeps in an access list of its own (``scheme``) is moved into the permission specifications, where the
move is clean (#782). Who may do what is said there, and a record type is its fields (``nova/field_lines.py``).

When Nova opens, and in the step of an install or an upgrade, each specification in force that has a line for the type says of the field what
the access list said: the groups on View read it, those on Edit change it. From then on the type's text may still name the list, and the name
stays the class of the field and of what is taken from it, but who is on the list is no longer asked: who views or changes it is who the
specifications say (:func:`classes`). It is done only where nobody may see or change more or less for it (:func:`plan`); any other field is read as
before, and Standard's page says which and why."""
from __future__ import annotations

import logging

from . import field_lines, schema

SETTING = "field_schemes_said"   # {"<type>.<field>": the list it was in}: what is said in specifications now
KEPT = "field_schemes_kept"   # {"<type>.<field>": why not}, as last logged: it is said once, not at each start
WHY = "Says who reads fields that their record types' own access lists said: nobody may see or change more, or less, than before"
ACTS = (("view", "view"), ("change", "edit"))   # what a line says of a field, and what was asked of the access list for it

log = logging.getLogger(__name__)


def said(hub) -> dict[tuple[str, str], str]:
    """The fields that specifications say now, each by the type that declares it and its name, with the list it was in."""
    return hub._worked_out(("field schemes said",), lambda: {
        tuple(k.rsplit(".", 1)): v for k, v in (hub.db.get_setting(SETTING) or {}).items()})


def moved(hub, rt) -> set[str]:
    """The fields of ``rt`` that are read by the specifications and no longer by the list their text names."""
    found = said(hub)
    if not found or rt is None:
        return set()
    ids = {rt.id, *rt.ancestors}
    had = {f["name"]: f for f in field_lines.gone(hub, rt)}
    return {name for (t, name), sid in found.items() if t in ids and (rt.field(name) or had.get(name) or {}).get("data_class") == sid}


def classes(hub, scheme: str) -> list[str]:
    """For a list whose fields were moved, the access classes the specifications limit them by: who views or changes what is in the list is
    who may every one of these. Empty for any other list. A field, and what was taken from it, keeps the list's name as its class, so a
    restriction, a step's ``record:<scheme>`` and words already kept go by it as before."""
    types = hub.record_types_for_reading() if scheme in said(hub).values() else {}
    return sorted({field_lines.class_of(rt.id, name) for rt in types.values() for (t, name), sid in said(hub).items()
                   if sid == scheme and (t == rt.id or t in rt.ancestors) and name in moved(hub, rt)})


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
    from . import permission_lines, specifications
    types = hub.record_types_for_reading()
    found = {k: v for k, v in _declared(types).items() if said(hub).get(k) != v}
    if not found:
        return {}, {}, {}
    if not permission_lines.written(hub):
        return {}, {}, {k: "the permission specification Standard is not written yet" for k in found}
    in_force = {ref: (specifications.says(hub, ref) or {}).get("lines") or []
                for ref in (permission_lines.STANDARD, *permission_lines.said(hub))}
    lines = {ref: x for ref, x in in_force.items() if x}
    of_types = {rt.data_class for rt in types.values()}
    going, changed, kept = {}, {}, {}
    for sid in sorted(set(found.values())):   # who is on a list is asked of the list or of the specifications, never of both
        here, tried = sorted(k for k, v in found.items() if v == sid), dict(changed)
        for t, name in here:
            why = _one(hub, types, of_types, lines, tried, t, name, sid)
            if why:
                kept.update({k: why if k == (t, name) else "another field in the same list stays in it" for k in here})
                break
        else:
            going.update({k: sid for k in here})
            changed = tried
    return going, changed, kept


def _one(hub, types: dict, of_types: set, lines: dict, changed: dict, t: str, name: str, sid: str) -> str:
    """Why this field stays in its list; or nothing, and ``changed`` (the new lines of each specification, by its reference) says it."""
    from . import permission_lines
    rt = types[t]
    if sid in of_types:
        return "the list also guards whole records of a type"
    if not field_lines.may_limit(rt, rt.field(name)):
        return field_lines.FIXED
    entry, why = _lists(hub, sid)
    if why:
        return why
    if not _same_people(hub, sid, entry):
        return "not everybody on the list is in a group that could be named, or the list does not let in who its groups hold"
    new = {}
    for ref, now in lines.items():
        of = permission_lines.by_type_of(now)
        line = of(rt)
        if line is None:
            if any(of(x) is not None for x in types.values() if t in x.ancestors):
                return f"a specification has a line for a kind of {rt.label} and none for {rt.label}"
            continue
        was = ((line.get("fields") or {}).get(t) or {}).get(name)
        if was is not None and {k: sorted(v) for k, v in was.items()} != entry:
            return "a permission specification already limits it with other groups"
        new[ref] = _saying(hub, changed.get(ref, now), [(t, name, entry)])
    if not new:   # (whoever later adds a line would open it without knowing)
        return f"no permission specification has a line for {schema.mid_sentence(rt.plural)}"
    if wrong := [p for ref, x in new.items() for p in field_lines.problems(hub, x, lines[ref])]:
        return wrong[0]
    changed.update(new)
    return ""


def _saying(hub, lines: list[dict], fields: list[tuple[str, str, dict]]) -> list[dict]:
    """``lines`` saying each of ``fields`` on the line of its type, where one has it."""
    from . import permission_lines
    types = hub.record_types_for_reading()
    for t, name, entry in fields:
        line = permission_lines.by_type_of(lines)(types[t])
        if line is not None and name not in ((line.get("fields") or {}).get(t) or {}):
            lines = [field_lines.with_field(x, t, name, entry) if x is line else x for x in lines]
    return lines


def _write(hub, ref: str, lines: list[dict] | None, fields: list) -> None:
    """``ref`` in force says ``lines``, and so does a next version that somebody is writing, which stays as far from approval as it was
    and says ``fields`` too: approving it must not open them. One that was never in force (``lines`` None) is such a version and no more.
    Where a version being written says something else of a field, its words stay and whoever reads it is told (``field_lines.left_open``)."""
    from . import approved, specifications
    tid, _, rid = ref.partition("/")
    standing, now = specifications.says(hub, ref), hub.records.read(tid, rid)
    waits = now.get(approved.STATUS) != approved.IN_FORCE
    if lines is None and _saying(hub, now.get("lines") or [], fields) == (now.get("lines") or []):
        return
    authors = sorted(hub.revision_authors(ref)) if waits else None

    def write(data: dict, *, put: bool, authors=None) -> None:
        rec = hub.records.update(tid, rid, data)
        hub._write_version(hub.record_type(tid), rec, approved.HUB, None, comment=WHY, authors=authors)
        hub.track.append(approved.HUB, "record.updated", ref, data={"changed": ["lines"], "upgrade": True,
                                                                    **({approved.PUT: hub._record_digest(rec)} if put else {})})
    if lines is not None:
        write({**{k: v for k, v in {**standing, "lines": lines}.items() if v is not None}, "meta": now["meta"], approved.STATUS: approved.IN_FORCE},
              put=True)
    if waits:
        again = hub.records.read(tid, rid)
        write({**now, "lines": _saying(hub, now.get("lines") or [], fields), "meta": again["meta"]}, put=False, authors=authors or None)


def _unborn(hub) -> list[str]:
    """The specifications that were never in force: a draft, or one that waits for its first approval."""
    from . import permission_lines, written_for
    refs = (f"{permission_lines.TYPE}/{x['id']}" for x in hub.records.search(permission_lines.TYPE, limit=None, aside=True))
    return [r for r in refs if r != permission_lines.STANDARD and written_for.unborn(hub, r)]


def convert(hub) -> None:
    """Moves each field that can be moved cleanly, in one transaction, and says once of each other why it was left. Idempotent."""
    from . import permission_lines
    if not hub.pack or hub.record_type(permission_lines.TYPE) is None:
        return
    moved, changed, kept = plan(hub)
    if moved:
        types = hub.record_types_for_reading()
        with hub._definitions_change():
            fields = [(t, name, _lists(hub, sid)[0]) for (t, name), sid in moved.items()]
            for ref, lines in changed.items():
                _write(hub, ref, lines, fields)
            for ref in _unborn(hub):
                _write(hub, ref, None, fields)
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
