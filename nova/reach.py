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

**Who may view what differs by space** where spaces follow different permission specifications (``nova/permission_lines.py``). A record whose
space's specification does not let the member view its type is out of their reach like any other, by the same three questions: whoever
asks whether there is anywhere they read the type (``Hub.may_read``) and whether this record is in their reach has asked both.

**A limit on who may see a record** (``nova/limits.py``), of any type, keeps it and everything under it from whoever is not on it, by the same
three questions. Every row under one has ``limit`` beside its ``scope``: the mark that says by which limits (:func:`nova.limits.mark_for`).
The marks a member may open are read once, by who is on what (``_opens``), and the condition of a list is that a row has one of them or none.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from . import acting, limits, schema

_UNREAD = object()   # not asked of the database yet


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


def stub(hub, rec: dict, plan: Plan | None = None, limited: bool = False) -> dict:
    """What a record out of reach is to the member: its type and id, and that it is withheld (``meta.withheld``,
    ``scope: true``); no key, no title fields and no scope, so it says nothing of which scope it is in. ``limited``: it is a limit
    that keeps it from them, and they may well be in its scope."""
    plan = plan or plan_of(hub)
    t = rec.get("resourceType") or ""
    label = plan.labels.get(t) or "scope"
    return {"resourceType": t, "id": rec.get("id"),
            "meta": {"withheld": {"note": "Not shown: you may not open it" if limited else f"Not shown: you are not a member of its {label}",
                                  "whole": True, "scope": True, **({"limited": True} if limited else {})}}}


def neutral_title(hub, rec: dict) -> str:
    """The name of a stub: what it is, in a scope its reader is not in (nothing of the record itself)."""
    plan = plan_of(hub)
    t = rec.get("resourceType") or ""
    rt = hub.record_type_for_reading(t)
    what = rt.label if rt is not None else t
    if ((rec.get("meta") or {}).get("withheld") or {}).get("limited"):
        return f"{what} you may not open"
    label = plan.labels.get(t) or "scope"
    if t in plan.scopes:
        a = schema.with_article(label)
        return f"{a[0].upper()}{a[1:]} you are not in"
    return f"{what} in {schema.with_article(label)} you are not in"


