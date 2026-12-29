"""An organization's overlay hands definitions of its own over to a module, and the organization keeps its work.

A domain that began as one organization's (its record types, workflows, skills, views and scripts in its overlay) may become a
module any organization can install. The overlay's next version says what it gives away (``hand_over`` in its pack.json,
``pack._hand_over``) and no longer ships it; the upgrade to that version (``Hub.upgrade_pack``), reviewed by another policy owner
like any, does the rest in its one transaction, or nothing at all:

* the module is installed, when it is not yet (its own code and definitions are reviewed as for any installation);
* a definition whose id the overlay said begins otherwise now is **renamed**, every version of it: the version numbers stay, so
  a run goes on with the version it started with. Its text says the new names wherever it said the old (the module's code has
  its actions under the new ones), and the text as it was approved stays beside it (``was``). Each version is checked against the track
  before, and sealed under its new name after (``<kind>.renamed``);
* what the organization works with says the new names: runs, the access lists, agents' skills (a version of the profile), a
  member's settings, the organization's own;
* what is handed over **belongs to the module** (``<kind>.handed_over``), and the module's text is in force. Where the organization
  had changed a definition itself, its text stays in force and the module's is proposed, as an upgrade of a module does; one it
  had retired stays retired;
* a definition of a module that the overlay had replaced goes back to that module's own text;
* a workflow the module had once and does another way now (``[module] replaces``) becomes the module's too, and is retired as an upgrade of
  the module retires it: its runs are stopped, and the module's ``UPGRADES`` carry on what was its own.

Records are not touched: a record type keeps its id, so records, keys, history and signatures are as they were. Only a view, which is a
record of its own id, is made again under its new one (``ViewRecordsMixin._rename_views``), and the old one put aside. History is not
rewritten either: the track, a record's earlier versions and who added a file go on saying the old names, and
``renamed_definition`` reads them (a link to a workflow under its old id finds it).

Refused, in words, before anything is written: a change to one of these definitions, to an agent's skills or to an access list that
waits for approval (it was written against the old names); an id the module already uses; a name in a workflow under way
that the module does not have; a replaced definition the organization changed on top; and a type whose records other people
could see under the module's text.

The core names no organization, module or id here: everything comes from the overlay's ``hand_over``."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field

from . import pack as packmod
from . import remarks

KIND_KEYS = {kind: key for key, (kind, _) in packmod.HAND_OVER.items()}   # "workflow" -> "workflows"


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _either(names: dict[str, str]) -> str:
    return "|".join(map(re.escape, sorted(names, key=len, reverse=True)))


def text_swap(names: dict[str, str]):
    """A function that says the new names in a definition's text, wherever an old one stands as a whole word."""
    if not names:
        return lambda text: text
    rx = re.compile(rf"(?<![\w.-])({_either(names)})(?![\w-])")
    return lambda text: rx.sub(lambda m: names[m.group(1)], text)


def value_swap(names: dict[str, str]):
    """A function that says the new names in stored data: a string or a key that **is** an old name, alone or as Nova writes
    one: ``workflow:<id>@v3``, ``exit:<id>/<exit>``, ``start:<id>``, ``<id>@3;<id>@1``. Words in which one only occurs (what a
    person or an agent wrote) are left as they are."""
    if not names:
        return lambda v: v
    one = rf"(?:[a-z_]+:)?(?:{_either(names)})(?:@v?\d+)?(?:/[\w.-]+)?"
    whole = re.compile(rf"{one}|(?:[\w.-]+@\d+;)*{one}(?:;[\w.-]+@\d+)*")
    word = text_swap(names)

    def swap(v):
        if isinstance(v, str):
            return word(v) if whole.fullmatch(v) else v
        if isinstance(v, dict):
            return {(swap(k) if isinstance(k, str) else k): swap(x) for k, x in v.items()}
        if isinstance(v, list):
            return [swap(x) for x in v]
        return v
    return swap


def who_sees(source: str) -> dict:
    """What a record type's text says about who sees its records, by the words a refusal uses."""
    d = remarks.loads(source)
    said = {"its scheme": d.get("scheme"), "members": d.get("members"), "access": d.get("access")}
    said.update({f"the scheme of its field {f.get('name')}": f["scheme"] for f in d.get("field") or [] if f.get("scheme")})
    return {k: v for k, v in said.items() if v}


