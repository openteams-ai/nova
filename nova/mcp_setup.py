"""The ``setup`` MCP server: read, check and propose changes to record types, workflows and views, from a chat.

Only data is in scope: these three kinds are JSON definitions, and none can hold code (they may *name* an action, a
check or a block that is already approved). Blocks, skills, agent profiles, actions, scripts and settings are refused by
name: they are changed in Nova. Nothing here approves, signs, withdraws, retires or rolls back; a change proposed from
a chat waits for a second policy owner on its page (``docs/plans`` of issue #82).

The server is switched on like every other (``mcp.ask_access``, a second policy owner approves), so an organization can
open its data servers to everyone and this one to a few.
"""
from __future__ import annotations

import difflib

from . import config_ops, mcp, remarks
from .catalog import DefinitionError
from .hub import Denied, HubError, Invalid, NotFound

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


CHANGE_PROPS = {"kind": KIND_PROP, "id": ID_PROP,
                "ops": {"type": "array", "items": {"type": "object"},
                        "description": "structural operations, each {op, ...} (see config_ops: add_field, "
                                       "remove_field, set_field, add_choice, remove_choice, add_state, set_state, "
                                       "add_work, add_edge, set_edge, remove_edge, add_move, set_key)"},
                "text": {"type": "string", "description": "the whole definition as JSON, instead of ops"},
                "based_on": {"type": "integer", "minimum": 1,
                             "description": "a version still waiting for approval, to build on instead of the one in force"}}
CHANGE_SCHEMA = mcp._obj(CHANGE_PROPS, ["kind", "id"])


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
        {"name": "check_change", "title": "Check a change",
         "description": "Check a change to a record type, workflow or view before proposing it, and see what it "
                        "would do. Give ops (a list of structural operations: add_field, add_choice, add_state, "
                        "add_edge, set_key...) or text (the whole JSON definition, for a new one), and optionally "
                        "based_on (a waiting version to build on). Nothing is stored. Gives problems, diff (against "
                        "what is in force), impact (what approving it changes) and refused_at_approval (workflows "
                        "it would break).",
         "inputSchema": CHANGE_SCHEMA, "annotations": {**mcp.READ, "title": "Check a change"},
         "_call": ("setup_check", None)},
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


def _normal(source: str) -> str:
    try:
        return remarks.dumps(remarks.raw(source))
    except remarks.TextError:
        return source


def _prepare(hub, member: dict, a: dict) -> dict:
    """A change as asked, worked out and checked, with nothing stored: the text it comes to, and what is wrong with
    it, what it would do, and what approving it would break."""
    kind = _kind(a)
    did = str(a.get("id") or "")
    ops, text, based_on = a.get("ops"), a.get("text"), a.get("based_on")
    if (ops is None) == (text is None):
        raise Invalid("give ops (structural operations on what is in force) or text (the whole definition), one of them")
    table, col = hub.KINDS[kind]
    active = hub._active_row(kind, did)
    if based_on is not None:
        under = hub.db[table].find_one({col: did, "version": int(based_on)})
        if not under or under["status"] != "proposed":
            raise Invalid(f"version {based_on} is not waiting for approval, so a change cannot be built on it: leave "
                          f"based_on out to change what is in force")
    base = under if based_on is not None else active
    notes: list[str] = []
    problems: list[str] = []
    written = None
    if ops is not None:
        if base is None:
            raise NotFound(f"there is no {KIND_WORDS[kind]} {did!r} in force to change: give its whole text instead")
        try:
            written = config_ops.apply_ops(kind, base["source"], ops, notes)
        except config_ops.OpError as exc:
            problems.append(str(exc))
    else:
        try:
            said = remarks.raw(str(text)).get("id")
            written = _normal(str(text))
            if said != did:
                problems.append(f"the text's id is {said!r}, not {did!r}")
        except (remarks.TextError, AttributeError) as exc:
            problems.append(f"the text is not a JSON definition: {exc}")
    diff, impact, refused, parsed = [], [], [], None
    if written is not None and not problems:
        try:
            if kind == "workflow":
                parsed = hub.check_workflow(written)
                # a block counts only when it is approved (the check at approval), never one that is only proposed
                problems += [p for p in hub._block_problems(parsed, approving=True) if p not in problems]
            else:
                written = hub.with_module_additions(kind, written)
                parsed = hub.check_definition(kind, written)
        except DefinitionError as exc:
            problems += list(exc.problems)
        except Invalid as exc:
            problems += [str(exc), *(p for p in exc.problems if p != str(exc))]
        except (TypeError, ValueError, AttributeError, KeyError, IndexError) as exc:
            problems.append(f"it is not shaped as expected ({type(exc).__name__}: {exc})")
        written = hub._written(written)
    if written is not None:
        old = _normal(active["source"]) if active else ""
        diff = list(difflib.unified_diff(old.splitlines(), written.splitlines(), "in force", "proposed",
                                         lineterm="", n=2))
    if parsed is not None and not problems:
        if kind == "workflow":
            try:
                before = hub.workflow(did)[0]
            except (NotFound, HubError):
                before = None
            impact = hub.agent_impact_of(before, parsed)
        else:
            impact = hub.impact_of(kind, did, hub._def_get(kind, did), hub._def_parse(kind, written))
        refused = hub.broken_by_text(kind, did, written)
    return {"kind": kind, "id": did, "text": written, "problems": problems, "diff": "\n".join(diff), "impact": impact,
            "refused_at_approval": refused, "notes": notes, "based_on": based_on, "ops": ops}


def _check(hub, member: dict, a: dict) -> dict:
    got = _prepare(hub, member, a)
    out = {k: got[k] for k in ("kind", "id", "problems", "diff", "impact", "refused_at_approval", "notes")}
    out["ok"] = not out["problems"] and not out["refused_at_approval"]
    out["_text"] = ("no problems" if out["ok"] else f"{len(out['problems']) + len(out['refused_at_approval'])} problem(s)")
    return out


CALLS = {"setup_list": _list, "setup_read": _read, "setup_check": _check}


def run(hub, member: dict, what: str, a: dict, seq: int | None = None) -> dict:
    if what not in CALLS:
        raise Invalid(f"there is no setup tool {what!r}")
    return CALLS[what](hub, member, a)
