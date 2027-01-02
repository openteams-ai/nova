"""What an upgrade of the organization's overlay, of a module or of a connector does to the definitions in force.

An upgrade is one change: the version's code, settings and definitions come into force together, or none of them does
(``CatalogMixin._definitions_change``). The definitions are the version's as another policy owner reviewed it, and that review
is their approval: there is no second one for each. Of what the new version ships (``_upgrade_says``):

* a definition the organization never had, and one whose text the version changed, come into force;
* one the organization changed or retired itself, or whose earlier change it declined, stays as it is, and the version's text
  is proposed, when it is not the one they changed, for a policy owner to compare and approve as any change;
* a changed one that only fits with such a proposed text waits with it, proposed too, and the upgrade says why (``_fit_beside``):
  what an organization changed for itself never stands in the way of an upgrade.

All of them are checked as they are once the others are in force too, so a record type, its screen and its workflow may
change together. A version whose own definitions do not fit one another is refused, and nothing of it stays.

What the version does to the records there (``UPGRADES``, and the records its workflows take up) is part of the same change
(``one_step``). More of them than one transaction holds are changed with everyone locked out (``nova/lockout.py``), which whoever
starts it is told beforehand, and it is whole or not at all then too."""

from __future__ import annotations

import contextvars
import functools
import hashlib
import threading
from graphlib import TopologicalSorter

from . import actions, ids, permission_lines, remarks, specifications, workflow_says
from .authz import LocalAuthorizer
from .definition_records import type_of
from . import workflows as wfmod
from .screens import misfits
from .setup_flow import another, strictest
from .groups import GROUP_TYPE
from .lockout import LockOut
from .store import ASC, DESC, Shut, TooMuch, Transient, is_transient, utcnow

# in the note of a proposal: the text in force is the organization's own (read back by ``_own_here``)
COMPARE = "the organization had changed this: compare before approving"
MODULE, CONNECTOR, OVERLAY = "The {} module ", "The {} connector ", "The organization pack "   # what the versions' notes begin with
UNREAD_UNDER = "unread_under"   # a proposed type version's row: it was held only because types under it could not be read


def one_step(change):
    """Of a method of the hub that changes what is installed: it and what it does to the records there are one transaction
    (``UpgradesMixin._in_one_step``). Called within another transaction, it is part of that one's step. ``lock_out``: everyone is
    locked out of Nova meanwhile, for one that was refused with ``LockOutNeeded`` (an ``Event``: set once they are)."""
    @functools.wraps(change)
    def run(self, actor, *args, lock_out: bool | threading.Event = False, **kw):
        if self.db.in_transaction():
            return change(self, actor, *args, **kw)
        return (self._locked_out if lock_out else self._in_one_step)(change, actor, args, kw, lock_out)
    return run


