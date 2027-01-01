"""A picture of data: a record under the core's ``Visualization`` (``nova/base/Visualization.json``), and what is drawn for whoever looks.

It keeps the requests (``nova/data_request.py``) and what draws them: one of Nova's own charts, or a drawing (``nova/drawings.py``).
:func:`look` answers the requests as the reader and says what may be drawn for them; the page around it is
``nova/web/picture_pages.py``. A picture is drawn whole or not at all: a request refused for this reader, a drawing with no approved
version, or a column the drawing needs and the data lacks leaves the table, and the reason in words (``Look.why``).

The core never says what a picture's home is: ``here`` is whatever record owns it (:func:`home`).
"""
from __future__ import annotations

from dataclasses import dataclass, field

from . import data_request, drawings, places_told, schema, visibility
from .data_request import Answer, Request, RequestError

PICTURE = "Visualization"
CHARTS = ("bars", "lines")
DRAWN_FROM = ("data", "chart", "drawing")   # the fields that decide what is drawn
NOT_OPEN = "a picture that is not open to you"


@dataclass
class Look:
    """A picture as one person has it now. ``code``: what draws it for them, or ``chart``: one of Nova's own; ``why``: why neither
    does, in words, and then only the data is shown."""
    answers: list[Answer] = field(default_factory=list)
    code: drawings.Code | None = None
    chart: str = ""
    why: str = ""

    def rows(self) -> list[dict]:
        """Every request's rows one after another, as the code is given them: a row's number is its place here."""
        return [r for a in self.answers for r in a.drawn()]

    def parts(self) -> list[list]:
        """Each request's name and how many of the rows are its own."""
        return [[a.request.name, len(a.rows)] for a in self.answers]


def requests(rec: dict) -> list[Request]:
    """What a picture asks for. Raises :class:`RequestError`."""
    return data_request.parse([{k: r[k] for k in data_request.KEYS if r.get(k) not in (None, "")} for r in rec.get("data") or [] if isinstance(r, dict)])


def home(rt, rec: dict) -> str | None:
    """The record a picture is kept in or under, which its requests call ``here``."""
    ways = [w["path"] for w in (rt.owner, rt.part_of) if w] + ([rt.parent] if rt.parent else [])
    return next((ref for w in ways if (ref := schema.ref_of(schema.first(rec, w)))), None)


def _version(hub, member: dict, ref: str, version: int | None, space: str | None) -> dict | None:
    """Version ``version`` of the picture ``ref`` as it was written (None: the newest one ``member`` is shown), or None: it is no picture, it
    is put aside, there is no such version, it is not one ``member`` may open, or ``space``, whose view it is on, neither holds it nor lists it
    (#510). Writes nothing in the log."""
    rt = hub.record_type(ref.partition("/")[0])
    if rt is None or not rt.is_a(PICTURE) or not hub.may(member, "view", ref) or hub.gone_among([ref]):
        return None
    if space and space not in hub.owner_chain(hub.records.read(*ref.split("/", 1))) and not hub.lists(space, ref):   # (moved, or taken out, since)
        return None
    cut = hub._told_through(member, ref)   # a reader with no part in a revision is not shown what was written in it
    if version is None:
        version = cut[0] if cut else hub.record_version(ref)
    elif cut and version > cut[0]:
        return None
    return (hub.db.record_versions.get(f"{ref}@{version}") or {}).get("data")


def is_there(hub, member: dict, ref: str, version: int | None, space: str | None = None) -> bool:
    """Whether :func:`at_version` has something for ``member``."""
    return _version(hub, member, ref, version, space) is not None


def told(hub, member: dict | None, vid: str, widgets) -> list:
    """The widgets of the view ``vid``, as the view's text and its record tell them to ``member``: one of a picture they may not open says that
    it is there and where it stands, and neither which picture it is nor which version. ``closed`` is a mark that tells nothing, by which the view
    is saved with the picture still on it (:func:`put_back`)."""
    if visibility._sees_all(member) or not isinstance(widgets, list):
        return widgets
    return [{"kind": "picture", "title": NOT_OPEN, "closed": _mark(hub, vid, w), **({"grid": w["grid"]} if w.get("grid") else {})}
            if _keeps(w) and (member is None or not is_there(hub, member, w["picture"], w.get("version"))) else w for w in widgets]


