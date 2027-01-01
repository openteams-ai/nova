"""Shared screens: what a form shows, in what tabs and order, as a definition of its own that several record types use.

A record has any number of screens, each under a name: ``create``, ``edit`` and ``view`` are the three actions, and the others
(``triage``, ``sign-off``) are the organization's. A type draws one for itself alone (``screen``, ``nova/schema.py``), or says in
``screens`` that a name means one of these:

    {"id": "case-intake", "title": "Case intake", "summary": "What is known when a case comes in", "for": "Case",
     "tab": [{"label": "Case", "fields": ["title", "client"]}, {"label": "Dates", "fields": ["received", "due"]}]}

An entry of ``fields`` is a name, or ``{"field": "client", "width": 6}``: 1 to 12 columns, side by side in the order written. A
screen that is a page (``"shows": true``) may place them, ``{"field": "client", "at": {"x": 0, "y": 2, "w": 6, "h": 2}}``, a whole tab
at a time.

On a page an entry may also be a widget (``schema.SCREEN_WIDGETS``): ``{"widget": "details", "title": "At a glance",
"fields": ["client", "due"], "width": 12}`` shows several fields in little room. A field in it may be elsewhere on the page too.
``list``, ``board`` and ``number`` show other records, as a view's widgets do (``nova/screen_widgets.py``).

Whatever reads a screen's text reads the names through ``schema.entry_names``; a tab that has been read has names in ``fields``
and the layout beside them (``schema.tab_of``).

Its text is versioned and approved as a view's is (``kind = "screen"``, ``screens/*.json`` in a module or an overlay). ``for`` says
which record type it is for: only that type and those under it can be given it (one written before there was the key may be given
to any). ``shows`` says whether it is a page (true) or a form that is filled in (false): only a page may place its fields, and only
a page can be a record's ``view`` (one written before there was the key is a page where somebody uses it as ``view``). Every type
that uses it has every field it names (``misfits``, checked when the
screen is approved and when the type is), so one change of it shows on all of them. A screen that a module, a connector or an
overlay ships may say what it is meant to be shown for (``"as": ["view"]``): Nova then puts it into its Standard screen
specification, once, where that says nothing yet (``nova/screen_rows.py``). How a field is asked (required, help,
choices) stays with the field, and who may read or change it with its access scheme: a screen gives no access and holds no data.

Which screen has a name on a record is one question, asked of the hub: ``CatalogMixin.screen_for``. Its answer is a
``schema.Screen``, whichever way the type said it, as plain data: tabs, and the names of the type's own fields on each.

Who asks for one by its name: a move of the type (``screen`` on a ``lifecycle.transition``), a way out of its workflow and a piece
of work (``screen`` on an edge, or on a task: asked whichever way it ends, before the way out's own). A move made by hand along a
way out asks what that way asks. ``row_asked`` makes a move that names screens one that asks their fields, in their tabs, so
whatever reads a move's ``asks`` (its dialog, the API, a tool, the checks) needs to know nothing of screens.
"""

from __future__ import annotations

import itertools
import re
from dataclasses import replace

from . import expr, remarks, schema
from .schema import Screen
from .workflows import DefinitionError

