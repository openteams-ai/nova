"""The lines that shipped screens bring into Nova's own Standard screen specification (#766). A record type's text names no
screen: a module, a connector or an overlay ships it as a definition of its own (``screens/*.json``), which says the type it is
``for`` and what it is shown as (``as``: ``view``, ``submit``).

Each such line is put into Standard once, by Nova, where Standard says nothing for that type and name. One that is there is never
changed, and one a person takes out does not come back. A change of Standard that waits keeps waiting, with the lines taken in.
"""
from __future__ import annotations

import re

from . import approved, remarks, schema, specifications as specs
from . import screens as screensmod

SETTING = "screen_rows_brought"   # "<screen> <type> <name>" for each line that has been put in, or was there
WHY = "A screen that was installed says what it is shown for."
WHY_CARRIED = "Upgrade: a record type no longer draws this screen; each space shows it as before."


def bring(hub) -> None:
    """Put into Standard what the screens in force that came with the organization's parts say they are shown as. Called in the
    transaction of the change that brings them; idempotent."""
    kind = specs.kind_of(hub, specs.SCREENS) if hub.pack else None
    if not kind or hub.record_type(kind) is None:
        return
    ref = f"{kind}/{specs.STANDARD}"
    if specs.says(hub, ref) is None:
        return
    done = set(hub.db.get_setting(SETTING) or ())
    rows, keys = [], []
    shipped = {sid: src for part in hub.pack.all_parts() for sid, src in part.screen_sources.items()}
    for sid, src in shipped.items():
        said = remarks.loads(src)   # what it is shown as is the part's word, not a changed version's
        sc = hub.screen(sid) if said.get("as") else None
        rt = hub.record_type(sc.of_type) if sc is not None and sc.of_type else None
        for name in said["as"] if rt is not None else ():
            key = f"{sid} {rt.id} {name}"
            # a type whose own text still says a screen for the name keeps it: what it says counts until it no longer does
            if key not in done and name not in rt.shared_screens and rt.own_screen(name) is None and not screensmod.misfits(rt, name, sc):
                keys.append(key)
                rows.append({"type": rt.id, "action": name, "screen": sid})
    if keys:
        add(hub, ref, rows, WHY)
        hub.db.set_setting(SETTING, sorted(done | set(keys)))


def take_back(hub, sids: list[str]) -> None:
    """The screens ``sids`` go with their module: the lines Nova brought for them are taken out of Standard, and are brought
    again when it is installed again. A line a person wrote elsewhere stays, and keeps its screen."""
    from .specification_join import _save
    done = set(hub.db.get_setting(SETTING) or ())
    theirs = {k for k in done if k.split(" ")[0] in sids}
    kind = specs.kind_of(hub, specs.SCREENS)
    if not theirs:
        return
    now, got = hub.records.read(kind, specs.STANDARD), approved.in_force(hub, f"{kind}/{specs.STANDARD}")
    without = lambda data: [r for r in data.get("screens") or () if f"{r.get('screen')} {r['type']} {r.get('action')}" not in theirs]   # noqa: E731
    if got is not None and without(got[0]["data"]) != (got[0]["data"].get("screens") or []):
        waits = now.get(approved.STATUS) != approved.IN_FORCE
        authors = sorted(hub.revision_authors(f"{kind}/{specs.STANDARD}")) if waits else None
        _save(hub, kind, specs.STANDARD, {**got[0]["data"], "meta": now["meta"], approved.STATUS: approved.IN_FORCE,
                                          "screens": without(got[0]["data"])}, "Its module was removed.", put=True)
        if waits:
            again = hub.records.read(kind, specs.STANDARD)
            _save(hub, kind, specs.STANDARD, {**now, "meta": again["meta"], "screens": without(now)}, "Its module was removed.",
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
    for ref in dict.fromkeys([standard, *(f"{kind}/{r['id']}" for r in hub.records.search(kind, limit=None, aside=True))]):
        add(hub, ref, rows, WHY_CARRIED)
    hub.db.set_setting(SETTING, sorted({*(hub.db.get_setting(SETTING) or ()), *(f"{r['screen']} {r['type']} {r['action']}" for r in rows)}))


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
