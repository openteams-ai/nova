"""Membership and permissions as relationship tuples, the OpenFGA way.

The authorization model (``AUTHZ_MODEL_DSL``) is the one the hub writes to OpenFGA when OpenFGA is configured. The
``LocalAuthorizer`` evaluates the same model over the hub's own ``tuples`` collection, so a hub without OpenFGA
behaves identically and the two can be swapped without changing a single tuple.

People and agents are both ``member:<id>`` principals. Nothing in the model distinguishes them: an agent gets exactly
the authority its groups give it, and the rules that do treat agents differently (who may sign, risk tiers) are guards
in the engine, written down where a reviewer can read them.

Access is lists of groups: a ``group`` holds members; a ``scheme`` (what an access class was) lists the groups that may
view, create, edit, delete, move and limit the records of the types that name it; a ``workflow`` lists who may start it and
each ``exit`` (an edge out of a state, ``exit:<workflow>/<edge>``) who may take it; the ``organization`` lists who holds
each of its powers. What an older Nova stored as ``role:<id>#assignee`` and ``data_class:<id>`` is the same tuple under
the new names (``OLDER_NAMES``): a hub renames what it holds when it opens, and what still writes or asks under the old
names (a module's code, an overlay's script) is read as the new.
"""

from __future__ import annotations

import json
import urllib.request
from typing import Protocol

from .db import Database
from . import decimals

AUTHZ_MODEL_DSL = """\
model
  schema 1.1

type member
  relations
    define sponsor: [member]

type group
  relations
    define member: [member]

type organization
  relations
    define owner: [member]
    define policy_owner: [member, group#member] or owner
    define member_admin: [member, group#member] or owner
    define break_glass: [member, group#member]

type scheme
  relations
    define creator: [member, group#member]
    define editor: [member, group#member]
    define deleter: [member, group#member]
    define mover: [member, group#member]
    define commenter: [member, group#member]
    define limiter: [member, group#member]
    define viewer: [member, group#member] or creator or editor or deleter or mover or commenter

type workflow
  relations
    define starter: [member, group#member]

type exit
  relations
    define taker: [member, group#member]

type channel
  relations
    define sender: [member]
"""

# relation -> relations on the same object that imply it ("or writer")
IMPLIED = {
    ("organization", "policy_owner"): ["owner"],
    ("organization", "member_admin"): ["owner"],
    ("scheme", "viewer"): ["creator", "editor", "deleter", "mover", "commenter"],
}

# what a scheme's relations are, by the action on a record type that each one allows
SCHEME_RELATIONS = {"view": "viewer", "create": "creator", "edit": "editor", "delete": "deleter", "move": "mover"}
# and those of a line of a permission specification (``nova/permission_lines.py``), which may say apart who comments, and who limits a record
LIST_RELATIONS = {**SCHEME_RELATIONS, "limit": "limiter"}   # the lists of an access scheme. Being on Limit lets nobody read or change a record
LINE_RELATIONS = {**LIST_RELATIONS, "comment": "commenter"}
# what an older Nova stored: object type -> (its new name, {relation -> the relations it is written again as}). A
# ``data_class``'s writer was every action on its records but viewing them; a reader only views. Read when a hub opens
# (``rename_object_type``) and where an old track event names the tuples it wrote (``newer``); nothing else uses them.
OLDER_NAMES = {"role": ("group", {"assignee": ["member"]}),
               "data_class": ("scheme", {"reader": ["viewer"], "writer": ["editor", "creator", "mover", "deleter"]})}


def newer(t: tuple[str, str, str]) -> list[tuple[str, str, str]]:
    """A tuple as the model now has it: one an older Nova wrote under an older name (``role:x#assignee``,
    ``data_class:x``, as an old track event records it) is the tuple or tuples it became (a writer of a data class edits,
    creates, moves and deletes); any other is itself."""
    obj, rel, sub = t
    sub_type = sub.split(":", 1)[0]
    if sub_type in OLDER_NAMES and "#" in sub:   # a userset: role:x#assignee
        new_type, rels = OLDER_NAMES[sub_type]
        set_obj, set_rel = sub.split("#", 1)
        sub = f"{new_type}{set_obj[len(sub_type):]}#{rels.get(set_rel, [set_rel])[0]}"
    obj_type = obj.split(":", 1)[0]
    if obj_type in OLDER_NAMES:
        new_type, rels = OLDER_NAMES[obj_type]
        return [(f"{new_type}{obj[len(obj_type):]}", r, sub) for r in rels.get(rel, [rel])]
    return [(obj, rel, sub)]


class Authorizer(Protocol):
    def write(self, tuples: list[tuple[str, str, str]]) -> None: ...
    def delete(self, tuples: list[tuple[str, str, str]]) -> None: ...
    def check(self, user: str, relation: str, obj: str, skip: frozenset = frozenset()) -> bool: ...
    def read(self, *, obj: str | None = None, relation: str | None = None, subject: str | None = None) -> list[tuple[str, str, str]]: ...