@dataclass
class HandOver:
    """What one upgrade hands over, worked out before anything is written."""
    names: dict = field(default_factory=dict)       # old id -> new id, of definitions and of code
    renamed: dict = field(default_factory=dict)     # (kind, old id) -> new id, of the definitions that are here
    given: dict = field(default_factory=dict)       # (kind, id as it is after) -> the module it goes to
    back: dict = field(default_factory=dict)        # (kind, id) -> the module whose own text comes back
    schemes: dict = field(default_factory=dict)     # scheme id -> the module it goes to
    replaced: dict = field(default_factory=dict)    # workflow id as it is after -> the module, which does that work another way now
    named: set = field(default_factory=set)         # (kind, id) the overlay names, whoever has it now
    install: list = field(default_factory=list)     # (module as loaded, as it is offered, what its installation says of its review)
    texts: dict = field(default_factory=dict)       # (kind, id as it is after) -> what the overlay in force ships of it
    proposed: list = field(default_factory=list)    # what the organization had changed: the module's text, waiting
    retired: list = field(default_factory=list)     # what the organization had retired: the module's too, until a person proposes it
    counts: dict = field(default_factory=dict)      # what was rewritten: {"runs": n, "agents": n, "lists": n}
    root: int = 0                                   # the event all of it was caused by

    def said(self) -> dict:
        """For whoever upgraded: what went where, by module."""
        out: dict[str, dict] = {}
        for what, ids in (("took", self.given), ("back", self.back)):
            for (kind, did), mid in sorted(ids.items()):
                out.setdefault(mid, {"took": [], "back": []})[what].append(f"{kind} {did}")
        return {"modules": out, "renamed": len(self.renamed), "retired": list(self.retired), **self.counts}


