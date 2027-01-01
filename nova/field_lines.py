"""Which fields of a record fewer people read or change, as the permission specification of its space says (#782).

The line of a type in a specification (``nova/permission_lines.py``) may hold ``fields``: ``{type: {field name: {"view": groups, "change":
groups}}}``. It only narrows. Whoever may not read the record doesn't read its field; whoever changes the field reads it too and edits the
record. A field that is not said, or a list that is not, is as the record is. What the type's text says of the field (``scheme``,
``change_by``) holds as well: both must allow. A limit said for a type holds for its kinds.

**The specification is that of the space the record is in** (``Reach.follows``), so the answer belongs to a record. ``visibility.hidden_fields``
is the one place that asks: every reader goes through it. Where it is given no record, a field is closed if any specification that holds for
records the member may view closes it; with :data:`SOMEWHERE` (is there a column for it at all?), only if every one does.

A field whose readers are limited has an access class of its own, ``field:<type>.<name>``, so that whatever keeps words by the classes they
were taken from (a run's steps, a message, a search's words) keeps these too, and a workflow or an action is checked as for a field with a
scheme of its own (:func:`guards`). A limit on who changes it gives it no such class.

**A record may hold a value under a field its type no longer has** (an edit took the field out, or it left with a connector or a module).
:func:`gone` says which those are, and they are read as the field was: by the lines that still say something of it, and by the access list
the newest version of the type that had it put it in."""
from __future__ import annotations

import contextlib
import contextvars

from . import remarks, schema

PREFIX = "field:"
SOMEWHERE = "somewhere"   # in place of a record: is it open in any space of theirs?


class Under(str):
    """In place of a record: the specification itself, by reference."""


def class_of(rtype: str, name: str) -> str:
    return f"{PREFIX}{rtype}.{name}"


def lines(hub) -> dict[str, list[dict]]:
    """The lines in force of every specification there is, by its reference, for those that say something of a field somewhere. Where the
    last change of a specification found none (``permission_lines._keep_lists``), none of them is read for it."""
    from . import permission_lines
    from . import specifications

    def work():
        if not hub.pack or hub._defs.get(("fields somewhere",)) is False:
            return {}
        return naming_fields({permission_lines.STANDARD: specifications.says(hub, permission_lines.STANDARD), **{
            ref: {"lines": x} for ref, x in permission_lines.said(hub).items()}})
    return hub._worked_out(("field lines",), work)


def naming_fields(said: dict) -> dict[str, list[dict]]:
    """Of what specifications say, by reference (None: not in force), the lines of those that say something of a field."""
    found = {ref: (x or {}).get("lines") or [] for ref, x in said.items()}
    return {ref: x for ref, x in found.items() if any(line.get("fields") for line in x)}


def said_fields(line: dict):
    """``(type, field name, what is said)`` for each field a line limits."""
    return ((t, name, entry) for t, names in (line.get("fields") or {}).items() for name, entry in names.items())


_SUPPOSED: contextvars.ContextVar = contextvars.ContextVar("fields supposed limited", default=None)


@contextlib.contextmanager
def supposing(found: dict[str, set]):
    """Within it, the fields limited for readers are ``found`` (names by type) and no other: what a check would say if they were."""
    token = _SUPPOSED.set(found)
    try:
        yield
    finally:
        _SUPPOSED.reset(token)


def supposed() -> bool:
    """Whether a check is being made as if other fields were limited (:func:`supposing`): what it works out is not kept."""
    return _SUPPOSED.get() is not None


def limited(hub, write: bool = False) -> dict[str, frozenset]:
    """The names of the fields that some specification limits for readers (``write``: for readers or for who changes), by the type they are
    said of."""
    supposed = _SUPPOSED.get()
    if supposed is not None:
        return supposed
    def work():
        out: dict[str, set] = {}
        for found in lines(hub).values():
            for line in found:
                for t, name, entry in said_fields(line):
                    if write or "view" in entry:
                        out.setdefault(t, set()).add(name)
        return {t: frozenset(v) for t, v in out.items()}
    return hub._worked_out(("fields limited", write), work)


