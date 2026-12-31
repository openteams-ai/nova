"""Definitions as records: one record for each definition the organization runs by (a workflow, a record type, a screen, a skill, a
block, an action, a gate), with the definition's id. Mixed into Hub.

What a definition says stays in one place, its versions (``Hub.KINDS``), proposed and approved as ever: only a version that a second
policy owner approved runs. The record copies none of that text. It shows what the definition is called and is for, where it stands
(:func:`standing`) and which version is in force, so it can be read, listed and followed like any record, and it holds what a definition
had no place for: who looks after it (the record's assignee) and its comments.

It can't say anything else than the versions do. Whatever writes them (a proposal, an approval, a retirement, an installation, an
upgrade, a hand-over to a module), the store asks ``_definitions_written`` before the transaction is committed, and the records are put
right in that transaction: both are written or neither is. Nobody writes one, whoever they are: a page, the API, a tool, an import, an
automation or an own action. No event says that Nova wrote one: the definition's own events do (who proposed it, who approved it), and
the record's history shows those (``_history_definition``). So no workflow of the organization starts by one either.

Each kind of ``Hub.KINDS`` has a type of its own under the core's ``Definition`` base (:func:`type_of`), so a new kind has its records
with no change here. The types are Nova's and nobody changes them. A view is not one of them: it is a record itself
(``nova/view_records.py``), of its space, not of how the organization works.

``sync_definition_records`` makes the types and the records an organization does not have yet, whenever the hub starts and after an
install or an upgrade, and writes nothing when nothing changed.
"""
from __future__ import annotations

from . import remarks, schema, setup_flow
from .groups import HUB
from .module_records import module_types
from .setup_space import SCHEME, SETUP_REF, SETUP_TYPE
from .store import ASC, DESC

BASE = "Definition"                # the core base type of them all
DRAFT, REVIEW, IN_FORCE, RETIRED = "draft", "review", "in-force", "retired"
WORDS = {"type": ("Record type", "Record types"), "settings": ("Settings page", "Settings pages"), "setup": ("Workflow of Setup", "Workflows of Setup")}   # a kind whose id is not what it is called
KEPT = ("status", "name", "about", "version", "proposed", "module")   # what the versions say
KEPT_IN = schema.OWNER_FIELD       # and where it is kept: in Setup (nova/setup_space.py)


def lifecycle(flow: setup_flow.Flow) -> dict:
    """Where a definition stands: in the states of Setup's workflow. Nothing but its versions moves it (``by`` the workflow: no person's page
    offers a move), and it stays there."""
    states, looks = [s["id"] for s in flow.states], flow.between
    return {
        "field": "status", "states": states, "initial": DRAFT, "terminal": [RETIRED],
        "labels": {s["id"]: s["label"] for s in flow.states},
        "abandoned": {st: st for st in states},
        "transition": [
            *({"from": [x for x in states if x != st], "to": st, "label": "Propose a version" if st == flow.first else f"To {flow.label(st)}", "by": "workflow"} for st in looks),
            {"from": [DRAFT, *looks, RETIRED], "to": IN_FORCE, "label": "Put in force", "by": "workflow"},
            {"from": looks if len(looks) > 1 else looks[0], "to": DRAFT, "label": "Take back", "by": "workflow"},
            {"from": [*looks, IN_FORCE], "to": RETIRED, "label": "Retire", "by": "workflow"},
        ]}


def type_of(kind: str) -> str:
    """The record type of a kind of definition: ``WorkflowDefinition``."""
    return f"{kind.capitalize()}{BASE}"


