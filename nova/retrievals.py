"""What an agent looked up in a step, as the History tells it: the calls of its sources (``agent.sources``) and, for a web
agent, of the web (``agent.internet``), each as a line of the step's work (``retrievals``, ``_Journey.work_line``).

A call of the sources keeps, for each passage it showed (at most ``sources.TRACK_HITS``), ``{doc, ref, version, n, where,
blob?}`` (``Engine.sources``). Here each document is told as it was in the version read: its key, its title then (the
record's version row, so a later revision changes nothing the History says), the version, the place in it, and a link to
that version where the viewer may open it. A call written before the version was kept (no ``hits``, no ``read``) names its
documents only (``passages``, ``ref``): its version is then the record's latest at or before the call, its file the
attachment of that version whose blob starts with the key's 16 hex, and no place was recorded (``placed`` false).

Access is the viewer's, document by document, and is asked of the hub as ever: the record's type, their reach and any
directive, the fields their data classes show, the hub's file check, and a version that was a draft only when they are
shown drafts (``Hub.sees_draft``). Of documents they may not read it is said that there are some (``unseen``), never which
or how many, and then the query is not shown either. A call to the outside (``outside``: a web search, a page asked for, or a tool of an outside MCP server) has no
version, for Nova keeps no copy of what came back: it is told by its query, its address or its server and tool, and the date. A
call that brought nothing back is told as that (``status``; a page that held nothing to read, ``read`` false), never as a page
that was read.

Read by the journey with a few queries and one memo for the whole page; nothing is stored."""
from __future__ import annotations

import re
import urllib.parse

from . import schema, visibility, web_access
from .store import ASC

ACTIONS = ["agent.sources", "agent.internet"]
FIELDS = ["seq", "at", "actor", "actor_kind", "action", "run_id", "data.item", "data.step", "data.tool", "data.person",
          "data.status", "data.query", "data.found", "data.documents", "data.refs", "data.passages", "data.hits",
          "data.read", "data.ref", "data.first", "data.last", "data.kind", "data.url", "data.start", "data.server", "cause"]
OUTSIDE = ("search", "fetch", "mcp")   # the kinds of ``agent.internet``
_PAGE = re.compile(r"^pp?\. (\d+)")


def read(hub, ids: list[str], before: int | None, lap_of) -> dict:
    """The calls of the runs ``ids``, as ``{(run, step): [event]}`` in the order made (the run as ``lap_of`` names the time
    round it went). A web call keeps its item and not its step, and one item walks the steps of its run, so it is placed by its
    cause, the event that brought the item to the step it was at then; one with no such cause, by the step the item is at now.
    Calls at or after ``before`` (a draft the viewer has no part in) are left out, and a list of the documents is not a look into
    one."""
    if not ids:
        return {}
    evs = hub.db.events.find({"run_id": {"$in": ids}, "action": {"$in": ACTIONS}}, sort=[("seq", ASC)], fields=FIELDS)
    evs = [e for e in evs if (before is None or e["seq"] < before)
           and (e["action"] == "agent.internet" and (e.get("data") or {}).get("kind") in OUTSIDE
                or e["action"] == "agent.sources" and (e.get("data") or {}).get("tool") in ("sources_search", "sources_read"))]
    lost = [e for e in evs if not (e.get("data") or {}).get("step")]
    causes = {c["seq"]: (c.get("data") or {}).get("step") for c in hub.db.events.find(
        {"seq": {"$in": sorted({e["cause"] for e in lost if isinstance(e.get("cause"), int)})}, "action": "step.activated"},
        fields=["seq", "data.step"])} if lost else {}
    items = {i["id"]: i.get("step_id") for i in hub.db.items.find(
        {"id": {"$in": sorted({e["data"]["item"] for e in lost if e["data"].get("item")})}},
        fields=["id", "step_id"])} if lost else {}
    out: dict = {}
    for e in evs:
        data = e.get("data") or {}
        step = data.get("step") or causes.get(e.get("cause")) or items.get(data.get("item"))
        if isinstance(step, str):
            out.setdefault((lap_of(e["run_id"], seq=e["seq"]), step), []).append(e)
    return out