def gone(hub, rt) -> list[dict]:
    """The fields that a version of ``rt`` (or of a type above it) had and that it has no longer, each as the newest version that had it says
    it, ``data_class`` being the access list of its own. One that a record can hold and that some reader may not read stays shut to them."""
    if rt is None:
        return []
    had = hub._worked_out(("fields had", rt.id, rt.ancestors), lambda: _had(hub, rt))
    if "" in had:   # a version that can't be read may be the one that had a field a line names: the line counts all the same
        named = frozenset().union(*(limited(hub, True).get(t, ()) for t in (rt.id, *rt.ancestors)))
        had = {**{n: {"name": n, "path": n, "label": schema.default_label(n), "type": "string", "data_class": None} for n in sorted(named)}, **had}
    if not had:
        return []
    here = {f["name"] for f in rt.fields}
    return [{**f, "columns": list(f.get("columns", {}).values()), "data_class": f["data_class"] if f["data_class"] != rt.data_class else None}
            for name, f in had.items() if name not in here]


def with_gone(hub, rt) -> list[dict]:
    """The fields of ``rt`` and those it had (:func:`gone`), each table with the columns it had too: what a record can refer to another by.
    A column has no readers of its own, but the record it names can keep its row, or the cell, from somebody."""
    had = hub._worked_out(("fields had", rt.id, rt.ancestors), lambda: _had(hub, rt))
    out = []
    for f in rt.fields:
        columns = (had.get(f["name"]) or {}).get("columns") or {}
        here = {c["name"] for c in f.get("columns") or []}
        more = [c for name, c in columns.items() if name not in here] if f["type"] == "table" else []
        out.append({**f, "columns": [*f["columns"], *more]} if more else f)
    out += gone(hub, rt)
    if "" in had:   # a version that can't be read may have said a column no other does: what a row holds under one is asked too
        out = [{**f, "unread": True} if f["type"] == "table" else f for f in out]
    return out


def guards_of(hub, found: str) -> set[str]:
    """:func:`guards` of the field named ``Type.field``, without the record's own class."""
    tid, _, name = found.partition(".")
    rt = hub.record_type_for_reading(tid)
    f = next((g for g in held(hub, rt) if g["name"] == name), None)
    return guards(hub, rt, f) - {rt.scheme} if f is not None else set()


def held(hub, rt) -> list[dict]:
    """Every field a record of ``rt`` may hold a value in: the type's own, and those it had (:func:`gone`)."""
    return [*rt.fields, *gone(hub, rt)] if rt is not None else []


def _versions(hub, tid: str) -> list[dict | None]:
    """Each version of the type that has been in force, newest first, as data; None for one that can't be read."""
    def rows():
        out: dict[str, list] = {}
        for row in sorted(hub._type_rows(), key=lambda r: -r["version"]):
            out.setdefault(row["type_id"], []).append(row["source"])
        return out

    def read():
        found = []
        for source in hub._worked_out(("type sources",), rows).get(tid, ()):
            try:
                found.append(remarks.raw(source))
            except remarks.TextError:
                found.append(None)
        return found
    return hub._worked_out(("type versions read", tid), read)


def _had(hub, rt) -> dict[str, dict]:
    """Each field that any version of ``rt``, or of a type above it, has said, as the newest that said it does. Under "": some version
    can't be read."""
    ids = [rt.id, *rt.ancestors]
    ids += [old for old, new in hub.type_renames().items() if new in ids]
    out: dict[str, dict] = {}
    for tid in ids:
        for doc in _versions(hub, tid):
            if doc is None:
                out[""] = {"name": "", "path": "", "label": "", "type": "string", "data_class": None, "unread": True}
                continue
            for f in doc.get("field") or []:
                if not (name := f.get("name")):
                    continue
                if name not in out:
                    out[name] = {"name": name, "path": f.get("path") or name, "label": f.get("label") or schema.default_label(name),
                                 "type": f.get("type") or "string", "rel": f.get("rel"), "list": bool(f.get("list")), "show": True,
                                 "from_file": f.get("from_file"), "data_class": f.get("scheme") or None, "columns": {}}
                for c in f.get("column") or []:
                    if c.get("name"):
                        out[name]["columns"].setdefault(c["name"], {"name": c["name"], "path": c["name"], "type": c.get("type") or "string",
                                                                    "row_link": c.get("row_link") is True})
    return out


