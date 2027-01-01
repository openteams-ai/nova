"""The lines that shipped screens bring into Nova's own Standard screen specification (#766). A record type's text names no
screen: a module, a connector or an overlay ships it as a definition of its own (``screens/*.json``), which says the type it is
``for`` and what it is shown as (``as``: ``view``, ``submit``).

Each such line is put into Standard once, by Nova, where Standard says nothing for that type and name. One that is there is never
changed, and one a person takes out does not come back. A change of Standard that waits keeps waiting, with the lines taken in.

A type of an organization that is there may still draw a screen in its own text. Each is made a screen of its own too, with its
lines (:func:`follow`). The text stays what is read and the screen is written from it, until somebody edits that screen.
"""
from __future__ import annotations

import logging
import re

from . import approved, remarks, schema, screen_widgets, specifications as specs, written_for
from . import screens as screensmod

log = logging.getLogger(__name__)
SETTING = "screen_rows_brought"   # "<screen> <type> <name>" for each line put into Standard; " <specification>" after it for another
WHY = "A screen that was installed says what it is shown for."
WHY_UNHELD = "Lines for types that no space holds are taken out: only Standard may have them, and with them this could not be changed."
WHY_CHOSEN = "Taken in with a module, as whoever installed it chose."
WHY_CARRIED = "Upgrade: a record type no longer draws this screen; each space shows it as before."
WHY_NAMED = "Upgrade: a screen a record type draws is a screen of its own; each space shows it as before."
MADE = "screens_drawn_made"   # {"<type> <name>": screen} for each screen made from what a type draws
LEFT = "screens_drawn_left"   # {"<type> <name>": why} for each that can't be a screen of its own as it is drawn


def bring(hub) -> None:
    """Put into Standard what the screens in force that came with the organization's parts say they are shown as: in the
    transaction of the change that brings them, or in one of its own, and none where there is nothing to put. Idempotent."""
    if not hub.pack:
        return
    done = set(hub.db.get_setting(SETTING) or ())
    # (by the parts' own texts first, so that where every line was brought nothing is read)
    sources = {sid: src for part in hub.pack.all_parts() for sid, src in part.screen_sources.items()
               if any(f"{sid} {said.get('for')} {name}" not in done for said in (remarks.loads(src),) for name in said.get("as") or ())}
    if not sources:
        return
    kind = specs.kind_of(hub, specs.SCREENS)
    if hub.record_type(kind) is None:
        return
    ref = f"{kind}/{specs.STANDARD}"
    if specs.says(hub, ref) is None:
        return
    new = {k: row for k, row in _said(hub, sources).items() if k not in done}
    if new:
        with hub._definitions_change():
            add(hub, ref, list(new.values()), WHY)
            # what stands beside a page stood there in every space: every specification takes its line, also one that lists other
            # types, as a kind under the line's type takes it from there
            beside = {k: row for k, row in new.items() if row["action"] == schema.BESIDE}
            for other in specs.in_force_of(hub, kind) if beside else ():
                if other != ref:
                    _into(hub, other, beside, WHY)
            done = set(hub.db.get_setting(SETTING) or ())
            hub.db.set_setting(SETTING, sorted(done | set(new)))


def _said(hub, sources: dict[str, str]) -> dict[str, dict]:
    """The lines that the shipped screens ``sources`` (their texts, by id) are said to be shown as, each by its key: of those in
    force, whose type is too and can show them."""
    out = {}
    for sid, src in sources.items():
        said = remarks.loads(src)   # what it is shown as is the part's word, not a changed version's
        sc = hub.screen(sid) if said.get("as") else None
        rt = hub.record_type(sc.of_type) if sc is not None and sc.of_type else None
        if sc is not None and screen_widgets.any_record(sc) and schema.BESIDE in (said.get("as") or ()):   # beside every record's page
            out[f"{sid} {schema.ROOT} {schema.BESIDE}"] = {"type": schema.ROOT, "action": schema.BESIDE, "screen": sid}
        for name in said["as"] if rt is not None else ():
            # a type whose own text still says a screen for the name keeps it: what it says counts until it no longer does
            if name not in rt.shared_screens and rt.own_screen(name) is None and not screensmod.misfits(rt, name, sc):
                out[f"{sid} {rt.id} {name}"] = {"type": rt.id, "action": name, "screen": sid}
    return out


