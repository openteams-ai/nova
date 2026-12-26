"""Groups as records: one record of the core's ``Group`` base type for each group the organization defines, with its
history and comments like any record. Mixed into Hub.

A group is what a role was (it keeps the role's id), defined by the overlay, by a module, or under Settings. The record is
its page: its name, what it is for and whether only people may be in it. Who is in it is not a field of the record: that
stays in tuples (``group:<id>#member``) and is changed on a person's page, and the record's page shows it
(``group_members``). The records are kept in step with the definitions, not written by hand: ``sync_group_records`` makes
the type and one record for each group, and brings a record up to date when its group's words change, whenever the hub
starts and after an install or an upgrade of the organization or a module (it does nothing when nothing changed).
"""
from __future__ import annotations

from . import remarks

GROUP_TYPE = "UserGroup"          # the type the records are of, under the core's ``Group`` base
GROUP_SCHEME = "access-groups"    # who may view them: everyone; nobody writes one by hand
GROUPS_SEEN = (f"scheme:{GROUP_SCHEME}", "viewer", "group:everyone#member")   # Nova's own entry: no overlay gives it or takes it away
HUB = {"id": "hub", "kind": "automation", "name": "Nova"}


def group_type_source() -> str:
    """The text of the type the group records are of, in the one layout every definition is written in."""
    return remarks.dumps({
        "remark": ["The group records Nova keeps, one for each group the organization defines (``nova/groups.py``). Nobody writes",
                   "one by hand: Nova keeps them in step with the groups' definitions, and a group's members are shown on its page."],
        "id": GROUP_TYPE,
        "label": "Group",
        "plural": "Groups",
        "extends": "Group",
        "scheme": GROUP_SCHEME,
        "title": "{name}",   # the list's title column says it: no Name column beside it
        "key": "GRP",   # its own: a key made from the label (GRO) would clash with a type of the organization's, and refuse it
        "summary": "A group of members that access is given to.",
        "order": 900,
    })


class GroupsMixin:
    def group_ref(self, gid: str) -> str:
        return f"{GROUP_TYPE}/{gid}"

    def group_members(self, gid: str) -> list[dict]:
        """Everyone in a group, by name: the members (switched on or off) the tuples put in it."""
        out = []
        for (_, _, s) in self.authz.read(obj=f"group:{gid}", relation="member"):
            row = self.db.members.get(s.split(":", 1)[1])
            if row:
                out.append(self.member(row["id"]))
        return sorted(out, key=lambda m: (m["name"].casefold(), m["id"]))

    def _group_type_ready(self, actor: dict) -> bool:
        """The type, its scheme and who views it, in force (made once, put right if Nova's own text moved on)."""
        row = self._active_row("type", GROUP_TYPE)
        src = group_type_source()
        if row is not None and (row.get("module") or "") != "":
            return True   # a module defined it: its type is the one kept
        table, col = self.KINDS["type"]
        if row is None and self.db[table].exists({col: GROUP_TYPE}):
            return False  # it was retired by two policy owners: Nova does not bring it back
        if self.db.data_classes.get(GROUP_SCHEME) is None:
            self.db.data_classes.insert({"_id": GROUP_SCHEME, "id": GROUP_SCHEME, "name": "Groups",
                                         "description": "The records of the groups the organization defines.",
                                         "module": "", "made_by": None})
        self.authz.write([GROUPS_SEEN])
        if row is None:
            self._install_put(actor, "", None, "type", GROUP_TYPE, src, GROUP_TYPE)
            self._defs_reset()
        elif row["source"] != src and row.get("author") == actor["id"]:
            self._put_version(actor, "type", GROUP_TYPE, src, "Kept in step with Nova", "", None, "type.upgraded")
        return self.record_type(GROUP_TYPE) is not None

    def sync_group_records(self, actor: dict | None = None) -> dict:
        """Make the group type and one record of it for each group, and put each record right with its group's words. A
        group no definition offers any more keeps its record, marked as no longer defined. Idempotent: returns what it
        did (``made``, ``changed``)."""
        done = {"made": [], "changed": []}
        if not self.pack:
            return done
        actor = actor if actor and actor.get("kind") == "automation" else HUB
        with self.db:
            if not self._group_type_ready(actor):
                return done
            gone = self.undefined_role_ids()
            rows = self.db.roles.find({}, sort="name")
            kept = dict(zip((r["id"] for r in rows), self.db.records.get_many(f"{GROUP_TYPE}/{r['id']}" for r in rows)))  # every group's record, in one query
            renamed = GROUP_TYPE in self.records.renames()
            for row in rows:
                gid = row["id"]
                want = {"name": row["name"], "description": row.get("description") or "",
                        "people_only": bool(row.get("people_only")),
                        "agents_only": bool(row.get("agents_only")), "retired": gid in gone}
                ref = self.group_ref(gid)
                have = kept[gid]["data"] if kept.get(gid) else (self.records.read(GROUP_TYPE, gid) if renamed else None)
                if have is None:
                    self.create_record(actor, GROUP_TYPE, {"id": gid, **want})
                    done["made"].append(gid)
                elif any(have.get(k) != v for k, v in want.items() if not (v in ("", False) and have.get(k) in (None, "", False))):
                    self.update_record(actor, ref, want)
                    done["changed"].append(gid)
        return done
