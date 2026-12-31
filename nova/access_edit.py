"""Who may do what, as lists of groups, read and changed here (the web's Access tabs and the access page). Mixed into Hub.

The lists live in tuples (``nova/authz.py``): a scheme's view, create, edit, delete, move and limit lists, a workflow's start list,
each exit's list, and the organization's own. A pack's ``access`` (and the older ``grants``) writes them when the
organization is installed; a change made afterwards is a proposal of the ``access`` kind (``nova/policy.py``): one policy
owner proposes it, another approves it, signed, and only then do the tuples change. What was changed here is kept
(``access_local``, a setting) and put back after anything that writes the pack's lists again (an upgrade of the
organization, a module), so an upgrade never undoes it: the lists changed here are the organization's own. A record type that
shares its lists with others is given a copy of them the same way (``propose_own_access``).

``everyone`` (every person, never an agent) may be named in a scheme's or a workflow's lists, not in the organization's.
"""
from __future__ import annotations

import copy
import re

from . import flows, permission_lines, remarks, schema
from .authz import LIST_RELATIONS
from .db import utcnow
from .setup_flow import RULES
from .view_records import is_view_type

EVERYONE = "everyone"
ACTIONS = ("view", "create", "edit", "delete", "move")
LISTS = (*ACTIONS, "limit")   # the lists of a scheme: whoever is on one of the first five may view too. Being on Limit gives nothing else
POWERS = ("policy_owner", "member_admin", "break_glass")
VERBS = {"view": "view", "create": "create", "edit": "edit", "delete": "delete", "move": "move", "limit": "limit"}
POWER_WORDS = {"policy_owner": "approve changes to how the organization works",
               "member_admin": "manage members: add people, give groups, give the code a person sets their passphrase with",
               "break_glass": "open what a subject's restriction withholds, with a reason"}
POWER_LABELS = {"policy_owner": "Policy owner", "member_admin": "Member admin", "break_glass": "Break glass"}
ACTION_LABELS = {"view": "View", "create": "Create", "edit": "Edit", "delete": "Delete", "move": "Move", "limit": "Limit"}
HELP = {"view": "Read the records. Whoever may create, edit, delete or move them can read them too.",
        "create": "Make a new record by hand, with all that is given with it. This list alone says who may, and it lets nobody change one.",
        "edit": "Change the fields of a record.",
        "delete": "Delete a record, saying why. It is put aside, never erased, and an administrator can restore it.",
        "move": "Move a record from one state to the next, where no exit of its own list says who.",
        "limit": "Say of one record which people and groups may see it, or change it. Only a person who may edit the record too can do it, and this "
                 "list lets nobody read or change anything."}


def _group_of(sub: str) -> str | None:
    return sub[6:-7] if sub.startswith("group:") and sub.endswith("#member") else None


def _set(gid: str) -> str:
    return f"group:{gid}#member"