class Reach:
    """What one member may reach under scopes and limits, built per request or call (no cache across requests).

    ``member``: the member's dict (None: someone with no membership and no role, who reaches only what is open). The
    hub's own automation (``kind = "automation"``) is not limited, and a hub with no scoped types and nothing limited limits no one:
    ``sees_all``."""

    def __init__(self, hub, member: dict | None):
        self.hub = hub
        self.member = member
        self.here = acting.here()   # who is on a page: what the organization's key opens to them is so there only (``Hub._reach_now``)
        self._roles: set[str] | None = None
        self._rows: dict[str, dict | None] = {}
        self._owners: dict[str, dict | None] = {}   # the rows of the records its records are kept under (``scope_ref``)
        self._lists: dict[tuple, tuple] = {}
        self._elsewhere: dict[str, str] | None = None   # the spaces that follow another specification than Standard, each with it
        self._homes: dict[str, str | None] = {}         # a scope record that is no space, and the space it is kept in
        self._view: dict[tuple, bool] = {}              # (type, specification) -> whether the member is on its View list
        self._limited: dict[str, bool] = {}             # a kind of limit -> whether anything here has one (``_limits_here``)
        self._marks = _UNREAD                           # what the member may open of what is limited (``_opens``)
        self._judged: dict[str, bool] = {}              # a mark -> whether they are on every limit it stands for (``_judge``)
        self._beside: dict[str, dict | None] = {}       # record -> what its row says of limits (``ahead``)

    @property
    def plan(self) -> Plan:
        return plan_of(self.hub)

    @property
    def _automation(self) -> bool:
        return (self.member or {}).get("kind") == "automation"

    @property
    def _unscoped(self) -> bool:
        """Whether no scope keeps the member from anything: automation, or no type is under one."""
        return self._automation or not self.plan.scoped

    @property
    def sees_all(self) -> bool:
        return self._unscoped and not self._limits_here()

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
        if self._unscoped or self.overrides(root):
            return True
        active = bool(self.member) and self.member.get("status", "active") == "active"
        flt = {"type": {"$in": list(self.plan.groups.get(root, ()))}, "scope_closed": True}
        if active and self._id:
            flt["scope_members"] = {"$ne": self._id}
            flt["scope_roles"] = {"$nin": sorted(self._held())}  # nor a role the record itself lists
        return not self.hub.db.records.find_one(flt, fields=["_id"])

    def _all_of(self, t: str) -> bool:
        """Whether an override role reaches every scope a record of this type can fall under, and may view the type in each."""
        return all(self.overrides(r) for r in self.plan.falls.get(t, ())) and not self.differs(t)

    # ------------------------------------------------------------------ who may view what, by space
    def follows(self, where) -> str:
        """The permission specification that holds for ``where`` (a record, also one that is not made yet, or a ``Type/id``): the one its
        space follows, or, for a record in none, the usual one (``permission_lines.usual_for``). A space that is not made yet is in none:
        its own choice gives nobody the right to make it."""
        from .permission_lines import space_types
        t = where.partition("/")[0] if isinstance(where, str) else where.get("resourceType") or ""
        if not self._other():
            return self._usual_for(self.hub.renamed_type(t))
        t = t if t in self._held_in_spaces else self.hub.renamed_type(t)
        usual = self._usual_for(t)
        if t not in self._held_in_spaces:
            return usual
        if isinstance(where, str):
            row = self.hub.row_of(where)
            if row is None:
                return usual
            return self._followed(row["scope"] if "scope" in row else self.scope_of(row["data"]))
        if t in self.plan.scopes and t not in space_types(self.hub):   # a scope record of another type: the space it says it is kept in
            owner = self._owner({"type": t, "data": where})
            return self.follows(owner) if owner else usual
        return self._followed(self.scope_of(where))

    def _other(self) -> dict[str, str]:
        if self._elsewhere is None:
            from . import permission_lines
            self._elsewhere = permission_lines.elsewhere(self.hub)
        return self._elsewhere

    def _usual_for(self, t: str) -> str:
        from . import permission_lines
        return permission_lines.usual_for(self.hub, t)

    @property
    def _held_in_spaces(self) -> frozenset:
        from . import permission_lines
        return permission_lines.held(self.hub)

    def _followed(self, scope: str | None) -> str:
        """For a record of a type that spaces hold."""
        from . import permission_lines
        return self._other().get(self._space(scope) or "", permission_lines.usual(self.hub))

    def _space(self, scope: str | None) -> str | None:
        """The space that what falls under ``scope`` is kept in: ``scope`` itself, or, for a scope record of another type, the space it is in."""
        from .permission_lines import space_types
        if not scope or scope.partition("/")[0] in space_types(self.hub):
            return scope
        if scope not in self._homes:
            self._find_homes([scope])
        return self._homes[scope]

    def _find_homes(self, scopes: list[str]) -> None:
        """The spaces these scope records, which are no spaces, are kept in: up their owners, a level at a time for all of them."""
        from .permission_lines import space_types
        spaces, at = space_types(self.hub), dict.fromkeys(scopes)
        rows = {r["_id"]: r for r in self.hub.db.records.get_many(scopes) if r}
        up = {s: self._owner(rows[s]) if s in rows else None for s in scopes}
        for _ in range(20):
            asked = sorted({o for o in up.values() if o})
            if not asked:
                break
            above = {r["_id"]: r for r in self.hub.db.records.get_many(asked) if r}
            for s, owner in up.items():
                scope = (above.get(owner) or {}).get("scope") if owner else None
                if owner and owner.partition("/")[0] in spaces or scope and scope.partition("/")[0] in spaces:
                    at[s], up[s] = owner if owner.partition("/")[0] in spaces else scope, None
                else:
                    up[s] = self._owner(above[owner]) if owner in above else None
        self._homes.update(at)

    def _owner(self, row: dict) -> str | None:
        rt = self.hub.record_type_for_reading(row["type"])
        return schema.ref_of(schema.first(row["data"], rt.owner["path"])) if rt is not None and rt.owner else None

    def _may_view(self, t: str, ref: str) -> bool:
        """Whether the member is on the View list that the specification ``ref`` has for the type. Someone with no membership is on none."""
        if (t, ref) not in self._view:
            rt = self.hub.record_type_for_reading(t)
            self._view[t, ref] = rt is not None and bool(self.member) and self.hub.can(self.member, "viewer", self.hub.lists_in(rt, ref))
        return self._view[t, ref]

    def differs(self, t: str) -> bool:
        """Whether the member may view the type in one place and not in another. Where they may nowhere, ``Hub.may_read`` has said so.
        The views of a space are seen by who sees the space, so they differ where a type of space does."""
        return self._listed_apart(t) or t == self.plan.views and any(self._listed_apart(s) for s in self._space_scopes())

    def _listed_apart(self, t: str) -> bool:
        """Whether the specifications in use have the member on the type's View list in one place and not in another."""
        return bool(self._other()) and t in self._held_in_spaces and len({self._may_view(t, ref) for ref in {self._usual_for(t), *self._other().values()}}) > 1

    def unlisted(self, t: str, scope: str | None) -> bool:
        """Whether the specification that holds under ``scope`` closes the type to the member, who may view it somewhere else."""
        if t == self.plan.views and scope and scope.partition("/")[0] in self._space_scopes() and self.unlisted(scope.partition("/")[0], scope):
            return True
        return self._listed_apart(t) and not self._may_view(t, self._followed(scope))

    def _space_scopes(self) -> list[str]:
        """The types of space that say who is in them: each such space may follow a specification of its own."""
        from .permission_lines import space_types
        return sorted(t for t in space_types(self.hub) if t in self.plan.scopes)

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
        if self._unscoped:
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
        return self.kept_by(ref_or_rec) is not None

    def kept_by(self, ref_or_rec) -> str | None:
        """What keeps the record (a ref ``Type/id``, or the record) from the member: "view" (it is a view of a space of a type they may not
        read), "scope" (it falls under a scope they are not in), "unlisted" (the permission specification of its space does not let them
        read its type), "limit" (a limit at or above it that they are not on), or None: nothing does."""
        if not ref_or_rec:
            return None
        if self.hub.view_kept_from(self.member, ref_or_rec):
            return "view"
        return self._kept_by_scope(ref_or_rec) or ("limit" if self.limit_kept_from(ref_or_rec) else None)

    def _kept_by_scope(self, ref_or_rec) -> str | None:
        if self._unscoped:
            return None
        t = ref_or_rec.partition("/")[0] if isinstance(ref_or_rec, str) else ref_or_rec.get("resourceType") or ""
        t = t if t in self.plan.scoped else self.hub.renamed_type(t)   # (history names a record by the ref it had then)
        if t not in self.plan.scoped or self._all_of(t):
            return None
        if isinstance(ref_or_rec, str):
            row = self.hub.row_of(ref_or_rec)
            if row is None:
                return None
            scope = row["scope"] if "scope" in row else scope_ref(self.hub, row["data"], self.plan)
        else:
            scope = self.scope_of(ref_or_rec)
        return "scope" if not self.reaches(scope) else "unlisted" if self.unlisted(t, scope) else None

    # ------------------------------------------------------------------ limits on single records (nova/limits.py)
    def is_on(self, limit: dict) -> bool:
        """Whether the member is on a limit as a row keeps it: by name, or by a group they are in. Nobody is who can't sign in."""
        return bool(self._active and (self._id in limit["people"] or self._held() & set(limit["groups"])))

    @property
    def _active(self) -> bool:
        return bool(self.member) and bool(self._id) and self.member.get("status", "active") == "active"

    def _limits_here(self, kind: str = limits.SEE) -> bool:
        """Whether anything here has a limit of the kind that may hold for the member: for Nova's own automation none does."""
        if kind not in self._limited:
            self._limited[kind] = not self._automation and self.hub._row_once(("limits", kind), lambda: limits.in_use(self.hub, kind))
        return self._limited[kind]

    def _without_limit(self, what, kind: str = limits.SEE) -> bool:
        """Whether no limit of the kind holds for a record, known without a look at what its row says: nobody has ever set one here, or
        nothing has one now. The row of a single record is at hand, mostly, so the first one is asked itself; before a second one is, a look
        says whether any has to be."""
        if self._automation or not limits.ever(self.hub):
            return True
        if kind not in self._limited and (not self._beside or self._ref(what) in self._beside):
            return False
        return not self._limits_here(kind)

    def _opens(self) -> frozenset[str] | None:
        """The marks of what the member may open of what is limited, for a query over many records; None: nothing here is limited. Asked of
        the database once a request."""
        if self._marks is _UNREAD:
            key = self._marks_key()
            self._marks = self.hub._row_once(key, lambda: limits.open_to(self.hub, *key[1:])) if self._limits_here() else None
        return self._marks

    def _marks_key(self) -> tuple:
        return "limits", self._id if self._active else None, frozenset(self._held())

    def _judge(self, marks: list[str]) -> None:
        """Learn whether the member is on every limit that each of these marks stands for: by those marks alone, in two queries however many they
        are. What one record needs is no reason to read every limit the member is on (``_opens``)."""
        if new := [m for m in dict.fromkeys(marks) if m not in self._judged]:
            known = self._marks if isinstance(self._marks, frozenset) else self.hub._row_kept(self._marks_key())   # (a list has read them)
            if known is not None:
                self._judged.update({m: m in known for m in new})
            else:
                self._judged.update({m: all(x is not None and self.is_on(x) for x in of) for m, of in limits.stood_for(self.hub, new).items()})

    def limited_somewhere(self, t: str | None = None) -> bool:
        """Whether there are limits here at all, for whom they hold: words that refuse something then say that there may be one. ``t``: whether
        there may be one on a record of this type, which a limit on a view says nothing of when it is no type of views."""
        if t is None or not self._limits_here() or self.hub.view_type() in self.hub.family(t):
            return self._limits_here()
        return self.hub._row_once(("limits", "but on views"), lambda: limits.but_on_views(self.hub))

    def hides(self, t: str) -> bool:
        """Whether there may be a record of the type that the member is kept from, so that one that isn't there is refused as those are."""
        return not self._unscoped and t in self.plan.scoped and not self._all_of(t) or self.limited_somewhere(t)

    def ahead(self, recs) -> None:
        """Read what the rows of these records say of limits, and those limits, in a query each, where anything is limited: before a page of
        them is asked about."""
        if not self._limits_here() and not self._limits_here(limits.CHANGE):
            return
        want = [ref for r in recs if isinstance(r, dict) and r.get("id") and (ref := f"{r.get('resourceType')}/{r['id']}") not in self._beside]
        if len(want) == 1:   # (as a request has read it already)
            self._beside[want[0]] = self.hub.row_of(want[0])
        else:
            for i in range(0, len(want), 1000):
                self._beside.update({r["_id"]: r for r in self.hub.db.records.find({"_id": {"$in": want[i:i + 1000]}}, fields=limits.COLUMNS)})
        if self._limits_here():
            self._judge([row["limit"] for ref in want if (row := self._beside.get(ref)) and row.get("limit")])

    @staticmethod
    def _ref(what) -> str | None:
        """The ref of a record, or of a ``Type/id``; None for one that has no id yet."""
        return what if isinstance(what, str) else f"{what.get('resourceType')}/{what['id']}" if what.get("id") else None

    def _limits_of(self, what) -> dict | None:
        """What the row of a record (or of a ``Type/id``) says of limits, or None: there is none, or none yet."""
        ref = self._ref(what)
        if ref is not None and ref not in self._beside:
            self._beside[ref] = self.hub.row_of(ref)
        return self._beside.get(ref)

    def _limit_marks(self, what) -> list[str]:
        """The marks that hold for a record: its row's, or, for one that is not made yet, those of what it would be kept under."""
        row = self._limits_of(what)
        rows = [row] if row is not None or isinstance(what, str) else [self._limits_of(ref) for ref in limits.kept_under(self.hub, what)]
        return [r["limit"] for r in rows if r and r.get("limit")]

    def limit_kept_from(self, what) -> bool:
        """Whether a limit on seeing keeps the member from a record, or a ``Type/id``: one on it, or one above it."""
        if self._without_limit(what):
            return False
        self._judge(marks := self._limit_marks(what))
        return not all(self._judged[m] for m in marks)

    def limits_on(self, what) -> list[tuple[str, bool]]:
        """The limits on seeing that hold for a record, each by the record it is on, its own first and then the nearest first, with whether the
        member is on it."""
        if self._without_limit(what):
            return []
        own = (self._limits_of(what) or {}).get("_id") or ""
        return [(ref, self.is_on(limit)) for ref, limit in limits.above(self.hub, self._limit_marks(what), own)]

    def on_change_limit(self, what) -> bool | None:
        """Whether the member is on the limit on changing that the record itself has; None: it has none (what is above it says nothing of this)."""
        row = None if self._without_limit(what, limits.CHANGE) else self._limits_of(what)
        limit = ((row or {}).get("limits") or {}).get(limits.CHANGE)
        return self.is_on(limit) if limit else None

    def change_kept_from(self, what) -> bool:
        """Whether the record has a limit on changing that the member is not on."""
        return self.on_change_limit(what) is False

    def off_team(self, ref: str | None) -> bool:
        """True when the record ``ref`` falls under a scope record that lists people (its members) and the member is
        not one of them, whether or not the scope is limited to them: reading is ``keeps_from``'s, and this is who
        work about the record may be given to (a project's work goes to the people on it, though anyone may read an
        open project). A scope that lists no one has no team, so nobody is off it, and a holder of the scope's
        override role is never off it (they are named in a limited scope as they are read in it)."""
        if self._unscoped or not ref or "/" not in str(ref) or self.member is None:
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
        if self._unscoped or not scope or self.member is None:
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
        return self.stub(rec)

    def stub(self, rec: dict) -> dict:
        return stub(self.hub, rec, self.plan, limited=self.kept_by(rec) == "limit")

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

    def filter(self, types=None, *, limited: bool = True) -> dict | None:
        """A database condition to AND into a query over ``records`` so it holds only what the member reaches; None:
        no limit (automation, nothing limited and no scoped type among ``types`` or every one reached by an override role). ``types``:
        the record types the query is about (None: any). It is on the ``scope`` column: the scopes the member is in
        or that are open (``$in``), or, when the closed ones they are not in are fewer, those left out (``$nin``); on the type and that
        column, for a type they may view in some spaces only; and on the ``limit`` column, where anything is limited: none, or one they are on.
        ``limited`` False: without that last, for a count of what may be said to be kept from them (``Hub.count_there``), never for a list."""
        if self.sees_all:
            return None
        opens = self._opens() if limited else None
        both = [x for x in (*([] if self._unscoped else [self._in_scopes(types), *self._in_spaces(types)]),
                            {"limit": {"$in": [None, *sorted(opens)]}} if opens is not None else None) if x]
        return {"$and": both} if len(both) > 1 else both[0] if both else None

    def _in_spaces(self, types) -> list[dict]:
        """The part of :meth:`filter` about who may view what by space: for each type they may view in some spaces and not in others, that a
        record of it is in one of those they may, or in none of those they may not."""
        if not self._other():
            return []
        asked = [types] if isinstance(types, str) else list(types) if types else sorted(self.plan.scoped)   # (no other type differs)
        others = sorted(set(self._other().values()))
        alike: dict[tuple, list[str]] = {}
        for t in asked:
            if self._listed_apart(t):
                usual = self._may_view(t, self._usual_for(t))
                alike.setdefault((usual, tuple(ref for ref in others if self._may_view(t, ref) != usual)), []).append(t)
        out = []
        every = lambda ts: bool(types) and len(ts) == len(asked)   # noqa: E731 - the query is about no other type
        for (usual, refs), ts in alike.items():
            there = {"scope": {"$in": self._under({s for s, ref in self._other().items() if ref in refs})}}
            of = {"type": {"$in": sorted(ts)}}
            if usual:
                out.append({"$nor": [there if every(ts) else {**of, **there}]})
            else:
                out.append(there if every(ts) else {"$or": [{"type": {"$nin": sorted(ts)}}, there]})
        if self.plan.views in asked:   # and those of a space the member may not see, by its own specification or by Standard
            for s in self._space_scopes():
                if self._listed_apart(s):
                    usual, at = self._may_view(s, self._usual_for(s)), {"$gte": f"{s}/", "$lt": f"{s}0"}
                    odd = sorted(x for x, ref in self._other().items() if x.partition("/")[0] == s and self._may_view(s, ref) != usual)
                    out.append({"$nor": [{"type": self.plan.views, "scope": {"$in": odd} if usual else {**at, "$nin": odd}}]})
        return out

    def going_by(self, ref: str) -> dict:
        """The rows of what the permission specification ``ref`` holds for (:meth:`follows`), as a filter: with Standard's, those of the
        types that no space holds."""
        from .permission_lines import STANDARD, usual
        held = sorted(self._held_in_spaces)
        there = {"$nin": self._under(set(self._other()))} if ref == usual(self.hub) else {"$in": self._under({s for s, x in self._other().items() if x == ref})}
        inside = {"type": {"$in": held}, "scope": there}
        return {"$or": [inside, {"type": {"$nin": held}}]} if ref == STANDARD else inside

    def in_no_space(self) -> dict:
        """The rows of the records in no space, of the types that spaces hold, as a filter."""
        from .permission_lines import space_types
        spaces = {r["_id"] for r in self.hub.db.records.find({"type": {"$in": sorted(space_types(self.hub))}}, fields=["_id"])}
        return {"type": {"$in": sorted(self._held_in_spaces)}, "scope": {"$nin": self._under(spaces)}}

    def under(self, space: str) -> list[str]:
        """What the ``scope`` column says of everything kept in this space, at every level."""
        return self._under({space})

    def _under(self, spaces: set[str]) -> list[str]:
        """What the ``scope`` column says of everything kept in these spaces: the spaces, and the scope records of other types in them."""
        from .permission_lines import space_types
        kinds = [t for t in self.plan.scopes if t not in space_types(self.hub) and (rt := self.hub.record_type_for_reading(t)) is not None and rt.owner]
        if not kinds:
            return sorted(spaces)
        rest = [r["_id"] for r in self.hub.db.records.find({"type": {"$in": kinds}}, fields=["_id"])]
        self._find_homes([s for s in rest if s not in self._homes])
        return sorted({*spaces, *(s for s in rest if self._homes[s] in spaces)})

    def _in_scopes(self, types) -> dict | None:
        plan = self.plan
        if types is None:
            asked = set(plan.scoped)
        else:
            asked = {t for t in ([types] if isinstance(types, str) else types) if t in plan.scoped}
        if all(self.overrides(r) for t in asked for r in plan.falls.get(t, ())):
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
