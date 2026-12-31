"""What the organization does not use of its modules: "Not used here", changed in the browser.

An overlay's pack.json may say ``leave_out``: workflows, types and views of the modules it uses that the organization never
installs (``pack.left_out_of``). Only the overlay's file could change that list. Here a policy owner proposes that one
definition (or a few, together) is not used here, with a reason, and a second policy owner approves: the active version is
retired, as the pack's own upgrade retires it (work under way finishes, records and history stay), and the definition joins
the organization's leave-out list. Using it here again is the same proposal reversed: the module's text comes back as a
version, in force at once.

The list is kept as the overlay's own (the pinned ``pack_config.left_out``, which only a reviewed upgrade of the overlay
changes) and, apart from it, what the organization changed in the browser (the setting ``left_out_local``: ``add`` and
``back``). What is in force is the one with the other applied (``pack.left_out_merged``): a change made here wins over the
overlay, and an overlay upgrade never overwrites it (what the upgrade now says the same is dropped from the change).

Mixed into Hub."""
from __future__ import annotations

from . import pack as packmod
from . import specifications
from .db import utcnow

KEYS = {"workflow": "workflows", "type": "types", "view": "views"}   # a kind of definition -> the key of leave_out
PAGES = {"workflow": "/workflows/{}", "type": "/define/types/{}", "view": "/define/views/{}"}
NOUNS = {"workflow": "workflow", "type": "record type", "view": "view"}
ORDER = ("workflow", "view", "type")   # a type goes once the workflows and views about it have gone (the pack's own order)