_CITE = re.compile(r"\[\[([^\[\]\n|]{1,200})(?:\|[^\[\]\n]{0,200})?\]\]")
_CITE_SCAN = 200000   # characters of an answer read for citations


def cited(hub, looked: dict, before: int | None, lap_of) -> dict:
    """What the answers of the steps in ``looked`` (``read``'s result) cite, as ``{(run, step): {"KEY", ...}}`` in capitals:
    every ``[[KEY]]`` (or ``[[KEY|words]]``) in the words of what each ``item.completed`` of the step answered, whatever
    field they are in. Only the steps that looked something up are read, and no answer given at or after ``before`` (:func:`read`)."""
    runs = sorted({e["run_id"] for evs in looked.values() for e in evs})
    steps = {step for _, step in looked}
    if not runs:
        return {}
    out: dict = {}
    done = hub.db.events.find({"run_id": {"$in": runs}, "action": "item.completed"}, sort=[("seq", ASC)],
                              fields=["seq", "run_id", "data.step", "data.output"])
    for e in done:
        data = e.get("data") or {}
        if data.get("step") not in steps or (before is not None and e["seq"] >= before):
            continue
        words, left = [], _CITE_SCAN
        stack = [data.get("output")]
        while stack and left > 0:
            v = stack.pop()
            if isinstance(v, str):
                words.append(v[:left])
                left -= len(v)
            elif isinstance(v, dict):
                stack.extend(v.values())
            elif isinstance(v, list):
                stack.extend(v)
        keys = {m.group(1).strip().upper() for w in words for m in _CITE.finditer(w)}
        out.setdefault((lap_of(e["run_id"], seq=e["seq"]), data["step"]), set()).update(keys)
    return out


