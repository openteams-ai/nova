"""An organization's own action that works out what a step is shown (#770): ``"context": ["action:own.<id>"]``.

Such an action only answers, as a module's provider does: it writes nothing, fetches nothing and does not go on later. ``run`` returns

    {"sections": [{"title": "...", "text": "..."},
                  {"title": "...", "rows": [{"<column>": "<value>"}]},
                  {"title": "...", "parts": [{"title": "...", "text": "...", "ref": "..."}]}]}

and the step is given ``{"sections": [...], "parts": [...]}``: the sections with words or rows, and the parts of the others in one list, which a
step may work through (``in_parts`` over ``action:own.<id>.parts``, keyed by ``ref``).

**It reads as whoever does the step.** The record it works on and everything it asks Nova for (``nova/asks.py``) are what that person or agent may
read, field by field, and what is closed to them is absent. It is worked out each time the step is shown and kept nowhere. Nobody's own
automation is given it: an answer the workflow itself gives is checked without it.

**Words from outside.** Its definition says ``"outside": "<what they are and who wrote them>"`` when what it gives holds them: an agent is then given
each piece framed (``web_access.framed``), and the step is held as one that reads a module's ``OUTSIDE`` provider (``Hub._reads_fetched``). It has
to say so when what it reads is written by an action that fetches from the internet, or made of what one read (:func:`outside_fields`).
"""

from __future__ import annotations

import re

from . import acting, actions as actionsmod, decimals, field_lines, limits, web_access
from .fields import coerce

PREFIX = "action:"
MAX_SECTIONS, MAX_PARTS, MAX_ROWS, MAX_COLUMNS = 50, 200, 200, 20
MAX_TITLE, MAX_TEXT, MAX_PART, MAX_CELL, MAX_COLUMN = 200, 40000, 30000, 2000, 80
MAX_ALL = 400_000   # characters of all one action gives one step
REF = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/\-]{0,99}")

CLOSED_TO_AGENTS = ("Not shown to an agent: it holds words from records that not everybody who reads this work may open.")
STRANGERS_UNSAID = ("Not shown to this agent: it holds words from outside the organization, which the action's definition does not say.")


def key_in(entry: str) -> str:
    """The action a context entry names: ``own.<id>``."""
    return entry[len(PREFIX):]


def entries(step) -> list[str]:
    return [c for c in step.context if c.startswith(PREFIX)]


def unfit(a) -> str | None:
    """Why the action ``a`` cannot work out what a step is shown, or None."""
    if a.gives:
        return "it gives a list, which a screen or a view shows, not a step"
    if a.writes_any():
        return f"it declares writes ({a.writes_in_words()}), and one that shows a step only answers"
    if a.fetches:
        return "it declares fetches from the internet, and one that shows a step only answers"
    if a.goes_on:
        return "it says goes_on, and one that shows a step answers at once"
    if need := [p["name"] for p in a.params if p.get("required") and p.get("default") is None]:
        return f"it takes {', '.join(need)}, which nothing gives it where it shows a step"
    return None


def in_force(hub, key: str):
    """``(action, version)`` of the organization's own action ``key`` in force, or None."""
    if not str(key).startswith(actionsmod.PREFIX):
        return None
    try:
        a, row = hub.action(actionsmod.id_of(key))
    except Exception:  # noqa: BLE001 - none in force, or one that cannot be read
        return None
    return a, row["version"]


def title_of(hub, key: str) -> str:
    got = in_force(hub, key)
    return got[0].title if got else key


def outside_of(hub, key: str) -> str:
    """What the action ``key`` in force says its words from outside are, or ""."""
    got = in_force(hub, key)
    return got[0].outside if got else ""


# ------------------------------------------------------------------------------------------------ which fields hold words from outside
def _written(a) -> dict[str, set[str]]:
    """What the action writes, by type: field names, ``*`` for all of a record it makes."""
    out: dict[str, set[str]] = {}
    if a.set:
        out.setdefault(a.record, set()).update(a.set)
    for t, names in a.change.items():
        out.setdefault(t, set()).update(names)
    for t in a.create:
        out.setdefault(t, set()).add("*")
    return out


def _read(a) -> dict[str, set[str]]:
    out: dict[str, set[str]] = {a.record: set(a.reads)} if a.reads else {}
    for t, names in a.asks.items():
        out.setdefault(t, set()).update(names)
    return out