KEYS = {"id", "title", "summary", "for", "shows", "tab", "as", "drawn"}
ANSWER = "record"   # the key an answer to a piece of work gives the values of the record's screens under (``Engine.complete``)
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
    of_type, shows = doc.get("for", ""), doc.get("shows")
    if not isinstance(of_type, str) or "for" in doc and not of_type:
        problems.append("for: the id of the record type the screen is for")
        of_type = ""
    if "shows" in doc and not isinstance(shows, bool):
        problems.append('shows: true for a page that is shown, false for a form that is filled in')
        shows = None
    as_ = doc.get("as", [])
    if not isinstance(as_, list) or not all(isinstance(n, str) and schema.SCREEN_ID.fullmatch(n) for n in as_):
        problems.append('as: the names it is shown for, as in "as": ["view"]')
        as_ = []
    elif as_ and not of_type:
        problems.append('as: a screen that says what it is shown for says which type too ("for")')
    said = doc.get("tab")
    if not said or not isinstance(said, list) or not all(isinstance(t, dict) for t in said):
        problems.append('tab: a list of the screen\'s tabs, each {"label": "Details", "fields": ["title"]}')
        said = []
    tabs = schema.screen_tabs(said, "screen", problems, lambda n: n, widgets=True)
    names = [n for t in tabs for n in t["fields"]]   # (a widget may repeat one of them)
    widgets = any("widgets" in t for t in tabs)
    if said and not names and not widgets:
        problems.append("tab: a screen shows at least one field")
    problems += [f"tab: {n} is on two tabs: a field is on one" for n in dict.fromkeys(names) if names.count(n) > 1]
    if schema.placed(tabs) and shows is not True:
        problems.append('shows: a screen that places its fields ("at") is a page: give it "shows": true')
    if widgets and shows is not True:
        problems.append('shows: a screen with a widget is a record\'s page, which is shown, not filled in: give it "shows": true')
    sc = Screen(id=sid, title=str(doc.get("title") or ""), summary=str(doc.get("summary") or "").strip(), tabs=tabs, source=source,
                of_type=of_type, shows=shows, suggested=tuple(as_), drawn=doc.get("drawn") is True)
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
    if name in ("create", "edit"):   # one that only a move gives is on that move's form
        adds = [{**t, "fields": [n for n in t["fields"] if (rt.field(n) or {}).get("by") != "move"]} for t in adds]
    for t in [*sc.tabs, *adds]:
        names = []
        was: dict = {}
        for n in t["fields"]:
            own = rt.own_field_name(n)
            if own is not None and own not in seen:
                seen.add(own)
                names.append(own)
                was[own] = n
        tabs.append(schema.tab_of(t, names, was, inside=rt.own_field_name))
    return replace(sc, tabs=tabs)


def page_tabs(sc: Screen | None, hidden=(), unread=()) -> list[dict]:
    """The tabs a record's page has from its view screen, beside its own (History, Work): ``{"id", "label", "fields"}`` each, with the
    fields its reader may read (``hidden``: the names of those they may not); one with none of them is not there. The ``id`` is what
    the address calls it (``?tab=screen-dates``): from its label, so it stays when the tabs are put in another order. The first of
    them is the page's Details. [] for a screen of one tab, whose fields are Details. ``unread``: the fields the reader may not
    read, for a viewer widget, whose file is among ``hidden`` because it is not a row of the page."""
    if sc is None or len(sc.tabs) < 2:
        return []
    out, taken = [], set()
    for t in sc.tabs:
        label = t["label"] or "Details"
        tid = base = "screen-" + (re.sub(r"[^a-z0-9]+", "-", label.casefold()).strip("-") or "tab")
        n = 1
        while tid in taken:
            n += 1
            tid = f"{base}-{n}"
        taken.add(tid)
        mine = schema.tab_of(t, [n for n in t["fields"] if n not in hidden], inside=lambda n: None if n in hidden else n,
                             file=lambda n: None if n in unread else n)
        if schema.screen_items(mine):
            out.append({"id": tid, **mine, "label": label})
    return out


def saying(rt, tabs: list[dict], rec: dict, by_hand=()) -> list[dict]:
    """Those of a page's ``tabs`` (:func:`page_tabs`) that say something of the record ``rec``: with a field it shows that holds
    something, that says what being empty means (``empty``), or that whoever reads it can fill in now (``by_hand``, by name)."""
    def says(f) -> bool:
        return schema.shows(rt, f, rec) and (bool(f.get("empty")) or f["name"] in by_hand or schema.holds(rec, f))
    return [t for t in tabs if any(says(rt.field(n)) for n in schema.tab_names(t))
            or any("fields" not in w for w in t.get("widgets", {}).values())]


