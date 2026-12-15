"""A record's history as rows: one row for each thing that happened, in words the viewer may read.

``Hub.history_rows(viewer, ref)`` is the one builder behind the History tab (and, later, its CSV and the API). It reads
the record's versions, its track events and its comments once each, and gives plain dicts, oldest first::

    {"seq", "group", "at", "actor": {"id", "name", "kind", "via", "authors"}, "kind", "field", "version", "change",
     "before", "after", "full_before", "full_after", "hidden", "links", "note", ...}

``kind`` is created, field, move, signature, file or comment. ``group`` is the write the row belongs to (the seq of its
track event): a move's values, the signature that made it and what its edge ran share the move's group; a comment, or a
signature given on its own, is a group alone; a version seeded with no event is the negative of its version number.
``before`` and ``after`` are the words for a cell ("—" when there is nothing); ``full_before`` and ``full_after`` are the
whole text ("" when there is nothing). A field the viewer may not read is one row, ``hidden``, naming no field and no
value. The writes are told by ``MovesMixin._record_changes`` (never read twice here); what a viewer may read is decided
there and by ``Hub.record_history`` (redaction, reach, a subject's directive), so no value is told that they may not read.

Nothing here knows any one record type or module.
"""

from __future__ import annotations

import re

from . import decimals, keep, schema, visibility
from .store import ASC

NONE = "—"
HIDDEN = "Hidden"
HIDDEN_CHANGE = "A field you may not read changed"
NOT_READABLE = "a record you may not read"
WORDS_AT = 80


def _human(key) -> str:
    """A slug as words: new-concern -> New concern (a field's own label for a choice wins over this)."""
    text = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", str(key)).replace("_", " ").replace("-", " ").strip()
    if not text or text.isupper():
        return text
    words = [w if i and len(w) == 1 and w.isupper() else w.lower() for i, w in enumerate(text.split(" "))]
    return " ".join(words)[:1].upper() + " ".join(words)[1:]


def _choice_label(f, v) -> str:
    words = schema.choice_words(f, v)
    return _human(words) if words == str(v) and re.fullmatch(r"[a-z][a-z0-9_-]*", words) else words


def value_lines(hub, viewer, rec: dict | None, f: dict, rt=None, *, strict: bool = False) -> list[str]:
    """A field's value as lines of words, for a history and what changed in it: each value (each row of a table) on a
    line; a reference by its key and title, a member by name, a choice in words, a number as written, yes or no. The
    lifecycle's own field stays its code (the caller says it in the lifecycle's words). ``strict``: a reference to a
    record the viewer may not read is "a record you may not read", never its bare ref (a history shows that; a page
    that compares two versions has always shown the ref)."""
    from .views import ref_words
    if rec is None:
        return []
    state = (rt.lifecycle or {}).get("field") if rt is not None else None
    reach = hub.reach(viewer) if viewer else None

    def member_name(mid: str) -> str:
        if str(mid).startswith(("workflow:", "trigger:")):
            return "automation"
        row = hub.db.members.get(mid)
        return (row or {}).get("name") or hub.actor_words(mid) or mid

    def word(g, x) -> str:
        if isinstance(x, bool):
            return "Yes" if x else "No"
        if isinstance(x, decimals.Decimal):
            return decimals.words(x)
        if g.get("type") == "member" and isinstance(x, str):
            return member_name(x.removeprefix("member:"))
        if g.get("type") == "choice" and g.get("name") != state and isinstance(x, (str, int)):
            return _choice_label(g, x)
        if g.get("people") and isinstance(x, str):  # a role or a member, by name
            kind, words = hub.named_by(x)
            return f"{words} (group)" if kind == "role" else words
        ref = schema.ref_of(x)
        if ref and (isinstance(x, dict) or schema.REF_TEXT.fullmatch(x)):
            if strict:
                return ref_text(hub, viewer, ref, reach)
            return str(ref_words(hub, viewer, ref)) if viewer else ref
        if isinstance(x, dict):
            return schema.words(x)
        return x if isinstance(x, str) else str(x)

    out = []
    for v in (v for v in schema.get(rec, f["path"]) if v not in (None, "", [], {})):
        if f.get("type") == "table" and isinstance(v, list):  # a row a line: "No. 1 · Clause 7.4 · Grade Minor"
            out += [" · ".join(f"{c['label']} {word(c, x)}" for c in f.get("columns") or []
                               for x in [schema.first(row, c["path"])] if x not in (None, "", [], {}))
                    for row in v if isinstance(row, dict)]
            continue
        for x in (v if isinstance(v, list) else [v]):
            out.append(word(f, x))
    return out