# ------------------------------------------------------------------------------------------------ the other specifications
def others(hub) -> list[str]:
    """The screen specifications in force beside Standard that a new type's lines may go into: written for a record specification
    that offers every type, which a new one is then too."""
    kind = specs.kind_of(hub, specs.SCREENS)
    if not hub.pack or hub.record_type(kind) is None:
        return []
    out = []
    for ref in specs.in_force_of(hub, kind):
        records = written_for.linked(specs.says(hub, ref)) if specs.split(hub) else ref
        if ref != f"{kind}/{specs.STANDARD}" and (records is None or (specs.says(hub, records) or {}).get("offers") != specs.LISTED):
            out.append(ref)
    return out


def coming(hub, m) -> list[dict]:
    """The lines that a module that is looked at would bring anew, for whoever installs it: ``{screen, type, label, action}`` for
    each that its screens say and that was not brought before."""
    done = set(hub.db.get_setting(SETTING) or ())
    labels = {tid: remarks.loads(src).get("label") or tid for tid, src in m.type_sources.items()}
    out = []
    for sid, src in m.screen_sources.items():
        said = remarks.loads(src)
        out += [{"screen": sid, "type": t, "label": labels.get(t) or specs.label(hub, t), "action": name}
                for t in [said.get("for")] if t for name in said.get("as") or () if f"{sid} {t} {name}" not in done]
    return out


def offered(hub, actor: dict) -> list[str]:
    """Those of :func:`others` that ``actor``, who puts a module in, may open and change. None for who is no person."""
    return [ref for ref in others(hub) if hub.may(actor, "view", ref) and hub.may(actor, "edit", ref)] if actor.get("kind") == "person" else []


def check_chosen(hub, actor: dict, refs: list[str]) -> None:
    from .hub import Invalid
    if other := sorted(set(refs) - set(offered(hub, actor))):
        named = [f"the screen specification {(specs.says(hub, ref) or {}).get('name')}"   # (by its name only to who may open it)
                 if actor.get("kind") == "person" and hub.may(actor, "view", ref) else "a screen specification" for ref in other]
        raise Invalid("; ".join(f"{words} isn't among the screen specifications offered" for words in dict.fromkeys(named)))


def add_to(hub, actor: dict, refs: list[str], sources: dict[str, str], new: list[dict]) -> None:
    """The lines of ``new`` (:func:`coming`, asked before the install) into each of the specifications ``refs`` too, as ``actor``, who
    installs them, chose among those :func:`offered`; in the transaction of the install."""
    if not refs:
        return
    check_chosen(hub, actor, refs)
    keys = {f"{r['screen']} {r['type']} {r['action']}" for r in new}
    rows = {k: row for k, row in _said(hub, sources).items() if k in keys}
    for ref in refs:
        _into(hub, ref, rows, WHY_CHOSEN)


def _into(hub, ref: str, rows: dict[str, dict], why: str) -> None:
    """:func:`add` for a specification that is not Standard, noting which lines Nova wrote there, so that they go with their module."""
    got, may = approved.in_force(hub, ref), specs.screened(hub)   # (a line for a type that no space holds is only Standard's)
    lacking = _lacking(got[0]["data"], [r for r in rows.values() if may(r["type"])]) if got else []
    if lacking:
        add(hub, ref, lacking, why)
        hub.db.set_setting(SETTING, sorted({*(hub.db.get_setting(SETTING) or ()),
                                            *(f"{r['screen']} {r['type']} {r['action']} {ref}" for r in lacking)}))