class UpgradesMixin:
    """Mixed into Hub: the definitions of an upgrade, in its transaction, and what it does to the records."""

    # ------------------------------------------------------------------ all that waits, in one step
    def what_waits(self) -> dict:
        """The versions there are to put into force in place of those that are: ``{"parts": [{"kind": "module" | "overlay" | "connector",
        "id", "what", "version", "have", "digest", "reviewed_by"}], "left": [why something that is there too is no part of it],
        "first": [the modules these build on that are not installed: they are installed by themselves before], "seen": what stands for
        these very versions}``. The modules come first, each after those it builds on, for the overlay may
        need them."""
        from .hub import HubError
        modules, left = {}, []
        for mid in self.modules_waiting():
            if mid not in self.installed_modules():
                left.append(f"the {mid} module is added and not installed: it is installed by itself")
            elif self.module_other_version(mid).get("older"):
                left.append(f"the version of the {mid} module that waits is older than the one in force: it is put in by itself")
            else:
                modules[mid] = self.module_looked_at(mid)
        order = TopologicalSorter({mid: sorted(set(m.requires) & modules.keys()) for mid, m in modules.items()}).static_order()
        parts = [{"kind": "module", "id": mid, "what": f"the {mid} {m.kind}", "version": str(m.version), "have": self.module_version(mid),
                  "digest": m.digest, "reviewed_by": self.module_code_reviewers(mid, m), "rule": self.review_rule("module", mid, m)}
                 for mid, m in ((x, modules[x]) for x in order)]
        also = []   # what an upgrade installs with it (``Hub.brought_with``): reviewed and signed with it
        for x in parts:
            for _, c in self.brought_with(modules[x["id"]]):
                also.append(f"connector {c.id} {c.digest}")
                x["what"] += f", with the {c.id} connector it installs"
                x["reviewed_by"] = [r for r in x["reviewed_by"] if r in self.module_code_reviewers(c.id, c)]
                x["rule"] = strictest([x["rule"], self.review_rule("module", c.id, c)])
        force = self._pack_in_force() or {}
        try:
            p = self.overlay_to_review(in_force=True).pack
        except (HubError, ValueError, OSError) as exc:
            p = None
            if force:
                left.append(f"the overlay and its connectors: {exc}")
        if p is not None and not self._digest_ok(force.get("digest"), p):
            parts.append({"kind": "overlay", "id": p.id, "what": "the overlay", "version": str(p.version), "have": force.get("version"),
                          "digest": p.digest, "reviewed_by": self.pack_reviewers(p),
                          "rule": self.review_rule("organization", p.organization.get("id", p.id), p)})
        named = {c.id for c in p.connectors} if p is not None else ()   # (one it no longer names goes with it)
        for c in (x for x in self.connector_status() if x["id"] in named):
            if c["changed"] and c.get("needs"):
                left.append(self.connectors_wait({c["id"]: c["needs"]}))
            elif c["changed"] and c.get("digest"):
                parts.append({"kind": "connector", "id": c["id"], "what": f"the {c['id']} connector", "version": str(c["version"]),
                              "have": c.get("in_force_version"), "digest": c["digest"], "reviewed_by": c["reviewed_by"], "rule": c["rule"]})
        seen = hashlib.sha256("\n".join([*(f"{x['kind']} {x['id']} {x['digest']}" for x in parts), *also]).encode()).hexdigest()
        here = self.installed_modules()
        first = sorted({r for m in modules.values() for r in m.requires if r not in here})
        asked = {mid: (m, d) for mid, m in modules.items() if (d := self.settings_digest(m))}
        settings_seen = self.values_digest({mid: d for mid, (_, d) in asked.items()}) if asked else ""
        return {"parts": parts, "left": left, "first": first, "seen": seen, "settings": {mid: m for mid, (m, _) in asked.items()},
                "settings_seen": settings_seen}

    @staticmethod
    def said_first(first: list[str]) -> str:
        """``what_waits``' ``first``, in words, or "" when there is none."""
        if not first:
            return ""
        return (f"what waits builds on {', '.join(first)}, which {'is' if len(first) == 1 else 'are'} not installed: one policy owner "
                f"reviews {'it' if len(first) == 1 else 'them'} and another installs {'it' if len(first) == 1 else 'them'} first")

    def not_reviewed(self, actor: dict, parts: list[dict], alone: str = "") -> list[str]:
        """Which of these ``actor`` may not put into force yet, in words: nobody else has reviewed them (``_review_alone``)."""
        return [f"{x['what']}, version {x['version']}" for x in parts if self._review_alone(actor, x["reviewed_by"], alone, x["rule"]) is None]

    @one_step
    def upgrade_all_that_waits(self, actor: dict, alone: str = "", seen: str = "", settings_seen: str | None = None) -> dict:
        """Everything that waits is put into force: the modules, the overlay and its connectors, together or not at all. Each is
        reviewed as when it is upgraded by itself, and is signed into the track by the person who starts this. ``seen``: what the page
        showed (``what_waits``). Returns ``{"modules": [what each one's upgrade says], "overlay", "connectors", "waiting"}``, the last
        three as ``Hub.upgrade_overlay`` has them."""
        from .hub import Denied, Invalid
        if actor.get("kind") != "person":
            raise Denied("what waits is put into force by a person")
        self.require(actor, "policy_owner", "organization:main", "upgrade everything that waits")
        waits = self.what_waits()
        if not waits["parts"]:
            raise Invalid("; ".join(["there is nothing to upgrade", *waits["left"]]))
        if seen and seen != waits["seen"]:
            raise Invalid("what waits has changed since you opened the page: read it again before you sign")
        if settings_seen is not None and waits["settings_seen"] and settings_seen != waits["settings_seen"]:
            raise Invalid(self.SETTINGS_CHANGED)
        if waits["first"]:
            raise Invalid(self.said_first(waits["first"]))
        if missing := self.not_reviewed(actor, waits["parts"], alone):
            two = any(x["rule"][0] for x in waits["parts"])
            raise Denied(f"all of it is upgraded together, and {another(two)} has not reviewed {'; '.join(missing)}")
        modules = [self.upgrade_module(actor, x["id"], alone) for x in waits["parts"] if x["kind"] == "module"
                   and (self.module_other_version(x["id"]) or {}).get("waits")]   # (one may have taken another with it)
        rest = self.upgrade_overlay(actor, alone) if any(x["kind"] != "module" for x in waits["parts"]) else \
            {"overlay": None, "connectors": [], "waiting": {}}
        return {"modules": modules, **rest}

    # ------------------------------------------------------------------ whole, or not at all

    # What an upgrade may take in its one transaction, which MongoDB ends after 60 seconds and which what is written elsewhere waits for.
    # Measured on a busy server, two modules and the overlay together: 14 s with 83 records and runs written, 35 s with 943. So it takes
    # 12 s whatever is there, and 25 ms for each. ``ONE_STEP``: as many as that makes 20 s with, a third of what there is. A slower
    # machine takes longer for as many: past ``ONE_STEP_SECONDS`` by its own clock nothing more is written either.
    ONE_STEP, ONE_STEP_SECONDS = 300, 45

    FAILED = "upgrade_failed"   # setting: the last upgrade made with everyone locked out that failed, {"what", "error", "at", "by"}

    def _in_one_step(self, change, actor: dict, args: tuple, kw: dict, _=False):
        """``change`` with what it does to the records (``run_pack_upgrades``, ``walk_unwalked``), whole or not at all. More records
        than ``ONE_STEP``, or more time than ``ONE_STEP_SECONDS``: nothing is done, and ``LockOutNeeded`` says so."""
        from .hub import LockOutNeeded
        self.sync_modules()   # what another process put into force comes first: a change goes on with what it began with
        tally = None
        try:
            # (the records Nova keeps of the definitions are as many as the definitions it writes, which are not counted either; nor is a module's own)
            kept = [*map(type_of, self._kinds_kept()), *self.module_record_types()]
            with self._definitions_change(), self.db.at_most(self.ONE_STEP, self.ONE_STEP_SECONDS, but=kept) as tally:
                return self._changed_whole(change, actor, args, kw)
        except Exception as exc:
            if tally is None or not (tally.over or tally.late and is_transient(exc)):   # (or MongoDB ended it, on a machine slower still)
                raise
        types = sorted(tally.types - {GROUP_TYPE})   # (a record for each new group is Nova's own)
        named = [rt.plural if (rt := self.record_type(t)) else t for t in types]
        late = tally.done <= tally.most
        about = max(self.db.records.count({"type": {"$in": types}}), round(tally.done)) if types or not late else 0   # (0: not known yet)
        raise LockOutNeeded(about, named, late=late)

    def _changed_whole(self, change, actor: dict, args: tuple, kw: dict):
        out = change(self, actor, *args, **kw)
        self._in_step = True
        self._goes_through(self.run_pack_upgrades, actor)
        self._goes_through(lambda _: self.keep_shipped(), actor)   # the records an overlay's and a connector's files ship
        self._say_left_out(out)
        self._goes_through(self.walk_unwalked, actor)
        if self.db.get_setting(self.FAILED) is not None:
            self.db.del_setting(self.FAILED)
        return out

    def _locked_out(self, change, actor: dict, args: tuple, kw: dict, begun: bool | threading.Event):
        """The same with everyone locked out, however many records it changes: made by a hub of its own on copies of the
        collections, which take their place at the end (``nova/lockout.py``). One that fails leaves all as it was, and says why
        on the track and on the modules page (``FAILED``)."""
        self.sync_modules()
        try:
            with LockOut(self.db, self.engine.now().strftime("%H:%M"), begun if isinstance(begun, threading.Event) else None) as side:
                beside = type(self)(self.state_dir, database=side,
                                    authorizer=None if isinstance(self.authz, LocalAuthorizer) else self.authz)
                beside.alone_via = self.alone_via
                with beside._definitions_change():
                    out = beside._changed_whole(change, actor, args, kw)
        except Shut:
            raise
        except Exception as exc:
            of = args[:1] if change.__code__.co_varnames[2:3] != ("alone",) else ()   # (the overlay has no name to say)
            said = {"what": " ".join([change.__name__.replace("_", " "), *map(str, of)]), "error": str(exc)[:500]}
            with self.db:
                self.track.append({"id": "hub", "kind": "automation", "name": "Nova"}, "organization.upgrade_failed",
                                  f"organization:{(self.pack.organization or {}).get('id', self.pack.id)}",
                                  data={**said, "by": actor["id"], "locked_out": True})
                self.db.set_setting(self.FAILED, {**said, "at": utcnow(), "by": actor["id"]})
            raise
        self.sync_modules()
        return out

    def start_locked_out(self, name: str, actor: dict, *args) -> threading.Thread:
        """The change ``name`` (``upgrade_module``...) with everyone locked out, in a thread of its own, for a page that cannot wait
        for its end: gives back once nobody comes in any more; raises what kept it from beginning."""
        begun, failed = threading.Event(), []

        def run():
            try:
                getattr(self, name)(actor, *args, lock_out=begun)
            except Exception as exc:  # noqa: BLE001 - said on the track and on the modules page (``_locked_out``)
                failed.append(exc)
            finally:
                begun.set()
        t = threading.Thread(target=contextvars.copy_context().run, args=(run,), name="upgrade", daemon=True)
        t.start()
        begun.wait()
        if failed:
            raise failed[0]
        return t

    @staticmethod
    def _goes_through(does, actor: dict) -> None:
        """What an upgrade does to the records, refused in words when it fails: nothing is upgraded then."""
        from .hub import HubError, Invalid
        try:
            does(actor)
        except (Transient, TooMuch):
            raise
        except Exception as exc:  # noqa: BLE001 - whatever a module's or an overlay's code raises
            why = str(exc) if isinstance(exc, HubError) else f"{type(exc).__name__}: {exc}"
            raise Invalid(f"what it does to the records there does not go through, so nothing was changed: {why}",
                          getattr(exc, "problems", None) or [why]) from exc

    def _text_last_shipped(self, kind: str, did: str, mid: str | None) -> str | None:
        """The text a module or a connector (``mid`` None: any) last put into force here, or None. A version the organization made before it handed the
        definition over (``nova/handover.py``) is the organization's."""
        table, col = self.KINDS[kind]
        of = {"$nin": ["", None]} if mid is None else mid
        for row in self.db[table].find({col: did, "module": of, "approved_by": {"$ne": None}}, sort=[("version", DESC)]):
            if (row.get("was") or {}).get("module") != "":
                return row["source"]
        return None

    def _own_here(self, kind: str, did: str, active: dict, shipped: str | None, mid: str) -> bool:
        """Whether the version in force is the organization's own choice: it says something else than what was shipped last, or
        a later text of the part was declined (or waits to be compared with it)."""
        table, col = self.KINDS[kind]
        if shipped is not None and not remarks.same_meaning(self._own_text(active["source"], mid), self._own_text(shipped, mid)):
            return True
        later = self.db[table].find_one({col: did, "module": mid, "version": {"$gt": active["version"]}}, sort=[("version", DESC)]) if mid else None
        return later is not None and (later["status"] == "withdrawn" and not later.get("replaced_by")
                                      or later["status"] == "proposed" and COMPARE in (later.get("note") or ""))

    def _upgrade_says(self, kind: str, did: str, src: str, mid: str, shipped: str | None, *, extends: bool = False,
                      comes_back: bool = False) -> str:
        """What an upgrade does with a definition the new version ships as ``src``: ``new`` and ``changed`` come into force with
        it, and so does ``remarked`` (only its remarks or its layout differ); ``kept`` is the organization's own and stays, the
        new text is proposed (``pending``: it is already); ``same``, also for the organization's own when the part's text is to the letter
        the one it put into force last, which they changed. ``shipped``: the text the part put into force last.
        ``extends``: ``mid`` only adds to a definition of the organization's, whose own text ``src`` has as it is now. One that is
        retired stays so, unless it ``comes_back``: a module's, which an earlier version of it retired or which has changed since."""
        table, col = self.KINDS[kind]
        active = self._active_row(kind, did)
        as_it_was = (src, remarks.with_end(src))
        waits = self.db[table].exists({col: did, "status": "proposed", "source": {"$in": list(as_it_was)}})
        if active is None:
            if self._owner_of(kind, did) is None:
                return "new"
            if not comes_back or self._stays_retired(kind, did, src, mid):
                return "stays_retired"
            return "changed" if not self._retired_by_people(kind, did) else "pending" if waits else "kept"
        if active["source"] in as_it_was:
            return "same"
        if remarks.same_meaning(active["source"], src):
            return "remarked"
        if not extends and self._own_here(kind, did, active, shipped, mid):
            return "pending" if waits else "same" if shipped in as_it_was else "kept"
        return "changed"

    def _retired_by_people(self, kind: str, did: str) -> bool:
        """Two policy owners retired it here; an upgrade or a removal of its module did not."""
        ev = self.track.trusted({"action": f"{kind}.retired", "subject": {"$in": self._subjects_of(kind, did)}}, sort=[("seq", DESC)], limit=1)
        return bool(ev and (ev[0].get("data") or {}).get("proposed_by"))

    def upgrade_impact(self, p, labels) -> dict[str, list[str]]:
        """What each of these definitions (``"kind id"``) of the version ``p`` changes from the one in force, in words, for whoever
        reviews the version: the review is their approval (``impact``, ``agent_impact`` say it of a single proposal)."""
        out = {}
        for kind, did, src in self._module_definitions(p):
            if f"{kind} {did}" not in labels:
                continue
            try:
                if kind == "workflow":
                    out[f"{kind} {did}"] = self.agent_impact_of(self._workflow_in_force(did), self._parsed_workflow(src), module=True)
                elif kind == "action":
                    out[f"{kind} {did}"] = self.action_impact_of(self.action(did)[0] if self._active_row(kind, did) else None, actions.parse(src))
                elif kind != "block":
                    old, new = self._def_get(kind, did), self._def_parse(kind, src)
                    out[f"{kind} {did}"] = self.impact_of(kind, did, old, new, workflow_says.coming_rows(p.workflow_sources))
                    if kind == "type":
                        out[f"{kind} {did}"] += self.state_from_field_words(old, new, p.workflow_sources)
            except wfmod.DefinitionError as exc:   # it needs something else of the version: said when it is put into force
                out[f"{kind} {did}"] = [f"It cannot be read by itself: {exc}"]
        # who may sign what, with all of the version in force together: what no definition of it says by itself
        texts = [(kind, did, src) for kind, did, src in self._module_definitions(p)
                 if f"{kind} {did}" in out and kind in ("type", "workflow")]
        if texts:
            said = {line for lines in out.values() for line in lines}
            out[f"{texts[0][0]} {texts[0][1]}"] += [x for x in workflow_says.signing_changes(self, texts, shipped=True) if x not in said]
        return out

    def state_from_field_words(self, old, new, workflows: dict) -> list[str]:
        """Where a choice field of the type ``old`` becomes, in ``new``, the states of the workflow it names, who set it was whoever
        may edit a record and is whoever may move one: said when the organization's lists (a permission specification's) differ there.
        ``workflows``: ``{id: source}`` of the version."""
        if old is None:
            return []
        wid = (workflow_says.applied(self, new, workflow_says.coming_rows(workflows), old).workflow or {}).get("id")
        if wid not in workflows:
            return []
        states = {s.get("id") for s in remarks.loads(workflows[wid]).get("state") or []}
        became = [f for f in old.fields if f.get("choices") and new.field(f["name"]) is None and set(f["choices"]) <= states]
        if not became:
            return []
        gains, loses = set(), set()
        for spec in [permission_lines.STANDARD, *(f"{permission_lines.TYPE}/{r['id']}" for r in
                                                   self.records.search(permission_lines.TYPE, limit=None))]:
            line = permission_lines.by_type_of(permission_lines.in_force(self, spec))(new)
            edit, move = permission_lines.on(line, "edit"), permission_lines.on(line, "move")
            gains |= move - edit
            loses |= edit - move
        if not gains and not loses:
            return []
        named = lambda groups: self.role_name(sorted(groups)) if groups else "nobody"  # noqa: E731
        return [f"{became[0]['label']} is now where a record stands: who may set it was said by Edit, and is by Move. "
                f"Gains it: {named(gains)}. Loses it: {named(loses)}."]

    def _new_version_in(self, actor: dict, p, root: int, says: dict[tuple[str, str], str], *, mid: str, name: str,
                        new_note: str, replaces: dict | None = None) -> dict:
        """The definitions of the version ``p`` of a part, in the transaction of its upgrade, each as ``says`` has it (``_upgrade_says``).
        ``name``: the part and its version, which the versions' notes begin with (``roll_back_module`` finds them by it).
        ``replaces``: ``{(kind, id): module}``, what an overlay puts its own over for the first time. Gives back ``{"added", "changed",
        "remarked"}``, labels, and ``"proposed"``, ``{kind, id, version}`` each."""
        defs = list(self._module_definitions(p))

        def of(*what: str) -> list[tuple]:
            return [d for d in defs if says.get(d[:2]) in what]
        for kind, did, src in of("remarked"):
            self._remarked(actor, kind, did, src, f"Remarks and layout only, with {name[:1].lower()}{name[1:]}", self._active_row(kind, did), root)
        new = of("new")
        held = self._held_in(p, name)
        changed, waits, unread = self._fit_beside(name, new, [*of("changed"), *(d[1:] for d in held)],
                                                  own=bool(held or of("kept", "pending", "stays_retired", "overridden")), mid=mid)
        if stuck := [(mod, did, waits[kind, did]) for mod, kind, did, _ in held if (kind, did) in waits]:
            from .hub import Invalid
            raise Invalid(f"{name[:1].lower()}{name[1:]} is not put into force: it needs record types as other modules now have them, "
                          f"and those still cannot be read here",
                          [f"{did} of the {mod} module: {why}" for mod, did, why in stuck])
        its_own = {(kind, did): mod for mod, kind, did, _ in held}
        # the note the module's other definitions went in under, which says they are one version (``Catalog._as_before``)
        noted = {(kind, did): self._waiting_note(kind, did) for _, kind, did, _ in held}
        for kind, did, _ in changed:
            if kind == "type":
                self.give_workflows(did)   # what is there keeps the workflow it follows, whatever this version names
        for kind, did, src in new:
            self._put_version(actor, kind, did, src, new_note, mid, root, f"{kind}.installed")
        for kind, did, src in changed:
            if (kind, did) in (replaces or {}):
                self._replace_by_overlay(actor, kind, did, src, replaces[kind, did], root)
                continue
            adds = (kind, did) in p.extensions
            self._put_version(actor, kind, did, src, noted.get((kind, did), name), its_own.get((kind, did), mid), root,
                              f"{kind}.extended" if adds else f"{kind}.upgraded")
        self._defs_reset()
        for kind, did, src in [*new, *changed]:
            if kind == "workflow":
                self._sync_starters(self.check_workflow(src, legacy=True))
        self._close_replaced(actor, changed, name)
        sets = self._screens_with_types([d for d in defs if d[:2] in waits])
        proposed = [{"kind": kind, "id": did, **self._propose(
            kind, actor, did, src, f"{name} ({COMPARE if (kind, did) not in waits else waits[kind, did]})",
            module=None if (kind, did) in p.extensions else mid or None, together=sets.get((kind, did)))}
            for kind, did, src in defs if (kind, did) in waits or says.get((kind, did)) == "kept"]
        for x in proposed:
            if (x["kind"], x["id"]) in unread and x["kind"] == "type":
                self.db[self.KINDS["type"][0]].set(f"{x['id']}@{x['version']}", {UNREAD_UNDER: True})
        return {"added": [f"{k} {d}" for k, d, _ in new], "changed": [f"{k} {d}" for k, d, _ in changed],
                "remarked": [f"{k} {d}" for k, d, _ in of("remarked")], "proposed": proposed}

    def held_beneath(self, p) -> list[tuple[str, str, str, str]]:
        """The type versions of other modules that wait only because types under them could not be read, and that the part ``p``
        brings types under: ``(module, "type", id, source)`` each. Such a version goes into force with ``p``'s upgrade, in one step,
        or ``p`` does not: a type under it is written for it, not for the one in force."""
        table, col = self.KINDS["type"]
        waiting = {}
        for row in self.db[table].find({UNREAD_UNDER: True, "status": "proposed"}, sort=[("version", ASC)]):
            if row.get("module") and row["module"] != p.id:
                waiting[row[col]] = row
        if not waiting:
            return []
        said = {tid: remarks.loads(src).get("extends") for tid, src in p.type_sources.items()}
        above = set()
        for tid in said:
            at = said[tid]
            while at and at not in above:
                above.add(at)
                rt = self.record_type(at)
                at = said.get(at) or (rt.extends if rt else None)
        return [(row["module"], "type", did, row["source"]) for did, row in waiting.items() if did in above]

    def held_along(self, p) -> list[tuple[str, str, list[str]]]:
        """``held_beneath``, as whoever approves ``p``'s upgrade reads it: ``(module, "kind id", what it changes)`` each."""
        out = []
        for mod, kind, did, src in self.held_beneath(p):
            old, new = self._def_get(kind, did), self._def_parse(kind, src)
            coming = workflow_says.waiting_rows(self, mod)
            wid = (workflow_says.applied(self, new, coming, old).workflow or {}).get("id")
            flows = {wid: row["source"]} if wid and (row := self._active_row("workflow", wid)) else {}
            flows.update({r["workflow_id"]: r["source"] for r in coming})
            out.append((mod, f"{kind} {did}", self.impact_of(kind, did, old, new, coming) + self.state_from_field_words(old, new, flows)))
        return out

    def _waiting_note(self, kind: str, did: str) -> str:
        """What the version that waits was proposed as, without why it waited: the part and its version."""
        table, col = self.KINDS[kind]
        row = self.db[table].find_one({col: did, "status": "proposed", UNREAD_UNDER: True}, sort=[("version", DESC)])
        return (row.get("note") or "").split(" (")[0]

    def _held_in(self, p, name: str) -> list[tuple[str, str, str, str]]:
        """``held_beneath``, refused in words where the organization has since made the type its own."""
        from .hub import Invalid
        held = self.held_beneath(p)
        for mod, kind, did, _ in held:
            if self._own_here(kind, did, self._active_row(kind, did), self._text_last_shipped(kind, did, mod), mod):
                raise Invalid(f"{name[:1].lower()}{name[1:]} is not put into force: it needs {did} as the {mod} module now has it, "
                              f"and the organization has since changed that type itself")
        return held

    def _fit_beside(self, name: str, new: list, changed: list, own: bool, mid: str) -> tuple[list, dict, set]:
        """Of an upgrade's ``changed`` definitions, those that fit what is in force once they and the ``new`` ones are, of the
        others why not, in words (``{(kind, id): why}``), and those of them that wait only for types under them that cannot be read. Refused, with every problem, when a new one does not fit, or when nothing of
        the organization's ``own`` stands in the way: then the version's definitions do not fit one another."""
        from .hub import Invalid
        held = {(k, d): self._workflows_broken_by(k, d) for k, d, _ in changed}   # wrong already: not the upgrade's to answer for
        flows = {d: self._workflow_in_force(d) for k, d, _ in changed if k == "workflow"}
        waits: dict[tuple[str, str], str] = {}
        unread: set[tuple[str, str]] = set()
        while True:
            wrong, breaks = {}, {}
            coming = {d[:2] for d in [*new, *changed]}
            with self._as_if_in_force([*new, *changed], shipped=mid):
                for kind, did, src in [*new, *changed]:
                    try:
                        read = self.check_definition(kind, src, legacy=True)
                        if kind == "workflow":
                            self._check_hand_over(read, flows.get(did))
                    except wfmod.DefinitionError as exc:
                        if theirs := self._shown_by_others(did, coming) if kind == "screen" else \
                                self._unread_under(src, coming, exc.problems) if kind == "type" else []:
                            breaks[kind, did] = theirs
                            if kind == "type":
                                unread.add((kind, did))
                        elif self._only_as_given(exc.problems):
                            breaks[kind, did] = exc.problems
                        else:
                            wrong[kind, did] = exc.problems
                    except Invalid as exc:
                        wrong[kind, did] = [str(exc), *exc.problems]
                for kind, did, _ in changed:
                    if (kind, did) not in wrong and (broken := [
                            p for p in self._workflows_broken_by(kind, did, {d for k, d in coming if k == "workflow"}) if p not in held[kind, did]]):
                        breaks.setdefault((kind, did), broken)
            if not wrong and not breaks:
                return changed, waits, unread & set(waits)
            own = own or bool(breaks)
            misfits = {k: v for k, v in {**wrong, **breaks}.items() if any(k == d[:2] for d in changed)}
            if not own or not misfits:
                wrong.update(breaks)
                if len(wrong) == 1:
                    [((kind, did), problems)] = wrong.items()
                    raise Invalid(f"the {kind} {did} would have problems", problems)
                raise Invalid(f"{name[:1].lower()}{name[1:]} is not put into force: its definitions would have problems",
                              [specifications.reason(f"{kind} {did}: ", p) for (kind, did), ps in wrong.items() for p in ps])
            waits.update({k: f"it does not fit with what the organization has of its own: {v[0]}" for k, v in misfits.items()})
            changed = [d for d in changed if d[:2] not in misfits]

    def _shown_by_others(self, sid: str, coming: set) -> list[str]:
        """Why record types that are none of the version's (``coming``) could not show the screen ``sid`` as it changes it."""
        sc = self.screen(sid)
        return [p for rt, names in self.shown_as(sid) if ("type", rt.id) not in coming for n in names for p in misfits(rt, n, sc)] if sc is not None else []

    def _only_as_given(self, problems: list[str]) -> bool:
        """Whether all that is wrong is what a specification of the organization's spaces gives a type (``nova/specifications.py``)."""
        return bool(problems) and all(isinstance(p, specifications.Reason) for p in problems)

    def _unread_under(self, src: str, coming: set, problems: list[str]) -> list[str]:
        """Why record types that are none of the version's (``coming``) could not be read under the type as ``src`` has it, when that
        is all there is wrong with it."""
        try:
            theirs = self._descendant_problems(self._def_parse("type", src), {d for k, d in coming if k == "type"})
        except wfmod.DefinitionError:
            return []
        return theirs if set(theirs) == set(problems) else []

    def _close_replaced(self, actor: dict, changed: list, name: str) -> None:
        """A proposal that says what is in force now, or that an earlier version of the same part made, waits for nobody: it is closed.
        One proposed together with others is closed when all of them are."""
        begins = OVERLAY if name.startswith(OVERLAY) else name.rpartition(" ")[0] + " "
        gone = {}
        for kind, did, src in changed:
            table, col = self.KINDS[kind]
            now = self._active_row(kind, did)["version"]
            for row in self.db[table].find({col: did, "status": "proposed"}, sort=[("version", ASC)]):
                if (row.get("note") or "").startswith(begins) or remarks.same_meaning(row["source"], src):
                    gone[kind, row["_id"]] = (did, row, now)
        for (kind, key), (did, row, now) in gone.items():
            tid = row.get("together")
            if tid and any((k, r["_id"]) not in gone for k, r in self.rows_together(tid)):
                continue
            self.db[self.KINDS[kind][0]].set(key, {"status": "withdrawn", "replaced_by": now})
            self._settle_approval(self._waits(kind, row))
            self.track.append(actor, f"{kind}.withdrawn", f"{kind}:{did}", data={
                "version": row["version"], "reason": f"replaced by version {now}", **({"together": tid} if tid else {})})

    def _screens_with_types(self, defs: list) -> dict[tuple[str, str], str]:
        """Of what an upgrade proposes, the shared screens and the record types naming them that only fit together (a field
        the type gains, and its screen shows): ``{(kind, id): the id they are proposed together under}``, so they are approved
        as one. What fits what is in force is proposed alone, as any change is."""
        from .hub import Invalid
        changed = {(kind, did): src for kind, did, src in defs if kind in ("type", "screen")}

        def fits(key) -> bool:
            try:
                self._check_source(*key, changed[key])
            except Invalid:
                return False
            return True
        sets: list[set] = []
        for kind, did in changed:
            named = remarks.loads(changed[kind, did]).get("screens") if kind == "type" else None
            both = {("screen", sid) for sid in (named or {}).values()} & set(changed)
            if both:
                both.add((kind, did))
                for other in [s for s in sets if s & both]:
                    sets.remove(other)
                    both |= other
                sets.append(both)
        together = [(ids.new("set-"), s) for s in sets if not all(map(fits, sorted(s)))]
        return {key: tid for tid, s in together for key in s}