def of_type(hub, rt, write: bool = False) -> list[dict]:
    """The fields of ``rt`` that some specification limits (:func:`limited`), each with its access class."""
    found = limited(hub, write)
    if rt is None or not found:
        return []
    names = frozenset().union(*(found.get(t, ()) for t in (rt.id, *rt.ancestors)))
    return [{**f, "data_class": class_of(rt.id, f["name"]), "limited": True} for f in (*rt.fields, *gone(hub, rt))
            if f["name"] in names] if names else []


def guarded(hub, rt) -> list[dict]:
    """Every field of ``rt`` that not everyone who reads a record may read, once for each class that guards it: the type's own
    (``rt.classed_fields``), and the one a specification's limit gives it."""
    return [*own_classed(hub, rt), *of_type(hub, rt)] if rt is not None else []


def own_classed(hub, rt) -> list[dict]:
    """The fields of ``rt``, and those it had (:func:`gone`), that an access list of their own keeps from some who read the record."""
    return [*rt.classed_fields, *(f for f in gone(hub, rt) if f["data_class"])]


def classes(hub, rt, f: dict) -> set[str]:
    """The access classes that guard words taken from the field ``f``."""
    return {rt.field_class(f), *(x["data_class"] for x in of_type(hub, rt) if x["name"] == f["name"])}


def guards(hub, rt, f: dict) -> set[str]:
    """The classes that a value of the field ``f`` goes with where it is copied: those that keep it from some who read the record, else
    the record's own."""
    return classes(hub, rt, f) - {rt.scheme} or {rt.scheme}


def copies(hub, was: list[dict], now: list[dict]) -> list[tuple[str, list[str]]]:
    """For each field whose readers the lines ``now`` limit otherwise than ``was`` did, what is in force that takes its value where fewer
    or other people are kept out: ``(the field in words, the actions, blocks and workflows)``."""
    old = {(t, name): entry.get("view") for line in was for t, name, entry in said_fields(line)}
    new = [(t, name) for line in now for t, name, entry in said_fields(line) if "view" in entry and entry["view"] != old.get((t, name))]
    out = []
    if new:
        with supposing({}):
            before = hub.copy_problems()
        for t, name in dict.fromkeys(new):
            with supposing({t: {name}}):
                after = hub.copy_problems()
            if found := [who for who, said in after.items() if said - before.get(who, set())]:
                out.append((label(hub, class_of(t, name)), found))
    return out


def view_lists(hub, ref: str, rt, name: str) -> list[str]:
    """The View lists that the specification ``ref`` puts on the field ``name`` of ``rt``, each of which has to let its reader."""
    return [obj for act, _, obj in _field_lists(hub, ref, rt, name) if act == "view"]


def _field_lists(hub, ref: str, rt, name: str):
    """``(act, relation, list)`` for each list the specification ``ref`` puts on the field."""
    from . import permission_lines
    for n, t, entry in entries(hub, ref, rt, name):
        obj = f"scheme:{permission_lines.lists_id(ref, n)}/{t}.{name}"
        yield from ((act, relation, obj) for act, relation in (("view", "viewer"), ("change", "editor")) if act in entry)


def entries(hub, ref: str, rt, name: str):
    """What the specification ``ref`` says of the field, each time it says something: the number of its line, the type said of it, and the
    groups for each act."""
    found = lines(hub).get(ref)
    if not found:
        return
    at = {t: (n, line) for n, line in enumerate(found) for t in line["types"]}
    for t in (rt.id, *rt.ancestors):
        above = hub.record_type_for_reading(t)
        held = next((at[x] for x in (t, *(above.ancestors if above else ())) if x in at), None)
        if held is not None and (entry := ((held[1].get("fields") or {}).get(t) or {}).get(name)):
            yield held[0], t, entry


def admits(hub, member: dict | None, ref: str, rt, name: str, write: bool = False) -> bool:
    """Whether the specification ``ref`` lets the member read (``write``: change) the field, as far as it says anything of it."""
    return all(member and hub.can(member, relation, obj) for act, relation, obj in _field_lists(hub, ref, rt, name) if act == "view" or write)