def mend(hub) -> None:
    """Only Standard may have a line for a type that no space holds. A specification that an earlier upgrade gave such lines of Standard's is
    refused at every change: they are taken out, and only those Standard says too, so nothing anybody chose is lost. Never raises."""
    try:
        kind = specs.kind_of(hub, specs.SCREENS)
        if not hub.pack or hub.record_type(kind) is None:
            return
        standard, may = f"{kind}/{specs.STANDARD}", specs.screened(hub)
        key = lambda r: f"{r.get('screen')} {r['type']} {r.get('action')}"   # noqa: E731
        theirs = {key(r) for r in (specs.says(hub, standard) or {}).get("screens") or ()
                  if hub.record_type(r["type"]) is not None and not may(r["type"])}
        held = [ref for ref in specs.in_force_of(hub, kind) if theirs and ref != standard
                and any(key(r) in theirs for r in (specs.says(hub, ref) or {}).get("screens") or ())]
        if held:
            with hub._definitions_change():
                for ref in held:
                    _without(hub, ref, theirs, WHY_UNHELD)
    except Exception:  # noqa: BLE001 - the hub still opens; the next start tries again
        log.exception("lines for types that no space holds could not be taken out of the specifications")


def _without(hub, ref: str, keys: set[str], why: str) -> None:
    """The specification ``ref`` without the lines ``keys``, in force by Nova; one that is being changed keeps waiting, without them."""
    from .specification_join import _save
    tid, _, rid = ref.partition("/")
    now, got = hub.records.read(tid, rid), approved.in_force(hub, ref)
    without = lambda data: [r for r in data.get("screens") or () if f"{r.get('screen')} {r['type']} {r.get('action')}" not in keys]  # noqa: E731
    if got is None or without(got[0]["data"]) == (got[0]["data"].get("screens") or []):
        return
    waits = now.get(approved.STATUS) != approved.IN_FORCE
    authors = sorted(hub.revision_authors(ref)) if waits else None
    _save(hub, tid, rid, {**got[0]["data"], "meta": now["meta"], approved.STATUS: approved.IN_FORCE,
                          "screens": without(got[0]["data"])}, why, put=True)
    if waits:
        again = hub.records.read(tid, rid)
        _save(hub, tid, rid, {**now, "meta": again["meta"], "screens": without(now)}, why, authors=authors or None)
    hub._request_forgets()


def take_back(hub, sids: list[str]) -> None:
    """The screens ``sids`` go with their module: the lines Nova wrote for them are taken out again, and are brought anew when it
    is installed again. A line a person wrote elsewhere stays, and keeps its screen."""
    done = set(hub.db.get_setting(SETTING) or ())
    theirs = {k for k in done if k.split(" ")[0] in sids}
    kind = specs.kind_of(hub, specs.SCREENS)
    if not theirs:
        return
    wrote: dict[str, set[str]] = {}
    for k in theirs:
        parts = k.split(" ")
        wrote.setdefault(parts[3] if len(parts) > 3 else f"{kind}/{specs.STANDARD}", set()).add(" ".join(parts[:3]))
    for ref, keys in sorted(wrote.items()):
        _without(hub, ref, keys, "Its module was removed.")
    hub.db.set_setting(SETTING, sorted(done - theirs))


def _lacking(data: dict, rows: list[dict]) -> list[dict]:
    has = {(r["type"], r.get("action")) for r in data.get("screens") or ()}
    return [r for r in rows if (r["type"], r["action"]) not in has]


def add(hub, ref: str, rows: list[dict], why: str) -> None:
    """The lines of ``rows`` that the specification ``ref`` lacks, in force by Nova. One that is being changed keeps waiting, with
    them in it, and whoever wrote it stays its writer."""
    from .specification_join import _save
    tid, _, rid = ref.partition("/")
    now, got = hub.records.read(tid, rid), approved.in_force(hub, ref)
    if got is None or not (new := _lacking(got[0]["data"], rows)):
        return
    said = got[0]["data"]
    waits = now.get(approved.STATUS) != approved.IN_FORCE
    authors = sorted(hub.revision_authors(ref)) if waits else None
    _save(hub, tid, rid, {**said, "meta": now["meta"], approved.STATUS: approved.IN_FORCE, "screens": [*(said.get("screens") or ()), *new]},
          why, put=True)
    if waits:
        again = hub.records.read(tid, rid)
        _save(hub, tid, rid, {**now, "meta": again["meta"], "screens": [*(now.get("screens") or ()), *_lacking(now, new)]},
              why, authors=authors or None)
    hub._request_forgets()