def _walk(read, user: str, relation: str, obj: str, skip: frozenset, _depth: int = 0) -> bool:
    """Whether ``user`` has ``relation`` on ``obj`` by the tuples ``read`` gives, not counting any userset of an object in ``skip``
    (``{"group:old"}``: a group nothing defines any more grants nothing, though the people who hold it still do).
    ``skip`` may also say ``<type>#<relation>`` (a relation that then implies no other) and ``direct:<object>`` (only
    groups hold the object's relations): what a model acting for a person is held to (``nova/acting.py``)."""
    if _depth > 8:
        return False
    for (_, _, sub) in read(obj=obj, relation=relation):
        if sub == user and f"direct:{obj}" not in skip:
            return True
        if "#" in sub:  # userset, e.g. group:physician#member
            set_obj, set_rel = sub.split("#", 1)
            if set_obj not in skip and _walk(read, user, set_rel, set_obj, skip, _depth + 1):
                return True
    otype = obj.split(":", 1)[0]
    return any(_walk(read, user, implied, obj, skip, _depth + 1) for implied in IMPLIED.get((otype, relation), [])
               if f"{otype}#{implied}" not in skip)


class LocalAuthorizer:
    """Evaluates AUTHZ_MODEL_DSL over the hub's tuples table."""

    def __init__(self, db: Database):
        self.db = db
        db.cache("tuples")  # every check reads them: once in a transaction, and kept for the process (store's notes)

    def write(self, tuples):
        want = {f"{obj}#{rel}@{sub}": {"_id": f"{obj}#{rel}@{sub}", "object": obj, "relation": rel, "subject": sub}
                for obj, rel, sub in tuples}
        if not want:
            return
        with self.db:  # the ones not there yet, in one read and one insert (an existing tuple is left as it is)
            have = {r["_id"] for r in self.db.tuples.find({"_id": {"$in": list(want)}}, fields=["_id"])}
            self.db.tuples.insert_many([d for i, d in want.items() if i not in have])

    def delete(self, tuples):
        ids = list(dict.fromkeys(f"{obj}#{rel}@{sub}" for obj, rel, sub in tuples))
        if ids:
            self.db.tuples.delete({"_id": {"$in": ids}})

    def read(self, *, obj=None, relation=None, subject=None):
        flt = {col: val for col, val in (("object", obj), ("relation", relation), ("subject", subject))
               if val is not None}
        return [(r["object"], r["relation"], r["subject"])
                for r in self.db.tuples.find(flt, sort=["object", "relation", "subject"],
                                             fields=["object", "relation", "subject"])]

    def rename_object_type(self, old: str, new: str, relations: dict[str, list[str]] | None = None) -> int:
        """Tuples written under an object type's older name (``practice:main``, now ``organization:main``) are
        written again under the new one and the old ones removed: the same tuple, only its object's type named
        anew. ``relations`` renames a relation too (``{"assignee": ["member"]}``; ``{"writer": ["editor", "creator"]}``
        is one tuple written as several), and a tuple whose subject is a userset of the old type
        (``role:x#assignee``) has its subject written anew in the same way. Idempotent; returns how many it moved."""
        import re
        relations = relations or {}
        rows = self.db.tuples.find({"$or": [{"object": {"$regex": f"^{re.escape(old)}:"}},
                                            {"subject": {"$regex": f"^{re.escape(old)}:"}}]})
        if not rows:
            return 0
        with self.db:
            for r in rows:
                obj, sub = r["object"], r["subject"]
                if sub.startswith(old + ":") and "#" in sub:
                    set_obj, set_rel = sub.split("#", 1)
                    sub = f"{new}{set_obj[len(old):]}#{relations.get(set_rel, [set_rel])[0]}"
                if obj.startswith(old + ":"):
                    for rel in relations.get(r["relation"], [r["relation"]]):
                        self.write([(new + obj[len(old):], rel, sub)])
                else:
                    self.write([(obj, r["relation"], sub)])
                self.db.tuples.delete({"_id": r["_id"]})
        return len(rows)

    def check(self, user: str, relation: str, obj: str, skip: frozenset = frozenset()) -> bool:
        return _walk(self.read, user, relation, obj, skip)