class AccessEditMixin:
    # ------------------------------------------------------------------ the lists as they stand
    def _groups_on(self, obj: str, relation: str) -> list[str]:
        return sorted({g for (_, _, s) in self.authz.read(obj=obj, relation=relation) if (g := _group_of(s))})

    def group_names(self) -> dict[str, str]:
        """Every group by id, with its name (``everyone`` too)."""
        out = {r["id"]: r["name"] for r in self.roles()}
        out[EVERYONE] = "Everyone"
        return out

    def group_name(self, gid: str) -> str:
        return self.group_names().get(gid, gid)

    def scheme_lists(self, sid: str) -> dict[str, list[str]]:
        """The lists of a scheme (an access class): the groups that may view, create, edit, delete, move and limit the records
        of the types that name it. The view list is the groups named for viewing: whoever may do any of the others may view
        too (``scheme_viewers``), but for Limit, which lets nobody read anything. Of a space the Limit list says nothing
        (``permission_lines.limit_said``)."""
        return {a: self._groups_on(f"scheme:{sid}", rel) for a, rel in LIST_RELATIONS.items()}

    def scheme_viewers(self, sid: str) -> list[str]:
        """Every group that may view a scheme's records: those named for viewing, and those that create, edit, delete or move."""
        lists = self.scheme_lists(sid)
        return sorted({g for a in ACTIONS for g in lists[a]})

    def starts_by_hand(self, wf) -> bool:
        """Whether a person may start the workflow by hand, so its Start list matters: not one that an event or a schedule
        starts, one that runs once for each record (``for_each``), one that starts with its record (about a record type and
        not one that makes its record: the record's own workflow), or one that another workflow's ``workflow.start`` step
        starts. For those a Start list that names no group is no warning."""
        if wf.event or wf.schedule or wf.for_each or (wf.record and not (wf.new_record or wf.makes)):
            return False
        return not any(s.action == "workflow.start" and (s.params or {}).get("workflow") == wf.id
                       for w in self.workflows() for s in w["workflow"].steps)

    def start_warning(self, wf, start: list[str]) -> str | None:
        """The warning for a Start list (``start``: the groups it names) that lets nobody start a workflow nothing else
        starts; None when it names a group or the workflow starts some other way (``starts_by_hand``)."""
        if start or not self.starts_by_hand(wf):
            return None
        return f"Nobody may start {wf.title}: its start list names no group, and no event or schedule starts it."

    def _edges_of(self, wf) -> list[dict]:
        """A workflow's exits (the edges out of its states) with the words that tell them apart: ``from_label`` and
        ``to_label`` (the states' words, as written), ``said`` (``from Review: Approve``) and ``automatic`` (the work of its
        state is an automation, or is done in order, and the exit lists no group: Nova takes it itself, and no group does). A piece of
        work done in order (``in_order``) is listed as an exit is, by its own id (``piece``): who does it is said there."""
        states = {s["id"]: s for s in (wf.shape or {}).get("states", [])}

        def word(sid):
            return str((states.get(sid) or {}).get("label") or sid)
        out = []
        for sid, s in states.items():   # work done in order: Nova takes the way out, and each piece has a list of its own
            for step in [wf.step(w) for w in s["work"]] if s.get("in_order") else []:
                if step.kind != "automation" and step.kind != "wait":
                    out.append({"id": step.id, "label": step.title, "from": sid, "to": sid, "from_label": word(sid), "to_label": word(sid),
                                "said": f"in {word(sid)}: {step.title}", "automatic": False, "piece": True})
        for e_ in (wf.shape or {}).get("edges", []):
            label = e_.get("label") or e_["id"]
            out.append({"id": e_["id"], "label": label, "from": e_.get("from"), "to": e_.get("to"),
                        "from_label": word(e_.get("from")), "to_label": word(e_.get("to")),
                        "said": f"from {word(e_.get('from'))}: {label}",
                        "automatic": any((states.get(e_.get("from")) or {}).get(k) for k in ("automated", "in_order"))
                        and not self._groups_on(f"exit:{wf.id}/{e_['id']}", "taker")})
        return out

    def workflow_lists(self, wid: str) -> dict:
        """A workflow's lists: ``start`` (the groups that may start it) and ``exits``: each exit (an edge out of a state)
        with the groups that take it (empty: the Move list of the record's type takes it, ``move``: those groups, by id;
        an ``automatic`` exit is taken by Nova itself and has no list that matters)."""
        wf, _ = self.workflow(wid)
        move = self.move_groups(wf.record)
        out = []
        for e_ in self._edges_of(wf):
            groups = self._groups_on(f"exit:{wid}/{e_['id']}", "taker")
            out.append({**e_, "groups": groups, "move": [] if groups or e_["automatic"] else move})
        return {"start": self._groups_on(f"workflow:{wid}", "starter"), "exits": out}

    def organization_lists(self) -> dict[str, list[str]]:
        return {p: self._groups_on("organization:main", p) for p in POWERS}

    def types_of_scheme(self, sid: str) -> list[str]:
        """The record types whose records the scheme's lists decide (those that name it), by label."""
        return [t for t, rt in sorted(self.record_types().items(), key=lambda kv: kv[1].label) if rt.data_class == sid
                and not rt.abstract]

    def list_warning(self, subject: str, action: str, groups: list[str]) -> str | None:
        """A warning in plain words for a list of a scheme's: nobody may take the action, or everyone may edit or delete. None for a Limit
        list that names nobody: that is how it starts."""
        if not groups and action == "limit":
            return None
        if not groups:
            return f"Nobody may {VERBS[action]} {subject} records: its {action} list names no group."
        if EVERYONE in groups and action in ("edit", "delete"):
            return (f"Everyone may {VERBS[action]} {subject} records: its {action} list names everyone, every person in the "
                    f"organization.")
        return None

    def exit_lists(self) -> dict[str, list[str]]:
        """The own list of each exit, and of each piece of work done in order, that has one: ``workflow/exit`` to its groups."""
        return {at: list(groups) for at, groups in self._taker_lists()[0].items()}

    def exits_changed(self, was: dict[str, list[str]]) -> dict[str, list[str]]:
        """Of what ``exit_lists`` said before a change, the lists that name other groups now, as they were; one that is new was empty."""
        now, known = self._taker_lists()[0], {}
        for at, groups in was.items():   # (a workflow that was handed over to a module may have another name now)
            wid, _, edge = at.partition("/")
            known[f"{self.renamed_definition('workflow', wid)}/{edge}"] = groups
        return {at: known.get(at, []) for at in sorted({*known, *now}) if set(known.get(at, [])) != set(now.get(at, []))}

    # ------------------------------------------------------------------ who edits and makes none
    MAKING_TOLD = "making_is_create"   # setting: when it was said here that the Create list alone says who makes a record, and of which types

    def edits_without_making(self) -> list[tuple[str, list[str]]]:
        """Each record type with groups that are on its Edit list and not on its Create list, by label, with those groups: they
        change its records and make none. Not a type nobody makes by hand, nor a view's (``view_change_refusal``)."""
        out, gone = [], self.undefined_role_ids()
        for rt in sorted(self.record_types().values(), key=lambda rt: rt.label.casefold()):
            if rt.abstract or is_view_type(rt) or schema.made_only_by_workflow(rt) or self.kept_record_refusal(rt):
                continue
            lists = self.scheme_lists(self.lists_or_none(rt.id))
            short = [g for g in lists["edit"] if g not in lists["create"] and g not in gone
                     and not (EVERYONE in lists["create"] and not self.role_agents_only(g))]
            if short:
                out.append((rt.label, short))
        return out

    def tell_of_making(self) -> str | None:
        """Once, when an organization that is in use first opens on a Nova where the Create list alone says who makes a record: the types
        with a group that is on Edit and not on Create, whose people can no longer make one, on the track and to every policy owner.
        No list is changed. Returns what it said, None when there is nothing to say."""
        if self.db.get_setting(self.MAKING_TOLD) is not None:
            return None
        found, actor = self.edits_without_making(), {"id": "hub", "kind": "automation", "name": "Nova"}
        named = "; ".join(f"{label}: {', '.join('everyone' if g == EVERYONE else self.group_words(g) for g in groups)}" for label, groups in found)
        said = (f"The Create list of a record type now says by itself who makes its records; being on its Edit list is no longer enough. "
                f"These groups are on Edit and not on Create, so their people can no longer make one: {named}. Nothing was changed: "
                f"put a group on the Create list, in the permission specification Standard, if its people are to make them.") if found else None

        def tell():
            if self.db.get_setting(self.MAKING_TOLD) is not None:   # another process opened it at the same moment
                return
            self.db.set_setting(self.MAKING_TOLD, {"at": utcnow(), "types": [label for label, _ in found]})
            if said:
                seq = self.track.append(actor, "access.warned", "organization:main", data={"warnings": [said]})
                self._tell_approvers(actor, seq, set(), "Some groups can no longer make records", said, "/define/types")
        self.db.atomic(tell)
        return said

    # ------------------------------------------------------------------ what was changed here
    def access_local(self) -> dict:
        return self.db.get_setting("access_local", {}) or {}

    def access_local_start(self, wid: str) -> list[str] | None:
        """The Start list of a workflow as it was changed here, or None when it never was."""
        got = ((self.access_local().get("workflows") or {}).get(wid) or {}).get("start")
        return None if got is None else list(got)

    def access_in_force(self, access: dict | None = None) -> dict:
        """The pack's ``access`` with the lists changed here put over it (a list changed here is the list)."""
        out = copy.deepcopy(access if access is not None else (getattr(self.pack, "access", None) or {}))
        local = self.access_local()
        for sid, lists in (local.get("schemes") or {}).items():
            out.setdefault("schemes", {}).setdefault(sid, {}).update(copy.deepcopy(lists))
        for wid, spec in (local.get("workflows") or {}).items():
            have = out.setdefault("workflows", {}).setdefault(wid, {})
            if "start" in spec:
                have["start"] = list(spec["start"])
            if spec.get("exits"):
                have.setdefault("exits", {}).update(copy.deepcopy(spec["exits"]))
        if local.get("organization"):
            out.setdefault("organization", {}).update(copy.deepcopy(local["organization"]))
        return out

    def started_with(self, m) -> tuple[list[dict], dict[tuple[str, str], list[str]]]:
        """What the organization starts with when the module ``m`` is installed: the groups it needs that are not here, and the lists of its
        ``starts_with`` that say something new here, whole, as ``(object, relation)`` to the groups. A list counts where the organization says
        nothing yet of that scheme or that workflow; where it does, only the groups made now are added to it, as nobody has said anything
        about them. No list at all for a module that takes a record type over from another (``takes_a_type_over``): they come with the type."""
        made = [g for g in m.needs_groups if not self.db.roles.exists({"_id": g["id"]})]
        new, said, lists = {g["id"] for g in made}, self.access_in_force(), {}

        def take(obj: str, relation: str, groups: list[str], ours: bool) -> None:
            have = [g for (_, _, s) in self.authz.read(obj=obj, relation=relation) if (g := _group_of(s))]
            want = [*have, *(g for g in groups if g not in have and (ours or g in new))]
            if want != have and (ours or have):   # (an exit with no list goes by Move: a list of the new groups alone would shut the others out)
                lists[(obj, relation)] = want
        from . import pack as packmod
        known = {k: v for k, v in packmod.shipped_types().items() if self.record_type(k) is None}   # (of a module it builds on, not in yet)
        starts = packmod.schemes_of_lines(m.starts_with, f"the {m.id} module: starts_with", {**known, **m.type_sources}, self.record_type)
        for sid, by in (starts.get("schemes") or {}).items():
            ours = not any((said.get("schemes") or {}).get(sid, {}).values())
            for action, groups in by.items():
                take(f"scheme:{sid}", LIST_RELATIONS[action], groups, ours)
        for wid, spec in (starts.get("workflows") or {}).items():
            ours = wid not in (said.get("workflows") or {})
            take(f"workflow:{wid}", "starter", spec.get("start") or [], ours)
            for edge, groups in (spec.get("exits") or {}).items():
                take(f"exit:{wid}/{edge}", "taker", groups, ours)
        return made, {} if lists and self.takes_a_type_over(m) else lists

    def _start_with(self, actor: dict, m, cause: int) -> None:
        """Make what ``started_with`` says, as the organization's own: its groups, and its lists as ones changed here are kept
        (``access_local``). Whoever installs it is put in the new groups a person may be in when they are the organization's owner and nobody else
        manages its members: nobody else could put them there."""
        from .hub import Invalid
        made, lists = self.started_with(m)
        for g in made:
            self.db.roles.insert({"_id": g["id"], "id": g["id"], "name": g["name"], "description": g["description"], "module": "",
                                  "people_only": 1 if g.get("people_only") else 0, "agents_only": 1 if g.get("agents_only") else 0,
                                  "made_by": actor["id"]})
            self.track.append(actor, "group.made", self.group_ref(g["id"]), cause=cause, data={"name": g["name"], "people": [], "with_module": m.id})
        if absent := sorted({g for groups in lists.values() for g in groups if g != EVERYONE and not self.db.roles.exists({"_id": g})}):
            raise Invalid(f"the {m.id} module's lists name groups that are not here: {', '.join(absent)}")
        if lists:
            relation_action = {v: k for k, v in LIST_RELATIONS.items()}
            local = copy.deepcopy(self.access_local())
            before = {f"{o}#{r}": sorted(self._groups_on(o, r)) for o, r in lists}
            for (obj, relation), groups in lists.items():
                kind, _, of = obj.partition(":")
                if kind == "scheme":
                    local.setdefault("schemes", {}).setdefault(of, {})[relation_action[relation]] = groups
                elif kind == "workflow":
                    local.setdefault("workflows", {}).setdefault(of, {})["start"] = groups
                else:
                    wid, _, edge = of.partition("/")
                    local.setdefault("workflows", {}).setdefault(wid, {}).setdefault("exits", {})[edge] = groups
            self.db.set_setting("access_local", local)
            self.keep_access_lists()
            self.track.append(actor, "access.changed", f"policy:access:module:{m.id}", cause=cause,
                              data={"target": "module", "id": m.id, "before": before, "after": {f"{o}#{r}": g for (o, r), g in lists.items()}})
        self._defs_reset()
        mine = {g["id"] for g in made if not g.get("agents_only")}
        if mine and actor.get("kind") == "person" and self.is_organization_owner(actor) and [a["id"] for a in self.member_admins()] == [actor["id"]]:
            had = set(self.member(actor["id"])["roles"])
            self._apply_roles(actor, actor["id"], had, had | mine, why={"why": f"made with the {m.id} module, and nobody else here manages members"})

    def _local_tuples(self) -> dict[tuple[str, str], set[str]]:
        """What each list changed here says, as ``(object, relation)`` to the groups: what the tuples must be."""
        local, want = self.access_local(), {}
        for sid, lists in (local.get("schemes") or {}).items():
            for action, groups in lists.items():
                want[(f"scheme:{sid}", LIST_RELATIONS[action])] = set(groups)
        for wid, spec in (local.get("workflows") or {}).items():
            if "start" in spec:
                want[(f"workflow:{wid}", "starter")] = set(spec["start"])
            for edge, groups in (spec.get("exits") or {}).items():
                want[(f"exit:{wid}/{edge}", "taker")] = set(groups)
        for power, groups in (local.get("organization") or {}).items():
            want[("organization:main", power)] = set(groups)
        return want

    def carry_exit_lists(self, actor: dict, wid: str, names: dict[str, str]) -> int:
        """For a module's upgrade: a new version of the workflow ``wid`` calls exits or pieces of work by new names, and the organization's own
        lists still have the old. ``names``: the new name to the old one (``":start"`` as a new name is who may start this workflow, and
        ``"another-workflow:start"`` as an old one who may start another). A new name with no list of its own takes the old one's groups as they are
        now, and keeps them as a list changed here does; one that has a list, or whose old one has none, is left. How many."""
        have = {x["id"] for x in self.workflow_lists(wid)["exits"]}
        local, carried = copy.deepcopy(self.access_local()), {}
        for new, old in names.items():
            other, _, start = old.rpartition(":")
            groups = self._groups_on(*((f"workflow:{other}", "starter") if start == "start" and other else (f"exit:{wid}/{old}", "taker")))
            on = (f"workflow:{wid}", "starter") if new == ":start" else (f"exit:{wid}/{new}", "taker")
            if (new == ":start" or new in have) and groups and not self._groups_on(*on):
                spec = local.setdefault("workflows", {}).setdefault(wid, {})
                (spec if new == ":start" else spec.setdefault("exits", {}))[new.lstrip(":")] = groups
                carried["#".join(on)] = (old, groups)
        if carried:
            self.db.set_setting("access_local", local)
            self.keep_access_lists()
            self.track.append(actor, "access.changed", f"policy:access:workflow:{wid}",
                              data={"target": "workflow", "id": wid, "before": {k: [] for k in carried}, "after": {k: g for k, (_, g) in carried.items()},
                                    "carried_from": {k: old for k, (old, _) in carried.items()}})
        return len(carried)

    def keep_access_lists(self) -> bool:
        """Put the tuples of every list changed here back as they were approved, after something that writes the pack's lists
        again (an upgrade of the organization or a module). Idempotent; True when it wrote anything."""
        wrote = False
        for (obj, rel), groups in self._local_tuples().items():
            have = {g for (_, _, s) in self.authz.read(obj=obj, relation=rel) if (g := _group_of(s))}
            if have != groups:
                self.authz.delete([(obj, rel, _set(g)) for g in have - groups])
                self.authz.write([(obj, rel, _set(g)) for g in groups - have])
                wrote = True
        if wrote:
            self._defs.pop(("exit takers",), None)
        if self.access_local() and self.pack is not None:
            self.pack.access = self.access_in_force(self.pack.access)
        return wrote

    def keep_groups(self, actor: dict | None = None) -> None:
        """What a hub keeps true about groups and members when it opens, and in the step of every install, upgrade and removal: the
        lists changed here as they were approved, one record for each group and one for each member, the types Nova makes itself
        (``keep_own_types``), who may do what with all of them (``nova/permission_lines.py``), and one record for each definition and for each module."""
        with self._definitions_change():
            self.keep_access_lists()
        with self._definitions_change():   # (apart, where a hub opens: the lists stand when a record cannot be written)
            self.keep_sponsors_group()   # Nova's own group, for an organization from before it (nova/groups.py)
            self.sync_group_records(actor)
        self.keep_own_types(actor)
        self.sync_member_records(actor)
        permission_lines.keep(self, actor)
        self.sync_definition_records(actor)
        self.sync_module_records()

    # ------------------------------------------------------------------ proposing a change
    def _clean_groups(self, groups, *, org: bool = False) -> list[str]:
        from .hub import Invalid
        known = set(self.group_names()) - ({EVERYONE} if org else set())
        out = sorted(dict.fromkeys(str(g) for g in (groups or []) if str(g)))
        bad = [g for g in out if g not in known]
        if bad:
            raise Invalid(f"there is no group {', '.join(bad)}" if EVERYONE not in bad or len(bad) > 1 or not org else
                          "everyone is not named in the organization's lists: they would make every person a policy owner")
        return out

    def propose_access(self, actor: dict, target: tuple, lists: dict, note: str = "") -> dict:
        """Propose new lists. ``target``: ``("scheme", id)`` with ``lists`` of view, create, edit, delete, move and limit;
        ``("workflow", id)`` with ``start`` and ``exits`` (an exit's id to its groups); ``("organization",)`` with
        policy_owner, member_admin and break_glass. Only what differs from now is proposed; another policy owner approves."""
        from .hub import Invalid, NotFound
        kind = target[0]
        payload: dict = {"target": kind}
        if kind == "scheme":
            sid = target[1]
            if sid not in self.data_class_ids():
                raise Invalid(f"there is no access scheme {sid}")
            if sid == permission_lines.SCHEME:
                raise Invalid(f"{permission_lines.WHO_WRITES}: that is not changed here")
            fields = self._field_schemes()
            if sid in permission_lines.moot(self):
                raise Invalid(permission_lines.CHANGE_THERE)
            now = self.scheme_lists(sid)
            changed = {a: self._clean_groups(lists[a]) for a in LISTS if a in lists and self._clean_groups(lists[a]) != now[a]}
            if why := self.setup_lists_refusal(sid, changed) or self._limit_list_refusal(sid, changed):
                raise Invalid(why)
            payload.update(id=sid, lists=changed, **({"fields": True} if sid in fields else {}))
            key, name = f"scheme:{sid}", self._class_label(sid)
            what = f"the access to {name} records"
        elif kind == "workflow":
            wid = target[1]
            try:
                wf, _ = self.workflow(wid)
            except NotFound:
                raise Invalid(f"there is no workflow {wid}") from None
            now = self.workflow_lists(wid)
            have = {x["id"]: x["groups"] for x in now["exits"]}
            exits = {}
            for edge, groups in (lists.get("exits") or {}).items():
                if edge not in have:
                    raise Invalid(f"{wf.title} has no exit {edge}")
                if self._clean_groups(groups) != have[edge]:
                    exits[edge] = self._clean_groups(groups)
            payload.update(id=wid, exits=exits)
            if "start" in lists and self._clean_groups(lists["start"]) != now["start"]:
                payload["start"] = self._clean_groups(lists["start"])
            changed = {**exits, **({"start": payload["start"]} if "start" in payload else {})}
            key, name = f"workflow:{wid}", wf.title
            what = f"who may start and take the exits of {name}"
        elif kind == "organization":
            now = self.organization_lists()
            changed = {p: self._clean_groups(lists[p], org=True) for p in POWERS
                       if p in lists and self._clean_groups(lists[p], org=True) != now[p]}
            payload.update(id="", lists=changed)
            key, name = "organization", "the organization"
            what = "who holds the organization's powers"
        else:
            raise Invalid(f"{kind!r} has no access lists")
        if not changed:
            raise Invalid("those are the lists as they are: there is nothing to propose")
        return self._policy_propose(actor, "access", key, payload, note, f"A change to {what} waits for your approval",
                                    f"{actor.get('name') or actor['id']} proposed a change to {what}. {self.approver_of(RULES, True)} "
                                    f"approves it, on its Access tab.", self.access_href(key))

    def _field_schemes(self) -> set[str]:
        """The schemes that fields are kept in, apart from their record's."""
        return {f["data_class"] for rt in self.record_types_for_reading().values() for f in rt.classed_fields}

    def fields_of_scheme(self, sid: str) -> list[str]:
        """The fields kept in the scheme ``sid`` apart from their record, each with its type, in words."""
        return sorted((f"{f['label']} of {schema.mid_sentence(rt.plural)}" for rt in self.record_types().values()
                       for f in rt.classed_fields if f["data_class"] == sid), key=str.casefold)

    def records_too(self, row: dict) -> bool:
        """Whether a waiting change was proposed to say who may do what with records, which Standard says now: approving it is refused."""
        if not permission_lines.written(self):
            return False
        if row["kind"] == "own_access":
            return True
        p = row["payload"]
        if p.get("target") != "scheme" or p.get("fields"):
            return False
        types, _, made = self._worked_out(("classes in use",), self._classes_in_use)
        return p["id"] in types or p["id"] in made

    def _limit_list_refusal(self, sid: str, lists: dict) -> str | None:
        """Why the scheme's Limit list is not changed to what ``lists`` say, or None: it says nothing of the types that name the scheme."""
        said = permission_lines.limit_said(self, self.types_of_scheme(sid)) if lists.get("limit") else ""
        return f"who may limit {self._class_label(sid)} records is not a list. {said}" if said else None

    def access_href(self, key: str) -> str:
        """The page a change to these lists is read and approved on."""
        if key.startswith("scheme:"):
            types = self.types_of_scheme(key[7:])
            return f"/define/types/{types[0]}/access" if types else "/settings/access"
        if key.startswith("workflow:"):
            return f"/workflows/{key[9:]}/access"
        return "/settings/access"

    def _access_words(self, row: dict) -> dict:
        """What approving the change does, in plain words: each list as it will be, and as it was; and what nobody (or
        everyone) may then do."""
        p, key = row["payload"], row["key"]
        names = self.group_names()

        def said(groups):
            return ", ".join(names.get(g, g) for g in groups) or "nobody"
        lines = []
        if p["target"] == "scheme":
            sid = p["id"]
            name, now = self._class_label(sid), self.scheme_lists(sid)
            for a in LISTS:
                if a in p["lists"]:
                    also = ", if they may edit them too" if a == "limit" else ""
                    lines.append(f"Who may {VERBS[a]} {name} records{also}: {said(p['lists'][a])} (now {said(now[a])})")
            for a in LISTS:
                w = self.list_warning(name, a, p["lists"][a]) if a in p["lists"] else None
                if w:
                    lines.append(f"Take care: {w}")
            title = f"Change who may do what with {name} records"
            if self.records_too(row):
                lines.append(f"Approving this is refused. {permission_lines.CHANGE_THERE}")
        elif p["target"] == "workflow":
            wid = p["id"]
            try:
                wf, _ = self.workflow(wid)
                lists = self.workflow_lists(wid)
            except Exception:  # noqa: BLE001 - a workflow retired since: said in its id
                wf, lists = None, {"start": [], "exits": []}
            title_of = wf.title if wf else wid
            if "start" in p:
                lines.append(f"Who may start {title_of}: {said(p['start'])} (now {said(lists['start'])})")
                warn = self.start_warning(wf, p["start"]) if wf is not None else None
                if warn:
                    lines.append(f"Take care: {warn}")
            exits = {x["id"]: x for x in lists["exits"]}
            rt = self.record_type(wf.record) if wf is not None and wf.record else None
            movers = f"whoever may move {schema.mid_sentence(rt.plural) if rt else 'records'} in the space"
            for edge, groups in p.get("exits", {}).items():
                label = (exits.get(edge) or {}).get("label") or edge
                was = (exits.get(edge) or {}).get("groups") or []
                lines.append(f"Who may take the exit {label} of {title_of}: "
                             + (said(groups) if groups else movers) + f" (now {said(was) if was else movers})")
            title = f"Change who may start and move {title_of}"
        else:
            now = self.organization_lists()
            for pw, groups in p["lists"].items():
                lines.append(f"Who may {POWER_WORDS[pw]}: {said(groups)} (now {said(now[pw])})")
                if not groups and pw != "break_glass":
                    lines.append(f"Take care: Nobody would {POWER_WORDS[pw]}.")
            title = "Change who holds the organization's powers"
        return {"title": title, "lines": lines}

    # ------------------------------------------------------------------ putting it in force
    @flows.watching
    def _apply_access(self, actor: dict, row: dict) -> None:
        """Approving a change to the lists: the tuples are written as the proposal says (what was proposed is checked again
        against what is in force now), kept in ``access_local``, and everything that read the old lists reads the new."""
        from .hub import Invalid
        if self.records_too(row):
            raise Invalid(permission_lines.CHANGE_THERE)
        p = row["payload"]
        local = copy.deepcopy(self.access_local())
        want: dict[tuple[str, str], list[str]] = {}
        if p["target"] == "scheme":
            sid = p["id"]
            if sid not in self.data_class_ids():
                raise Invalid(f"there is no access scheme {sid} now: propose this again")
            if why := self.setup_lists_refusal(sid, p["lists"]) or self._limit_list_refusal(sid, p["lists"]):   # (proposed before that was so)
                raise Invalid(why)
            for a, groups in p["lists"].items():
                want[(f"scheme:{sid}", LIST_RELATIONS[a])] = self._clean_groups(groups)
                local.setdefault("schemes", {}).setdefault(sid, {})[a] = want[(f"scheme:{sid}", LIST_RELATIONS[a])]
        elif p["target"] == "workflow":
            wid = p["id"]
            have = {x["id"] for x in self.workflow_lists(wid)["exits"]}
            spec = local.setdefault("workflows", {}).setdefault(wid, {})
            if "start" in p:
                want[(f"workflow:{wid}", "starter")] = spec["start"] = self._clean_groups(p["start"])
            for edge, groups in p.get("exits", {}).items():
                if edge not in have:
                    raise Invalid(f"the workflow has no exit {edge} now: propose this again")
                want[(f"exit:{wid}/{edge}", "taker")] = spec.setdefault("exits", {})[edge] = self._clean_groups(groups)
        else:
            for pw, groups in p["lists"].items():
                want[("organization:main", pw)] = local.setdefault("organization", {})[pw] = self._clean_groups(groups, org=True)
                if pw in ("policy_owner", "member_admin"):
                    far = [m["name"] for g in groups for m in self.group_members(g) if m["kind"] != "person"]
                    if far:
                        raise Invalid(f"only a person may be in a group that approves changes or manages members "
                                      f"({', '.join(sorted(set(far)))} is not one)")
        owners, admins = self.policy_owner_count(), len(self.member_admins())
        before, drop_any = {}, False
        for (obj, rel), groups in want.items():
            have = {g for (_, _, s) in self.authz.read(obj=obj, relation=rel) if (g := _group_of(s))}
            before[f"{obj}#{rel}"] = sorted(have)
            gone, new = have - set(groups), set(groups) - have
            drop_any = drop_any or bool(gone)
            if gone:
                self.authz.delete([(obj, rel, _set(g)) for g in sorted(gone)])
            if new:
                self.authz.write([(obj, rel, _set(g)) for g in sorted(new)])
        self.db.set_setting("access_local", local)
        if p["target"] == "scheme":
            permission_lines.changed_by_hand(self, p["id"])
        self._defs.pop(("exit takers",), None)
        self._defs_reset()
        if self.pack is not None:
            self.pack.access = self.access_in_force(self.pack.access)
        if p["target"] == "organization":
            self._keep_a_policy_owner(owners)
            self._keep_a_member_admin(admins)
        if drop_any or p["target"] == "organization":
            self.credentials_within_reach(actor, "who may do what was changed")
        self.track.append(actor, "access.changed", f"policy:access:{row['key']}",
                          data={"target": p["target"], "id": p.get("id", ""), "before": before,
                                "after": {f"{o}#{r}": g for (o, r), g in want.items()}, "asked_by": row["author"]})

    # ------------------------------------------------------------------ a record type's own lists
    # A type that shares a scheme with others is given a copy of it: a scheme like any other, named by a new version of the type,
    # so its lists are read and changed on its Access tab as before, and a change there touches no other type.
    def _copied_from(self) -> dict[str, str]:
        """``{scheme: the one it was copied from}``, read once until a definition changes."""
        return self._worked_out(("copied schemes",), lambda: {r["id"]: self.renamed_scheme(r["copy_of"])
                                                                for r in self._made_rows()[1] if r.get("copy_of")})

    def _scheme_origins(self, sid: str) -> list[str]:
        """The schemes this one was copied from, the nearest first."""
        copied, out = self._copied_from(), []
        while (sid := copied.get(sid)) and sid not in out:
            out.append(sid)
        return out

    def with_copies(self, schemes) -> set[str]:
        """These schemes and every one copied from them: a restriction that withholds the records of one goes on withholding those of
        a type that was given its own lists since."""
        named = set(schemes)
        return named | {s for s in self._copied_from() if named & set(self._scheme_origins(s))}

    def own_scheme(self, rtype: str | None) -> tuple[str, list[str]]:
        """The scheme of a record type and those it was copied from, for the steps of a workflow about it (``Step.gives``)."""
        rt = self.record_type(rtype) if rtype and self._copied_from() else None
        origins = self._scheme_origins(rt.data_class) if rt is not None else []
        return (rt.data_class, origins) if origins else ("", [])

    def _goes_along(self, did: str) -> list[str]:
        """The types under this one that take their scheme from it: they name none, nor does a type between."""
        def names_one(t):
            return bool(remarks.raw((self._active_row("type", t) or {}).get("source") or "{}").get("scheme"))
        types = self.record_types()
        return [t for t in self.family(did) if t != did and t in types and not any(
            names_one(x) for x in (t, *(a for a in types[t].ancestors if a in types and did in types[a].ancestors)))]

    def _reading(self, sid: str) -> list:
        """The workflows in force with a step whose context names this scheme."""
        return [w["workflow"] for w in self.workflows() if any(f"record:{sid}" in s.context for s in w["workflow"].steps)]

    def own_access_refusal(self, did: str) -> str:
        """Why a record type is not given lists of its own, or nothing."""
        rt = self.record_types().get(did)
        if rt is None or not rt.data_class or self._active_row("type", did) is None:
            return f"there is no record type {did}"
        if not set(self.types_of_scheme(rt.data_class)) - {did, *self._goes_along(did)}:
            return "its lists are its own already: no other record type uses them"
        above = next((wf for wf in self._reading(rt.data_class) if wf.record in rt.ancestors), None)
        if above:   # a step of it is given a record by the scheme it names: for this kind alone it could not be told
            label = self.record_type(above.record).label
            return f"its work runs {above.title}, which is written about {label}: give {label} its own access"
        return ""

    def _scheme_id_free(self, sid: str) -> bool:
        """Whether a scheme may be made under this id: one that was handed over goes on meaning what it became (``renamed_scheme``)."""
        return sid not in self.data_class_ids() and self.renamed_scheme(sid) == sid and not self.authz.read(obj=f"scheme:{sid}")

    def propose_own_access(self, actor: dict, did: str, note: str = "") -> dict:
        """Propose that a record type have lists of its own, a copy of those it shares today. A second policy owner approves it
        (the organization's owner may alone, with a reason)."""
        from .hub import Invalid
        self._may_propose(actor, "own_access")
        if permission_lines.written(self):
            raise Invalid(permission_lines.CHANGE_THERE)
        why = self.own_access_refusal(did)
        if why:
            raise Invalid(why)
        rt = self.record_type(did)
        base = re.sub(r"[^a-z0-9]+", "-", re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "-", did).lower()).strip("-")
        n, sid = 1, base
        while not self._scheme_id_free(sid):
            n += 1
            sid = f"{base}-{n}"
        p = {"from": rt.data_class, "scheme": sid, "name": rt.plural or rt.label}
        self._own_access_tried(did, p, actor["id"])
        return self._policy_propose(actor, "own_access", did, p, note,
                                    f"{rt.label} records having their own access waits for your approval",
                                    f"{actor.get('name') or actor['id']} proposed that {rt.label} records have their own access. "
                                    f"{self.approver_of(RULES, True)} approves it, on the type's Access tab.", f"/define/types/{did}/access")

    def _own_scheme_made(self, did: str, p: dict, author: str) -> str:
        """Makes the scheme, with the shared one's lists as they stand, and returns the type's text naming it."""
        old, new = p["from"], p["scheme"]
        self.db.data_classes.insert({"_id": new, "id": new, "name": p["name"], "description": f"The {self.record_type(did).label} records.",
                                     "module": "", "made_by": author, "copy_of": old,
                                     **({} if old in self.restricted_classes() else {"restricted": False})})
        self.authz.write([(f"scheme:{new}", rel, sub) for (_, rel, sub) in self.authz.read(obj=f"scheme:{old}")])
        self._defs_reset()
        return remarks.dumps({**remarks.raw(self._active_row("type", did)["source"]), "scheme": new})

    def _own_access_tried(self, did: str, p: dict, author: str) -> None:
        """Refuses a proposal that its approval would refuse (a type's text that has problems, a workflow it would break): the
        change is made and undone, for this thread alone."""
        from .hub import Invalid
        from .schema import DefinitionError

        class Undone(Exception):
            pass
        problems: list[str] = []
        try:
            with self._definitions_apart(), self.db:
                text = self._own_scheme_made(did, p, author)
                try:
                    self.check_definition("type", self.with_module_additions("type", text))
                    problems = self.broken_by_text("type", did, text)
                except DefinitionError as exc:
                    problems = exc.problems
                raise Undone
        except Undone:
            pass
        if problems:
            raise Invalid(f"{self.record_type(did).label} records can't have lists of their own as things are", problems)

    def _own_access_words(self, row: dict) -> dict:
        did, p = row["key"], row["payload"]
        types, names = self.record_types(), self.group_names()
        rt = types.get(did)
        label = rt.label if rt else did
        old, lists = self._class_label(p["from"]), self.scheme_lists(p["from"])
        along = self._goes_along(did) if rt else []
        others = [types[t].label for t in self.types_of_scheme(p["from"]) if t not in (did, *along)]
        lines = [f"{label} records leave the lists of {old}, shared with {', '.join(others) or 'no other type'}, and start from a copy "
                 f"of them. Nobody gains or loses anything by it."]
        editors = permission_lines.limited_by_editors(self, did)
        lines += [f"Who may {VERBS[a]} them: "
                  f"{'whoever may edit them' if a == 'limit' and editors else ', '.join(names.get(g, g) for g in lists[a]) or 'nobody'}" for a in LISTS]
        if along:
            lines.append(f"The same lists decide the records of its kinds: {', '.join(types[t].label for t in along)}.")
        mine, rest = [], []
        for wf in self._reading(p["from"]):
            (mine if wf.record in (did, *along) else rest).append(wf.title)
        if mine:
            lines.append(f"The work of {', '.join(mine)} goes on. Its steps name {old}, so whoever does them needs View on both "
                         f"lists until the steps name {p['name']}.")
        if rest:
            lines.append(f"Take care: {', '.join(rest)}: steps that name {old} are no longer given {label} records. A step that needs "
                         f"them names {p['name']} too.")
        if self.records_too(row):
            lines.append(f"Approving this is refused. {permission_lines.CHANGE_THERE}")
        return {"title": f"Give {label} records their own access", "lines": lines}

    def _apply_own_access(self, actor: dict, row: dict) -> None:
        """The approved copy: the scheme, its lists as the shared ones stand now, and a version of the type that names it."""
        from .hub import Invalid
        did, p = row["key"], row["payload"]
        if self.records_too(row):
            raise Invalid(permission_lines.CHANGE_THERE)
        rt = self.record_types().get(did)
        if rt is None or rt.data_class != p["from"] or not self._scheme_id_free(p["scheme"]):
            raise Invalid("the type's access changed since: propose this again")
        why = self.own_access_refusal(did)
        if why:
            raise Invalid(why)
        old, new = p["from"], p["scheme"]
        said = self._own_scheme_made(did, p, row["author"])
        lists, local = self.scheme_lists(new), copy.deepcopy(self.access_local())
        local.setdefault("schemes", {})[new] = lists
        self.db.set_setting("access_local", local)
        self._defs_reset()
        if self.pack is not None:
            self.pack.access = self.access_in_force(self.pack.access)
        made = self.propose("type", self.member(row["author"]), said, "Its own access, a copy of the lists it shared",
                            shortcut=False)
        self.approve(actor, "type", did, made["version"], alone=row.get("_alone") or "")
        self.track.append(actor, "access.changed", f"policy:own_access:{did}",
                          data={"target": "scheme", "id": new, "copy_of": old, "before": {},
                                "after": {f"scheme:{new}#{LIST_RELATIONS[a]}": g for a, g in lists.items()}, "asked_by": row["author"]})

    # ------------------------------------------------------------------ the review: what each person and group may do
    def _types_for_review(self) -> list:
        return [(t, rt) for t, rt in sorted(self.record_types().items(), key=lambda kv: kv[1].label.casefold())
                if not rt.abstract]

    def _review_labels(self) -> dict[str, str]:
        """Each record type's label for the review; a label two types share (a kind and the type it is a kind of) names the
        type's id too, so each is told from the other."""
        types = self._types_for_review()
        count: dict[str, int] = {}
        for _, rt in types:
            count[rt.label] = count.get(rt.label, 0) + 1
        return {t: rt.label if count[rt.label] == 1 else f"{rt.label} ({t})" for t, rt in types}

    def _workflows_for_review(self) -> list:
        out = [(w["workflow"], self._edges_of(w["workflow"])) for w in self.workflows()]
        return sorted(out, key=lambda x: x[0].title.casefold())

    def access_of_member(self, member: dict) -> dict:
        """What one member may do: for each record type its five actions and whether they may limit one, for each workflow whether they may
        start it and which of its exits they may take, and the organization's powers. Each is what the checker (``allowed``; ``may``) says. An exit
        with no list of its own is taken by the type's Move list (``via_work``); an automatic exit is taken by no one."""
        labels = self._review_labels()
        types = []
        for t, rt in self._types_for_review():
            can = {a: self.allowed(member, a, ("type", t)) for a in ACTIONS}
            # what is said of views is who changes those of the whole organization: whoever may edit a space limits the views of it besides
            can["limit"] = bool(self.may(member, "limit", t)) and (can["edit"] or t != self.view_type())
            types.append({"id": t, "label": labels[t], "scheme": rt.data_class, "scheme_name": self._class_label(rt.data_class), "can": can})
        flows = []
        for wf, edges in self._workflows_for_review():
            flows.append({"id": wf.id, "title": wf.title, "start": self.allowed(member, "start", ("workflow", wf.id)),
                          "exits": [{**x, "via_work": not self.exit_groups(wf.id, x["id"]),
                                     "can": self.allowed(member, "take", ("exit", wf.id, x["id"]))}
                                    for x in edges if not x["automatic"]]})
        return {"types": types, "workflows": flows,
                "organization": {p: self.allowed(member, p, ("org",)) for p in POWERS}}

    def access_of_group(self, gid: str) -> dict:
        """What a group's members may do, read from the lists: the same shape as ``access_of_member``. To limit a record of a type the group
        is on its Edit list too, by itself: nothing is said of a member who edits by another group. An exit with no list of
        its own is taken by whoever may move the records (``via_work``: the type's Move list). ``everyone`` is every person,
        never an agent: a group of agents only (its members all agents, or the group says ``agents_only``) does not get what the
        lists name for everyone."""
        members = self.group_members(gid) if gid != EVERYONE else []
        agents = self.role_agents_only(gid) or bool(members) and all(m["kind"] != "person" for m in members)

        def has(groups):
            return gid in groups or (EVERYONE in groups and not agents)
        labels, org = self._review_labels(), self.organization_lists()
        types = []
        for t, rt in self._types_for_review():
            sid = self.lists_or_none(t)
            lists = self.scheme_lists(sid)
            can = {a: has(lists[a]) for a in ACTIONS}
            if sid == permission_lines.SCHEME:   # who says who may do what is no list of groups
                can = permission_lines.of_group(org, gid, agents)
            can["view"] = can["view"] or any(can[a] for a in ACTIONS)
            can["limit"] = can["edit"] and not agents and not self.never_limited(rt) and (
                permission_lines.limited_by_editors(self, t) or has(lists["limit"]))
            types.append({"id": t, "label": labels[t], "scheme": rt.data_class, "scheme_name": self._class_label(rt.data_class),
                          "can": can})
        flows = []
        for wf, edges in self._workflows_for_review():
            exits = []
            for x in edges:
                if x["automatic"]:
                    continue
                named = self._groups_on(f"exit:{wf.id}/{x['id']}", "taker")
                via = not named   # an exit with no list of its own is taken by the type's Move list
                ok = has(named) if named else bool(wf.record) and has(self.scheme_lists(self.lists_or_none(wf.record))["move"])
                exits.append({**x, "can": ok, "via_work": via})
            flows.append({"id": wf.id, "title": wf.title, "start": has(self._groups_on(f"workflow:{wf.id}", "starter")),
                          "exits": exits})
        return {"types": types, "workflows": flows, "organization": {p: gid in org[p] for p in POWERS}}
