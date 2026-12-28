"""Shared screens: what a form shows, in what tabs and order, as a definition of its own that several record types use.

A record has any number of screens, each under a name: ``create``, ``edit`` and ``view`` are the three actions, and the others
(``triage``, ``sign-off``) are the organization's. A type draws one for itself alone (``screen``, ``nova/schema.py``), or says in
``screens`` that a name means one of these:

    {"id": "case-intake", "title": "Case intake", "summary": "What is known when a case comes in",
     "tab": [{"label": "Case", "fields": ["title", "client"]}, {"label": "Dates", "fields": ["received", "due"]}]}

Its text is versioned and approved as a view's is (``kind = "screen"``, ``screens/*.json`` in a module or an overlay). It names
fields, and no record type: the types that use it name it. Each of them has every field it names (``misfits``, checked when the
screen is approved and when the type is), so one change of it shows on all of them. How a field is asked (required, help,
choices) stays with the field, and who may read or change it with its access scheme: a screen gives no access and holds no data.

Which screen has a name on a record is one question, asked of the hub: ``CatalogMixin.screen_for``. Its answer is a
``schema.Screen``, whichever way the type said it, as plain data: tabs, and the names of the type's own fields on each.
"""

from __future__ import annotations

from dataclasses import replace

from . import remarks, schema
from .schema import Screen
from .workflows import DefinitionError

KEYS = {"id", "title", "summary", "tab"}
RESERVED = ("new", "together")   # words of the addresses its page is under (/define/screens/<id>)


def parse(source: str, catalog=None) -> Screen:
    """Parse and check a screen. ``catalog`` (the hub) also checks that each record type in force that uses it can show it."""
    try:
        doc = remarks.loads(source)
    except remarks.TextError as exc:
        raise DefinitionError([f"The screen is {exc}"]) from None
    problems = [f"unknown key {k!r} (a screen has: {', '.join(sorted(KEYS))})" for k in doc if k not in KEYS]
    sid = str(doc.get("id", ""))
    if not schema.SCREEN_ID.fullmatch(sid) or sid in RESERVED:
        problems.append("id: give the screen an id of lower-case letters, digits and dashes, starting with a letter (not 'new')")
    if not doc.get("title") or not isinstance(doc["title"], str):
        problems.append("title: give the screen a title")
    if not isinstance(doc.get("summary", ""), str):
        problems.append("summary: text: what the screen is for")
    said = doc.get("tab")
    if not said or not isinstance(said, list) or not all(isinstance(t, dict) for t in said):
        problems.append('tab: a list of the screen\'s tabs, each {"label": "Details", "fields": ["title"]}')
        said = []
    tabs = schema.screen_tabs(said, "screen", problems, lambda n: n)
    names = [n for t in tabs for n in t["fields"]]
    if said and not names:
        problems.append("tab: a screen shows at least one field")
    problems += [f"tab: {n} is on two tabs: a field is on one" for n in dict.fromkeys(names) if names.count(n) > 1]
    sc = Screen(id=sid, title=str(doc.get("title") or ""), summary=str(doc.get("summary") or "").strip(), tabs=tabs, source=source)
    if catalog is not None and not problems:
        problems += catalog.check_screen(sc)
    if problems:
        raise DefinitionError(problems)
    return sc


def as_shown(rt, name: str, sc: Screen) -> Screen:
    """The screen as the type ``rt`` shows it under ``name``: a base field (``subject``) by the type's own field that holds it,
    then the tabs of the fields it and its parents added to a screen it takes from them (``RecordType.screen_adds``). A field the
    type has no more is left out: approving either says so (``misfits``), and a page never fails for it."""
    seen, tabs = set(), []
    adds = rt.screen_adds.get(name, [])
    if name != "view":   # one that only a move gives is on that move's form
        adds = [{**t, "fields": [n for n in t["fields"] if (rt.field(n) or {}).get("by") != "move"]} for t in adds]
    for t in [*sc.tabs, *adds]:
        names = []
        for n in t["fields"]:
            own = rt.own_field_name(n)
            if own is not None and own not in seen:
                seen.add(own)
                names.append(own)
        tabs.append({"label": t["label"], "fields": names})
    return replace(sc, tabs=tabs)


def misfits(rt, name: str, sc: Screen) -> list[str]:
    """Why the type ``rt`` cannot show the screen under ``name``, each naming the type: a field it has not, a required one the
    create screen leaves out, and one only a move gives on a form that is not that move's."""
    out = [f"{rt.label} has no field {n!r}, which its {name} screen, {sc.title}, shows" for n in sc.fields if rt.own_field_name(n) is None]
    shown = as_shown(rt, name, sc).fields
    if name == "create":
        out += [f"{n} is required on {rt.label}, so its create screen, {sc.title}, shows it"
                for n in schema.left_off_create(rt.fields, rt.lifecycle, set(shown))]
    if name in ("create", "edit"):
        out += [f"{n} of {rt.label} is \"by\": \"move\", given only by the move that asks for it, not on its {name} screen, {sc.title}"
                for n in shown if rt.field(n).get("by") == "move"]
    return out