def type_source(kind: str, key: str, in_setup: bool = True, flow: setup_flow.Flow | None = None) -> str:
    """The text of the type a kind's records are of, in the one layout every definition is written in. ``in_setup``: they are kept in the
    space Setup, unless the organization has none; ``flow``: the workflow they go by there, or the one Nova comes with."""
    label, plural = WORDS.get(kind) or (kind.capitalize(), schema.plural_of(kind.capitalize()))
    about = schema.a_an(schema.mid_sentence(label))
    return remarks.dumps({
        "remark": ["The records Nova keeps of the organization's definitions (``nova/definition_records.py``). The type is Nova's own:",
                   "nobody changes it, and nobody makes, changes or deletes a record of it by hand."],
        "id": type_of(kind), "label": label, "plural": plural, "extends": BASE, "scheme": SCHEME, "title": "{name}",
        **({"owner": [SETUP_TYPE]} if in_setup else {}),
        "key": key,   # said nowhere a person reads: a definition is named by its name (``key_shown``)
        "summary": f"{about[:1].upper()}{about[1:]} the organization runs by.",
        "order": 920,
        "lifecycle": lifecycle(flow or setup_flow.parse(setup_flow.SHIPPED)),
    })


def keys(kind: str) -> list[str]:
    """What a kind's records may be keyed by: the first that no other type of the organization has."""
    k = kind.upper()
    return [*dict.fromkeys(f"DEF{k[:n]}" for n in range(1, 6)), *(f"DF{k[:2]}{n}" for n in range(1, 10))]


def is_definition_type(rt) -> bool:
    """Whether a record type is of the definitions' records Nova keeps."""
    return rt is not None and rt.is_a(BASE)


def standing(versions: list[dict], stage_of=lambda row: REVIEW) -> dict:
    """Where a definition stands, as its versions say (each ``version``, ``status``, ``stage`` and ``module``): in review while one waits for
    approval (``stage_of``: the state of Setup's workflow it waits in), though the one in force counts until then; in force; retired; or a draft, when somebody is still writing it, or what was
    proposed was withdrawn or declined, and nothing ever came into force. ``shown``: the version it is named from, which is one that is
    still being written only when there is no other."""
    rows = sorted(versions, key=lambda r: r["version"])
    last = {r["status"]: r for r in rows}
    active, waits = (last[s]["version"] if s in last else None for s in ("active", "proposed"))
    return {"status": stage_of(last["proposed"]) if waits else IN_FORCE if active else RETIRED if "retired" in last else DRAFT,
            "version": active, "proposed": waits, "module": rows[0].get("module") or "",
            "shown": active or ([r for r in rows if r["status"] != "draft"] or rows)[-1]["version"]}


def called(kind: str, did: str, source: str) -> dict:
    """What a definition's text calls itself, and says it is for."""
    said = remarks.meaning(source)
    said = said if isinstance(said, dict) else {}
    name = said.get("label") or schema.human(did) if kind == "type" else setup_flow.name_of(did) if kind == setup_flow.KIND else \
        said.get("title") or said.get("label") or did
    return {"name": str(name), "about": str(said.get("summary") or said.get("description") or "").strip()}