def _theirs(hub, member: dict | None, rt) -> list[str]:
    """The specifications that hold for records of the type the member may view; all that are in use, where they may view none."""
    from . import permission_lines
    held = rt.id in permission_lines.held(hub)
    refs = list(dict.fromkeys([permission_lines.usual_for(hub, rt.id), *(sorted(set(permission_lines.elsewhere(hub).values())) if held else [])]))
    return [r for r in refs if member and hub.can(member, "viewer", hub.lists_in(rt, r))] or refs


def open_to(hub, member: dict | None, rt, name: str, *, write: bool = False, where=None, reach=None) -> bool:
    """Whether the specifications let the member read (``write``: read and change) the field ``name`` of ``rt``. ``where``: the record or its
    ``Type/id``, whose space says which holds; :class:`Under`, the specification; :data:`SOMEWHERE`; None, no record is known."""
    if isinstance(where, Under):
        return admits(hub, member, str(where), rt, name, write)
    if where is not None and where != SOMEWHERE:
        ref = where if isinstance(where, str) else f"{where.get('resourceType')}/{where['id']}" if where.get("id") else None
        there = ref is not None and hub.row_of(ref) is not None   # where it is kept now, whatever an earlier version of it says
        if there or not isinstance(where, str):
            return admits(hub, member, (reach or hub.reach(member)).follows(ref if there else where), rt, name, write)
        where = None
    found = (admits(hub, member, ref, rt, name, write) for ref in _theirs(hub, member, rt))
    return any(found) if where == SOMEWHERE else all(found)


def hidden(hub, member: dict | None, rt, *, write: bool = False, where=None, reach=None) -> list[dict]:
    """The fields of ``rt`` that a specification keeps from the member (``write``: from being changed by them), as ``rt`` holds them."""
    shut = {f["name"] for f in of_type(hub, rt, write) if not open_to(hub, member, rt, f["name"], write=write, where=where, reach=reach)}
    return [f for f in (*rt.fields, *gone(hub, rt)) if f["name"] in shut] if shut else []


def reads_class(hub, member: dict | None, cls: str, where=None, reach=None, under: str | None = None, *, write: bool = False) -> bool:
    """:func:`open_to`, for words kept in a field's access class. ``under``: the specification, where that is what is known."""
    rtype, _, name = cls[len(PREFIX):].partition(".")
    rt = hub.record_type_for_reading(rtype)
    if rt is None:
        return False
    at = Under(under) if under and under != "*" else where
    return open_to(hub, member, rt, name, write=write, where=at, reach=reach)


def label(hub, cls: str) -> str:
    """A field's access class in words."""
    rtype, _, name = cls[len(PREFIX):].partition(".")
    rt = hub.record_type_for_reading(rtype)
    f = (rt.field(name) or next((g for g in gone(hub, rt) if g["name"] == name), None)) if rt is not None else None
    return f"{f['label']} of {rt.plural.lower()}" if f else cls


def lists(hub) -> set[tuple[str, str, str]]:
    """What the authorizer holds for the fields: who is on each list a line says."""
    from . import permission_lines
    from . import specifications
    out = set()
    for ref in (permission_lines.STANDARD, *permission_lines.others(hub)):
        for n, line in enumerate((specifications.says(hub, ref) or {}).get("lines") or []):
            for t, name, entry in said_fields(line):
                obj = f"scheme:{permission_lines.lists_id(ref, n)}/{t}.{name}"
                out |= {(obj, relation, f"group:{g}#member") for act, relation in (("view", "viewer"), ("change", "editor"))
                        for g in entry.get(act) or []}
    return out


def limits_here(found: list[dict], rt) -> bool:
    """Whether these lines say anything of the fields of ``rt``, or of those it takes from a type above it."""
    return any(t in (rt.id, *rt.ancestors) for line in found for t, _, _ in said_fields(line))