def ref_text(hub, viewer, ref: str, reach=None) -> str:
    """A reference in words for a viewer: a member by name; a record they may read by its key and title; one they may not
    read (its type, or out of their reach) as "a record you may not read", never its ref; one gone, as its ref."""
    t, _, rid = ref.partition("/")
    if t in hub.member_types():
        row = hub.db.members.get(rid)
        return (row or {}).get("name") or ref
    rt = hub.record_type_for_reading(t)
    if rt is None or not hub.may_read(viewer, t) or (reach or hub.reach(viewer)).keeps_from(ref):
        return NOT_READABLE
    rec = hub.records.read(t, rid)
    return hub.labelled(rec, short=True) if rec else ref


def _refs_in_value(hub, viewer, rec, f, reach) -> list[str]:
    """The records a field names that the viewer may read: what a row links to."""
    out = []
    for v in schema.get(rec or {}, f["path"]):
        for x in (v if isinstance(v, list) else [v]):
            ref = schema.ref_of(x)
            if not ref or not (isinstance(x, dict) or schema.REF_TEXT.fullmatch(str(x))):
                continue
            t = ref.split("/", 1)[0]
            if t in hub.member_types():
                continue
            if hub.record_type_for_reading(t) is not None and hub.may_read(viewer, t) and not reach.keeps_from(ref):
                out.append(ref)
    return out


def _files_of(rec, f) -> list[dict]:
    return [{"blob": x["blob"], "name": str(x.get("name") or x["blob"][:12]), "size": x.get("size")}
            for v in schema.get(rec or {}, f["path"]) for x in (v if isinstance(v, list) else [v])
            if isinstance(x, dict) and isinstance(x.get("blob"), str)]