class DefinitionRecordsMixin:
    def _kinds_kept(self) -> list[str]:
        return list(self.KINDS)

    def definition_types(self) -> dict[str, str]:
        """The types the definitions' records are of, each with its kind. Not one that isn't made yet (an organization being installed),
        nor one whose id the organization uses for a type of its own: no records of that kind are kept then."""
        if not getattr(self, "pack", None):
            return {}

        def work():   # asked for with every search and every key a page shows: kept until a definition changes
            rts = self.record_types()
            return {t: k for k in self._kinds_kept() if is_definition_type(rts.get(t := type_of(k)))}
        return dict(self._worked_out(("definition types",), work))

    def definition_ref(self, kind: str, did: str) -> str | None:
        """The record of a definition, or None when there is none."""
        tid = type_of(kind)
        return f"{tid}/{did}" if tid in self.definition_types() and self.records.read(tid, did) is not None else None

    def definition_of(self, ref: str | None) -> tuple[str, str] | None:
        """``(kind, id)`` of the definition whose record ``ref`` is, or None: another record."""
        tid, _, did = (ref or "").partition("/")
        kind = self.definition_types().get(tid) if tid.endswith(BASE) else None
        return (kind, did) if kind and did else None

    # ------------------------------------------------------------------ the types
    def _definition_types_ready(self, actor: dict) -> None:
        """The space they are kept in (its scheme is theirs too) and the types, that of the modules' records with them, in force: made once,
        and Nova's own text put right when it moved on."""
        table, col = self.KINDS["type"]
        self._setup_space_ready(actor)
        self._setup_flow_ready(actor)
        have: dict[str, dict] = {}   # each type's version in force, else any (it had a type of its own by that id, and retired it)
        for r in self.db[table].find({col: {"$in": [*(type_of(k) for k in self._kinds_kept()), *module_types()]}}):
            if r[col] not in have or r["status"] == "active":
                have[r[col]] = r
        for kind in self._kinds_kept():
            tid, row = type_of(kind), have.get(type_of(kind))
            if row is not None and row["status"] == "active" and is_definition_type(self.record_type(tid)) and row["source"] != (
                    src := self._definition_type_source(kind, self.record_type(tid).key)):
                self._put_version(actor, "type", tid, src, "Kept in step with Nova", "", None, "type.upgraded")
        modules = {tid: src for tid in module_types() if (src := self._module_type_wanted(have.get(tid), tid))}
        for tid, src in modules.items():
            if tid in have:
                self._put_version(actor, "type", tid, src, "Kept in step with Nova", "", None, "type.upgraded")
        free = self._free_definition_keys([k for k in self._kinds_kept() if type_of(k) not in have])
        new = {type_of(kind): self._definition_type_source(kind, key) for kind, key in free.items()}
        new.update({tid: src for tid, src in modules.items() if tid not in have})
        for tid, src in new.items():   # all worked out, then put in together: after each one, every type would be read again
            self._install_put(actor, "", None, "type", tid, src, tid, new=True)
        if new:
            self._defs_reset()

    def _definition_type_source(self, kind: str, key: str) -> str:
        return type_source(kind, key, self.setup_type() is not None, self.setup_flow())

    def _free_definition_keys(self, kinds: list[str]) -> dict[str, str]:
        """A key for the type of each kind: the first of the kind's own that no type, record or organization code here has, nor another of
        these. A type may not take another's."""
        out: dict[str, str] = {}
        for kind in kinds:
            out[kind] = next(k for k in keys(kind) if k not in out.values())
        rts = self.record_types().values()
        if not out or not (set(out.values()) & {self.organization_code(), *(rt.key for rt in rts)} or any(rt.code_field for rt in rts)
                           or self.db.records.exists({"key": {"$type": "string", "$regex": f"^({'|'.join(out.values())})-[0-9]+$"}})):
            return out   # none is anybody's, as in most organizations: asked once for all of them
        out = {}
        for kind in kinds:
            free = [k for k in keys(kind) if k not in out.values()]
            out[kind] = next((k for k in free if not self._key_problems(schema.parse(type_source(kind, k)))), free[0])
        return out

    def definition_type_problems(self, rt: schema.RecordType) -> list[str]:
        """What is wrong with a type under the core's ``Definition``: they are Nova's own, one for each kind, and say what Nova says."""
        if not is_definition_type(rt):
            return []
        kind = next((k for k in self._kinds_kept() if type_of(k) == rt.id), None)
        if kind is None:
            return [f"extends: Nova keeps the records of definitions itself: no other type is under {BASE}"]
        if self.definition_type_ours(rt):
            return []
        return [f"{rt.id}: it is Nova's own type for the records of definitions, and nobody changes it"]

    def definition_type_ours(self, rt: schema.RecordType) -> bool:
        """Whether the text of a type of the definitions' records is Nova's own, or as it is in force."""
        kind = next((k for k in self._kinds_kept() if type_of(k) == rt.id), None)
        if kind is None:
            return False
        own, row = remarks.meaning(rt.source), self._active_row("type", rt.id)
        return own in (remarks.meaning(self._definition_type_source(kind, rt.key)), remarks.meaning(row["source"]) if row else None)

    # ------------------------------------------------------------------ keeping them in step
    def _definitions_written(self, written: set[str]) -> None:
        """Called by the store before a transaction is committed, with the collections it wrote: the records of each kind of
        definition written are put right in that transaction."""
        kinds = [k for k in self._kinds_kept() if self.KINDS[k][0] in written]
        if kinds:
            self._keep_definition_records(kinds)

    def _definitions_behind(self, kinds: list[str]) -> list[tuple[str, str, dict, dict | None, str | None]]:
        """The definitions of these kinds whose record isn't there or says something else than their versions: each its kind and id, what
        the record should say, what it says now, and who wrote the version it is named from."""
        types, home = self.definition_types(), {KEPT_IN: SETUP_REF} if self.setup_type() is not None else {}
        kinds = [k for k in kinds if type_of(k) in types]
        kept: dict[str, dict[str, dict]] = {k: {} for k in kinds}
        if kinds:
            for r in self.db.records.find({"type": {"$in": [type_of(k) for k in kinds]}}, fields=["type", "id", "data"]):
                kept[types[r["type"]]][r["id"]] = r["data"]
        out = []
        for kind in kinds:
            (table, col), have, novas = self.KINDS[kind], kept[kind], self.fixed_types() if kind == "type" else ()
            versions: dict[str, list[dict]] = {}
            for r in self.db[table].find({}, fields=[col, "version", "status", "module", "author", "stage"]):
                if r[col] not in novas:   # the types of these very records, and of the others that are Nova's from end to end, have none
                    versions.setdefault(r[col], []).append(r)
            stands = {did: standing(rows, self.setup_stage_of) for did, rows in versions.items()}
            texts = {r[col]: r["source"] for r in self.db[table].find(
                {"_id": {"$in": [f"{did}@{s['shown']}" for did, s in stands.items()]}}, fields=[col, "source"])} if stands else {}
            for did in sorted({*versions, *have}):
                now = have.get(did)
                if did in versions:
                    said = {**stands[did], **called(kind, did, texts.get(did) or "")}
                    by = next(r["author"] for r in versions[did] if r["version"] == said["shown"])
                else:   # its versions are under another id now (nova/handover.py): this one stays, retired, with what was said on it
                    said, by = {**now, "status": RETIRED, "version": None, "proposed": None}, None
                want = {**{k: said.get(k) for k in KEPT if said.get(k) not in (None, "")}, **home}
                if now is None or want != {k: now[k] for k in (*KEPT, KEPT_IN) if now.get(k) not in (None, "")}:
                    out.append((kind, did, want, now, by))
        return out

    def _keep_definition_records(self, kinds: list[str]) -> dict:
        """The records of these kinds made, or put right, as the versions say now, in the transaction that is open. Idempotent: returns
        what it did (``made``, ``changed``: refs)."""
        with self.db:
            behind = self._definitions_behind(kinds)
            new = [(self.record_type(type_of(kind)), did, want, by) for kind, did, want, now, by in behind if now is None]
            if new:   # hundreds, when an organization is installed: written together
                self._make_definition_records(new)
            old = [(kind, did, want, now) for kind, did, want, now, _ in behind if now is not None]
            for kind, did, want, now in old:
                rt = self.record_type(type_of(kind))
                rec = self.records.update(rt.id, did, {**{k: v for k, v in now.items() if k not in (*KEPT, KEPT_IN)}, **want})
                self._write_version(rt, rec, HUB, None)
                if self.following.following_ids(f"{rt.id}/{did}", rec):
                    self._tell_who_follows(kind, did, f"{rt.id}/{did}", rec)
        return {"made": [f"{rt.id}/{did}" for rt, did, *_ in new], "changed": [f"{type_of(kind)}/{did}" for kind, did, *_ in old]}

    def _make_definition_records(self, new: list[tuple]) -> None:
        """Records of definitions that have none, each ``(type, id, what it says, who wrote the definition)``. It is its writer's to look
        after, until somebody else is chosen, and it was their asking."""
        who = {m["id"]: m for m in self.db.members.get_many(sorted({by for *_, by in new if by})) if m and m["kind"] != "automation"}
        given: dict[str | None, dict] = {}   # (what an install or an upgrade wrote is nobody's: asked about once)
        for rt, _, want, by in new:
            if (key := by if by in who else None) not in given:
                wrote = who.get(by) or HUB
                given[key] = {**self._with_first(rt, want, wrote, None, None), **self._with_reporter(rt, want, wrote, None, None)}
        rows = [(rt.id, {"id": did, **want}, given[by if by in who else None]) for rt, did, want, by in new]
        made = self.records.create_many(rows) if hasattr(self.records, "create_many") else [self.records.create(t, d) for t, d, _ in rows]
        self._write_first_versions([(rt, rec) for (rt, *_), rec in zip(new, made)], HUB)

    def _tell_who_follows(self, kind: str, did: str, ref: str, rec: dict) -> None:
        """Whoever follows the definition is told, but for the one whose act it was."""
        ev = self.db.events.find_one({"subject": f"{kind}:{did}"}, sort=[("seq", DESC)])
        by = self.db.members.get(ev["actor"]) if ev else None
        self.following.changed(self.member(by["id"]) if by else HUB, ref, rec, cause=ev["seq"] if ev else None)

    def sync_definition_records(self, actor: dict | None = None) -> dict:
        """The types (that of the modules' records too), and one record for each definition, as their versions say now. Idempotent: returns
        what it did (``made``, ``changed``: refs)."""
        if not self.pack:
            return {"made": [], "changed": []}
        with self._definitions_change():
            self._definition_types_ready(actor if actor and actor.get("kind") == "automation" else HUB)
        return self._keep_definition_records(self._kinds_kept())

    def definition_record_problems(self) -> list[str]:
        """The records that say something else than the definitions do: somebody wrote one around Nova (``verify``)."""
        return self.setup_space_problems() + [
            f"the record {type_of(kind)}/{did} does not say what the {kind} {did} does: the next start of Nova puts it right"
                for kind, did, *_ in self._definitions_behind(self._kinds_kept())]

    # ------------------------------------------------------------------ who changes one
    def definition_record_refusal(self, rt, what: str = "made") -> str:
        """Why nobody makes, changes, converts or deletes a definition's record."""
        return (f"the record of {schema.a_an(schema.mid_sentence(rt.label))} is not {what} by hand: Nova keeps it as the definition's versions "
                f"say, and those change only by a proposal that a second policy owner approves")

    # ------------------------------------------------------------------ its history
    ACTS = {"drafted": "Draft begun", "draft_dropped": "Draft dropped", "proposed": "Proposed", "approved": "Approved", "installed": "Installed", "upgraded": "Upgraded", "extended": "Added to by a module",
            "unextended": "A module's additions taken out", "overridden": "Replaced by the organization's own", "remarked": "Remarks changed",
            "renamed": "Renamed", "handed_over": "Handed over to a module", "withdrawn": "Withdrawn or declined", "joined": "Put together with other changes", "moved": "Moved on", "retired": "Retired",
            "retire_proposed": "Asked to retire", "retire_withdrawn": "Stays in force"}

    def _history_definition(self, b) -> list[dict]:
        """The definition's own events, for the history of its record: who proposed, approved or retired which version, and why."""
        found = self.definition_of(b.ref)
        if found is None:
            return []
        out = []
        for ev in self.db.events.find({"subject": {"$in": self._subjects_of(*found)}}, sort=[("seq", ASC)]):
            act, data = ev["action"].partition(".")[2], ev.get("data") or {}
            version = data.get("version")
            out.append(b.row(seq=ev["seq"], group=ev["seq"], at=ev["at"], actor=b.actor(ev["actor"]), version=None, sub=0,
                             kind="signature" if ev.get("signature") else "move", change=self.ACTS.get(act) or schema.human(act),
                             after=(f"version {version}" if version else "") + (f", {data['to']}" if act == "moved" else ""),
                             note=str(data.get("note") or data.get("reason") or data.get("comment") or "")))
        return out