class Lines:
    """One viewer's reading of the calls: the memo of what they may read and of each version, for one journey."""

    def __init__(self, hub, viewer: dict, who):
        self.hub, self.viewer, self.who = hub, viewer, who
        self.reach = hub.reach(viewer)
        self.versions: dict = {}   # ref -> [(version, at, state, data)] oldest first
        self.revs: dict = {}
        self.cites: dict = {}      # ref -> the names it may be cited by, in capitals
        self.docs: dict = {}       # (doc, ref, version, at if guessed) -> the document as told, or None
        self.servers = {s["id"]: s.get("title") or s["id"] for s in web_access.config(hub.pack).get("mcp") or []}   # as named now

    # ------------------------------------------------------------------ one call
    def lines(self, evs: list[dict], cited: set | None = None) -> list[dict]:
        return [self.line(e, cited) for e in evs]

    def is_cited(self, ref: str, cited: set | None) -> bool:
        """Whether the answer cites the record, by its key or its number (``[[DOC-12]]``)."""
        if not cited:
            return False
        if ref not in self.cites:
            from . import sources
            c = sources.cite_of(self.hub, ref)
            self.cites[ref] = {str(x).upper() for x in (c["key"], c["number"]) if x}
        return bool(self.cites[ref] & cited)

    def line(self, e: dict, cited: set | None = None) -> dict:
        data = e.get("data") or {}
        line = {"at": e["at"], "by": self.who(e["actor"], e.get("actor_kind")),
                "for": self.who(data["person"]) if data.get("person") else None, "status": data.get("status"),
                "found": data.get("found"), "query": None, "documents": [], "unseen": 0, "outside": None}
        if e["action"] == "agent.internet":
            kind, url, server = data["kind"], str(data.get("url") or ""), str(data.get("server") or "")
            read = data.get("status") == "ok" and data.get("read") is not False
            line.update(tool={"search": "web_search", "fetch": "web_fetch"}.get(kind, "outside_tool"), found=None,
                        outside={"kind": kind, "query": str(data.get("query") or "") or None, "url": url or None,
                                 "href": self.outward(url) if data.get("status") == "ok" else None, "read": read,
                                 "start": data.get("start") or 0, "server": self.servers.get(server, server) or None,
                                 "tool": (str(data.get("tool") or "") or None) if kind == "mcp" else None,
                                 "at": e["at"], "version": None})
            return line
        line["tool"] = data.get("tool")
        if data.get("first") is not None and data.get("last") is not None:   # a read of several passages in one call
            line["span"] = [data["first"], data["last"]]
        seen, unseen = [], False
        for doc, passages, guessed in self.entries(data, e["at"]):
            told = self.told(doc, passages, e["at"], guessed)
            if told is None:
                unseen = True
            else:
                seen.append({**told, "cited": self.is_cited(told["ref"], cited)})
        line.update(documents=seen, unseen=unseen)
        # the query names what was looked for: shown only to someone who may read all that came back
        line["query"] = str(data.get("query") or "") or None if not unseen else None
        line["query_hidden"] = bool(unseen and data.get("query"))
        return line

    @staticmethod
    def outward(url: str) -> str | None:
        """The address of a page as a link may give it: http or https, with a host, no name or password in it, and whole."""
        try:
            got = urllib.parse.urlsplit(url)
        except ValueError:   # what a model asked for need not be an address
            return None
        return url if got.scheme in ("http", "https") and got.hostname and not got.username and not got.password \
            and len(url) < web_access.URL_KEPT else None

    @staticmethod
    def entries(data: dict, at) -> list[tuple]:
        """``[(doc, [{"n", "where", "version", "blob"}], guessed)]``, one for each document, in the order first shown."""
        hits = data.get("hits") or ([data["read"]] if isinstance(data.get("read"), dict) else [])
        order: dict = {}
        for h in hits:
            if isinstance(h, dict) and isinstance(h.get("doc"), str):
                order.setdefault(h["doc"], []).append(h)
        if order:
            return [(d, ps, False) for d, ps in order.items()]
        keys = list(dict.fromkeys(data.get("passages") or ([data["ref"]] if data.get("found") and data.get("ref") else [])))
        return [(k, [], True) for k in keys if isinstance(k, str) and "/" in k.partition("#")[0]]

    # ------------------------------------------------------------------ one document
    def told(self, doc: str, passages: list[dict], at, guessed: bool) -> dict | None:
        ref, _, part = doc.partition("#")
        version = None if guessed else passages[0].get("version")
        key = (doc, version, at if guessed else None)
        if key not in self.docs:
            self.docs[key] = self._told(doc, ref, part, passages, at, version)
        got = self.docs[key]
        return None if got is None else {**got, "passages": [{"n": p.get("n"), "where": p.get("where") or None}
                                                              for p in passages],
                                         "where": (passages[0].get("where") or None) if passages else None}

    def _told(self, doc: str, ref: str, part: str, passages: list[dict], at, version) -> dict | None:
        hub, viewer = self.hub, self.viewer
        rtype, _, rid = ref.partition("/")
        rt = hub.record_type_for_reading(rtype)
        rows = self.rows(ref)
        if rt is None or not rows or hub.records.read(rtype, rid) is None:
            return None
        if hub.record_type(rtype) is None or not hub.may_read(viewer, rtype) \
                or hub.kept_from(viewer, ref, reaching=True, reach=self.reach):
            return None
        guessed = version is None
        if guessed:  # written before the version was kept: the latest at or before the call
            before = [r for r in rows if str(r["at"]) <= str(at)]
            version = (before[-1] if before else rows[0])["version"]
        row = next((r for r in rows if r["version"] == version), None)
        if row is None:
            return None
        rt = hub.as_held(rt, row["data"])
        lc = rt.lifecycle if rt else None
        if lc and lc.get("in_use") and self.drafted(lc, row["data"]) and not hub.sees_draft(viewer, ref):
            return None   # a draft, to someone who is not shown drafts (a released revision later made obsolete is not one)
        face = visibility.redact(hub, viewer, row["data"], reach=self.reach)
        if not face or visibility.withheld(face):
            return None
        blob = next((p["blob"] for p in passages if p.get("blob")), None)
        name = ctype = None
        if part.startswith("file:"):
            from .hub import _files_in
            att = next((a for a in _files_in(row["data"])
                        if (blob and a["blob"] == blob) or (not blob and a["blob"].startswith(part[5:]))), None)
            blob = att["blob"] if att else blob
            if not blob or not hub.may_read_file(viewer, ref, blob):
                return None
            if att and not any(a["blob"] == blob for a in _files_in(face)):
                return None   # a file in a field of a data class they may not read
            name, ctype = (att or {}).get("name"), (att or {}).get("contentType")
        elif not [v for v in schema.get(face, part) if isinstance(v, str) and v.strip()]:
            return None   # a field their data class hides, or one the version had none of
        title = hub.title(face, seen=True) or ref   # named as this viewer sees the version, never from its raw data
        if title == ref or title.startswith("a record you may not"):
            title = hub.key_of(ref) or ref
        return {"doc": doc, "ref": ref, "key": hub.key_of(ref) or ref, "title": title, "file": name, "version": version,
                "placed": bool(passages), "href": self.href(ref, rt, rows, version, blob, ctype, passages)}

    @staticmethod
    def drafted(lc: dict, data: dict) -> bool:
        """Whether a version was a draft: in the state a revision starts in, one it is revised in, one it is commented on in
        or one of a discarded draft. A state a released revision later reached (obsolete, proposed for withdrawal) is not."""
        state = schema.first(data, lc["path"])
        return state == lc.get("initial") or state in (lc.get("revising") or []) \
            or state in ((lc.get("comment_by") or {}).get("states") or []) or state in (lc.get("gone") or [])

    def rows(self, ref: str) -> list[dict]:
        if ref not in self.versions:
            rtype, _, rid = ref.partition("/")
            self.versions[ref] = self.hub.db.record_versions.find({"type": rtype, "id": rid}, sort=[("version", ASC)])
        return self.versions[ref]

    # ------------------------------------------------------------------ where the version can be opened
    def href(self, ref: str, rt, rows: list[dict], version: int, blob, ctype, passages: list[dict]) -> str:
        """A PDF: the file itself, at its page. A version inside a released revision's span: that revision's page, or the
        record's page for the one in force. Any other version: the comparison from it to the latest."""
        base = "/records/" + "/".join(urllib.parse.quote(p) for p in ref.split("/", 1))
        if blob and ctype == "application/pdf":
            page = next((m.group(1) for p in passages if (m := _PAGE.match(p.get("where") or ""))), None)
            return f"{base}/files/{blob}" + (f"#page={page}" if page else "")
        latest = rows[-1]["version"]
        rt = self.hub.as_held(rt, rows[-1]["data"])
        lc = rt.lifecycle if rt else None
        if lc and lc.get("in_use"):
            states = [(r["version"], schema.first(r["data"], lc["path"]) == lc["in_use"]) for r in rows]
            i = next(n for n, (v, _) in enumerate(states) if v == version)
            if states[i][1]:
                while i > 0 and states[i - 1][1]:
                    i -= 1
                first = states[i][0]
                revs = self.revisions(ref)
                rev = max((r for r in revs if r["state"] != "draft" and r["version"] <= first),
                          key=lambda r: r["version"], default=None)
                if rev is not None:
                    return base if rev["state"] == "in_force" else f"{base}/revisions/{rev['version']}"
        elif version == latest:
            return base
        return f"{base}/compare?a={version}&b={latest}"

    def revisions(self, ref: str) -> list[dict]:
        if ref not in self.revs:
            try:
                self.revs[ref] = self.hub.revisions(self.viewer, ref)
            except Exception:  # noqa: BLE001 - a record the viewer may not open has no revision pages for them
                self.revs[ref] = []
        return self.revs[ref]