class OpenFGAAuthorizer:
    """The same interface against an OpenFGA server (HTTP API, no SDK).

    ``store_id`` and ``model_id`` are created by ``nova openfga init`` and kept in the hub's settings."""

    def __init__(self, url: str, store_id: str, model_id: str, token: str | None = None):
        self.url, self.store_id, self.model_id, self.token = url.rstrip("/"), store_id, model_id, token

    def _call(self, method: str, path: str, body: dict | None = None) -> dict:
        req = urllib.request.Request(self.url + path, method=method,
                                     data=json.dumps(body, default=decimals.jsonable).encode() if body is not None else None,
                                     headers={"Content-Type": "application/json",
                                              **({"Authorization": f"Bearer {self.token}"} if self.token else {})})
        with urllib.request.urlopen(req, timeout=10) as resp:
            return json.loads(resp.read() or b"{}")

    @staticmethod
    def _key(t):
        return {"object": t[0], "relation": t[1], "user": t[2]}

    def write(self, tuples):
        for i in range(0, len(tuples), 100):  # OpenFGA takes up to 100 writes per call
            chunk = [t for t in tuples[i:i + 100] if not self._exists(t)]
            if chunk:
                self._call("POST", f"/stores/{self.store_id}/write",
                           {"authorization_model_id": self.model_id,
                            "writes": {"tuple_keys": [self._key(t) for t in chunk]}})

    def _exists(self, t) -> bool:
        return bool(self.read(obj=t[0], relation=t[1], subject=t[2]))

    def delete(self, tuples):
        for t in tuples:
            if self._exists(t):
                self._call("POST", f"/stores/{self.store_id}/write",
                           {"authorization_model_id": self.model_id, "deletes": {"tuple_keys": [self._key(t)]}})

    def read(self, *, obj=None, relation=None, subject=None):
        # OpenFGA's read filters by object (optionally relation and user); without an object it returns every tuple,
        # which we filter here. The hub's tuple count is small (groups, schemes, workflows).
        key = {}
        if obj is not None:
            key = {"object": obj, **({"relation": relation} if relation else {}), **({"user": subject} if subject else {})}
        out, token = [], ""
        while True:
            body = {"page_size": 100, **({"tuple_key": key} if key else {}),
                    **({"continuation_token": token} if token else {})}
            res = self._call("POST", f"/stores/{self.store_id}/read", body)
            for t in res.get("tuples", []):
                k = t["key"]
                if (relation is None or k["relation"] == relation) and (subject is None or k["user"] == subject):
                    out.append((k["object"], k["relation"], k["user"]))
            token = res.get("continuation_token") or ""
            if not token:
                return sorted(out)

    def check(self, user, relation, obj, skip=frozenset()):
        if skip:  # groups to leave out are not a thing the server can be asked: walk the tuples here
            return _walk(self.read, user, relation, obj, skip)
        res = self._call("POST", f"/stores/{self.store_id}/check",
                         {"authorization_model_id": self.model_id,
                          "tuple_key": {"user": user, "relation": relation, "object": obj}})
        return bool(res.get("allowed"))


def model_json() -> dict:
    """AUTHZ_MODEL_DSL as the JSON OpenFGA's write-authorization-model API takes (no DSL parser needed)."""
    def this():
        return {"this": {}}

    def union(*children):
        return {"union": {"child": list(children)}}

    def computed(rel):
        return {"computedUserset": {"relation": rel}}

    def direct(*types):
        out = []
        for t in types:
            if "#" in t:
                typ, rel = t.split("#")
                out.append({"type": typ, "relation": rel})
            else:
                out.append({"type": t})
        return {"directly_related_user_types": out}

    return {
        "schema_version": "1.1",
        "type_definitions": [
            {"type": "member", "relations": {"sponsor": this()}, "metadata": {"relations": {"sponsor": direct("member")}}},
            {"type": "group", "relations": {"member": this()}, "metadata": {"relations": {"member": direct("member")}}},
            {"type": "organization",
             "relations": {"owner": this(), "policy_owner": union(this(), computed("owner")),
                           "member_admin": union(this(), computed("owner")), "break_glass": this()},
             "metadata": {"relations": {"owner": direct("member"), "policy_owner": direct("member", "group#member"),
                                        "member_admin": direct("member", "group#member"),
                                        "break_glass": direct("member", "group#member")}}},
            {"type": "scheme",
             "relations": {"creator": this(), "editor": this(), "deleter": this(), "mover": this(), "commenter": this(),
                           "limiter": this(),
                           "viewer": union(this(), computed("creator"), computed("editor"), computed("deleter"),
                                           computed("mover"), computed("commenter"))},
             "metadata": {"relations": {r: direct("member", "group#member")
                                        for r in ("viewer", "creator", "editor", "deleter", "mover", "commenter", "limiter")}}},
            {"type": "workflow", "relations": {"starter": this()},
             "metadata": {"relations": {"starter": direct("member", "group#member")}}},
            {"type": "exit", "relations": {"taker": this()},
             "metadata": {"relations": {"taker": direct("member", "group#member")}}},
            {"type": "channel", "relations": {"sender": this()},
             "metadata": {"relations": {"sender": direct("member")}}},
        ],
    }