def compare(hub, was: list[dict], now: list[dict]) -> list[tuple[str, str, tuple, tuple, object]]:
    """Who reads and who changes a limited field more, and who less, by the lines ``now`` than by ``was``: ``(act, field name, who gains, who
    loses, type)``, members by id; ``act`` is "view" or "change"."""
    from . import permission_lines
    said = {(t, name) for found in (was, now) for line in found for t, name, _ in said_fields(line)}
    if not said:
        return []
    gone = hub.undefined_role_ids()
    members = {m["id"] for m in hub.members() if m.get("status") == "active" and m["kind"] != "automation"}
    ours: dict[str, set[str]] = {}

    def of(groups) -> set[str]:
        for g in set(groups) - ours.keys():
            ours[g] = set() if g in gone else {m["id"] for m in hub.group_members(g)} & members
        return set().union(set(), *(ours[g] for g in groups))

    def who(found: list[dict], rt, name: str, act: str) -> set[str]:
        by = permission_lines.by_type_of(found)
        line = by(rt)
        ok = of(permission_lines.on(line, "view"))
        if act == "change":
            ok = {m for m in ok & of(permission_lines.on(line, "edit")) if not hub.is_answer_only(hub.member(m))}
        for t in (rt.id, *rt.ancestors):
            above = hub.record_type(t)
            entry = (((by(above) if above else None) or {}).get("fields") or {}).get(t, {}).get(name) or {}
            for a in ("view", "change") if act == "change" else ("view",):
                if a in entry:
                    ok = ok & of(entry[a])
        return ok
    out = []
    for rt in permission_lines.in_spaces(hub):
        for name in sorted({name for t, name in said if t in (rt.id, *rt.ancestors) and rt.field(name)}):
            for act in ("view", "change"):
                a, b = who(was, rt, name, act), who(now, rt, name, act)
                if a != b:
                    out.append((act, name, tuple(sorted(b - a)), tuple(sorted(a - b)), rt))
    return out


def left_open(hub, ref: str, found: list[dict]) -> list[str]:
    """What the lines ``found``, as the specification ``ref`` would say them, leave to more groups than hold elsewhere, a sentence for each
    field: "Price of quotes: here everybody who may view quotes reads it. Standard: only Billing." Held against what ``ref`` in force says of
    the field, and Standard where that says nothing of it. Nothing is refused by it: what a specification says is what counts for who follows
    it, so whoever writes, sends and approves one is told (#782)."""
    from . import permission_lines, specifications
    held: dict[tuple, tuple] = {}
    gone_open = _gone_opened(hub, ref, found)
    for source in (ref, permission_lines.STANDARD):
        for line in (specifications.says(hub, source) or {}).get("lines") or []:
            for t, name, entry in said_fields(line):
                for act, groups in entry.items():
                    held.setdefault((t, name, act), ("In force" if source == ref else "Standard", set(groups)))
    if not held:
        return gone_open
    of, types, out = permission_lines.by_type_of(found), hub.record_types_for_reading(), gone_open
    for (t, name, act), (source, limit) in sorted(held.items()):
        rt = types.get(t)
        if rt is None or rt.field(name) is None or "everyone" in limit:
            continue
        lines_ = [x for x in (of(k) for k in types.values() if k.id == t or t in k.ancestors) if x is not None]   # (else closed)
        here = ((((of(rt) or {}).get("fields") or {}).get(t) or {}).get(name) or {}).get(act)
        may = "view" if act == "view" else "edit"
        opened = set(here) if here is not None and lines_ else set().union(set(), *(permission_lines.on(x, may) for x in lines_))
        if opened <= limit:
            continue
        verb = "reads" if act == "view" else "changes"
        who = f"{_named(hub, here)} {verb} it" if here is not None else \
            f"everybody who may {may} {schema.mid_sentence(rt.plural)} {verb} it"
        out.append(f"{rt.field(name)['label']} of {schema.mid_sentence(rt.plural)}: here {who}. {source}: only {_named(hub, limit)}.")
    return out


def _gone_opened(hub, ref: str, found: list[dict]) -> list[str]:
    """A sentence for each field no type has any more (:func:`gone`) whose line the lines ``found`` take out of ``ref``, as it is in force (of
    Standard, for one that is not), while records still hold what was in it: nothing would keep that from their readers."""
    from . import permission_lines, specifications
    was = specifications.says(hub, ref) or specifications.says(hub, permission_lines.STANDARD) or {}
    now = {(t, name) for line in found for t, name, entry in said_fields(line) if "view" in entry}
    out = []
    for t, name in sorted({(t, name) for line in was.get("lines") or [] for t, name, entry in said_fields(line) if "view" in entry} - now):
        rt = hub.record_type_for_reading(t)
        f = next((g for g in gone(hub, rt) if g["name"] == name), None)
        if f and hub.db.records.exists({"type": {"$in": hub.family(t)}, f"data.{f['path']}": {"$exists": True}}):
            out.append(f"{f['label']} of {schema.mid_sentence(rt.plural)}: the type no longer has this field and records still hold what was "
                       f"in it. Without its line, whoever reads them reads that too.")
    return out


