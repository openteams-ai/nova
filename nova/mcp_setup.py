"""The ``setup`` MCP server: read, check and propose changes to record types, workflows and views, from a chat.

Only data is in scope: these three kinds are JSON definitions, and none can hold code (they may *name* an action, a
check or a block that is already approved). Blocks, skills, agent profiles, actions, scripts and settings are refused by
name: they are changed in Nova. Nothing here approves, signs, withdraws, retires or rolls back; a change proposed from
a chat waits for a second policy owner on its page (``docs/plans`` of issue #82).

The server is switched on like every other (``mcp.ask_access``, a second policy owner approves), so an organization can
open its data servers to everyone and this one to a few.
"""
from __future__ import annotations

from . import mcp
from .hub import Denied, Invalid, NotFound

KINDS = ("type", "workflow", "view")
KIND_WORDS = {"type": "record type", "workflow": "workflow", "view": "view"}
REFUSED_KIND = ("the chat reads and proposes record types, workflows and views; blocks, skills, actions, agent "
                "profiles, scripts and settings are changed in Nova")


def _kind(a: dict) -> str:
    """The kind asked for, if it is one of the three; anything else (a block, a skill, a word of nothing) is refused in
    words, before anything is read."""
    kind = str(a.get("kind") or "").strip().lower()
    if kind not in KINDS:
        raise Denied(f"{REFUSED_KIND}" + (f" (asked for {kind!r})" if kind else ""))
    return kind


KIND_PROP = {"type": "string", "description": "one of type, workflow or view"}
ID_PROP = {"type": "string", "pattern": "^[A-Za-z0-9_.-]+$", "description": "the definition's id"}


def tools(hub, member: dict) -> list[dict]:
    """The tools this member sees on ``setup``."""
    return [
        {"name": "list_definitions", "title": "List definitions",
         "description": "The record types, workflows or views of this organization in force: each one's id, label, "
                        "the version in force, and any version waiting for approval.",
         "inputSchema": mcp._obj({"kind": KIND_PROP}, ["kind"]),
         "annotations": {**mcp.READ, "title": "List definitions"}, "_call": ("setup_list", None)},
        {"name": "read_definition", "title": "Read a definition",
         "description": "One definition as its JSON text (remarks included): the version in force, or the version you "
                        "name (a waiting one, an earlier one).",
         "inputSchema": mcp._obj({"kind": KIND_PROP, "id": ID_PROP,
                                  "version": {"type": "integer", "minimum": 1,
                                              "description": "a version (left out: the one in force)"}},
                                 ["kind", "id"]),
         "annotations": {**mcp.READ, "title": "Read a definition"}, "_call": ("setup_read", None)},
    ]


def _name(hub, kind: str, did: str, source: str) -> str:
    try:
        return hub._definition_name(kind, did, source)
    except Exception:  # noqa: BLE001 - a text that does not read is listed by its id
        return did


def _waiting(hub, kind: str, did: str) -> list[dict]:
    table, col = hub.KINDS[kind]
    out = []
    for r in hub.db[table].find({col: did, "status": "proposed"}, sort=[("version", 1)]):
        who = hub.db.members.get(r["author"]) or {}
        out.append({"version": r["version"], "by": who.get("name") or r["author"], "note": r.get("note") or "",
                    **({"based_on": r["based_on"]} if r.get("based_on") is not None else {})})
    return out


def _list(hub, member: dict, a: dict) -> dict:
    kind = _kind(a)
    table, col = hub.KINDS[kind]
    out = []
    for did in sorted(hub.db[table].distinct(col, {"status": {"$in": ["active", "proposed"]}})):
        row = hub._active_row(kind, did)
        shown = row or hub.db[table].find_one({col: did, "status": "proposed"}, sort=[("version", 1)])
        out.append({"id": did, "label": _name(hub, kind, did, shown["source"]),
                    "version": row["version"] if row else None, "waiting": _waiting(hub, kind, did)})
    return {"kind": kind, "definitions": out, "_text": f"{len(out)} {KIND_WORDS[kind]}(s)"}


def _read(hub, member: dict, a: dict) -> dict:
    kind = _kind(a)
    did = str(a.get("id") or "")
    table, col = hub.KINDS[kind]
    if a.get("version") is None:
        row = hub._active_row(kind, did)
    else:
        row = hub.db[table].find_one({col: did, "version": int(a["version"])})
    if not row:
        raise NotFound(f"there is no {KIND_WORDS[kind]} {did!r}" + (f" version {a['version']}" if a.get("version") else
                                                                      " in force"))
    return {"kind": kind, "id": did, "version": row["version"], "status": row["status"], "text": row["source"],
            "waiting": _waiting(hub, kind, did), "_text": f"{KIND_WORDS[kind]} {did}, version {row['version']}"}


CALLS = {"setup_list": _list, "setup_read": _read}


def run(hub, member: dict, what: str, a: dict, seq: int | None = None) -> dict:
    if what not in CALLS:
        raise Invalid(f"there is no setup tool {what!r}")
    return CALLS[what](hub, member, a)