def _meet(hub, reads: dict, held: dict) -> tuple[str, str, str] | None:
    """``(type, field, who wrote it)`` of the first field ``reads`` names that ``held`` holds, or None."""
    for t, names in sorted(reads.items()):
        for u, fields in sorted(held.items()):
            if hub.is_a(t, u) or hub.is_a(u, t):
                for n in sorted(names):
                    if by := fields.get(n) or fields.get("*"):
                        return t, n, by
    return None


def outside_fields(hub) -> dict[str, dict[str, str]]:
    """``{type: {field or "*": who writes it}}``: what holds words from outside, or an agent's that read them. Written by an action of the
    organization's that fetches from the internet or says ``outside``, by one a workflow runs unread after an agent's work, by a workflow that
    puts a fetching action's answer in a record, and by any action that reads one of these and writes."""
    own = {}
    for aid in sorted(hub.db.action_versions.distinct("action_id", {"status": "active"})):
        if got := in_force(hub, actionsmod.key_of(aid)):
            own[got[0].key] = got[0]
    held: dict[str, dict[str, str]] = {}

    def add(writes: dict, by: str) -> bool:
        grew = False
        for t, names in writes.items():
            at = held.setdefault(t, {})
            for n in names:
                grew |= n not in at
                at.setdefault(n, by)
        return grew

    for a in own.values():
        if a.fetches or a.outside:
            add(_written(a), f"the action “{a.title}”")
    for row in hub.workflows():
        wf = row["workflow"]
        fetching = [s.id for s in wf.steps if s.kind == "automation" and hub.action_fetches(s.action)]
        for s in wf.steps:
            if s.kind == "automation" and s.action in ("record.update", "record.create") and any(web_access.reads(s, sid) for sid in fetching):
                t = wf.record if s.action == "record.update" else str((s.params or {}).get("type") or "")
                given = (s.params or {}).get("set")
                if t:
                    add({t: set(given) if s.action == "record.update" and isinstance(given, dict) else {"*"}}, f"the workflow “{wf.title}”")
        shape = wf.shape or {}
        marks = [a for st in shape.get("states", []) for a in (st.get("saves") or {}).values()]
        marks += [a for e in [*shape.get("edges", []), *([shape["start"]] if shape.get("start") else [])] for a in e.get("do") or []]
        for m in marks:
            if isinstance(m, dict) and m.get("unread") is True and (a := own.get(str(m.get("action") or ""))):
                add(_written(a), f"the action “{a.title}”, run unread by the workflow “{wf.title}”")
    grew = True
    while grew:
        grew = False
        for a in own.values():
            if _written(a) and _meet(hub, _read(a), held):
                grew |= add(_written(a), f"the action “{a.title}”")
    return held


def problems(hub, wf) -> list[str]:
    """Why a step of the workflow may not be shown what an action it names works out."""
    out, held = [], None
    for s in wf.steps:
        for c in entries(s):
            where = f"step {s.id}: context {c!r}"
            key = key_in(c)
            if not key.startswith(actionsmod.PREFIX) or s.kind not in ("task", "gate"):   # (the first is said by the pack's check)
                continue
            if not (got := in_force(hub, key)):
                out.append(f"{where}: there is no action {key!r} in force: approve it first")
                continue
            a = got[0]
            if why := unfit(a):
                out.append(f"{where}: the action “{a.title}” cannot show a step: {why}")
                continue
            if a.reads and not (wf.record and hub.is_a(wf.record, a.record)):
                out.append(f"{where}: the action “{a.title}” reads fields of a {a.record}, and the workflow is about {wf.record or 'no record'}")
            if a.outside:
                continue
            held = outside_fields(hub) if held is None else held
            if met := _meet(hub, _read(a), held):
                t, name, by = met
                out.append(f"{where}: the action “{a.title}” reads {name} of {t}, which holds words from outside the organization "
                           f'(written by {by}), so its definition has to say "outside": what they are and who wrote them')
    return out


def offered(hub) -> list[dict]:
    """The actions in force that may show a step, for the workflow editor: ``{value, title, types, outside}``, the types a workflow may be
    about for it to be one (None: any, for it reads no record)."""
    out = []
    for aid in sorted(hub.db.action_versions.distinct("action_id", {"status": "active"})):
        got = in_force(hub, actionsmod.key_of(aid))
        if got and not unfit(a := got[0]):
            out.append({"value": PREFIX + a.key, "title": a.title, "outside": bool(a.outside),
                        "types": [t for t in hub.record_types() if hub.is_a(t, a.record)] if a.reads else None})
    return sorted(out, key=lambda x: x["title"].lower())