def _named(hub, groups) -> str:
    names = sorted((hub.group_name(g) for g in groups), key=str.casefold)
    return f"{', '.join(names[:-1])} and {names[-1]}" if len(names) > 1 else names[0] if names else "nobody"


def with_field(line: dict, rtype: str, name: str, entry: dict | None) -> dict:
    """``line`` saying ``entry`` of a field (None, or nothing in it: the field is as the record)."""
    said = {t: dict(v) for t, v in (line.get("fields") or {}).items()}
    said.setdefault(rtype, {}).pop(name, None)
    if entry:
        said[rtype][name] = entry
    said = {t: v for t, v in said.items() if v}
    return {**{k: v for k, v in line.items() if k != "fields"}, **({"fields": said} if said else {})}


FIXED = "it says which record this is (its state, owner, parent or subject): it is read by whoever reads the record"


def may_limit(rt, f: dict) -> bool:
    """Whether fewer people than read the record can read this field: not what says which record it is."""
    keep = {(rt.lifecycle or {}).get("path"), (rt.part_of or {}).get("path"), (rt.owner or {}).get("path"), rt.parent}
    subj = (rt.base_map.get("subject") or {}).get("fields") or []
    return not (f["path"] in keep or f["name"] in subj or (f["rel"] == "subject" and f["type"] == "reference"))


def problems(hub, found: list[dict], held: list[dict] = ()) -> list[str]:
    """What is wrong with what the lines say of fields, in words. ``held``: the lines in force, whose words stay sayable: a type, a field or a
    group that is gone since."""
    was = {(t, name): entry for line in held for t, name, entry in said_fields(line)}
    groups, out, seen = set(hub.group_names()), [], set()
    groups |= {g for entry in was.values() for act in ("view", "change") for g in entry.get(act) or []}
    for line in found:
        said = line.get("fields") or {}
        if not isinstance(said, dict) or any(not isinstance(v, dict) or any(not isinstance(x, dict) for x in v.values()) for v in said.values()):
            out.append("say each field by its type: who may view it, and who may change it")
            continue
        for t, name, entry in said_fields(line):
            rt = hub.record_type(t)
            if was.get((t, name)) == entry and (rt is None or rt.field(name) is None):
                continue
            if rt is None or not {rt.id, *rt.ancestors} & set(line.get("types") or []):
                out.append(f"{rt.label if rt else t} is not on the line that says who reads its fields")
                continue
            what = f"{rt.label} {name}"
            f = rt.field(name)
            if f is None:
                out.append(f"{rt.label} has no field {name!r}")
                continue
            what = f"{rt.label} {f['label']}"
            if (t, name) in seen:
                out.append(f"{what} is said twice")
            seen.add((t, name))
            if not may_limit(rt, f):
                out.append(f"{what}: {FIXED}")
            out += [f"{what}: {k!r} is nothing a line says of a field" for k in entry if k not in ("view", "change")]
            for act in ("view", "change"):
                if act in entry and not isinstance(entry[act], list):
                    out.append(f"{what}: say which groups may {act} it")
                else:
                    out += [f"{what}: there is no group {g}" for g in entry.get(act) or [] if g not in groups]
    kept: dict[str, dict] = {}   # what stands around a field whose readers are limited holds it: it is limited the same way
    for line in found:
        for t, name, entry in said_fields(line) if isinstance(line.get("fields"), dict) else ():
            if isinstance(entry, dict) and isinstance(entry.get("view"), list):
                kept.setdefault(t, {})[name] = ",".join(sorted(map(str, entry["view"])))
    for t, names in kept.items():
        if (rt := hub.record_type(t)) is not None:
            out += schema._check_field_classes(rt, {n: v for n, v in names.items() if rt.field(n)})
    return out