class LeaveOutMixin:
    LEFT_OUT_LOCAL = "left_out_local"        # setting: {"add": {key: ids}, "back": {key: ids}}
    LEAVE_OUT_REQUEST = "leave_out_request:"   # setting prefix: one proposal, by its first definition: "<kind>:<id>"

    # ------------------------------------------------------------------ what is not used here
    def left_out_local(self) -> dict:
        """What the organization changed in the browser of the overlay's own list: ``{"add": {key: ids}, "back": {key: ids}}``."""
        held = self.db.get_setting(self.LEFT_OUT_LOCAL) or {}
        return {w: {k: sorted(v) for k, v in (held.get(w) or {}).items() if v} for w in ("add", "back")}

    def left_out_file(self) -> dict:
        """The overlay's own ``leave_out`` as it was put into force (pinned with its other settings)."""
        held = (self.db.get_setting("pack_config") or {}).get("left_out")
        if isinstance(held, dict):
            return held
        return {}

    def left_out_effective(self, file_list: dict | None = None) -> dict:
        """The list in force: the overlay's own (``file_list``, or the one pinned) as the organization changed it here."""
        return packmod.left_out_merged(self.left_out_file() if file_list is None else file_list, self.left_out_local())

    def leave_out_state(self, kind: str, did: str) -> str | None:
        """None when the definition is in use here; ``"pack"`` when the organization's pack leaves it out (and nothing
        said here brings it back); ``"here"`` when a change made here does."""
        key = KEYS.get(kind)
        if not key or not self.pack or did not in (self.pack.left_out or {}).get(key, ()):
            return None
        return "pack" if did in self.left_out_file().get(key, ()) else "here"

    def left_out_entries(self, kind: str) -> list[dict]:
        """Every definition of a kind not used here, ``[{"id", "state", "request"}]``, by id."""
        key = KEYS[kind]
        return [{"id": did, "state": self.leave_out_state(kind, did), "request": self.leave_out_request(kind, did)}
                for did in sorted((self.pack.left_out or {}).get(key, ())) if self.pack]

    def has_versions(self, kind: str, did: str) -> bool:
        """Whether the definition has a version at all (one never installed has a page of none)."""
        if kind == "view":
            return bool(self.definition_versions(kind, did))
        table, col = self.KINDS[kind]
        return self.db[table].exists({col: did})

    def module_of(self, kind: str, did: str) -> str | None:
        """The module a workflow, type or view comes with: the one that ships it as the organization reads it, or the one
        its first version says. None for what the organization defines itself."""
        if not self.pack:
            return None
        attr = packmod.LEAVE_OUT[KEYS[kind]][1]
        found = next((m.id for m in [*self.pack.modules, *self.pack.connectors] if did in getattr(m, attr)), None)
        return found or self._owner_of(kind, did) or None

    # ------------------------------------------------------------------ the proposal
    def leave_out_requests(self) -> list[dict]:
        """Every proposal waiting for a second policy owner, oldest first: ``{"kind", "id", "with": [[kind, id]], "mode":
        "leave" or "use", "by", "reason", "at"}``."""
        out = []
        for row in self.db.settings.find({"_id": {"$regex": "^" + self.LEAVE_OUT_REQUEST}}):
            kind, _, did = row["_id"].removeprefix(self.LEAVE_OUT_REQUEST).partition(":")
            out.append({"kind": kind, "id": did, **(row["value"] or {})})
        return sorted(out, key=lambda r: r.get("at") or "")

    def leave_out_request(self, kind: str, did: str) -> dict | None:
        """The proposal that names this definition (first or together with others), if one waits."""
        return next((r for r in self.leave_out_requests()
                     if (r["kind"], r["id"]) == (kind, did) or [kind, did] in [list(x) for x in r.get("with") or []]), None)

    def _leave_out_items(self, kind: str, did: str, together) -> list[tuple[str, str]]:
        """The definitions one proposal is about: the first, then each id in ``together`` (a list of ids, or a line of them
        split by spaces and commas) read as the one workflow, record type or view of that id that a module brings or that is
        not used here."""
        from .hub import Invalid
        if kind not in KEYS:
            raise Invalid(f"a {kind} is not left out here: a workflow, a record type or a view is")
        if isinstance(together, str):
            together = together.replace(",", " ").split()
        items = [(kind, did)]
        for other in together or ():
            if isinstance(other, (tuple, list)):
                found = [tuple(other)]
            else:
                found = [(k, other) for k in KEYS if self.leave_out_state(k, other) or (
                    self._active_row(k, other) and self.module_of(k, other))]
            if len(found) != 1:
                raise Invalid(f"{other!r} is not a workflow, record type or view that comes with a module" if not found else
                              f"{other!r} is more than one thing ({', '.join(NOUNS[k] for k, _ in found)}): "
                              f"propose them one at a time")
            if found[0] not in items:
                items.append(found[0])
        return items

    def leave_out_blockers(self, items: list[tuple[str, str]]) -> list[tuple[str, str | None]]:
        """What keeps the definitions of ``items`` in use, in words (each as ``(words, a page that changes it or None)``), the
        checks the overlay's own list is held to at load (``pack.left_out_uses``) and those of retiring (``retire_blockers``):
        work in force that starts one, shows one, names one or is about one. What is in the set itself does not count."""
        left: dict = {}
        for kind, did in items:
            left.setdefault(KEYS[kind], []).append(did)
        mine = set(items)
        pages = {PAGES[k].format(d) for k, d in items}
        out: list[tuple[str, str | None]] = []
        for kind, did in items:
            out += [b for b in self.retire_blockers(kind, did, in_flight=True) if b[1] not in pages]
        rows = []
        for kind in KEYS:
            if kind == "view":
                rows += [(kind, vid, r["source"], self._owner_of(kind, vid) or "the organization")
                         for vid, r in self._own_view_rows().items() if (kind, vid) not in mine]
                continue
            table, col = self.KINDS[kind]
            rows += [(kind, r[col], r["source"], r.get("module") or "the organization")
                     for r in self.db[table].find({"status": "active"}) if (kind, r[col]) not in mine]
        out += [(words, None) for words in packmod.left_out_uses(rows, left)]
        return list(dict.fromkeys(out))

    def leave_out_refusal(self, items: list[tuple[str, str]], mode: str) -> str | None:
        """Why this change cannot be proposed (or approved) now, in words, or None."""
        out = mode == "leave"
        for kind, did in items:
            said = f"the {NOUNS[kind]} {did}"
            if out:
                if self.leave_out_state(kind, did):
                    return f"{said} is already not used here"
                if not self.module_of(kind, did):
                    return (f"{said} is the organization's own, not one a module brings: it is retired, not left out "
                            f"(its Retire section)")
                if not self._active_row(kind, did):
                    return f"{said} is not in force here"
            else:
                if not self.leave_out_state(kind, did):
                    return f"{said} is in use here"
        if not out:
            return self._needs_still_out(items)
        if out:
            blockers = self.leave_out_blockers(items)
            if blockers:
                return specifications.reason(f"{', '.join(d for _, d in items)} {'is' if len(items) == 1 else 'are'} still in use here: ",
                                             *specifications.between("; ", [w for w, _ in blockers]))
        return None

    def _needs_still_out(self, items: list[tuple[str, str]]) -> str | None:
        """Why definitions that would come back cannot yet, in words: the module's text of one names a record type, a
        workflow or a view that is still not used here and is not in the same change (the checks the overlay's list is held
        to, read the other way). A definition no module brings, or a module that is not the one in force, is refused too."""
        import re
        mods, _ = self._fresh_definitions(items)
        mine = set(items)
        left: dict = {}
        for key, ids in (self.pack.left_out or {}).items():
            kept = [d for d in ids if (next(k for k, v in KEYS.items() if v == key), d) not in mine]
            if kept:
                left[key] = kept
        rows = []
        for kind, did in items:
            attr = packmod.LEAVE_OUT[KEYS[kind]][1]
            m = next(x for x in mods.values() if did in getattr(x, attr))
            rows.append((kind, did, getattr(m, attr)[did], m.id))
        named = [re.split(r": leave | \(step", w)[0] for w in packmod.left_out_uses(rows, left)]
        if named:
            return (f"{', '.join(d for _, d in items)} cannot come back yet: " + "; ".join(named)
                    + ", which is not used here: use it in the same change (Together with)")
        return None

    def propose_leave_out(self, actor: dict, kind: str, did: str, reason: str, together=()) -> dict:
        """Propose that a workflow, record type or view a module brings is not used here (or, when it is not used, that it
        is used here again), with a reason; ``together``: the ids of others the same change is about. A second policy owner
        approves it (``approve_leave_out``)."""
        from .hub import Denied, Invalid
        if actor.get("kind") != "person":
            raise Denied("what the organization uses is changed by a person, never an agent")
        self.require(actor, "policy_owner", "organization:main", "change what the organization uses of its modules")
        reason = (reason or "").strip()
        if not reason:
            raise Invalid("say why: a reason goes with the change")
        items = self._leave_out_items(kind, did, together)
        mode = "use" if self.leave_out_state(kind, did) else "leave"
        for k, d in items:
            if bool(self.leave_out_state(k, d)) != (mode == "use"):
                raise Invalid(f"the {NOUNS[k]} {d} is {'not used' if mode == 'use' else 'used'} here, the others are "
                              f"{'used' if mode == 'use' else 'not used'}: propose them separately")
            if self.leave_out_request(k, d):
                raise Invalid(f"a change to the {NOUNS[k]} {d} is already proposed: a second policy owner approves or "
                              f"withdraws it")
        why = self.leave_out_refusal(items, mode)
        if why:
            raise Invalid(why)
        kept = self._kinds_kept()   # by Setup's workflow only where all of it goes by that
        rule = (self.retire_rule() if mode == "leave" else self.use_again_rule()) if all(k in kept for k, _ in items) else None
        req = {"mode": mode, "by": actor["id"], "reason": reason, "at": utcnow(), "with": [list(x) for x in items[1:]], "rule": rule}
        with self.db:
            self.db.set_setting(f"{self.LEAVE_OUT_REQUEST}{kind}:{did}", req)
            self.track.append(actor, f"{kind}.{'left_out' if mode == 'leave' else 'used_again'}_proposed", f"{kind}:{did}",
                              data={"reason": reason, "with": req["with"]})
        return {"kind": kind, "id": did, "proposed": True, **req}

    def withdraw_leave_out(self, actor: dict, kind: str, did: str) -> None:
        """Whoever proposed it, or another policy owner, takes the proposal back."""
        from .hub import Invalid
        req = self.leave_out_request(kind, did)
        if not req:
            raise Invalid(f"nobody has proposed a change to the {NOUNS.get(kind, kind)} {did}")
        if actor["id"] != req["by"]:
            self.require(actor, "policy_owner", "organization:main", "withdraw a change to what the organization uses")
        with self.db:
            self.db.del_setting(f"{self.LEAVE_OUT_REQUEST}{req['kind']}:{req['id']}")
            self.track.append(actor, f"{req['kind']}.{'left_out' if req['mode'] == 'leave' else 'used_again'}_withdrawn",
                              f"{req['kind']}:{req['id']}", data={})

    def approve_leave_out(self, actor: dict, kind: str, did: str, alone: str = "") -> dict:
        """A policy owner other than the proposer puts the change in force, signing it. Not used here: the active versions
        are retired (what the pack's own upgrade does: runs under way finish, records and history stay). Used again: the
        module's text comes back in force."""
        from .hub import Invalid
        req = self.leave_out_request(kind, did)
        if not req:
            raise Invalid(f"nobody has proposed a change to the {NOUNS.get(kind, kind)} {did}")
        extra = self._second_person(actor, req["by"], alone=alone, row={"author": req["by"], "rule": req.get("rule")})
        items = [(req["kind"], req["id"]), *[tuple(x) for x in req.get("with") or []]]
        mode = req["mode"]
        why = self.leave_out_refusal(items, mode)
        if why:
            raise Invalid(why)
        fresh, providers = self._fresh_definitions(items) if mode == "use" else ({}, {})
        words = ", ".join(f"the {NOUNS[k]} {d}" for k, d in items)
        meaning = (f"I agree the organization does not use {words}" if mode == "leave" else
                   f"I put {words} back in use here")
        if extra:
            meaning = self._alone_meaning(meaning)
        done = []
        with self._definitions_change():
            self.db.del_setting(f"{self.LEAVE_OUT_REQUEST}{req['kind']}:{req['id']}")
            root = self.track.append(
                actor, f"{req['kind']}.{'left_out' if mode == 'leave' else 'used_again'}", f"{req['kind']}:{req['id']}",
                data={"reason": req["reason"], "proposed_by": req["by"], "with": req["with"], **extra},
                signed={"kind": req["kind"], "id": req["id"], "with": req["with"], "meaning": meaning,
                        "proposed_by": req["by"]})
            if mode == "leave":
                for k in ORDER:
                    for _, d in sorted((i for i in items if i[0] == k), key=lambda i: -self._type_depth(*i)):
                        if k != "view":   # a view is a record, which ``keep_shipped`` puts aside, and brings back, below
                            self._retire_now(actor, k, d, f"Not used here: {req['reason']}", proposed_by=req["by"],
                                             in_flight=True)
                        done.append((k, d))
            else:
                for k in ("type", "workflow", "view"):
                    for _, d in sorted((i for i in items if i[0] == k), key=lambda i: self._type_depth(*i)):
                        if k != "view":
                            self._bring_back(actor, k, d, fresh, providers[(k, d)], root)
                        done.append((k, d))
            self._left_out_set(items, mode == "leave")
            self._left_out_as_it_runs(items, mode == "leave", fresh)
        self.shipped_after(root)
        return {"mode": mode, "items": [{"kind": k, "id": d} for k, d in done]}

    # ------------------------------------------------------------------ the effect
    def _type_depth(self, kind: str, did: str) -> int:
        """How far down the record types a type is (a type under another is deeper): those under go first when types are
        left out, last when they come back."""
        if kind != "type":
            return 0
        depth, rt, seen = 0, self.record_types().get(did), set()
        while rt is not None and rt.extends and rt.extends not in seen:
            seen.add(rt.extends)
            depth, rt = depth + 1, self.record_types().get(rt.extends)
        return depth

    def _left_out_set(self, items: list[tuple[str, str]], out: bool) -> None:
        """Keep the change apart from the overlay's own list: a definition the overlay does not leave out is ``add``ed, one
        it does is ``back``ed; changing it again undoes that."""
        file, local = self.left_out_file(), self.left_out_local()
        add = {k: set(v) for k, v in local["add"].items()}
        back = {k: set(v) for k, v in local["back"].items()}
        for kind, did in items:
            key = KEYS[kind]
            if out:
                back.get(key, set()).discard(did)
                if did not in file.get(key, ()):
                    add.setdefault(key, set()).add(did)
            else:
                add.get(key, set()).discard(did)
                if did in file.get(key, ()):
                    back.setdefault(key, set()).add(did)
        self.db.set_setting(self.LEFT_OUT_LOCAL, {"add": {k: sorted(v) for k, v in add.items() if v},
                                                  "back": {k: sorted(v) for k, v in back.items() if v}})

    def _left_out_as_it_runs(self, items, out: bool, fresh: dict) -> None:
        """The organization as it runs, in this change, reads the list as it now is: the modules as read are taken without what
        is left out, or given it back (from the same modules read in full)."""
        self.pack.left_out = self.left_out_effective()
        for parts in (self.pack.modules, self.pack.connectors):
            parts[:] = [packmod.part_of_its_own(x) for x in parts]
        for kind, did in items:
            key = KEYS[kind]
            for part in [*self.pack.modules, *self.pack.connectors]:
                if out:
                    packmod.left_out_of(part, {key: [did]})
                elif part.id in fresh:
                    packmod.left_out_returned(part, fresh[part.id], key, did)
        self._defs_reset()

    def left_out_settled(self, file_list: dict) -> None:
        """An upgrade of the overlay that now says the same as a change made here makes that change redundant: drop it (the
        overlay's list is the one in force again, and a change that differs stays on top of it)."""
        local = self.left_out_local()
        keep = {"add": {k: [i for i in v if i not in file_list.get(k, ())] for k, v in local["add"].items()},
                "back": {k: [i for i in v if i in file_list.get(k, ())] for k, v in local["back"].items()}}
        keep = {w: {k: v for k, v in t.items() if v} for w, t in keep.items()}
        if keep != local:
            self.db.set_setting(self.LEFT_OUT_LOCAL, keep)

    def _fresh_definitions(self, items: list[tuple[str, str]]) -> tuple[dict, dict]:
        """The modules as they are in force, read in full (nothing left out: ``Hub.module_as_in_force``), for the ones that
        bring a definition of ``items``: ``({module id: module}, {(kind, id): the module that brings it})``. A definition no
        module the organization uses brings, or one of a module that is not here as it is in force, is refused in words."""
        from .hub import Invalid
        full = {m.id: self.module_as_in_force(m.id) for m in self.pack.modules}
        out, need = {}, {}
        for kind, did in items:
            attr = packmod.LEAVE_OUT[KEYS[kind]][1]
            mid = next((mid for mid, m in full.items() if m is not None and did in getattr(m, attr)), None)
            if mid is None:
                gone = [mid for mid, m in full.items() if m is None]
                raise Invalid(f"no module the organization uses brings the {NOUNS[kind]} {did}" + (
                    f" ({', '.join(gone)} cannot be read as in force here: upgrade {'it' if len(gone) == 1 else 'them'} "
                    f"first, then use what {'it brings' if len(gone) == 1 else 'they bring'})" if gone else ""))
            out[mid], need[(kind, did)] = full[mid], mid
        return out, need

    def _bring_back(self, actor: dict, kind: str, did: str, fresh: dict, mid: str, root: int) -> None:
        """Put one definition back in force: its module's text, as an install does (a new version when it had been in
        force before), with what other modules add to it."""
        import dataclasses
        attr = packmod.LEAVE_OUT[KEYS[kind]][1]
        src = getattr(fresh[mid], attr)[did]
        self._installing = kind == "type"   # a type's scope lists workflows that are checked once they are in
        try:
            self._check_source(kind, did, src)
        finally:
            self._installing = False
        self._install_put(actor, mid, root, kind, did, src, did)
        self._defs_reset()
        if kind == "workflow":
            self._sync_starters(self.check_workflow(src, legacy=True))
        for m in fresh.values():
            mine = {k: v for k, v in m.extensions.items() if k == (kind, did)}
            if mine:
                self._install_extensions(actor, dataclasses.replace(m, extensions=mine), root)
        self._defs_reset()

    def leave_out_waiting(self, actor: dict, alone: bool = False) -> list[dict]:
        """What waits for ``actor`` to approve (a policy owner; not who proposed it, where Setup's workflow says so), for the list of
        approvals; ``alone``: what they proposed themselves and only approve alone instead (the organization's owner)."""
        out = []
        for r in self.leave_out_requests():
            two, may = self.second_person_asked({"rule": r.get("rule")})
            own = two and bool(self.no_second_person(actor["id"], r["by"]))
            if (not (own and may)) if alone else own:
                continue
            names = ", ".join([r["id"], *[d for _, d in r.get("with") or []]])
            out.append({"what": (f"Not using {names} here" if r["mode"] == "leave" else f"Using {names} here again")
                                + f": {r['reason']}", "by": r["by"], "at": r.get("at") or "",
                        "href": PAGES[r["kind"]].format(r["id"])})
        return out