def put_back(hub, vid: str, stored, sent) -> list:
    """The widgets ``sent`` for the view ``vid`` by somebody who was told them so (:func:`told`), with each of its ``stored`` pictures in the
    place of its mark. Where it stands is theirs to change; one with anything else changed, or not on the view, is left as it was sent."""
    if not isinstance(sent, list) or not any(isinstance(w, dict) and w.get("closed") for w in sent):
        return sent
    held: dict[str, list[dict]] = {}
    for w in stored if isinstance(stored, list) else []:
        if _keeps(w):
            held.setdefault(_mark(hub, vid, w), []).append(w)
    for w in sent:
        if _keeps(w) and held.get(mark := _mark(hub, vid, w)):   # there already
            held[mark].pop()

    def back(w):
        if not isinstance(w, dict) or not isinstance(w.get("closed"), str) or not held.get(w["closed"]) or \
                {k: v for k, v in w.items() if k != "grid"} != {"kind": "picture", "title": NOT_OPEN, "closed": w["closed"]}:
            return w
        was = held[w["closed"]].pop(0)
        return {**{k: v for k, v in was.items() if k != "grid"}, **({"grid": w["grid"]} if w.get("grid") else {})}
    return [back(w) for w in sent]


def _keeps(w) -> bool:
    return isinstance(w, dict) and w.get("kind") == "picture" and isinstance(w.get("picture"), str)


def _mark(hub, vid: str, w: dict) -> str:
    return hub.track.seal(f"picture:{vid}:{w['picture']}@{w.get('version') or ''}")[:16]


def at_version(hub, member: dict, ref: str, version: int | None, space: str | None = None) -> dict | None:
    """The picture ``ref`` for a view that keeps its ``version``: its title, what it asks for and what draws it as they were then, and the place
    it is kept in now, from which it draws also where another space lists it. ``version`` None: the view follows it. ``space``: the one the view
    is of. None: nothing is shown (:func:`_version`). A
    drawing's code follows the drawing: the version of it in force."""
    then = _version(hub, member, ref, version, space)
    if then is None:
        return None
    now, rt = hub.read_record(member, ref), hub.record_type(ref.partition("/")[0])
    hidden = {f["path"] for f in visibility.hidden_fields(hub, member, rt, where=ref)}
    kept = {k: then[k] for k in ("title", *DRAWN_FROM) if then.get(k) not in (None, "", []) and k not in hidden}
    if "data" in kept:
        kept["data"] = places_told.told(hub, member, now["id"], kept["data"])
    return {**{k: v for k, v in now.items() if k not in ("title", *DRAWN_FROM)}, **kept}


def look(hub, member: dict, rt, rec: dict, code: drawings.Code | None = None) -> Look:
    """The picture ``rec`` (as ``member`` may read it), its data answered for them now. ``code``: what draws it when that is not saved yet."""
    if not rec.get("data"):
        return Look(why="It asks for nothing that you may read.")
    try:
        asked = requests(rec)
    except RequestError as exc:   # kept by an older Nova, which read it another way
        return Look(why=f"What it asks for cannot be read: {'; '.join(exc.problems)}.")
    out = Look(data_request.run(hub, member, asked, home(rt, rec)))
    ref = schema.ref_of(rec.get("drawing"))
    if ref or code:
        out.code = code or drawings.runs(hub, member, ref)
    else:
        out.chart = rec.get("chart") if rec.get("chart") in CHARTS else ""
    refused = [f"{a.request.name}: {a.problem}" if len(asked) > 1 else a.problem for a in out.answers if a.problem]
    if refused:
        out.why = f"It cannot be drawn for you: {'; '.join(refused)}."
    elif ref and out.code is None:
        out.why = drawings.why_not(hub, member, ref)
    elif lacks := lacking(asked, out.chart, out.code, {a.request.name: a.columns for a in out.answers}):
        out.why = f"It cannot be drawn: {'; '.join(lacks)}."
    return out


def on_a_move(hub, member: dict, recs: list[dict], space: dict) -> list[str]:
    """What going to ``space`` means for these pictures, in the question before the move (``nova/move_words.py``): what whoever may open one
    there sees, what it draws from then on, and for whom its code runs. That is the approval's to say, not the place's: it is given for
    the whole organization, so a move neither takes it away nor asks for it again."""
    one, there = len(recs) == 1, hub.title(space)
    asked = [r for r in recs if _asks_here(r)]
    codes = {ref for r in recs if (ref := schema.ref_of(r.get("drawing"))) and drawings.may_open(hub, member, ref)}
    waits = [ref for ref in codes if drawings.in_force(hub, member, ref) is None]
    its = "its" if one else "their"
    shown = [f"{its} title{'' if one else 's'}", *([f"the words that say what {'it' if one else 'they'} should show"] if any(r.get("about") for r in recs) else []),
             *([f"the code that draws {'it' if one else 'them'}"] if codes else [])]
    who = f"Whoever may open the picture “{hub.title(recs[0])}” in {there}" if one else f"{len(recs)} pictures go there. Whoever may open them in {there}"
    out = [f"{who} sees {' and '.join(x for x in (', '.join(shown[:-1]), shown[-1]) if x)}."]
    if asked:
        out.append(f"{'It draws' if one else 'They draw' if len(asked) == len(recs) else 'Some of them draw'} what is kept in {there} from then on.")
    if codes and len(waits) < len(codes):
        out.append(f"{'The' if not waits else 'Some of the'} code is approved for the whole organization, so it runs there at once.")
    if waits:
        out.append(f"{'The' if len(waits) == len(codes) else 'The other'} code is not approved: until a policy owner approves it, only its writer has the drawing, "
                   "and others see the data alone.")
    return [*out, *(said for r in recs for said in _shown_elsewhere(hub, member, r, there, "It" if one else f"“{hub.title(r)}”"))]