def misfits(rt, name: str, sc: Screen) -> list[str]:
    """Why the type ``rt`` cannot show the screen under ``name``, each naming the type: a screen that is for another type, a form as
    its page, a field it has not, a required one the create screen leaves out, and one only a move gives on a form that is not that
    move's. ``name`` "": whether it has the fields the screen shows, under no name yet."""
    if sc.of_type and not rt.is_a(sc.of_type):
        return [f"the screen {sc.title} is for {sc.of_type} records, so {rt.label} cannot be given it"]
    whose = f"its {name} screen, {sc.title}," if name else f"the screen {sc.title}"
    out = [f"{rt.label} has no field {n!r}, which {whose} shows" for n in sc.fields if rt.own_field_name(n) is None]
    shown = as_shown(rt, name, sc).fields
    if name == "view" and sc.shows is False:
        out.append(f"{rt.label}: the screen {sc.title} is filled in, not shown, so it cannot be a record's page: set it to Shown "
                   f"(\"shows\": true)")
    if name and name != "view" and schema.placed(sc.tabs):
        out.append(f"{rt.label} shows the screen {sc.title} as a form, under {name}, and it places fields (\"at\"), which {schema.FILLED_IN}")
    for w in (w for t in sc.tabs for w in t.get("widgets", {}).values() if w.get("when")):
        for path in expr.paths(w["when"]):
            head, _, field = path.partition(".")
            field = field.split(".")[0]
            if head == "record" and field not in ("at_start", "has_changes", "stage") and rt.field(field) is None:
                out.append(f"{rt.label} has no field {field!r}, which {whose} asks in a widget's when")
    if name == schema.BESIDE and any(t["fields"] for t in sc.tabs):
        out.append(f"{rt.label} shows the screen {sc.title} beside its page, which holds widgets only: put its fields in a Details widget")
    if name and name not in ("view", schema.BESIDE) and any("widgets" in t for t in sc.tabs):
        out.append(f"{rt.label} shows the screen {sc.title} as a form, under {name}, and it holds a widget, which only a record's page "
                   f"can: a form asks")
    for n in sorted(schema.viewed(sc.tabs)):
        if (own := rt.own_field_name(n)) is not None and rt.field(own)["type"] != "attachment":
            out.append(f"{rt.label}: {whose} shows {rt.field(own)['label']} in a document viewer, which only a field that holds a "
                       f"file can be in")
    if name == "create":
        out += [f"{n} is required on {rt.label}, so its create screen, {sc.title}, shows it"
                for n in schema.left_off_create(rt.fields, rt.lifecycle, set(shown))]
    for t in (rt.lifecycle or {}).get("transition", []):
        if t.get("screen") == name and (gone := left_out(rt, t, shown)):
            out.append(f"{', '.join(gone)}: {rt.label} needs {'it' if len(gone) == 1 else 'them'} to move to {t['to']!r}, so its {name} "
                       f"screen, {sc.title}, shows {'it' if len(gone) == 1 else 'them'}, or the move's own asks do")
    if name in ("create", "edit"):
        out += [f"{n} of {rt.label} is \"by\": \"move\", given only by the move that asks for it, not on its {name} screen, {sc.title}"
                for n in shown if rt.field(n).get("by") == "move"]
    return out


def left_out_of_new(rt, sc: Screen) -> list[str]:
    """The labels of the required fields the screen leaves out, when that alone keeps the type from showing it for a new one; else none."""
    left = schema.left_off_create(rt.fields, rt.lifecycle, set(as_shown(rt, "create", sc).fields))
    return [rt.field(n)["label"] for n in left] if left and len(misfits(rt, "create", sc)) == len(left) else []


# ------------------------------------------------------------------------------------------------ on a move and on work
def left_out(rt, t: dict, shown) -> list[str]:
    """The fields the move ``t`` needs and nothing of it asks: neither ``shown`` (its screens' fields) nor its own ``asks``. Not one
    every record holds anyway, nor one no person gives."""
    fill = t["said"]["fill"] if t.get("said") else t.get("fill") or ()
    return [n for n in fill if n not in shown and not rt.field(n)["required"] and schema.written_by(rt, rt.field(n)) != "workflow"]


def chosen(said, holds=None) -> list[str]:
    """The names one ``screen`` says: its name, or, of a list of ``{"when", "screen"}``, the first whose condition holds (``holds``: a
    condition to whether it does), none when none does. Without ``holds``, every one it may be."""
    if not isinstance(said, list):
        return [said] if said else []
    if holds is None:
        return list(dict.fromkeys(c["screen"] for c in said))
    return next(([c["screen"]] for c in said if not c.get("when") or holds(c["when"])), [])


def named_by(t: dict, holds=None) -> list[str]:
    """The names of the screens a move asks: its way out's (``on_ways``: the work's, then the way's), then its own."""
    return list(dict.fromkeys(n for said in [*(t.get("screens") or ()), t.get("screen")] for n in chosen(said, holds)))