# ------------------------------------------------------------------------------------------------ what a type drew
def drawn(hub) -> dict[tuple[str, str], schema.Screen]:
    """Each screen a record type in force draws in its own text or takes from a parent's, by type and name, as it is shown."""
    return {(rt.id, name): sc for rt in hub.record_types().values() for name in rt.screen_names
            if name not in rt.shared_screens and (sc := rt.own_screen(name)) is not None and not only_an_id(hub, rt, name)}


def carry(hub, before: dict[tuple[str, str], schema.Screen]) -> None:
    """For each screen of ``before`` (:func:`drawn`) that its type draws no more: a screen of its own that shows the same, and a
    line for it in every screen specification in force that says nothing for that type and name, so each form and page is drawn
    as it was, in each space (#766). Called in the transaction of the change that took it off the type."""
    kind = specs.kind_of(hub, specs.SCREENS)
    gone = [(tid, name, was) for (tid, name), was in sorted(before.items()) if (rt := hub.record_type(tid)) is not None
            and name not in rt.shared_screens and rt.own_screen(name) is None]
    if not gone or hub.record_type(kind) is None:
        return
    made = hub.db.get_setting(MADE) or {}
    rows = []
    for tid, name, was in gone:
        rt = hub.record_type(tid)
        sid = made.get(f"{tid} {name}") or _showing(hub, rt, name, was) or _made(hub, rt, name, was)
        rows.append({"type": tid, "action": name, "screen": sid})
    standard = _name_in(hub, rows, WHY_CARRIED)
    carried = {f"{tid} {name}" for tid, name, _ in gone}   # (theirs to keep now: no text says them)
    if carried & set(made):
        hub.db.set_setting(MADE, {k: v for k, v in made.items() if k not in carried})
    hub.db.set_setting(SETTING, sorted({*(hub.db.get_setting(SETTING) or ()), *(f"{r['screen']} {r['type']} {r['action']}"
                                                                               for r in rows if r in standard)}))


def _name_in(hub, rows: list[dict], why: str) -> list[dict]:
    """A line for each of ``rows`` in Standard, and in every other screen specification in force that is used for its type, where
    it says none: each one the screen shown there now, which for a name that is no action is Standard's where Standard says one.
    Returns those Standard took."""
    kind = specs.kind_of(hub, specs.SCREENS)
    standard = f"{kind}/{specs.STANDARD}"
    got = approved.in_force(hub, standard)
    new = _lacking(got[0]["data"], rows) if got else []
    add(hub, standard, rows, why)
    got = approved.in_force(hub, standard)
    usual = {(r["type"], r.get("action")): r.get("screen") for r in (got[0]["data"].get("screens") or ()) if got} if got else {}
    kept = set(hub.kept_in_spaces())
    for ref in specs.in_force_of(hub, kind):
        if ref == standard:
            continue
        records = written_for.linked(specs.says(hub, ref)) if specs.split(hub) else ref
        said = (specs.says(hub, records) or {}) if records else {}
        # (a line for a type no space holds is only Standard's; a specification that lists its types has none for another)
        types = set(written_for.types_of(hub, said)) if said.get("offers") == specs.LISTED else kept
        lines = {}
        for r in rows:
            rt = hub.record_type(r["type"])
            if r["type"] in kept and r["type"] in types or r["type"] not in kept and rt.made_by:
                sid = r["screen"] if r["action"] in schema.OPS else usual.get((r["type"], r["action"])) or r["screen"]
                lines[f"{sid} {r['type']} {r['action']}"] = {**r, "screen": sid}
        _into(hub, ref, lines, why)
    return new


