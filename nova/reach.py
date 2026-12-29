"""Access scoped to a record's members: what one member of the hub may reach under scopes.

A *scope type* says (``[members]``) that its records list their members, in a member field. A type *under a scope*
(``[access] scope = "<reference field>"``) has each record seen only by the members of the scope record it names, and
by who holds one of the scope type's *override* roles; a part of such a record takes its owner's scope. The scope
record itself falls under itself: its members and the override roles see it. This only narrows: reading still needs
the data class, and membership grants nothing by itself.

Three ways to ask, all through :class:`Reach`, built by ``Hub.reach(member)`` for one request or call (nothing is
kept between them: a removed member loses reach on their next request):

* ``keeps_from(ref_or_rec)``: whether the record is out of reach (``Hub.kept_from`` adds a subject's directive);
* ``apply(rec)``: the record, or the stub that says nothing about it (``visibility.redact`` calls it);
* ``filter(types)``: a database condition to AND into a query over ``records``, so a list, a count and a page come
  from the database and nothing is read to be dropped.

The database holds ``scope`` on every row of a scoped type (the scope record's ref; a scope record's own ref on its
own row; a part's owner's), and ``scope_members`` and ``scope_closed`` on a scope record's row, written with it
(:func:`columns`), so a change of members is one write and no scoped record is touched.

A record of a scoped type that names no scope (made before the field was required) is open to its readers.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from . import schema


def _ids(rec: dict, path: str | None) -> list[str]:
    """The member ids a record holds in a field of members (a list), without the ``member:`` of a reference."""
    out: list[str] = []
    for v in schema.get(rec, path) if path else []:
        for x in v if isinstance(v, list) else [v]:
            if isinstance(x, str) and x:
                out.append(x.removeprefix("member:"))
    return list(dict.fromkeys(out))


def _words(rec: dict, path: str | None) -> list[str]:
    """The distinct words (role ids) a record holds in a list field."""
    out: list[str] = []
    for v in schema.get(rec, path) if path else []:
        for x in v if isinstance(v, list) else [v]:
            if isinstance(x, str) and x:
                out.append(x)
    return list(dict.fromkeys(out))


@dataclass
class Plan:
    """What the hub's types say about scopes, read once per change of its types (``scoped``: type -> the field it is
    scoped by, ``roots``: scope type -> the topmost type in its chain that says ``[members]``, ``groups``: that root
    -> its scope types, ``falls``: scoped type -> the roots of the scopes it can fall under)."""
    scoped: dict[str, str] = field(default_factory=dict)
    scopes: dict[str, schema.Members] = field(default_factory=dict)
    roots: dict[str, str] = field(default_factory=dict)
    groups: dict[str, list[str]] = field(default_factory=dict)
    falls: dict[str, tuple] = field(default_factory=dict)
    labels: dict[str, str] = field(default_factory=dict)   # scoped type -> its scope type's label, lower case
    access: dict[str, dict] = field(default_factory=dict)  # type -> {"path": where its scope ref is} for [access]
    views: str | None = None  # the type of the organization's views: one of a space falls under what the space falls under


def plan_of(hub) -> Plan:
    """The hub's :class:`Plan` (kept with its definitions, so a change of a type makes it anew), with the types that were retired: what
    is limited stays so."""
    return hub._worked_out(("reach plan",), lambda: _plan(hub.record_types_for_reading(), hub.type_renames()))


def plan_stamp(hub) -> str:
    """What the plan says about where scope columns are written, as a short string: kept with the columns
    (``Hub._scopes_ready``) so a hub knows whether the rows were given them for the types now in force. Empty when no
    type is scoped."""
    import hashlib
    import json
    p = plan_of(hub)
    if not p.scoped:
        return ""
    body = {"scoped": {t: f for t, f in p.scoped.items() if t != p.views}, "access": p.access,
            "scopes": {t: [m.field, m.path, m.restricted_path, m.roles_path] for t, m in p.scopes.items()}}
    return hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()[:16]


def _plan(rts: dict, renames: dict | None = None) -> Plan:
    """``renames``: the type ids a module renamed, each with the id it has now (``Hub.type_renames``). A type whose text in
    force still names its owner by the old id is under it as before: what is private stays so."""
    p, now = Plan(), renames or {}
    for t, rt in rts.items():
        if rt.members:
            p.scopes[t] = rt.members
    if not p.scopes:
        return p
    for t in p.scopes:  # the topmost type in its chain that is a scope type: the family that shares one list
        chain = [a for a in (t, *rts[t].ancestors) if a in p.scopes]
        p.roots[t] = chain[-1]
        p.groups.setdefault(chain[-1], []).append(t)
    for t, root in p.roots.items():
        p.scoped[t] = p.scopes[t].field
        p.falls[t] = (root,)
        p.labels[t] = schema.mid_sentence(rts[root].label)
    for t, rt in rts.items():
        if rt.access and t not in p.scopes:
            f = rt.field(rt.access)
            roots = []
            for target in f["target"] if f else []:
                roots += [p.roots[s] for s in p.scopes if rts[s].is_a(now.get(target, target))]
            if roots:
                p.scoped[t] = rt.access
                p.falls[t] = tuple(dict.fromkeys(roots))
                p.labels[t] = schema.mid_sentence(rts[p.falls[t][0]].label)
                p.access[t] = {"path": f["path"]}
    grew = True
    while grew:  # a record falls under its owner's scope (a part, or an owned record), to any depth
        grew = False
        for t, rt in rts.items():
            if t in p.scoped or not rt.owner:
                continue
            owners = [o for o in p.scoped if any(rts[o].is_a(now.get(x, x)) for x in rt.owner["target"])]
            if owners:
                p.scoped[t] = rt.owner["field"]
                p.falls[t] = tuple(dict.fromkeys(r for o in owners for r in p.falls[o]))
                p.labels[t] = p.labels[owners[0]]
                grew = True
    p.views = next((t for t, rt in rts.items() if rt.is_a(schema.VIEW_BASE)), None)
    if p.views:   # (nova/view_records.py)
        p.scoped[p.views], p.falls[p.views], p.labels[p.views] = "space", tuple(dict.fromkeys(p.roots.values())), "space"
    return p


def scope_ref(hub, rec: dict | None, plan: Plan | None = None, _depth: int = 0, strict: bool = False,
              held: dict | None = None) -> str | None:
    """The scope record a record falls under (``Type/id``): a scope record, itself; a record under a scope
    (``[access]``), the record its field names; a part, its owner's (read from the owner's row; ``strict``: worked
    out from the owner's record, as ``give_scopes`` and ``verify`` do, not taken from a column they check). ``held``: the owners'
    rows read already, for one pass over many records."""
    if not rec or not isinstance(rec, dict):
        return None
    plan = plan or plan_of(hub)
    t = rec.get("resourceType") or ""
    if t not in plan.scoped:
        return None
    if t in plan.scopes:
        return f"{t}/{rec['id']}" if rec.get("id") else None
    if t in plan.access:
        ref = schema.ref_of(schema.first(rec, plan.access[t]["path"]))
        return ref if ref and ref.partition("/")[0] in plan.scopes else None
    rt = hub.record_type_for_reading(t)
    owner = schema.ref_of(rec.get("space")) if t == plan.views else \
        schema.ref_of(schema.first(rec, rt.owner["path"])) if rt is not None and rt.owner else None
    if not owner or _depth > 20:
        return None
    if held is None or owner not in held:
        row = hub.db.records.get(owner) or hub.db.records.get(hub.resolve_ref(owner) or "")   # (a deleted record names an owner as it was then)
        if held is not None:
            held[owner] = row
    else:
        row = held[owner]
    if not row:
        return None
    if "scope" in row and not strict:
        return row["scope"]
    return scope_ref(hub, row["data"], plan, _depth + 1, strict)  # an owner not yet given its column (give_scopes)


def columns(hub, rec: dict, strict: bool = False) -> dict:
    """What a record's row keeps for scopes, written with it: ``scope`` (for a scoped type) and, for a scope record,
    ``scope_members`` (the ids it lists), ``scope_roles`` (the roles it lists, when its type says ``roles``) and
    ``scope_closed`` (limited: its ``restricted`` field true, or none is named). Nothing for a record of a type that has none, so a hub without scopes stores nothing more."""
    plan = plan_of(hub)
    t = rec.get("resourceType") or ""
    if t not in plan.scoped:
        return {}
    out = {"scope": scope_ref(hub, rec, plan, strict=strict)}
    m = plan.scopes.get(t)
    if m:
        out["scope_members"] = _ids(rec, m.path)
        if m.roles_path:
            out["scope_roles"] = _words(rec, m.roles_path)
        out["scope_closed"] = True if not m.restricted_path else schema.first(rec, m.restricted_path) is True
    return out


def stub(hub, rec: dict, plan: Plan | None = None) -> dict:
    """What a record out of reach is to the member: its type and id, and that it is withheld (``meta.withheld``,
    ``scope: true``); no key, no title fields and no scope, so it says nothing of which scope it is in."""
    plan = plan or plan_of(hub)
    t = rec.get("resourceType") or ""
    label = plan.labels.get(t) or "scope"
    return {"resourceType": t, "id": rec.get("id"),
            "meta": {"withheld": {"note": f"Not shown: you are not a member of its {label}", "whole": True,
                                  "scope": True}}}


def neutral_title(hub, rec: dict) -> str:
    """The name of a stub: what it is, in a scope its reader is not in (nothing of the record itself)."""
    plan = plan_of(hub)
    t = rec.get("resourceType") or ""
    rt = hub.record_type_for_reading(t)
    what = rt.label if rt is not None else t
    label = plan.labels.get(t) or "scope"
    if t in plan.scopes:
        a = schema.with_article(label)
        return f"{a[0].upper()}{a[1:]} you are not in"
    return f"{what} in {schema.with_article(label)} you are not in"


class Reach:
    """What one member may reach under scopes, built per request or call (no cache across requests).

    ``member``: the member's dict (None: someone with no membership and no role, who reaches only what is open). The
    hub's own automation (``kind = "automation"``) is not limited, and a hub with no scoped types limits no one:
    ``sees_all``."""

    def __init__(self, hub, member: dict | None):
        self.hub = hub
        self.member = member
        self._roles: set[str] | None = None
        self._rows: dict[str, dict | None] = {}
        self._owners: dict[str, dict | None] = {}   # the rows of the records its records are kept under (``scope_ref``)
        self._lists: dict[tuple, tuple] = {}

    @property
    def plan(self) -> Plan:
        return plan_of(self.hub)

    @property
    def sees_all(self) -> bool:
        return (self.member or {}).get("kind") == "automation" or not self.plan.scoped

    # ------------------------------------------------------------------ who the member is
    @property
    def _id(self) -> str | None:
        return (self.member or {}).get("id")

    def _held(self) -> set[str]:
        if self._roles is None:
            ok = bool(self.member) and self.member.get("status", "active") == "active"
            self._roles = set(self.hub.roles_of(self._id)) if ok and self._id else set()
        return self._roles

    def overrides(self, root: str) -> bool:
        """Whether the member holds an override role of the scope types under ``root`` (a role is a role, held by a
        person or an agent)."""
        m = self.plan.scopes.get(root)
        return bool(m and set(m.override) & self._held())

    def reaches_whole(self, root: str) -> bool:
        """Whether the member reaches every record under the scope types of ``root`` today, as an override role of it
        does: automation, an override role of it, or a member of every closed scope record of it (one indexed query).
        Someone with no membership, or not active, is a member of none."""
        if self.sees_all or self.overrides(root):
            return True
        active = bool(self.member) and self.member.get("status", "active") == "active"
        flt = {"type": {"$in": list(self.plan.groups.get(root, ()))}, "scope_closed": True}
        if active and self._id:
            flt["scope_members"] = {"$ne": self._id}
            flt["scope_roles"] = {"$nin": sorted(self._held())}  # nor a role the record itself lists
        return not self.hub.db.records.find_one(flt, fields=["_id"])

    def _all_of(self, t: str) -> bool:
        """Whether an override role reaches every scope a record of this type can fall under."""
        return all(self.overrides(r) for r in self.plan.falls.get(t, ()))

    # ------------------------------------------------------------------ one record
    def scope_of(self, rec: dict) -> str | None:
        """The scope ref a record falls under (a scope record: itself; a part: its owner's)."""
        return scope_ref(self.hub, rec, self.plan, held=self._owners)

    def _scope_row(self, ref: str) -> dict | None:
        if ref not in self._rows:
            row = self.hub.db.records.get(ref)
            if row is not None and "scope_closed" not in row:  # a row kept before it had its columns
                row = {**row, **columns(self.hub, row["data"])}
            self._rows[ref] = row
        return self._rows[ref]

    def reaches(self, scope: str | None) -> bool:
        """Whether the member reaches the scope record at ``scope``: a member of it, or it is open, or an override
        role of its type is theirs. A scope that names none is open to all."""
        if not scope:
            return True
        if self.sees_all:
            return True
        root = self.plan.roots.get(scope.partition("/")[0])
        if root is None:
            return True
        if self.overrides(root):
            return True
        row = self._scope_row(scope)
        if row is None:
            return False
        return (not row.get("scope_closed") or self._id in (row.get("scope_members") or [])
                or bool(set(row.get("scope_roles") or ()) & self._held()))

    def keeps_from(self, ref_or_rec) -> bool:
        """True when the record (a ref ``Type/id``, or the record) is out of reach."""
        if ref_or_rec and self.hub.view_kept_from(self.member, ref_or_rec):
            return True
        if self.sees_all or not ref_or_rec:
            return False
        if isinstance(ref_or_rec, str):
            t = ref_or_rec.partition("/")[0]
            t = t if t in self.plan.scoped else self.hub.renamed_type(t)   # (history names a record by the ref it had then)
            if t not in self.plan.scoped or self._all_of(t):
                return False
            row = self.hub.row_of(ref_or_rec)
            if row is None:
                return False
            scope = row["scope"] if "scope" in row else scope_ref(self.hub, row["data"], self.plan)
            return not self.reaches(scope)
        t = ref_or_rec.get("resourceType") or ""
        if t not in self.plan.scoped or self._all_of(t):
            return False
        return not self.reaches(self.scope_of(ref_or_rec))

    def off_team(self, ref: str | None) -> bool:
        """True when the record ``ref`` falls under a scope record that lists people (its members) and the member is
        not one of them, whether or not the scope is limited to them: reading is ``keeps_from``'s, and this is who
        work about the record may be given to (a project's work goes to the people on it, though anyone may read an
        open project). A scope that lists no one has no team, so nobody is off it, and a holder of the scope's
        override role is never off it (they are named in a limited scope as they are read in it)."""
        if self.sees_all or not ref or "/" not in str(ref) or self.member is None:
            return False
        row = self.hub.db.records.get(str(ref))
        t = str(ref).partition("/")[0]
        if row is None or t not in self.plan.scoped or self._all_of(t):  # an override role is named, as it is read
            return False
        scope = row["scope"] if "scope" in row else scope_ref(self.hub, row["data"], self.plan)
        return self.off_scope_team(scope)

    def off_scope_team(self, scope: str | None) -> bool:
        """True when the scope record ``scope`` lists people and the member is neither one of them nor holds an override
        role of its type: the same rule as ``off_team``, for a record not yet written (a new one that names its scope),
        and for who a member field of a record in the scope may name."""
        if self.sees_all or not scope or self.member is None:
            return False
        root = self.plan.roots.get(scope.partition("/")[0])
        if root is None or self.overrides(root):
            return False
        row = self._scope_row(scope) or {}
        team = row.get("scope_members") or []
        return bool(team) and self._id not in team and not set(row.get("scope_roles") or ()) & self._held()

    def apply(self, rec: dict | None) -> dict | None:
        """The record, or the stub when it is out of reach (``None`` and non-records come back as they are)."""
        if not rec or not isinstance(rec, dict) or not self.keeps_from(rec):
            return rec
        return stub(self.hub, rec, self.plan)

    def stub(self, rec: dict) -> dict:
        return stub(self.hub, rec, self.plan)

    # ------------------------------------------------------------------ the database
    def _scopes(self, roots: tuple) -> tuple[list[str], list[str] | None]:
        """(the scope records of these roots the member is in or that are open, the ones they are kept from): one
        indexed query over the scope types; the second is read only when the first is long (None: not read). It holds
        the closed scopes they are not in, and the scopes some record still names that are no longer there (a scope row
        gone): a record under one is out of reach, as ``reaches`` says and as the ``$in`` form of ``filter`` leaves it
        (the scopes named are the distinct values of the indexed column, a walk down the index by value, not by record)."""
        if roots not in self._lists:
            types = sorted({t for r in roots for t in self.plan.groups.get(r, ())})
            roles = sorted(self._held())
            mine = [r["_id"] for r in self.hub.db.records.find(
                {"type": {"$in": types}, "$or": [{"scope_members": self._id}, {"scope_closed": {"$ne": True}},
                                                 *([{"scope_roles": {"$in": roles}}] if roles else [])]},
                fields=["_id"])]
            theirs = None
            if len(mine) > 200:
                theirs = [r["_id"] for r in self.hub.db.records.find(
                    {"type": {"$in": types}, "scope_closed": True, "scope_members": {"$ne": self._id},
                     "scope_roles": {"$nin": roles}}, fields=["_id"])]
                named = {v for v in self.hub.db.records.distinct("scope")
                         if isinstance(v, str) and v.partition("/")[0] in types}
                theirs += sorted(named - set(mine) - set(theirs))
            self._lists[roots] = (mine, theirs)
        return self._lists[roots]

    def filter(self, types=None) -> dict | None:
        """A database condition to AND into a query over ``records`` so it holds only what the member reaches; None:
        no limit (automation, no scoped type among ``types`` or every one reached by an override role). ``types``:
        the record types the query is about (None: any). It is on the ``scope`` column alone: the scopes the member is in
        or that are open (``$in``), or, when the closed ones they are not in are fewer, those left out (``$nin``)."""
        if self.sees_all:
            return None
        plan = self.plan
        if types is None:
            asked = set(plan.scoped)
        else:
            asked = {t for t in ([types] if isinstance(types, str) else types) if t in plan.scoped}
        limited = sorted(t for t in asked if not self._all_of(t))
        if not limited:
            return None
        roots = tuple(sorted({r for t in asked for r in plan.falls[t]}))   # (those they reach whole too: the condition says what is kept)
        ranged = []  # a scope type whose override role is theirs: every scope of it
        for r in roots:
            if self.overrides(r):
                ranged += [{"scope": {"$gte": f"{t}/", "$lt": f"{t}0"}} for t in plan.groups[r]]
        mine, theirs = self._scopes(tuple(r for r in roots if not self.overrides(r))) \
            if any(not self.overrides(r) for r in roots) else ([], None)
        # every row of an unscoped type has no ``scope`` (and a scoped record that names none has None): both are open,
        # so the whole condition is on the one indexed column, ``(scope, updated_at)``, and None is in the set: one
        # ``$in`` (no ``$or`` of null and the rest, which the planner answers by the index on type and a filter, a walk
        # down every record of the type)
        if theirs is not None and len(theirs) < len(mine):
            return {"scope": {"$nin": theirs}} if theirs else None  # none closed that they are not in: all is theirs
        found = {"scope": {"$in": [None, *mine]}}
        return {"$or": [found, *ranged]} if ranged else found