def asked_by(wf, step, outcome: str = "", holds=None) -> list[str]:
    """The names of the record's screens that whoever ends ``step`` this way fills in: the work's own, then the way out's (the edge
    ``outcome`` names, or the one way out of its state)."""
    outs = [e for e in (wf.shape or {}).get("edges") or [] if step.at_state and e["from"] == step.at_state]
    way = next((e for e in outs if e["id"] == outcome), None) if step.outcomes else outs[0] if len(outs) == 1 else None
    return list(dict.fromkeys(n for said in (step.screen, (way or {}).get("screen")) for n in chosen(said, holds)))


def in_turn(asks: list) -> list[list[str]]:
    """Each list of names that may be asked together where ``asks`` are said (``flow_names``): one of every ``screen``'s choices, and
    none of one whose last choice has a condition too."""
    ways = [[[c["screen"]] for c in said] + ([[]] if said[-1].get("when") else []) if isinstance(said, list) else [[said]] for said in asks]
    return [list(dict.fromkeys(n for names in way for n in names)) for way in itertools.product(*ways)]


def flow_names(wf) -> list[tuple[str, dict, list]]:
    """Where a workflow asks for screens: ``(where, in words, the way out, what each says)``, for each way out that asks any."""
    works: dict[str, list] = {}
    for s in wf.steps:
        if s.at_state and s.screen:
            works.setdefault(s.at_state, []).append(s)
    out = []
    for e in (wf.shape or {}).get("edges") or []:
        here = works.get(e["from"], [])
        asks = [s.screen for s in here] + ([e["screen"]] if e.get("screen") else [])
        if asks:
            out.append((" and ".join([f"step {s.id}" for s in here] + ([f"edge {e['id']}"] if e.get("screen") else [])), e, asks))
    return out


def on_ways(moves: list[dict], wf) -> list[dict]:
    """A type's moves (``schema.move_row``), those along a way out of its workflow that asks for screens saying which (``screens``): the
    move the workflow makes of it, and the one a person makes by hand from the same state to where it leads, which is taken out of a
    row that leaves other states too. A move from any state (``*``) is no way out of one."""
    for _, e, names in flow_names(wf):
        out = []
        for t in moves:
            its = t.get("edge") == e["id"] if t["by"] == "workflow" else t["to"] == e["to"] and not t.get("abandon")
            if e["from"] not in t["from"] or not its or t.get("screens"):
                out.append(t)
                continue
            out.append({**t, "from": [e["from"]], "screens": names})
            if rest := [f for f in t["from"] if f != e["from"]]:
                out.append({**t, "from": rest})
        moves = out
    return moves


def row_asked(rt, t: dict, screens: dict, holds=None) -> dict:
    """The move ``t`` of the type ``rt`` asking what its screens show: ``asks`` begins with their fields, those a person gives on a
    form, ``tabs`` says where each is, and ``fill`` keeps only what no screen asks. ``screens``: name to screen (or None, when the
    record has none of that name: then it asks nothing). ``holds``: whether a condition holds of the record, for a screen chosen by
    one (without it, every screen it may be). ``edits``: those of ``asks`` that only somebody who may edit the record gives
    (``Hub.move_kept``): a screen gives no access, so all but what the type itself says its move asks, in the move's own ``asks`` or on
    a screen the type draws for it (one it only requires is asked by the screen here). ``said`` is the row as it was, so one made before for another record's screens is made anew."""
    t = {**t, **t["said"]} if t.get("said") else t
    found = [sc for n in named_by(t, holds) if (sc := screens.get(n)) is not None]
    if not found:
        return t
    may = {f["name"] for f in schema.form_fields(rt, moves=True)} | set(t["asks"])
    tabs, seen = [], []
    for sc in found:
        for tab in sc.tabs:
            on = [n for n in tab["fields"] if n in may and n not in seen and n != (rt.lifecycle or {}).get("field")]
            seen += on
            if on:
                tabs.append({**schema.tab_of(tab, on), "label": tab["label"] or (sc.title if len(found) > 1 and not sc.drawn else "")})
    fill = [n for n in t.get("fill") or () if n not in seen]
    its_own = [n for n in t["asks"] if n not in (t.get("fill") or ())]   # with the fields of a screen the type draws (``schema``)
    return {**t, "asks": [*seen, *(n for n in t["asks"] if n not in seen)], "tabs": tabs, "fill": fill,
            "edits": [n for n in seen if n not in its_own],
            "said": {"asks": t["asks"], "tabs": [], "fill": list(t.get("fill") or ()), "edits": []}}
