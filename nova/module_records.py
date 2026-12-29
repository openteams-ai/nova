"""Modules as records: one record for each module the organization has installed, or that was added and waits to be, with the module's id.
Mixed into Hub.

What puts a module into force stays in one place, the signed track (``Hub.install_module`` and the rest), and is asked for on the module's own
page as ever. The record copies what that comes to: what the module is called and adds, which version is in force, which one waits, and how much it
brings. So a module can be read, listed and followed like any record, and it holds what a module had no place for: who looks after it (the record's
assignee) and its comments. One that was taken out, or dropped before it was ever installed, keeps its record, with what was said on it.

Nobody writes one, whoever they are, as with a definition's record (``nova/definition_records.py``). Whatever changes a module has the records put
right in its own transaction, and so does each start of Nova, which is when a newer version may have come with it; nothing is written when nothing
changed. No event says that Nova wrote one: the module's own events do, and the record's history shows those (``_history_module``).

They are found in Setup, and go by none of the rules for definitions (``nova/setup_space.py``): a module comes and goes in a way of its own.

What a record says is what the list of modules has always told everybody who may open it. What that never said is on the record's page for policy
owners alone: that somebody asked to remove the module, the reasons that were given, and what a version that waits would change.
"""
from __future__ import annotations

import logging

from . import remarks, schema
from .groups import HUB
from .setup_space import SCHEME
from .store import ASC, DESC

BASE = "InstalledModule"           # the core base type
MODULE_TYPE = "NovaModule"         # the type the records are of, under it
WAITS, INSTALLED, OUT = "waiting", "installed", "not-installed"
KEPT = ("status", "name", "about", "version", "waiting", "brings")
KEYS = ("MODU", "NMOD", "MODL", *(f"MOD{n}" for n in range(2, 10)))   # what they are keyed by, which is said nowhere (``key_shown``): the first that nobody has
# what a module brings, in the order it is said: a table of the module as read, and one of them in words
BRINGS = (("type_sources", "record type"), ("workflow_sources", "workflow"), ("gate_sources", "gate"), ("actions", "action"), ("block_sources", "block"),
          ("skills", "skill"), ("view_sources", "view"), ("screen_sources", "screen"))
log = logging.getLogger(__name__)


def lifecycle() -> dict:
    """Where a module stands. Nothing but what is done with the module moves its record (``by`` the workflow: no person's page offers a move)."""
    states = [WAITS, INSTALLED, OUT]
    words = {WAITS: "Send a version", INSTALLED: "Put in force", OUT: "Take out"}
    return {
        "field": "status", "states": states, "initial": WAITS, "terminal": [OUT],
        "labels": {WAITS: "Waiting for approval", INSTALLED: "Installed", OUT: "Not installed"},
        "abandoned": {s: s for s in states},
        "transition": [{"from": [s for s in states if s != to], "to": to, "label": words[to], "by": "workflow"} for to in states]}


def type_source(key: str) -> str:
    """The text of the type, in the one layout every definition is written in."""
    return remarks.dumps({
        "remark": ["The records Nova keeps of the organization's modules (``nova/module_records.py``). The type is Nova's own: nobody changes",
                   "it, and nobody makes, changes or deletes a record of it by hand."],
        "id": MODULE_TYPE, "label": "Module", "plural": "Modules", "extends": BASE, "scheme": SCHEME, "title": "{name}",
        "key": key, "summary": "A module the organization has installed, or that waits to be.", "order": 921,
        "lifecycle": lifecycle(),
    })


def is_module_type(rt) -> bool:
    """Whether a record type is that of the modules' records Nova keeps."""
    return rt is not None and rt.is_a(BASE)


def standing(installed: bool, waits: bool) -> str:
    """Where a module stands: waiting while a version of it does, though the one in force counts until then; installed; or not."""
    return WAITS if waits else INSTALLED if installed else OUT


def brings(m) -> str:
    """What a module brings, counted, in words: ``6 record types, 2 workflows``."""
    parts = [schema.counted(n, word) for table, word in BRINGS if (n := len(getattr(m, table, None) or ()))]
    if n := len(getattr(m, "extensions", None) or ()):
        parts.append(f"additions to {schema.counted(n, 'other definition')}")
    return ", ".join(parts)


def called(m, mid: str) -> dict:
    """What a module says of itself, as its record has it."""
    return {"name": str(m.organization.get("name") or mid), "about": str(m.organization.get("summary") or "").strip(), "brings": brings(m)}