def _shown_elsewhere(hub, member: dict, rec: dict, there: str, it: str) -> list[str]:
    """What the question says of the spaces that show a picture it is not kept in: each that lists it goes on doing so, and each other one
    that has it on a tab (the one it leaves, as a rule) shows it there only while it lists it. Only spaces ``member`` may open are named."""
    from .hub import _and
    ref, what = f"{rec['resourceType']}/{rec['id']}", "it" if it == "It" else it
    listed = hub.spaces_listing(member, ref)[0]
    listing = {f"{x['space']['resourceType']}/{x['space']['id']}": x["space"] for x in listed}
    own = home(hub.record_type(rec["resourceType"]), hub.records.read(rec["resourceType"], rec["id"]))
    out = []
    if listing:
        named = _and([f"“{hub.title(s)}”" for s in listing.values()])
        out.append(f"{named} {'lists' if len(listing) == 1 else 'list'} {what} too, and {'goes' if len(listing) == 1 else 'go'} "
                   f"on showing it, to those alone who may open it in {there}.")
    for space in sorted(_spaces_with_a_tab(hub, member, ref) - {own, *listing}):
        named = f"“{hub.title(hub.face_of(member, hub.records.read(*space.split('/', 1))))}”"
        out.append(f"{it} is on a tab of {named}, which shows it only while {named} lists it.")
    return out


def _spaces_with_a_tab(hub, member: dict, ref: str) -> set[str]:
    """The spaces ``member`` may open one of whose views, one they may open too, has the picture on it."""
    found = {}
    for row in hub.db.records.find({"view_in": {"$ne": None}, "data.meta.deleted": None}, fields=["data", "view_in"]):
        rec = hub._view_in_force(row["data"])
        if rec and any(_keeps(w) and w["picture"] == ref for w in rec.get("widgets") or []):
            found.setdefault(row["view_in"], []).append(hub._def_of_row("view", hub._view_row_of(rec)))
    return {space for space, views in found.items() if hub.views_open_to(member, views)}


def _asks_here(rec: dict) -> bool:
    try:
        return any(q.place == data_request.HERE for q in requests(rec))
    except RequestError:
        return False


def lacking(asked: list[Request], chart: str, code, columns: dict[str, list]) -> list[str]:
    """What the data does not give the chart or the drawing, in words."""
    if code is not None:
        return drawings.lacking(code.needs, columns)
    first, cols = asked[0], columns[asked[0].name]
    if not chart:
        return []
    out = [] if any(c.kind == "number" and not c.many for c in cols) else ["a chart needs a number: add a total, or a column that holds one"]
    if chart == "lines" and not first.by:
        out.append("a line needs one number for each step along it: say what its totals are by (due:month)")
    return out


def lacks(hub, member: dict, rec: dict, needs: list[dict]) -> list[str]:
    """Which of the columns a drawing ``needs`` the picture ``rec`` does not give it, in words. Empty where ``member`` may not be told
    what its data is."""
    try:
        return drawings.lacking(needs, {q.name: data_request.shape(hub, member, q) for q in requests(rec)})
    except RequestError:
        return []


def problems(hub, member: dict, rt, rec: dict, before: dict | None = None) -> list[str]:
    """What is wrong with a picture as it would be written, in words for its writer: what it asks for cannot be read or answered, or does
    not give what draws it all that needs. Judged only when one of those changes, so that a picture which asks for what its reader
    may not see can still be given another title by them."""
    if before is not None and all(rec.get(k) == before.get(k) for k in DRAWN_FROM):
        return []
    try:
        asked = requests({**rec, "data": places_told.told(hub, member, str(rec.get("id") or ""), rec.get("data"))})   # what is wrong is said to them
    except RequestError as exc:
        return exc.problems
    out, columns = [], {}
    for q in asked:
        where = f"{q.name}: " if len(asked) > 1 else ""
        if q.place == data_request.HERE and home(rt, rec) is None:
            out.append(f"{where}it is kept in no record, so its place is not {data_request.HERE}: say {data_request.EVERYWHERE}, or a record")
        elif not data_request.may_open(hub, member, q.place):
            out.append(f"{where}{data_request.NO_PLACE}")
        try:
            columns[q.name] = data_request.shape(hub, member, q)
        except RequestError as exc:
            out += [where + p for p in exc.problems]
    ref = schema.ref_of(rec.get("drawing"))
    code = drawings.runs(hub, member, ref) if ref else None
    if not out and (code or not ref):   # a drawing that does not run for its writer yet is judged when it does
        out += lacking(asked, "" if ref else rec.get("chart") or "", code, columns)
    return out