def follow(hub) -> None:
    """A screen of its own for each one a type in force draws, named in the screen specifications that are used for the type, and
    written again when the type draws it otherwise, while nobody has edited it and no line gives it to anything else. Idempotent."""
    kind = specs.kind_of(hub, specs.SCREENS) if hub.pack else None
    if kind is None or hub.record_type(kind) is None:
        return
    # a module's type as the module brought it is the module's to move, with its next version (``carry``)
    now = {f"{tid} {name}": (tid, name, was) for (tid, name), was in sorted(drawn(hub).items())}
    made = hub.db.get_setting(MADE) or {}
    if not now and not made:
        return
    theirs = {r["type_id"] for r in hub.db.type_versions.find({"status": "active", "module": {"$nin": ["", None]}})}
    now = {key: got for key, got in now.items() if got[0] not in theirs}
    left = hub.db.get_setting(LEFT) or {}
    new = [key for key in now if key not in made]
    types = hub.record_types()
    again, gone = [], []
    for key, (sid, held) in _followed(hub).items():
        tid, _, name = key.partition(" ")
        if key not in now:   # the type draws it no more: its forms are what the text says now
            if tid not in theirs and not _given_otherwise(hub, sid, tid, name):
                gone.append((tid, name, sid))
        else:
            tid, name, was = now[key]
            source = _text(types[tid], sid, name, was)
            if held != source and not _given_otherwise(hub, sid, tid, name):
                again.append((sid, source))
    if not new and not again and not gone or specs.says(hub, f"{kind}/{specs.STANDARD}") is None:
        return
    rows, why = [], {k: v for k, v in left.items() if k in now and k not in new}
    for key in new:
        tid, name, was = now[key]
        rt = types[tid]
        if problems := _unmade(rt, name, was):
            why[key] = "; ".join(problems)
        else:
            rows.append((key, {"type": tid, "action": name, "screen": None}, was))
    if not rows and not again and not gone and why == left:
        return
    with hub._definitions_change():
        if gone:
            _take_out(hub, {f"{sid} {tid} {name}" for tid, name, sid in gone})
            made = {k: v for k, v in made.items() if k not in {f"{tid} {name}" for tid, name, _ in gone}}
            hub.db.set_setting(MADE, made)
        for key, row, was in rows:
            row["screen"] = _made(hub, hub.record_type(row["type"]), row["action"], was)
        if rows:
            hub.db.set_setting(MADE, {**made, **{key: row["screen"] for key, row, _ in rows}})
            _name_in(hub, [row for _, row, _ in rows], WHY_NAMED)
        for sid, source in again:
            hub._put_version(approved.HUB, "screen", sid, source, "Written again as its record type draws it now.", "", None,
                             "screen.installed")
        if why != left:
            hub.db.set_setting(LEFT, why)
        hub._defs_reset()


def said_of(hub, tid: str) -> list[tuple[str, str | None, bool, str]]:
    """Where each screen that ``tid`` draws in its text is now, for whoever edits the text: ``(name, screen, edited, why)``. The screen
    of its own, and whether somebody has edited it since; or why there is none."""
    made, left, followed = hub.db.get_setting(MADE) or {}, hub.db.get_setting(LEFT) or {}, _followed(hub)
    out = []
    for name in hub.record_types()[tid].screen_names if tid in hub.record_types() else ():
        key = f"{tid} {name}"
        if hub.record_types()[tid].own_screen(name) is not None and (key in made or key in left):
            sid = made.get(key)
            out.append((name, sid, bool(sid) and key not in followed, left.get(key, "")))
    return out


def made_of(hub, tid: str, sid: str) -> bool:
    """Whether Nova has made every screen that the screen ``sid`` written in the type ``tid``'s text is shown as."""
    rt = hub.record_types().get(tid)
    names = rt and (rt.screens.get(sid) or {}).get("on") or [sid]
    made = hub.db.get_setting(MADE) or {}
    return all(f"{tid} {name}" in made for name in names)