class HistoryMixin:
    # The sources of rows, in the order they are read: each is a method that takes the build and returns rows. A source
    # an extension adds (what an agent read, say) is added here and reads the same build.
    HISTORY_SOURCES = ("_history_writes", "_history_signatures", "_history_comments")

    def history_rows(self, viewer: dict, ref: str) -> list[dict]:
        """Every row of ``ref``'s history as ``viewer`` may read it, oldest first (a write's rows in the order its group
        tells them: the move, its signature, then its fields). Refused as the record is when it is out of their reach.
        The record is noted as viewed, once."""
        rtype, _, rid = ref.partition("/")
        rt = self.type_at(self._type(rtype), ref)
        self.require_allowed(viewer, "view", ("type", rtype), f"read {self.records_words(rtype)}")
        self.require_reach(viewer, ref)
        b = _Build(self, viewer, rt, ref)
        rows: list[dict] = []
        for source in self.HISTORY_SOURCES:
            rows += getattr(self, source)(b)
        rows.sort(key=lambda r: (max(r["seq"], -1), r["version"] or 0, r["_sub"]))
        for r in rows:
            r.pop("_sub")
        return rows

    # ------------------------------------------------------------------------------------------ the writes
    def _history_writes(self, b) -> list[dict]:
        rt, ref, viewer = b.rt, b.ref, b.viewer
        lc = rt.lifecycle or {}
        state_label = (rt.field(lc["field"]) or {}).get("label") if lc.get("field") and rt.field(lc["field"]) else None
        fields = [f for f in rt.fields if "*" not in f["path"] and not (lc and f["path"] == lc.get("path"))]
        out = []
        for c in b.changes:
            v = b.versions.get(c.get("version"))
            if v is None:
                continue
            seq = c["seq"]
            group = seq if seq >= 0 else -v["version"]
            actor = b.actor(c["actor"], run=v.get("run_id") or c.get("run"), via=v.get("via"), authors=v.get("authors"))
            note = c.get("comment") or ""
            base = dict(seq=seq, group=group, at=v["at"], actor=actor, version=v["version"], note=note)
            kind = c["kind"]
            if kind in ("filed", "created"):
                after = rt.state_label(c.get("state")) if lc and c.get("state") else ""
                out.append(b.row(**base, sub=0, kind="created", change="Created", after=after))
                continue
            if kind == "move":
                ran = b.ran(c)
                out.append(b.row(**base, sub=0, kind="move", change=state_label or "State",
                                 before=rt.state_label(c.get("from")) if c.get("from") else "",
                                 after=rt.state_label(c.get("to")) if c.get("to") else "", ran=ran))
            elif kind == "same" and note:
                out.append(b.row(**base, sub=0, kind="field", change="Saved with a note"))
            if kind in ("move", "edit"):
                prev = b.versions.get(v["version"] - 1)
                if c.get("converted"):
                    out.append(b.row(**base, sub=1, kind="field", change="Kind", before=c["converted"][0] or "",
                                     after=c["converted"][1] or ""))
                n = 2
                for f in fields:
                    if c.get("placed") and f.get("rank"):
                        continue
                    old = value_lines(self, viewer, prev["data"] if prev else None, f, rt, strict=True)
                    new = value_lines(self, viewer, v["data"], f, rt, strict=True)
                    if old == new:
                        continue
                    files = f.get("type") == "attachment"
                    links = _refs_in_value(self, viewer, v["data"], f, b.reach) + \
                        _refs_in_value(self, viewer, prev["data"] if prev else None, f, b.reach)
                    extra = {"before_files": _files_of(prev["data"] if prev else None, f),
                             "after_files": _files_of(v["data"], f)} if files else {}
                    out.append(b.row(**base, sub=n, kind="file" if files else "field", change=f["label"], field=f["name"],
                                     before="\n".join(old), after="\n".join(new), links=[{"ref": r} for r in dict.fromkeys(links)],
                                     **extra))
                    n += 1
                if c.get("unread") or c.get("hide"):
                    classes = f" ({c['hide']})" if c.get("hide") else ""
                    out.append(b.row(**base, sub=n, kind="field", change=HIDDEN_CHANGE + classes, before=HIDDEN, after=HIDDEN,
                                     hidden=True))
        return out

    def _history_signatures(self, b) -> list[dict]:
        """Every signature the viewer may know of (a person's on the record, a signed decision of a workflow): in the group of
        the move it made, else a group of its own."""
        rtype, _, rid = b.ref.partition("/")
        self.require_reach(b.viewer, b.ref)  # (history_rows has, too: the signatures' covering is worked out on the record as it is)
        rec = self.records.read(rtype, rid)
        if rec is None:
            return []
        moved = {}
        for c in b.changes:
            if c.get("signed") and c["signed"].get("seq") is not None:
                moved[c["signed"]["seq"]] = c
        out = []
        for s in self._signatures_of(b.ref, rec):
            c = moved.get(s["seq"])
            tail = f"{s['name']}, covers version {s['version']}" if s.get("version") else s["name"]
            if not s.get("current"):
                tail += ", no longer current"
            if not s.get("valid"):
                tail += ", not valid"
            who = b.actor(s["by"], run=s.get("run"))
            out.append(b.row(seq=c["seq"] if c else s["seq"], group=c["seq"] if c else s["seq"], at=s["at"], actor=who,
                             version=(b.versions.get(c.get("version")) or {}).get("version") if c else None,
                             sub=1 if c else 0, kind="signature", change=f"Signed “{s['meaning']}”", after=tail,
                             note=s.get("comment") or "", signature={"seq": s["seq"], "by": s["by"], "version": s.get("version"),
                                                                    "current": bool(s.get("current")), "valid": bool(s.get("valid"))}))
        return out

    # ------------------------------------------------------------------------------------------ the comments
    def _history_comments(self, b) -> list[dict]:
        refs = self.refs_of(b.ref)
        events = self.db.events.find({"subject": {"$in": refs},
                                      "action": {"$in": ["comment.added", "comment.replied", "comment.deleted"]}},
                                     sort=[("seq", ASC)])
        if not events:
            return []
        threads = {t["id"]: t for t in self.db.live_comments.find({"ref": {"$in": refs}})}
        out = []
        for e in events:
            d = e.get("data") or {}
            t = threads.get(d.get("comment"))
            if t is None:
                continue
            rid = d.get("reply")
            item = next((r for r in t.get("replies") or [] if r.get("id") == rid), None) if rid else t
            if item is None:
                continue
            kind = "Reply" if rid else "Comment"
            who = b.actor(e["actor"])
            base = dict(seq=e["seq"], group=e["seq"], at=e["at"], actor=who, version=None, sub=0, kind="comment",
                        links=[{"anchor": t["id"]}])
            if e["action"] == "comment.deleted":
                out.append(b.row(**base, change=f"{kind} deleted"))
            else:
                body = "" if item.get("deleted") else str(item.get("body") or "")
                cut = body if len(body) <= WORDS_AT else body[:WORDS_AT - 1].rstrip() + "…"
                out.append(b.row(**base, change=f"{kind} added",
                                 after=cut if body else "This comment was deleted", full_after=body))
        return out