class HandOverMixin:
    DEFINITION_RENAMES = "definition_renames"   # setting: {"kind:old id": the id it has now}
    _handing: HandOver | None = None            # while an upgrade puts the modules in that take over definitions

    # ------------------------------------------------------------------ reading an older name
    def renamed_definition(self, kind: str, did: str) -> str:
        """The id a definition has now: ``did`` itself unless an upgrade handed it over under another."""
        return (self.db.get_setting(self.DEFINITION_RENAMES) or {}).get(f"{kind}:{did}", did)

    def _subjects_of(self, kind: str, did: str) -> list[str]:
        """The subjects the track has a definition under: its id, then the ones it had before."""
        known = self.db.get_setting(self.DEFINITION_RENAMES) or {}
        return [f"{kind}:{did}", *(k for k, v in known.items() if v == did and k.startswith(kind + ":"))]

    # ------------------------------------------------------------------ before anything is written
    def _hand_over_ready(self, actor: dict, p: packmod.Pack, alone: str = "") -> HandOver | None:
        """What putting the overlay ``p`` into force hands over, or None when there is nothing left to. Reads only; refuses
        in words what could not be carried through."""
        from .hub import Invalid
        h, starts = HandOver(), []
        for entry in p.hand_over:
            to = entry["to"]
            here = to in self.installed_modules()
            m = next(x for x in (self.pack.modules if here else p.modules) if x.id == to)
            found = self._to_hand_over(entry, m, here)
            h.named |= {(kind, did) for kind, key in KIND_KEYS.items() for did in entry[key]}   # (of an entry with nothing left to do too)
            if not any(found.values()):
                continue   # done by an earlier upgrade, or never had here
            if here and (state := self.module_status(to))["state"] != "running":   # its text here may be one nobody reviewed
                raise Invalid(f"the overlay hands definitions to the {to} module, which is installed but not running here "
                              f"({state['why']}): fix that first")
            if not here:
                m, offered, extra = self._module_to_install(actor, m, p, alone)
                h.install.append((m, offered, extra))
            names = self._names_of(entry, m)
            h.names.update(names)
            starts += list(entry["names"])
            h.renamed.update({(k, old): names[old] for k, old in found["renamed"]})
            h.given.update({(k, names[old]): to for k, old in found["renamed"]})
            h.replaced.update({names[old]: m for k, old in found["renamed"] if k == "workflow" and names[old] in self._replaced_by(m)})
            h.given.update({x: to for x in found["given"]})
            h.back.update({x: to for x in found["back"]})
            h.schemes.update({s: to for s in found["schemes"]})
        if not (h.given or h.back or h.schemes):
            return None
        word = text_swap(h.names)
        olds = {(k, new): old for (k, old), new in h.renamed.items()}
        for kind, did in [*h.given, *h.back]:
            src = self._module_text_of(self.pack, kind, olds.get((kind, did), did))
            if src is not None:
                h.texts[kind, did] = word(src)
        problems = self._hand_over_refusals(h, starts, p)
        if problems:
            raise Invalid(f"the organization pack {p.version} hands definitions over to a module, and that cannot be done as "
                          f"things are here", problems)
        return h

    def _to_hand_over(self, entry: dict, m: packmod.Pack, here: bool) -> dict:
        """Of what an entry of ``hand_over`` names, the definitions and schemes the organization still has as its own."""
        found = {"renamed": [], "given": [], "back": [], "schemes": []}
        overrides = self.db.get_setting(self.OVERRIDES, {}) or {}
        names = self._names_of(entry, m)
        for kind, (table, col) in self.KINDS.items():
            if kind not in KIND_KEYS:
                continue
            ships = {*getattr(m, packmod.HAND_OVER[KIND_KEYS[kind]][1]), *(self._replaced_by(m) if kind == "workflow" else ())}
            for did in self.db[table].distinct(col, {col: {"$in": list(names)}}) if names else []:
                if names[did] in ships:
                    found["renamed"].append((kind, did))
            for did in entry[KIND_KEYS[kind]]:
                owner = self._owner_of(kind, did)
                if owner == m.id and here:
                    if f"{kind}:{did}" in overrides:
                        found["back"].append((kind, did))
                elif owner == "":
                    found["given"].append((kind, did))
        # a view is a record: under its own id it becomes the module's when that ships it (``keep_shipped``)
        found["renamed"] += [("view", old) for old, new in sorted(names.items()) if new in m.view_sources and self._own_view_still(old)]
        found["given"] += [("view", did) for did in entry["views"] if self._own_view_still(did)]
        for sid in entry["schemes"]:
            row = self.db.data_classes.get(sid)
            if row is not None and not row.get("module"):
                found["schemes"].append(sid)
        return found

    def _own_view_still(self, vid: str) -> bool:
        return bool(self.view_type()) and self.renamed_definition("view", vid) == vid and self._owner_of("view", vid) == ""

    @staticmethod
    def _replaced_by(m: packmod.Pack) -> list[str]:
        """The workflows the module does another way now (``[module] replaces``): an organization that never had the module may have them still."""
        return list(m.organization.get("replaces") or [])

    @classmethod
    def _names_of(cls, entry: dict, m: packmod.Pack) -> dict[str, str]:
        """Every id the module has, or had and replaced, that begins as ``names`` says ids begin now, by the id it had: its definitions', and its
        code's (a stand-in's ``research:<skill>`` by the skill)."""
        now = {i for attr in ("workflow_sources", "skills", "block_sources", "view_sources", "gate_sources", "screen_sources", *packmod.CODE_TABLES, *packmod.READ_TABLES)
               for i in getattr(m, attr)}
        now = {i.rpartition(":")[2] for i in now if isinstance(i, str)} | set(cls._replaced_by(m))
        out = {}
        for new in now:
            start = max((s for s in entry["names"].values() if new.startswith(s)), key=len, default=None)
            if start is not None:
                old = next(o for o, s in entry["names"].items() if s == start)
                out[old + new[len(start):]] = new
        return out

    def _module_to_install(self, actor: dict, m: packmod.Pack, p: packmod.Pack, alone: str) -> tuple:
        """The module, read again (one snapshot, ``_module_target``) and its reviewed code run, ready to go in with the overlay
        ``p``, with what is offered of it (its files) and what its installation says of its review."""
        from .hub import Invalid
        try:
            offered, read = self._module_target(m.id)
        except (FileNotFoundError, ValueError) as exc:
            raise Invalid(str(exc)) from None
        if offered.package and read.digest != m.digest:
            raise Invalid(f"the overlay hands definitions to the {m.id} module, and a package of it waits here: install the package "
                          f"first, or drop it")
        if read.digest != m.digest:
            raise Invalid(f"the {m.id} module changed on disk while it was being installed: review it again")
        self._module_ready(m)
        extra = self._require_code_review(actor, m, None, alone)
        return self._load_reviewed(read, p.left_out), offered, extra

    def _hand_over_refusals(self, h: HandOver, starts: list[str], p: packmod.Pack) -> list[str]:
        out = []
        have = {r["id"]: r for r in [*self.db.roles.find({}), *p.roles]}
        out += packmod.groups_missing(p, have, [m for m, *_ in h.install])
        word, named = text_swap(h.names), value_swap(h.names)
        # (one it names may be the module's already: a replacement of it that was proposed and never approved waits still)
        mine = {(k, d) for k, d in [*h.given, *h.back]} | set(h.renamed) | h.named
        left = re.compile(rf"(?<![\w.-])(?:{_either(dict.fromkeys(starts, ''))})[a-z0-9-]*[a-z0-9]") if starts else None
        used = {(r["workflow_id"], r["version"]) for r in self.db.runs.find({"status": "running"}, fields=["workflow_id", "version"])}
        for vid, src in self._view_texts() if left else ():
            if lost := sorted({x for x in left.findall(src) if x not in h.names}):
                out.append(f"the view {vid} names {', '.join(lost)}, which the module does not have")
        for (kind, old), new in sorted(h.renamed.items()):
            table, col = self.KINDS.get(kind, ("", ""))
            if self.records.read(self.view_type(), new) is not None if kind == "view" else self.db[table].exists({col: new}):
                out.append(f"there is a {kind} {new} here already, and {old} would become it")
        for kind, (table, col) in self.KINDS.items():
            for row in self.db[table].find({}, sort=[col, "version"]):
                did, src = row[col], row["source"]
                if row["status"] == "proposed" and ((kind, did) in mine or word(src) != src):
                    out.append(f"version {row['version']} of the {kind} {did} waits for approval: approve or decline it first")
                if kind == "workflow" and h.renamed.get((kind, did)) in h.replaced:
                    continue   # retired by this upgrade, its runs stopped: what it names is not needed any more
                if left and (row["status"] == "active" or kind == "workflow" and (did, row["version"]) in used):
                    lost = sorted({x for x in left.findall(src) if x not in h.names})
                    if lost:
                        out.append(f"version {row['version']} of the {kind} {did} names {', '.join(lost)}, which the module does not have")
            for did in {d for k, d in mine if k == kind}:
                if self.db.get_setting(f"retire_request:{kind}:{did}"):
                    out.append(f"retiring the {kind} {did} waits for approval: approve or withdraw that first")
        for r in self.leave_out_requests():
            if {(r["kind"], r["id"]), *map(tuple, r.get("with") or [])} & mine:
                out.append(f"not using the {r['kind']} {r['id']} here waits for approval: approve or withdraw that first")
        for row in self.db.agent_profile_versions.find({"status": "proposed"}):
            if named(row["profile"]) != row["profile"]:
                out.append(f"a change to {self.member_name_of(row['agent_id'])}'s profile waits for approval: approve or decline it first")
        for row in self.db.policy_changes.find({"status": "proposed"}):
            if named(row["payload"]) != row["payload"] or named(row["key"]) != row["key"]:
                out.append(f"a change under Settings ({row['kind']} {row['key']}) waits for approval: approve or decline it first")
        for (kind, did), mid in sorted(h.back.items()):
            if self._changed_since(h, kind, did, self._active_row(kind, did)):
                out.append(f"the overlay replaced the {mid} module's {kind} {did}, and the organization changed it since: put the "
                           f"overlay's text back in force first (propose the version it had), then make the change again on the "
                           f"module's")
        out += self._seen_otherwise(h)
        return out

    def _seen_otherwise(self, h: HandOver) -> list[str]:
        """A type whose records other people could see under the module's text than now: never put in force by a hand-over,
        whatever version of the module is here (a private space's documents would be open the moment it is)."""
        out, coming = [], {m.id: m for m, *_ in h.install}
        for (kind, did), mid in sorted({**h.given, **h.back}.items()):
            row = self._active_row(kind, did) if kind == "type" else None
            if row is None or self._changed_since(h, kind, did, row):   # (what the organization changed stays in force)
                continue
            text = self._module_text_of(coming[mid], kind, did) if mid in coming else self._module_text(mid, kind, did)
            if text is None:
                continue
            now, then = who_sees(self._own_text(row["source"], "")), who_sees(text)
            differ = sorted(k for k in {*now, *then} if now.get(k) != then.get(k) and not (k.startswith("the scheme of its field") and k not in now))
            if differ:
                out.append(f"the {mid} module's type {did} does not say the same as the one in force here about who sees its records "
                           f"({', '.join(differ)}): others could see them. The module has to say the same first, or a newer version of it")
        return out

    def _changed_since(self, h: HandOver, kind: str, did: str, row: dict | None) -> bool:
        """Whether the organization runs something other than what its overlay shipped (nothing to compare with counts as so).
        Both are read with the new names, so it says the same before the renames and after."""
        shipped = h.texts.get((kind, did))
        return bool(row) and (shipped is None or not remarks.same_meaning(
            self._own_text(text_swap(h.names)(row["source"]), ""), self._own_text(shipped, "")))

    # ------------------------------------------------------------------ within the upgrade's transaction
    def _hand_over_names(self, actor: dict, h: HandOver, p: packmod.Pack) -> None:
        """The first half, before anything of the new overlay goes in: the renames, and everything that says an old name."""
        root = h.root = self.track.append(actor, "organization.handed_over", f"organization:{p.organization.get('id', p.id)}", data={
            "pack": p.id, "version": p.version, "to": sorted({*h.given.values(), *h.back.values(), *h.schemes.values()}),
            "renamed": {f"{k}:{old}": new for (k, old), new in sorted(h.renamed.items())},
            "given": sorted(f"{k}:{d}" for k, d in h.given), "given_back": sorted(f"{k}:{d}" for k, d in h.back)})
        if h.names:
            self._rename_definitions(actor, h, root)
            self._rename_in_work(actor, h, root)
        for (kind, did), mid in sorted(h.given.items()):
            table, col = self.KINDS.get(kind, ("", ""))
            for row in self.db[table].find({col: did}) if table else ():   # (a view's module is noted with what it ships)
                if not row.get("module"):   # (a version another module's addition made stays that module's)
                    self.db[table].set(row["_id"], {"module": mid, "was": {**(row.get("was") or {}), "module": ""}})
            self.track.append(actor, f"{kind}.handed_over", f"{kind}:{did}", cause=root, data={"to": mid})
        for sid, mid in sorted(h.schemes.items()):
            self.db.data_classes.set(sid, {"module": mid})
        self._code_handed(h)
        self._defs_reset()

    def _rename_definitions(self, actor: dict, h: HandOver, root: int) -> None:
        """Each version of what is renamed, under its new id, and of every other definition whose text says an old name. The
        version in force is sealed last, so it is the one the track puts in force under the new id."""
        word = text_swap(h.names)
        for kind, (table, col) in self.KINDS.items():
            rows = [r for r in self.db[table].find({}, sort=[col, "version"])
                    if (kind, r[col]) in h.renamed or word(r["source"]) != r["source"]]
            for row in sorted(rows, key=lambda r: (r[col], r["status"] == "active", r["version"])):
                was, did = row[col], h.renamed.get((kind, row[col]), row[col])
                approved = row["status"] in ("active", "retired")
                if approved:
                    self._require_sealed(kind, row)   # never a new seal on a text that was changed outside change control
                src = word(row["source"])
                self.db[table].delete({"_id": row["_id"]})
                self.db[table].insert({**row, "_id": f"{did}@{row['version']}", col: did, "source": src,
                                       "was": {"id": was, "source": row["source"]}})
                if approved:
                    self.track.append(actor, f"{kind}.renamed", f"{kind}:{did}", cause=root, data={
                        "version": row["version"], "from": was, "in_force": row["status"] == "active",
                        "source_sha256": _sha(src), "from_sha256": _sha(row["source"])})
        known = {k: h.renamed.get((k.partition(":")[0], v), v) for k, v in (self.db.get_setting(self.DEFINITION_RENAMES) or {}).items()}
        known.update({f"{kind}:{old}": new for (kind, old), new in h.renamed.items()})
        self.db.set_setting(self.DEFINITION_RENAMES, known)
        self._defs_reset()
        self._rename_views(h, word, root)
        self._defs_reset()

    # settings that say names and are written by this upgrade itself, or hold what was signed
    NOT_SWAPPED = ("pack", "overlay", "pack_config", "organization", "track_verified", DEFINITION_RENAMES)

    def _rename_in_work(self, actor: dict, h: HandOver, root: int) -> None:
        """What the organization works with, where it says an old name: runs and their work (finished ones too: a record's last
        walk is found by its workflow), the records that say which workflow they follow, access lists, members and agents, settings."""
        swap, n = value_swap(h.names), {"runs": 0, "agents": 0, "lists": 0}
        for what in ("runs", "items"):
            ids = [r["_id"] for r in self.db[what].find({}, fields=["_id"])]
            for i in range(0, len(ids), 100):
                for row in self.db[what].find({"_id": {"$in": ids[i:i + 100]}}):
                    fixed = swap(row)
                    if fixed != row:
                        self.db[what].replace(fixed)
                        n["runs"] += what == "runs"
        flows = [old for kind, old in h.renamed if kind == "workflow"]
        for row in self.db.records.find({"workflow": {"$in": flows}}, fields=["type", "id", "workflow"]) if flows else []:
            self.records.pin(row["type"], row["id"], swap(row["workflow"]))
        old = [t for t in self.authz.read() if swap(t[0]) != t[0]]
        if old:
            self.authz.write([(swap(o), rel, sub) for o, rel, sub in old])
            self.authz.delete(old)
            n["lists"] = len({t[0] for t in old})
        for m in self.db.members.find({}):
            prefs, profile = swap(m.get("prefs") or {}), swap(m.get("profile") or {})
            if prefs != (m.get("prefs") or {}):
                self.db.members.set(m["_id"], {"prefs": prefs})
            if profile != (m.get("profile") or {}):
                self.db.agent_profile_versions.update({"agent_id": m["id"], "status": "active"}, {"$set": {"status": "retired"}}, many=True)
                self._record_profile(actor, m["id"], profile, "Its skills are the same under their new names")
                self.db.members.set(m["_id"], {"profile": profile})
                n["agents"] += 1
        for row in self.db.settings.find({}):
            if row["_id"] in self.NOT_SWAPPED:
                continue
            value = swap(row["value"])
            if value != row["value"]:
                self.db.set_setting(row["_id"], value)
        h.counts = n

    def _hand_over_modules(self, actor: dict, h: HandOver) -> None:
        """The second half, once the new overlay's groups and lists are in: what goes back to its module, then the modules
        that take the rest."""
        for (kind, did), mid in sorted(h.back.items()):
            row = self._active_row(kind, did)
            src = self._with_others_additions(kind, did, self._module_text(mid, kind, did), mid)
            if row is None or row["source"] != src:
                self._put_version(actor, kind, did, src, f"The {mid} module's own again: the overlay no longer replaces it", mid,
                                  h.root, f"{kind}.upgraded")
            held = dict(self.db.get_setting(self.OVERRIDES, {}) or {})
            held.pop(f"{kind}:{did}", None)
            self.db.set_setting(self.OVERRIDES, held)
        self._defs_reset()
        for kind, did in h.back:
            self._check_source(kind, did, self._active_row(kind, did)["source"])
        self._handing = h
        try:
            for m, offered, extra in h.install:
                self._put_module_in(actor, m, offered, extra)
            for did, m in sorted(h.replaced.items(), key=lambda x: x[0]):
                if self._active_row("workflow", did):
                    self._retire_replaced_workflow(actor, m, did, h.root)
        finally:
            self._handing = None

    def _put_handed(self, actor: dict, h: HandOver, mid: str, root: int, kind: str, did: str, src: str) -> None:
        """The module's text for a definition it was handed: in force, unless the organization had changed the definition
        itself. Then that stays in force, and the module's is proposed. One the organization had retired stays retired."""
        row = self._active_row(kind, did)
        if row is None:
            h.retired.append(f"{kind} {did}")
            return
        src = self._with_others_additions(kind, did, src, mid)
        if row["source"] == src:
            return
        if remarks.same_meaning(row["source"], src):
            self._remarked(actor, kind, did, src, f"Remarks and layout only, with the {mid} module", row, root)
        elif self._changed_since(h, kind, did, row):
            version = next(m.version for m, *_ in h.install if m.id == mid)
            h.proposed.append({"kind": kind, "id": did, **self._propose(
                kind, actor, did, src, f"The {mid} module {version} (the organization had changed this: compare before approving)",
                module=mid)})
        else:
            self._put_version(actor, kind, did, src, f"Installed with the {mid} module", mid, root, f"{kind}.installed")

    def _gave_away(self, h: HandOver) -> None:
        """The overlay as this process holds it no longer ships what it gave away: the upgrade is done."""
        olds = {(k, new): old for (k, old), new in h.renamed.items()}
        for kind, did in [*h.given, *h.back]:
            getattr(self.pack, packmod.HAND_OVER[KIND_KEYS[kind]][1]).pop(olds.get((kind, did), did), None)
        self._code_handed(h)
        self._defs_reset()

    def _code_handed(self, h: HandOver) -> None:
        """This process stops offering the overlay's code under the old names, and offers what the modules that are in have
        under the new: nothing runs twice (clock work, an upgrade already done) before Nova is restarted."""
        for what in (*packmod.CODE_TABLES, *packmod.READ_TABLES):
            table = getattr(self.pack, what)
            for name in [k for k in table if isinstance(k, str) and k.rpartition(":")[2] in h.names]:
                del table[name]
            for m, *_ in h.install:
                if m in self.pack.modules:
                    table.update(getattr(m, what))