class ModuleRecordsMixin:
    def module_record_type(self) -> schema.RecordType | None:
        """The type, or None: not made yet (an organization being installed), or the organization has a type of its own by that id."""
        rt = self.record_type(MODULE_TYPE) if getattr(self, "pack", None) else None
        return rt if is_module_type(rt) else None

    def module_ref(self, mid: str) -> str | None:
        """The record of a module, or None when there is none."""
        return f"{MODULE_TYPE}/{mid}" if self.module_record_type() is not None and self.records.read(MODULE_TYPE, mid) is not None else None

    def module_at(self, ref: str | None) -> str | None:
        """The id of the module whose record ``ref`` is, or None: another record."""
        tid, _, mid = (ref or "").partition("/")
        return mid if tid == MODULE_TYPE and mid and self.module_record_type() is not None else None

    # ------------------------------------------------------------------ the type
    def _module_type_ready(self, actor: dict) -> None:
        """The type in force: made once, and Nova's own text put right when it moved on. Their scheme is Setup's (``_setup_space_ready``)."""
        row, (table, col) = self._active_row("type", MODULE_TYPE), self.KINDS["type"]
        if row is None:
            if self.db[table].exists({col: MODULE_TYPE}):   # it had a type of its own by that id, and retired it
                return
            key = next((k for k in KEYS if not self._key_problems(schema.parse(type_source(k)))), KEYS[0])
            self._install_put(actor, "", None, "type", MODULE_TYPE, type_source(key), MODULE_TYPE)
            self._defs_reset()
        elif (rt := self.module_record_type()) is not None and row["source"] != (src := type_source(rt.key)):
            self._put_version(actor, "type", MODULE_TYPE, src, "Kept in step with Nova", "", None, "type.upgraded")
            self._defs_reset()

    def module_type_problems(self, rt: schema.RecordType) -> list[str]:
        """What is wrong with a type under the core's ``InstalledModule``: there is one, it is Nova's own, and it says what Nova says."""
        if not is_module_type(rt):
            return []
        if rt.id != MODULE_TYPE:
            return [f"extends: Nova keeps the records of modules itself: no other type is under {BASE}"]
        own, row = remarks.meaning(rt.source), self._active_row("type", rt.id)
        return [] if own in (remarks.meaning(type_source(rt.key)), remarks.meaning(row["source"]) if row else None) else [
            f"{rt.id}: it is Nova's own type for the records of modules, and nobody changes it"]

    # ------------------------------------------------------------------ keeping them in step
    def _module_says(self, mid: str, now: dict) -> dict:
        """What the record of a module should say. ``now``: what it says, which stands where the module's own files can't be read here."""
        here, waits = mid in self.installed_modules(), None
        try:
            other = self.module_other_version(mid)
            waits = str(other["version"]) if other and other["waits"] else None
        except (ValueError, OSError, SyntaxError) as exc:   # (its page says what is wrong with it)
            log.warning("what waits for the module %s does not read: %s", mid, exc)
        m = next((x for x in self.pack.modules if x.id == mid), None)
        if m is None:
            try:
                m = self.module_read(mid) if here or waits else None
            except (ValueError, OSError, SyntaxError):
                m = None
        said = {**{k: now.get(k) for k in ("name", "about", "brings")}, "name": now.get("name") or mid, **(called(m, mid) if m is not None else {})}
        return {k: v for k, v in {**said, "status": standing(here, bool(waits)), "version": str(self.module_version(mid) or "") if here else None,
                                  "waiting": waits}.items() if v not in (None, "")}

    def _keep_module_records(self, only: tuple | None = None, acted: bool = True) -> dict:
        """The records made, or put right, as the modules are now, in the transaction that is open: of all of them, or of ``only`` these.
        ``acted``: somebody did something with a module in that transaction, and is not told of it as its follower. Idempotent: returns what it
        did (``made``, ``changed``: refs)."""
        done: dict[str, list[str]] = {"made": [], "changed": []}
        rt = self.module_record_type()
        if rt is None:
            return done
        kept = {r["id"]: r["data"] for r in self.db.records.find({"type": MODULE_TYPE, **({"id": {"$in": list(only)}} if only else {})}, fields=["id", "data"])}
        for mid in only or sorted({*self.installed_modules(), *self.packages_waiting(), *kept}):
            now = kept.get(mid)
            want = self._module_says(mid, now or {})
            if now is None:
                if want["status"] == OUT:
                    continue
                by = self._who_brought(mid)
                rec = self.records.create(MODULE_TYPE, {"id": mid, **want}, **self._with_first(rt, want, by, None, None), **self._with_reporter(rt, want, by, None, None))
                self._write_version(rt, rec, HUB, None)
                done["made"].append(f"{MODULE_TYPE}/{mid}")
            elif want != {k: now[k] for k in KEPT if now.get(k) not in (None, "")}:
                rec = self.records.update(MODULE_TYPE, mid, {**{k: v for k, v in now.items() if k not in KEPT}, **want})
                self._write_version(rt, rec, HUB, None)
                ref = f"{MODULE_TYPE}/{mid}"
                if self.following.following_ids(ref, rec):
                    ev = self._module_last(mid) if acted else None   # (else a newer version came with Nova)
                    self.following.changed(self._member_or_nova(ev["actor"]) if ev else HUB, ref, rec, cause=ev["seq"] if ev else None)
                done["changed"].append(ref)
        return done

    def _module_last(self, mid: str) -> dict | None:
        """The newest thing done with a module."""
        return self.db.events.find_one({"subject": f"module:{mid}"}, sort=[("seq", DESC)])

    def _member_or_nova(self, mid: str) -> dict:
        row = self.db.members.get(mid)
        return self.member(mid) if row and row["kind"] == "person" else HUB

    def _who_brought(self, mid: str) -> dict:
        """Who installed or added the module last: theirs to look after until somebody else is chosen. Nova's, where it came with the organization."""
        ev = self.db.events.find_one({"subject": f"module:{mid}", "action": {"$in": ["module.installed", "module.added"]}}, sort=[("seq", DESC)])
        return self._member_or_nova(ev["actor"]) if ev else HUB

    def sync_module_records(self, actor: dict | None = None) -> dict:
        """The type, and one record for each module, as they are now. Idempotent: returns what it did (``made``, ``changed``: refs)."""
        if not self.pack:
            return {"made": [], "changed": []}
        if self._active_row("type", MODULE_TYPE) is None or self.module_type_behind():
            with self._definitions_change():
                self._module_type_ready(actor if actor and actor.get("kind") == "automation" else HUB)
        return self.db.atomic(self._keep_module_records, acted=self.db.in_transaction())

    def module_type_behind(self) -> bool:
        """Whether Nova's own text of the type has moved on from the one in force."""
        rt = self.module_record_type()
        return rt is not None and self._active_row("type", MODULE_TYPE)["source"] != type_source(rt.key)

    def module_record_problems(self) -> list[str]:
        """The records that say something else than the modules do: somebody wrote one around Nova (``verify``)."""
        if self.module_record_type() is None:
            return []
        kept = {r["id"]: r["data"] for r in self.db.records.find({"type": MODULE_TYPE}, fields=["id", "data"])}
        return [f"the record {MODULE_TYPE}/{mid} does not say what the module {mid} does: the next start of Nova puts it right"
                for mid in sorted({*self.installed_modules(), *self.packages_waiting(), *kept})
                if self._module_says(mid, kept.get(mid) or {}) != {k: v for k, v in (kept.get(mid) or {}).items() if k in KEPT and v not in (None, "")}]

    # ------------------------------------------------------------------ who changes one
    def module_record_refusal(self, rt, what: str = "made") -> str:
        """Why nobody makes, changes, converts or deletes a module's record."""
        return (f"the record of a module is not {what} by hand: Nova keeps it as the module is. A policy owner adds, installs, upgrades and "
                f"removes a module on its page")

    # ------------------------------------------------------------------ its history
    MODULE_ACTS = {"added": "Added as a file", "dropped": "Dropped", "code_approved": "Reviewed", "installed": "Installed", "upgraded": "Upgraded",
                   "rolled_back": "Upgrade taken back", "removal_proposed": "Asked to remove", "removal_withdrawn": "Stays installed", "removed": "Removed"}
    MODULE_ACTS_FOR_ALL = ("installed", "upgraded", "removed")   # what the list of modules told everybody: which version, since when, by whom

    def _history_module(self, b) -> list[dict]:
        """The module's own events, for the history of its record: who added, reviewed, installed, upgraded or removed which version, and why. Whoever
        is no policy owner reads which version came into force and when, without the reasons given."""
        mid, owner = self.module_at(b.ref), b.viewer.get("kind") == "person" and self.is_policy_owner(b.viewer)
        out = []
        for ev in self.db.events.find({"subject": f"module:{mid}", "action": {"$in": [
                f"module.{a}" for a in (self.MODULE_ACTS if owner else self.MODULE_ACTS_FOR_ALL)]}}, sort=[("seq", ASC)]):
            act, data = ev["action"].partition(".")[2], ev.get("data") or {}
            out.append(b.row(seq=ev["seq"], group=ev["seq"], at=ev["at"], actor=b.actor(ev["actor"]), version=None, sub=0,
                             kind="signature" if ev.get("signature") else "move", change=self.MODULE_ACTS[act],
                             after=f"version {data['version']}" if data.get("version") else "", note=str(data.get("reason") or "") if owner else ""))
        return out

    # ------------------------------------------------------------------ what it brings
    def module_brought(self, mid: str) -> dict[str, list[str]]:
        """The definitions here that came with a module, by kind: their ids, whatever became of them since."""
        out: dict[str, list[str]] = {}
        for kind in self._kinds_kept():
            table, col = self.KINDS[kind]
            if ids := sorted(self.db[table].distinct(col, {"module": mid, "version": 1})):
                out[kind] = ids
        return out