def asking(hub, aid: str) -> list[tuple[str, str, str]]:
    """The work in force that is shown what the action ``aid`` works out, each ``(step title, workflow title, page)``."""
    entry = PREFIX + actionsmod.key_of(aid)
    return [(s.title, row["workflow"].title, f"/workflows/{row['workflow'].id}")
            for row in hub.workflows() for s in row["workflow"].steps if entry in s.context]


def said_to_approver(hub, wf) -> list[str]:
    """What the workflow's approver reads of each action that shows a step: what it may read."""
    out = []
    for s in wf.steps:
        for c in entries(s):
            if not (got := in_force(hub, key_in(c))):
                continue
            a = got[0]
            rt = hub.record_type(a.record)
            own = [f["label"] for n in a.reads if rt is not None and (f := rt.field(n))]
            reads = "; ".join(x for x in (
                f"of the record: {', '.join(own)}" if own else "",
                a.asks_in_words(hub) if a.asks else "",
                f"the organization's settings {a.organization_in_words(hub)}" if a.organization else "",
                f"the names of who is in {a.groups_in_words(hub)}" if a.groups else "") if x) or "no record"
            out.append(f"the step “{s.title}” is shown what the action “{a.title}” works out, which may read {reads}, each only as far as "
                       f"whoever does the step may" + (f"; it holds words from outside: {a.outside}" if a.outside else ""))
    return out


def classes(hub, step, record_type: str | None) -> set[str]:
    """The classes kept from some who read the run's record that the actions showing this step may give: what the step answers is read by
    those who read them (``visibility.step_given``)."""
    out: set[str] = set()
    for c in entries(step):
        if not (got := in_force(hub, key_in(c))):
            continue
        a = got[0]
        out |= actionsmod.asked_schemes(hub, a)
        rt = hub.record_type(a.record)
        out |= {x for n in a.reads if rt is not None and (f := rt.field(n)) for x in field_lines.guards(hub, rt, f)}
    own = hub.record_type_for_reading(record_type) if record_type else None
    return out - ({own.scheme} if own is not None else set())


# ------------------------------------------------------------------------------------------------ working it out
class _Bad(ValueError):
    pass


def _title(row: dict) -> str:
    t = row.get("title")
    if not isinstance(t, str) or not t.strip() or len(t) > MAX_TITLE or "\n" in t:
        raise _Bad("title")
    return t.strip()


def _text(v, most: int) -> str:
    if not isinstance(v, str) or len(v) > most:
        raise _Bad("text")
    return v


def _cell(v):
    if v is None or isinstance(v, (bool, int, float)):
        return v
    if not isinstance(v, str):
        v = decimals.jsonable(v)
    return _text(v, MAX_CELL)


def held(answer) -> dict:
    """What an action answered, in the forms a step is shown and within their sizes; raises ``ValueError``."""
    if not isinstance(answer, dict) or set(answer) != {"sections"} or not isinstance(answer["sections"], list) \
            or len(answer["sections"]) > MAX_SECTIONS:
        raise _Bad("sections")
    sections, parts, total, refs = [], [], 0, set()
    for row in answer["sections"]:
        kinds = set(row) - {"title"} if isinstance(row, dict) else set()
        if len(kinds) != 1 or not kinds <= {"text", "rows", "parts"}:
            raise _Bad("section")
        title = _title(row)
        total += len(title)
        if "text" in row:
            sections.append({"title": title, "text": _text(row["text"], MAX_TEXT)})
            total += len(row["text"])
        elif "rows" in row:
            rows = row["rows"]
            if not isinstance(rows, list) or len(rows) > MAX_ROWS or not all(
                    isinstance(r, dict) and len(r) <= MAX_COLUMNS and all(isinstance(k, str) and 0 < len(k) <= MAX_COLUMN for k in r) for r in rows):
                raise _Bad("rows")
            sections.append({"title": title, "rows": [{k: _cell(v) for k, v in r.items()} for r in rows]})
            total += sum(len(k) + len(str(v)) for r in sections[-1]["rows"] for k, v in r.items())
        else:
            got = row["parts"]
            if not isinstance(got, list) or len(parts) + len(got) > MAX_PARTS:
                raise _Bad("parts")
            for p in got:
                if not isinstance(p, dict) or set(p) != {"title", "text", "ref"} or not isinstance(p["ref"], str) \
                        or not REF.fullmatch(p["ref"]) or p["ref"] in refs:
                    raise _Bad("part")
                refs.add(p["ref"])
                parts.append({"title": _title(p), "text": _text(p["text"], MAX_PART), "ref": p["ref"], "section": title})
                total += len(parts[-1]["title"]) + len(p["text"]) + len(p["ref"])
    if total > MAX_ALL:
        raise _Bad("size")
    return {"sections": sections, "parts": parts}