class _Build:
    """What one build of a record's history reads once: its versions, the writes told against its events, the names."""

    def __init__(self, hub, viewer, rt, ref):
        self.hub, self.viewer, self.rt, self.ref = hub, viewer, rt, ref
        self.reach = hub.reach(viewer)
        self.names: dict = {}
        self.runs: dict = {}
        self.vias: dict = {}
        rows = keep.framed_history(hub, viewer, ref, hub.record_history(viewer, ref))  # noted as viewed; an agent: framed
        self.versions = {v["version"]: v for v in rows}
        self.changes = hub._record_changes(viewer, rt, ref)
        self._activity = None

    # ------------------------------------------------------------------ who
    def actor(self, mid, *, run=None, via=None, authors=None) -> dict:
        hub = self.hub
        row = hub.db.members.get(mid) if mid else None
        kind = (row or {}).get("kind")
        kind = kind if kind in ("person", "agent", "service") else "automation"
        name = hub._who(self.names, mid) if row else (hub.actor_words(mid) or "Nova")
        if kind == "automation" and run:
            title = self.workflow_title(run)
            if title:
                name = f"the {title} workflow"
        out = {"id": mid, "name": name, "kind": kind, "via": None, "authors": []}
        if via is not None:
            if via not in self.vias:
                ev = hub.db.events.get(via)
                self.vias[via] = hub._who(self.names, ev["actor"]) if ev else None
            if self.vias[via]:
                out["via"] = {"seq": via, "name": self.vias[via]}
        if authors:
            out["authors"] = [hub._who(self.names, a) for a in authors]
        return out

    def workflow_title(self, run_id) -> str | None:
        if run_id not in self.runs:
            row = self.hub.db.runs.get(run_id) if run_id else None
            title = None
            if row:
                try:
                    title = self.hub.workflow(row["workflow_id"], row.get("version"))[0].title
                except Exception:  # noqa: BLE001 - a workflow since removed
                    title = row.get("workflow_id")
            self.runs[run_id] = title
        return self.runs[run_id]

    # ------------------------------------------------------------------ what a move ran
    def ran(self, c) -> list[dict]:
        """What the edge a move took ran, as ``record_activity`` tells it: ``{"step", "title", "state", "said"}``."""
        if not c.get("run"):
            return []
        if self._activity is None:
            self._activity = self.hub.record_activity(self.viewer, self.ref)
        mine = [m for m in self._activity if m.get("run") == c.get("run") and m.get("to") == c.get("to")
                and (m.get("seq") or 0) <= (c.get("moved") or c["seq"]) + 1_000_000]
        m = min(mine, key=lambda m: abs((m.get("seq") or 0) - (c.get("moved") or c["seq"])), default=None)
        return [{"step": r.get("step"), "title": r.get("title"), "state": r.get("state"), "said": r.get("said")}
                for r in (m or {}).get("ran") or [] if not r.get("hidden")]

    # ------------------------------------------------------------------ a row
    @staticmethod
    def row(*, seq, group, at, actor, version, sub, kind, change, before="", after="", full_before=None, full_after=None,
            hidden=False, links=None, note="", field="", **extra) -> dict:
        return {"seq": seq, "group": group, "at": at, "actor": actor, "kind": kind, "field": field, "version": version,
                "change": change, "before": before or NONE, "after": after or NONE,
                "full_before": before if full_before is None else full_before,
                "full_after": after if full_after is None else full_after,
                "hidden": hidden, "links": links or [], "note": note, "_sub": sub, **extra}
