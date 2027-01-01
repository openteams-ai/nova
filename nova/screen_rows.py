"""The lines that shipped screens bring into Nova's own Standard screen specification (#766). A record type's text names no
screen: a module, a connector or an overlay ships it as a definition of its own (``screens/*.json``), which says the type it is
``for`` and what it is shown as (``as``: ``view``, ``submit``).

Each such line is put into Standard once, by Nova, where Standard says nothing for that type and name. One that is there is never
changed, and one a person takes out does not come back. A change of Standard that waits keeps waiting, with the lines taken in.
"""
from __future__ import annotations

import re

from . import approved, remarks, schema, specifications as specs, written_for
from . import screens as screensmod

SETTING = "screen_rows_brought"   # "<screen> <type> <name>" for each line put into Standard; " <specification>" after it for another
WHY = "A screen that was installed says what it is shown for."
WHY_CHOSEN = "Taken in with a module, as whoever installed it chose."
WHY_CARRIED = "Upgrade: a record type no longer draws this screen; each space shows it as before."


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
            hub.db.set_setting(SETTING, sorted(done | set(new)))


def _said(hub, sources: dict[str, str]) -> dict[str, dict]:
    """The lines that the shipped screens ``sources`` (their texts, by id) are said to be shown as, each by its key: of those in
    force, whose type is too and can show them."""
    out = {}
    for sid, src in sources.items():
        said = remarks.loads(src)   # what it is shown as is the part's word, not a changed version's
        sc = hub.screen(sid) if said.get("as") else None
        rt = hub.record_type(sc.of_type) if sc is not None and sc.of_type else None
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
    got = approved.in_force(hub, ref)
    lacking = _lacking(got[0]["data"], list(rows.values())) if got else []
    if lacking:
        add(hub, ref, lacking, why)
        hub.db.set_setting(SETTING, sorted({*(hub.db.get_setting(SETTING) or ()),
                                            *(f"{r['screen']} {r['type']} {r['action']} {ref}" for r in lacking)}))


def take_back(hub, sids: list[str]) -> None:
    """The screens ``sids`` go with their module: the lines Nova wrote for them are taken out again, and are brought anew when it
    is installed again. A line a person wrote elsewhere stays, and keeps its screen."""
    from .specification_join import _save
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
        tid, _, rid = ref.partition("/")
        now, got = hub.records.read(tid, rid), approved.in_force(hub, ref)
        without = lambda data: [r for r in data.get("screens") or () if f"{r.get('screen')} {r['type']} {r.get('action')}" not in keys]   # noqa: B023, E731
        if got is None or without(got[0]["data"]) == (got[0]["data"].get("screens") or []):
            continue
        waits = now.get(approved.STATUS) != approved.IN_FORCE
        authors = sorted(hub.revision_authors(ref)) if waits else None
        _save(hub, tid, rid, {**got[0]["data"], "meta": now["meta"], approved.STATUS: approved.IN_FORCE,
                              "screens": without(got[0]["data"])}, "Its module was removed.", put=True)
        if waits:
            again = hub.records.read(tid, rid)
            _save(hub, tid, rid, {**now, "meta": again["meta"], "screens": without(now)}, "Its module was removed.",
                  authors=authors or None)
        hub._request_forgets()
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
            if name not in rt.shared_screens and (sc := rt.own_screen(name)) is not None}


def carry(hub, before: dict[tuple[str, str], schema.Screen]) -> None:
    """For each screen of ``before`` (:func:`drawn`) that its type draws no more: a screen of its own that shows the same, and a
    line for it in every screen specification in force that says nothing for that type and name, so each form and page is drawn
    as it was, in each space (#766). Called in the transaction of the change that took it off the type."""
    kind = specs.kind_of(hub, specs.SCREENS)
    gone = [(tid, name, was) for (tid, name), was in sorted(before.items()) if (rt := hub.record_type(tid)) is not None
            and name not in rt.shared_screens and rt.own_screen(name) is None]
    if not gone or hub.record_type(kind) is None:
        return
    rows = []
    for tid, name, was in gone:
        rt = hub.record_type(tid)
        sid = _showing(hub, rt, name, was) or _made(hub, rt, name, was)
        rows.append({"type": tid, "action": name, "screen": sid})
    standard = f"{kind}/{specs.STANDARD}"
    add(hub, standard, rows, WHY_CARRIED)
    hub.db.set_setting(SETTING, sorted({*(hub.db.get_setting(SETTING) or ()), *(f"{r['screen']} {r['type']} {r['action']}" for r in rows)}))
    for ref in (f"{kind}/{r['id']}" for r in hub.records.search(kind, limit=None, aside=True)):
        if ref != standard:
            _into(hub, ref, {f"{r['screen']} {r['type']} {r['action']}": r for r in rows}, WHY_CARRIED)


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
    tabs = [{**({"label": t["label"]} if t.get("label") else {}), "fields": schema.written_entries(t)} for t in was.tabs if t["fields"]]
    doc = {"id": sid, "title": f"{rt.label}: {name}", "for": rt.id, "shows": name == "view" or schema.placed(was.tabs), "tab": tabs}
    hub._put_version(approved.HUB, "screen", sid, remarks.dumps(doc), "Upgrade: a screen its record type drew, as a screen of its own.",
                     "", None, "screen.installed")
    return sid