def _framed(shown: dict, source: str) -> dict:
    """Every word of it marked as from outside, its titles and column names with it."""
    def mark(*words):
        return web_access.framed(source, "\n".join(words))

    def body(s):
        return s["text"] if "text" in s else "\n".join("; ".join(f"{k}: {'' if v is None else v}" for k, v in r.items()) for r in s["rows"])

    return {"sections": [{"title": f"Piece {n}", "text": mark(s["title"], body(s))} for n, s in enumerate(shown["sections"], 1)],
            "parts": [{"title": f"Part {n}", "text": mark(p["section"], p["title"], p["text"]), "ref": p["ref"], "section": ""}
                      for n, p in enumerate(shown["parts"], 1)]}


def _without(line: str) -> dict:
    return {"sections": [], "parts": [], "not_shown": line}


def worked_out(engine, a, version: int, ref: str, member: dict, answering, **run):
    """Run ``a`` for ``member`` about the record ``ref`` ("": none), only reading (``answering``: ``asks.Shows`` or one under it):
    ``(what it returned, what answered it, the record as it was given it or None, its block)``."""
    from . import asks as asksmod
    hub = engine.hub
    block = actionsmod.OwnBlock(a, version)
    block.follows = hub.reach(None).follows(ref) if ref else None
    block.beyond = actionsmod.beyond_schemes(hub, a)
    block.limits, block.given, block.given_limits = limits.holding(hub, ref) if ref else set(), [], set()
    block.files = actionsmod.MAX_FILES_BYTES if any(a.file_fields(hub)) else 0
    answers = answering(hub, block, ref, member)
    record = None
    if a.reads and "/" in ref and hub.is_a(ref.split("/")[0], a.record):
        rt = hub.record_type(ref.split("/")[0])
        try:
            record = answers._give(answers._read(member, rt, ref.split("/", 1)[1]), a.reads)
        except asksmod.Refused:
            record = None
    given = {"params": coerce(a.params, {}), "settings": coerce(a.settings, {}), "today": engine.now().date().isoformat(), "record": record,
             **({"organization": actionsmod.organization_values(hub, a)} if a.organization else {})}
    got = actionsmod.run_sandboxed(a.code, given, answer=answers, files=block.files, **run)["output"]
    return got, answers, record, block


def shown(engine, run: dict, step, member: dict | None, entry: str) -> dict | None:
    """What ``member``, a person or an agent, is shown of the step's ``entry``; None for anybody else (nothing is worked out as the
    workflow). A failing action leaves a line in its place; an agent's work then waits (``ProviderMissing``)."""
    from . import asks as asksmod   # (it reads through ``visibility``, which reads this)
    hub = engine.hub
    if not member or member.get("kind") not in ("person", "agent"):
        return None
    key = key_in(entry)
    got = in_force(hub, key)
    try:
        if not got or unfit(got[0]):
            raise _Bad("not in force")
        a, version = got
        ref = str(run.get("record") or "")
        answer, answers, record, block = worked_out(engine, a, version, ref, member, asksmod.Shows)
        out = held(answer)
    except Exception:  # noqa: BLE001 - whatever went wrong is not said: it may hold what a record says
        line = f"“{got[0].title if got else key}” could not be worked out, so this step is shown without it."
        if member.get("kind") == "agent":
            from .hub import ProviderMissing
            raise ProviderMissing(line) from None
        return _without(line)
    for read in [*([ref] if record else []), *block.given]:
        hub.note_view(member, read, how="shown on a work item")
    if acting.reads_as_model(member):
        if member.get("kind") == "agent" and not answers.kept():
            return _without(CLOSED_TO_AGENTS)
        if answers.strangers and not a.outside and member.get("kind") == "agent" and not hub.is_web_agent(member):
            return _without(STRANGERS_UNSAID)
        if a.outside or answers.strangers:
            return _framed(out, a.outside or "words from outside the organization, in the records it was made of")
    return out