def only_an_id(hub, rt, name: str) -> bool:
    """Whether ``name`` is no more than the id of a screen the type draws for its actions, which nothing asks by it."""
    if name in schema.OPS or not (rt.screens.get(name) or {}).get("on"):
        return False
    asked = [n for t in (rt.lifecycle or {}).get("transition") or () for n in screensmod.named_by(t)]
    return name not in asked and name not in hub._asked_screen_names().get(rt.id, ())


def _take_out(hub, lines: set[str]) -> None:
    """The lines ``lines`` ("<screen> <type> <name>") out of every screen specification that holds them."""
    kind = specs.kind_of(hub, specs.SCREENS)
    for ref in specs.in_force_of(hub, kind):
        _without(hub, ref, lines, "The record type draws this screen no more.")


def _followed(hub) -> dict[str, tuple[str, str]]:
    """``{"<type> <name>": (screen, its text)}`` of those made from what a type draws which nobody has edited since."""
    def read():
        made = hub.db.get_setting(MADE) or {}
        table, col = hub.KINDS["screen"]
        rows = {r[col]: r["source"] for r in (hub.db[table].find({col: {"$in": sorted(made.values())}, "status": "active"}) if made else ())
                if r["author"] == approved.HUB["id"]}
        return {key: (sid, rows[sid]) for key, sid in made.items() if sid in rows}
    # (kept with the definitions: what changes it puts a screen or a line in force, or says so itself, ``follow``)
    return hub._worked_out(("screens followed",), read)


def stands_for(hub, rt, name: str, sid: str) -> bool:
    """Whether the screen ``sid``, given to ``rt`` under ``name``, is no more than what the type itself, or one it is under, draws
    there: the text is then what is read, so that it counts the moment it is in force."""
    return rt.own_screen(name) is not None and any(_followed(hub).get(f"{t} {name}", ("",))[0] == sid for t in (rt.id, *rt.ancestors))


def _given_otherwise(hub, sid: str, tid: str, name: str) -> bool:
    return any(g["screen"] == sid and (g["type"], g["action"]) != (tid, name) for g in specs.screens_given(hub))


def _text(rt, sid: str, name: str, was: schema.Screen) -> str:
    tabs = [{**({"label": t["label"]} if t.get("label") else {}), "fields": schema.written_entries(t)} for t in was.tabs if t["fields"]]
    return remarks.dumps({"id": sid, "title": f"{rt.label}: {name}", "for": rt.id, "drawn": True,
                          "shows": name == "view" or schema.placed(was.tabs), "tab": tabs})


def _unmade(rt, name: str, was: schema.Screen) -> list[str]:
    """Why what the type draws can't be a screen of its own that shows exactly the same."""
    sc = screensmod.parse(_text(rt, "made", name, was))
    full = lambda tabs: [t for t in tabs if t["fields"] or t.get("widgets")]
    if full(screensmod.as_shown(rt, name, sc).tabs) != full(was.tabs):
        return ["written as a screen of its own it would not look the same"]
    return screensmod.misfits(rt, name, sc)


def _showing(hub, rt, name: str, was: schema.Screen) -> str | None:
    """A screen in force that shows ``rt`` what ``was`` did under ``name``: a shipped one, as a rule."""
    for sid in sorted(hub._def_ids("screen")):
        sc = hub.screen(sid)
        if sc is not None and sc.of_type and not screensmod.misfits(rt, name, sc) and screensmod.as_shown(rt, name, sc).tabs == was.tabs:
            return sid
    return None


def _made(hub, rt, name: str, was: schema.Screen) -> str:
    """``was`` as a screen of its own, in force by Nova, beside whatever the module of its type brought."""
    base = sid = re.sub(r"[^a-z0-9-]+", "-", f"{rt.id}-{name}".lower())
    n = 1
    while hub._def_ids("screen", ("active", "proposed", "retired")).count(sid):
        n += 1
        sid = f"{base}-{n}"
    hub._put_version(approved.HUB, "screen", sid, _text(rt, sid, name, was), "Upgrade: a screen its record type drew, as a screen of its own.",
                     "", None, "screen.installed")
    return sid
