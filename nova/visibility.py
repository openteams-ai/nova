"""What a member may see of a run and of the track.

Records are guarded per data class, but a workflow copies record data into its run: a draft note in a step's output,
a transcript in a run's input, lab values in an event. So step data carries the data classes its step read:

* a task or gate step carries the classes in its ``context``, plus those of the step it reviews (transitively);
* an automation, a run's input, and an event that starts workflows carry every class the workflow reads.

A member sees step data only if they may read every class it carries. An agent sees less: only the data of the steps whose work
it may take, and of those its own steps name whole in their ``context`` (``Viewer._agent_steps``), whatever classes the rest
carry. One run may have an agent that reads the organization's documents and another that searches the web, and what the first
found must not reach the second through the run, the track or a work item. An automation is nobody's work, so its parameters are
no agent's to see. Everything else about the run (who did what,
when, because of what) stays visible: that is the audit, and it holds no record content. Signatures stay visible.

A field may have a data class of its own (``data_class`` on the field: a visit's reason is restricted, its time is
not). The type's class says who sees the record exists, lists it and creates it; the field's class says who sees
and sets that value. Every path that hands a record to a member goes through ``redact`` (the hub's reads, searches,
history, chart; the pages, lists, calendar, exports, MCP, the API, an agent's context): a field the member may not
read is left out, never blanked, so nothing says it holds a value. ``guard_write`` refuses a member who sets or
changes a field they may not write, and keeps its stored value when their write leaves it out. A record's title and
facts never use such a field, for anyone (titles travel: notices, pickers, the track).

A link follows the access of the record it goes to (#763). Whatever hands out a value that may name a record, in whatever form and however
deep, hands out ``told(hub, member, value)``: without what names one that its reader may not open. What they save of it is put back beside
that (``put_back``, in ``Hub.update_record``).

An input of a run's start form may hold the value of such a field: its default reads it, a change of the record fills it, or the
workflow writes it there (``input_classes``, worked out from the workflow version when it is shown). It is kept as the field is:
the input itself (whoever typed it still sees it), a task, gate or wait that is given it, and what an automation given it says.

A block that takes the record (``nova/protocols.py``) is given the fields its protocol names. What it answers and says is kept as
those fields are, and as the record is (``block_classes``).

An organization's own action (``own.<id>``) is code that may print or raise any value it was given. So its log, its
traceback, its error and its parameters are for those who read every scheme it was given a value from
(``own_action_classes``, worked out when they are shown). That it ran or failed, its version, its code's hash and the names
of what it wrote are for whoever sees the step.
"""

from __future__ import annotations

import contextlib
import contextvars
import copy
import difflib
import json
import re

from . import acting
from . import field_lines
from . import field_schemes
from . import markup
from . import ot
from . import schema
from . import space_starts
from .actions import PREFIX as OWN
from .actions import asked_schemes, id_of
from .notices import STEP as HIDDEN_STEP   # how a step is named to somebody it is kept from
from .people import MEMBER_SCHEME
from .permissions import EVERYWHERE
from .person_paths import reaches
from .workflows import TEMPLATE, Step, Workflow


# ------------------------------------------------------------------------------------------------ fields
def _sees_all(member: dict | None) -> bool:
    return bool(member) and member.get("kind") == "automation"  # the hub itself, a workflow step, an import


def hidden_fields(hub, member: dict | None, rt, *, write: bool = False, where=None, reach=None) -> list[dict]:
    """The fields of ``rt`` the member may not read (or, with ``write``, change): by the field's own data class, and by what
    the permission specification says of it (``nova/field_lines.py``). ``where``: the record, or its ``Type/id``, whose space
    says which specification holds; None, no record is known, and a field that any space of theirs closes is closed;
    ``field_lines.SOMEWHERE``, only one that every space of theirs closes."""
    if rt is None or _sees_all(member):
        return []
    action = "edit" if write else "view"
    ok: dict[str, bool] = {}
    out = []
    moved = field_schemes.moved(hub, rt)   # (who reads those is the specification's to say, below)
    for f in field_lines.own_classed(hub, rt):
        if f["name"] in moved:
            continue
        dc = f["data_class"]
        if dc not in ok:
            ok[dc] = bool(member) and hub.allowed(member, action, ("scheme", dc))
        if not ok[dc]:
            out.append(f)
    said = field_lines.hidden(hub, member, rt, write=write, where=where, reach=reach)
    return out + [f for f in said if f not in out] if said else out


def may_field(hub, member: dict | None, rt, f: dict, *, write: bool = False, where=None) -> bool:
    """Whether the member may read (``write``: change) the field ``f`` of ``rt``, as :func:`hidden_fields` has it. That they
    may read or edit the record is asked of the record as a whole."""
    if rt is None:   # no record and no type is at hand: the field's own data class
        dc = f.get("data_class")
        return not dc or _sees_all(member) or (bool(member) and hub.allowed(member, "edit" if write else "view", ("scheme", dc)))
    return all(x["name"] != f["name"] for x in hidden_fields(hub, member, rt, write=write, where=where))


def sees(hub, member: dict | None, rt, where=None):
    """Whether the member may read a field of a record of type ``rt``, as a function of the field: they may read the type's
    records, and what is kept at the field's place (``fields_at``). ``where``: as :func:`hidden_fields` has it."""
    if _sees_all(member):
        return lambda f: True
    if not member or not hub.may_read(member, rt.id):
        return lambda f: False
    gone = {f["name"] for f in hidden_fields(hub, member, rt, where=where)}
    return lambda f: not any(g["name"] in gone for g in fields_at(rt, f["path"]))


def _drop(value, parts: list[str]):
    """``value`` without what is at ``parts``; a list or object emptied by it goes too (None: nothing is left)."""
    if not parts:
        return None
    head, rest = parts[0], parts[1:]
    if isinstance(value, dict):
        if head not in value:
            return value
        out = dict(value)
        sub = _drop(out[head], rest)
        if sub is None:
            out.pop(head)
        else:
            out[head] = sub
        return out or None
    if isinstance(value, list):
        if head == "*":
            idx = list(range(len(value)))
        elif head.isdigit() and int(head) < len(value):
            idx = [int(head)]
        else:
            return value
        out = list(value)
        for i in idx:
            out[i] = _drop(out[i], rest) if rest else None
            if out[i] is None and rest:
                out[i] = {}  # an emptied entry keeps its place: the next one stays where it is
        if not rest:
            out = [x for i, x in enumerate(out) if i not in idx]
        return None if all(x in ({}, [], None) for x in out) else out
    return value


def strip(rec: dict, fields: list[dict]) -> dict:
    """A copy of ``rec`` without these fields' values."""
    out = rec
    for f in fields:
        top = f["path"].split(".")[0]
        if top in out:
            out = dict(out)
            sub = _drop(out[top], f["path"].split(".")[1:])
            if sub is None:
                out.pop(top)
            else:
                out[top] = sub
    return out


def from_files(hub, member: dict | None, rt) -> list[dict]:
    """The fields of ``rt`` filled with a file's words (``from_file``) when the member is an agent answered by a model
    off the premises that the organization has not let read files (``Hub.kept_from_files``): a file's words stay here,
    as the file does."""
    if rt is None or not member or member.get("kind") != "agent":
        return []
    got = [f for f in (*rt.fields, *field_lines.gone(hub, rt)) if f.get("from_file")]
    return got if got and hub.kept_from_files(member) else []


def redact(hub, member: dict | None, rec: dict | None, *, reach=None, hidden: list[dict] | None = None) -> dict | None:
    """What the member may see of a record: without the fields whose data class they may not read, without the words
    of its files for an agent answered off the premises (:func:`from_files`), without what a restriction of its
    subject withholds from them (``nova/restrictions.py``: a record it masks becomes a stub saying so,
    ``meta.withheld``), and nothing at all of a record out of their reach (``nova/reach.py``: the member is not in the
    scope it falls under; a stub that says nothing of the record, ``meta.withheld.scope``). ``reach``: the member's
    :class:`~nova.reach.Reach`, when the caller has one for the lot. ``hidden``: the fields it takes out, when the caller has
    them for the lot (the versions of one record: its type's hidden fields are the same in each)."""
    if not rec or not isinstance(rec, dict):
        return rec
    rt = hub.record_type_for_reading(rec.get("resourceType") or "")
    if hidden is None:
        hidden = hidden_fields(hub, member, rt, where=rec, reach=reach) + from_files(hub, member, rt)
    out = strip(rec, hidden) if hidden else rec
    out = _unread_versions(hub, member, rt, rec, out)
    out = hub.restrictions.apply(member, out) if hasattr(hub, "restrictions") else out
    reach = reach or hub.reach(member)
    # asked of the record whole: the field that names its scope may be one the member's data class hides
    if reach.keeps_from(rec):
        return reach.stub(rec)
    out = _original_told(hub, member, _places_told(hub, member, rt, out), reach)
    return _pictures_told(hub, member, rt, _open_rows(hub, member, rt, without_limited(hub, rt, out, reach), reach))


def _unread_versions(hub, member: dict | None, rt, rec: dict, out: dict) -> dict:
    """Where an old version of the type can't be read, nothing says who read a field it may have had: what a record holds under no field
    of the type is then shown only to one who reads every limited field of the record."""
    if rt is None or _sees_all(member) or not any(f.get("unread") for f in field_lines.gone(hub, rt)):
        return out
    if field_lines.guarded(hub, rt) and not hidden_fields(hub, member, rt, where=rec):
        return out
    known = schema.RESERVED | {f["path"].split(".")[0] for f in (*rt.fields, *field_lines.gone(hub, rt))}
    return {k: v for k, v in out.items() if k in known}


# ---------------------------------------------------------------- what a record says of one that a limit keeps from its reader
_GONE = object()


def references_ahead(hub, recs: list[dict], reach) -> None:
    """Reads what limits there are on all that ``recs`` refer to, in one query, before each of ``recs`` is told to somebody."""
    if reach.limited_somewhere():
        refs = {ref for r in recs if r and (rt := hub.record_type_for_reading(r.get("resourceType") or "")) for _, ref in schema.links(rt, r)}
        reach.ahead([{"resourceType": t, "id": rid} for t, _, rid in (ref.partition("/") for ref in sorted(refs))])


def without_limited(hub, rt, rec: dict, reach) -> dict:
    """``rec`` without what refers to a record that a limit keeps from the reader: a field that does reads as one nobody filled in, a list is
    without that item and a table without that row. Nothing says so, since that record is not there for them, and what they save is put back
    beside it (:func:`put_back`)."""
    if rt is None or not reach.limited_somewhere():
        return rec
    references_ahead(hub, [rec], reach)
    return _less_referring(hub, rt, rec, reach.limit_kept_from)


def _less_referring(hub, rt, rec: dict, shut) -> dict:
    """``rec`` without what its reference fields and tables say of a record that is ``shut``."""
    for path, f in _referring(hub, rt):
        value = schema.first(rec, path)
        told = _less(f, value, shut)
        if told is _GONE:
            rec = strip(rec, [{"path": path}])
        elif told != value:
            rec = schema.put(rec, path, told)
    return rec


def _referring(hub, rt) -> list[tuple[str, dict]]:
    """Where a record of the type refers to others: the path of each value that holds a reference, or lists of them however deep, with its field.
    Not what a picture asks for: the place each request names is told, and the request is there (:func:`_places_told`)."""
    from . import places_told
    out, apart = {}, places_told.held_in(rt)
    for f in sorted((f for f in field_lines.with_gone(hub, rt) if f["type"] in ("table", "reference")), key=lambda f: f["type"] != "table"):
        path = f["path"].split(".")[0] if f.get("with") else f["path"].partition(".*")[0]
        if path != apart and not any(path == p or path.startswith(f"{p}.") for p in out):
            out[path] = f
    return list(out.items())


def _less(f: dict, value, shut):
    """``value`` without what refers to a record that is ``shut`` (``_GONE``: that is all it was)."""
    if isinstance(value, list):
        return [y for x in value if (y := _less_item(f, x, shut)) is not _GONE]
    if f["type"] == "table" or not isinstance(value, (dict, str)):
        return value
    if ref := _named(value):
        return _GONE if shut(ref) else value
    return {k: y for k, x in value.items() if (y := _less(f, x, shut)) is not _GONE} if isinstance(value, dict) else value


def _less_item(f: dict, x, shut):
    if f["type"] != "table" or not isinstance(x, dict):
        return _less(f, x, shut)
    cols = f.get("columns") or []
    if f.get("unread"):   # a cell under no column that is known may be a reference, and of a column that said what its row is about
        known = {c["name"] for c in cols}
        cols = [*cols, *({"name": k, "path": k, "type": "reference"} for k in x if k not in known)]
    row = row_shown(cols, x, shut)
    return _GONE if row is None else row


# ---------------------------------------------------------------- a reference, as it is told to somebody who may not open the record it names
NOT_SHOWN = "Not shown"   # what stands for a record its reader may not open, where something has to: a cell of a view, a link in a sentence


class Shut:
    """``shut(ref)``: whether ``ref`` is a record that the member may not open, whatever keeps it from them. ``shut.about(ref)``: whether words about it are
    kept from them: that, or a directive of its subject withholds some of its file from them, which they open without that. Each is asked once."""

    def __init__(self, hub, member: dict | None, reach=None):
        self.hub, self.member, self.reach, self._shut, self._about = hub, member, _memo(hub, member, reach), {}, {}

    def ahead(self, refs) -> None:
        """Reads what will be asked of all these together (``Reach.ahead``)."""
        self.reach.ahead([{"resourceType": t, "id": i} for t, _, i in (r.partition("/") for r in dict.fromkeys(refs))])

    def __call__(self, ref: str) -> bool:
        if ref not in self._shut:
            from .views_access import may_open
            kind = ref.partition("/")[0]
            self._shut[ref] = kind not in self.hub.member_types() and self.hub.record_type_for_reading(kind) is not None if self.member is None else \
                not may_open(self.hub, self.member, ref, self.reach)
        return self._shut[ref]

    def about(self, ref: str) -> bool:
        if ref not in self._about:
            self._about[ref] = self(ref) or _closed(self.hub, self.member, ref, self.reach)
        return self._about[ref]


def shut_to(hub, member: dict | None, reach=None) -> Shut:
    """What is closed to the member (:class:`Shut`)."""
    return Shut(hub, member, reach)


def told(hub, member: dict | None, value, reach=None, *, shut=None):
    """``value`` (a record, an answer, lists and objects of them, however deep) as it is handed to the member: without what names a record they
    may not open. The one question for every place that writes a reference out, in any of its forms: an object with a ``reference``, its bare
    ``Type/id``, an item of a list, a row of a table (:func:`row_shown`), a ``[[link]]`` in a formatted text (:func:`text_told`). A field that
    holds one is not there, and a list is without that item, with nothing that says so. None where ``value`` is that and no more. What somebody
    who was handed it so saves is put back beside what they were not shown (:func:`put_back`). ``shut``: another rule than the member's own, for
    whom the organization serves (``Portal._not_theirs``)."""
    if shut is None and _sees_all(member) or value in (None, "", [], {}):
        return value
    if shut is None:
        shut = shut_to(hub, member, reach)
        shut.ahead(_refs_deep(value))
    out = _told(hub, value, shut)
    return None if out is _GONE else out


def _told(hub, v, shut, rt=None):
    """``v`` without what names a record that is ``shut`` (``_GONE``: that is all it was). ``rt``: the type of the record it is of."""
    if isinstance(v, str):
        return _GONE if _named(v) and shut(v) else text_told(hub, rt, v, shut)
    if isinstance(v, (list, tuple)):
        return [y for x in v if (y := _told_item(hub, x, shut, rt)) is not _GONE]
    if not isinstance(v, dict):
        return v
    if (own := hub.record_type_for_reading(str(v.get("resourceType") or ""))) is not None:
        v, rt = _less_referring(hub, own, v, shut), own
    elif ref := _named(v):
        if shut(ref):
            return _GONE
        if set(v) > {"reference"} and getattr(shut, "about", shut)(ref):   # (words kept beside it are about it: a pin's)
            return {"reference": ref}
    return {k: y for k, x in v.items() if not (_named(k) and shut(k)) and (y := _told(hub, x, shut, rt)) is not _GONE}


def _told_item(hub, x, shut, rt=None):
    """An item of a list: one that names such a record beside its own words is about that record, and goes whole. (A record is not: it only refers to it.)"""
    if isinstance(x, dict) and not x.get("resourceType") and any((ref := _named(y)) and shut(ref) for y in x.values()):
        return _GONE
    return _told(hub, x, shut, rt)


_AWAY = f"[[{NOT_SHOWN}]]"


def text_told(hub, rt, text: str, shut, as_long: bool = False) -> str:
    """A formatted text, in which each ``[[link]]`` to a record that is ``shut`` reads "Not shown": a sentence is not silently without a word.
    ``rt``: the type of the record it is in, by which a link's title is looked up (``Hub.mention_ref``). ``as_long``: in as many characters as the link."""
    if "[[" not in text:
        return text

    def one(m):
        if not (ref := hub.mention_ref(rt, m.group(1).strip())) or not shut(ref):
            return m.group(0)
        n = ot.u16len(m.group(0)) - 4
        return f"[[{NOT_SHOWN.ljust(n, '·')[:n]}]]" if as_long else _AWAY
    return markup.MENTION.sub(one, text)


def put_back(hub, member: dict | None, rt, before: dict, after: dict, names=(), only: str | None = None) -> dict:
    """``after``, sent by a member who was handed ``before`` without what names a record they may not open (:func:`told`), with that as it was and in its
    place: they can't take out what they were not shown. A field that holds one value they fill in themselves holds what they chose. ``names``: the
    top-level keys that they sent; whoever collects it (:func:`saver_told`) is told of each of these that kept something (:func:`_is_said`).
    ``only``: this top-level key, and no other."""
    if _sees_all(member):
        return after
    reach = _memo(hub, member, None)
    shut, held, done = shut_to(hub, member, reach), {}, set()
    for path, f in _referring(hub, rt) if only is None else [(p, f) for p, f in _referring(hub, rt) if p.partition(".")[0] == only]:
        whole, item = _as_seen(hub, member, rt, before, path, lambda v: v if (v := _less(f, v, shut)) is _GONE else _told(hub, v, shut, rt),   # noqa: B023
                               lambda x: x if (x := _less_item(f, x, shut)) is _GONE else _told_item(hub, x, shut, rt))   # noqa: B023 - called at once
        was, sent = schema.first(before, path), schema.first(after, path)
        if was not in (None, "", [], {}) and (kept := _back(was, sent, whole, item)) != sent:
            after, held[path.partition(".")[0]] = schema.put(after, path, kept), f
        done.add(path)
    for key, was in before.items():
        if key in schema.RESERVED or key in done or only not in (None, key) or was in (None, "", [], {}):
            continue
        sent = after.get(key)
        if (kept := _back(was, sent, *_as_seen(hub, member, rt, before, key, lambda v: _told(hub, v, shut, rt), lambda x: _told_item(hub, x, shut, rt)))) != sent:
            after = {**after, key: kept}
            held.setdefault(key, next((f for f in rt.fields if f["path"].partition(".")[0] == key), None))
    if held and (tell := _SAVER.get()) is not None:
        tell += [f"{rt.id}.{f['name']}" for key, f in held.items() if key in names and f and _is_said(f, schema.first(before, f["path"]), shut, reach)]
    return after


def _as_seen(hub, member, rt, before: dict, path: str, whole, item) -> tuple:
    """``whole`` and ``item`` for what a picture asks for and a view lists, which say by words of their own that something there is not open
    to their reader (:func:`_pictures_told`, :func:`_places_told`): what they say so was shown to them, so it is theirs to move or take out, and
    what was said so is as it was in what is shown here (:func:`rows_put_back`)."""
    from . import pictures, places_told
    if path != places_told.held_in(rt):
        return whole, item
    rid = str(before.get("id") or "")

    def seen(v: list) -> list:
        shown = places_told.told(hub, member, rid, _pictures_told(hub, member, rt, {"id": rid, "widgets": v})["widgets"])
        shown = [y for x in shown if (y := item(x)) is not _GONE]
        if _is_view(rt):
            shown = pictures.put_back(hub, rid, v, shown)
        return places_told.put_back(hub, rid, v, shown)
    return (lambda v: seen(v) if isinstance(v, list) else whole(v)), (lambda x: next(iter(seen([x])), _GONE))


def _back(was, sent, whole, item):
    """What is kept of the value ``sent`` by somebody who was handed ``whole(was)`` in place of ``was``: ``item(x)`` for an item of a list."""
    told = whole(was)
    if told == was or sent == was:
        return sent
    empty = (None, "", [], {})
    if _bare(sent) == _bare(told) or sent in empty and (told is _GONE or told in empty):
        return was
    if isinstance(was, list) and isinstance(sent or [], list):
        return _rows_back(was, sent or [], whole, item)
    if isinstance(was, dict) and isinstance(sent or {}, dict) and told is not _GONE:
        sent = sent or {}
        kept = {k: _back(x, sent.get(k), whole, item) for k, x in was.items() if whole(x) != x}
        return {**sent, **{k: x for k, x in kept.items() if x is not None or k in sent}}
    if isinstance(was, str) and isinstance(sent, str) and isinstance(told, str):
        return _links_back(was, told, sent)
    return sent


def _bare(v):
    """A value with each reference in it as its bare ``Type/id``: a form and a tool send it so, where the record holds an object."""
    if isinstance(v, dict):
        return v["reference"] if isinstance(v.get("reference"), str) else {k: _bare(x) for k, x in v.items()}
    return [_bare(x) for x in v] if isinstance(v, list) else v


def _rows_back(was: list, sent: list, whole, item) -> list:
    """The items ``sent`` with those of ``was`` that were not shown in their place, each after the one it stood after, and what was not shown of
    an item that was. An item is the one it equals, else the one of those left that it shares most with."""
    each = [(i, x, item(x)) for i, x in enumerate(was)]
    seen = [z for z in each if z[2] is not _GONE]
    at = _matched({i: _bare(y) for i, _, y in seen}, [_bare(s) for s in sent])   # where each of ``was`` is in ``sent``
    out = list(sent)
    for i, x, y in seen:
        if i in at and y != x:
            s = sent[at[i]]
            if isinstance(x, dict) and isinstance(s, dict):   # (a cell that only links to such a record)
                s = {**s, **{k: v for k, v in x.items() if k not in y and s.get(k) in (None, "", [], {})}}
            out[at[i]] = _back(x, s, whole, item)
    after: dict[int, list] = {}   # what goes after each of ``sent`` (-1: before them all)
    for i, x, y in each:
        if y is _GONE and x not in out:
            after.setdefault(next((at[j] for j in range(i, -1, -1) if j in at), -1), []).append(x)
    return [x for n in range(-1, len(out)) for x in ([out[n]] if n >= 0 else []) + after.get(n, [])]


def _matched(shown: dict, asked: list, at: dict | None = None) -> dict:
    """Where each item of ``shown`` (by its number) is in ``asked``: the one it equals, else the one of those left that it shares most with.
    ``at``: what is matched already."""
    at = dict(at or {})
    for n, s in enumerate(asked):
        if n not in at.values() and (i := next((i for i in shown if i not in at and shown[i] == s), None)) is not None:
            at[i] = n
    left, new = [i for i in shown if i not in at], [n for n in range(len(asked)) if n not in at.values()]
    if len(left) == len(new):
        return at | dict(zip(left, new))
    for n in new:
        if left and _shared(shown[(best := max(left, key=lambda i: _shared(shown[i], asked[n])))], asked[n]):   # noqa: B023 - called at once
            at[best] = n
            left.remove(best)
    return at


def keep_gone_cells(hub, member: dict, rt, before: dict, sent: dict, whole: bool = False) -> dict:
    """``sent``, a save's values, with what the rows of its tables hold under a column the type no longer has in the rows it sends back: a
    form or a tool names the columns there are, and the rest stays with its row. A row that sends such a column anew, as something other than
    what the member was shown of it, is refused, so that nobody learns what they aren't shown by sending it. What they aren't shown is put back
    as the rest of it is (:func:`put_back`). ``whole``: a workflow's write, which is of the record as held."""
    from .hub import Invalid
    told = None
    for f in rt.fields:
        if f["type"] != "table" or "*" in f["path"]:
            continue
        rows = schema.first(sent, f["path"])
        here = {c["name"] for c in f["columns"]}
        if not isinstance(rows, list) or not any(isinstance(r, dict) and set(r) - here for r in (*rows, *(schema.first(before, f["path"]) or ()))):
            continue
        told = (before if whole else redact(hub, member, before)) if told is None else told
        shown = [r for r in schema.first(told, f["path"]) or () if isinstance(r, dict)]
        bare = {i: _bare(r) for i, r in enumerate(shown)}
        asked = [_bare(r) if isinstance(r, dict) else r for r in rows]
        at: dict[int, int] = {}
        for n, row in enumerate(asked):   # whole first, then by the columns there are
            if (i := next((i for i in bare if i not in at and bare[i] == row), None)) is not None:
                at[i] = n
        cut = lambda row: {k: v for k, v in row.items() if k in here} if isinstance(row, dict) else row   # noqa: E731
        at = _matched({i: cut(r) for i, r in bare.items()}, [cut(r) for r in asked], at)
        was = {n: shown[i] for i, n in at.items()}
        out = []
        for n, row in enumerate(rows):
            if isinstance(row, dict):
                old = was.get(n) or {}
                if anew := sorted(k for k in set(row) - here if k not in old or _bare(old[k]) != _bare(row[k])):
                    raise Invalid(f"{f['label']}, row {n + 1}: {', '.join(anew)} {'is not a column' if len(anew) == 1 else 'are not columns'}")
                row = {**{k: v for k, v in old.items() if k not in here}, **row}
            out.append(row)
        sent = schema.put(sent, f["path"], out)
    return sent


def _shared(a, b) -> int:
    return sum(v not in (None, "") and b.get(k) == v for k, v in a.items()) if isinstance(a, dict) and isinstance(b, dict) else 0


def _links_back(was: str, told: str, sent: str) -> str:
    """A text saved by somebody who was handed ``told`` in place of ``was``: each link that reads "Not shown" there is the one that it was. Where they took
    one out or moved it, the others are told apart by the words around them."""
    stood = [m.group(0) for m, t in zip(markup.MENTION.finditer(was), markup.MENTION.finditer(told)) if t.group(0) == _AWAY]
    if sent.count(_AWAY) != len(stood):
        a, b = (re.split(rf"({re.escape(_AWAY)}|\s+)", x) for x in (told, sent))
        same = {i + n: j + n for i, j, size in difflib.SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks() for n in range(size)}
        now = {same[i]: link for i, link in zip([i for i, x in enumerate(a) if x == _AWAY], stood) if i in same}
        return "".join(now.get(j, x) for j, x in enumerate(b))
    links = iter(stood)
    return re.sub(re.escape(_AWAY), lambda _: next(links), sent)


# ---------------------------------------------------------------- what whoever saves a record is told of what was kept
_SAVER: contextvars.ContextVar[list | None] = contextvars.ContextVar("saver", default=None)


@contextlib.contextmanager
def saver_told():
    """Collects, for whoever saves something in this block (on a page, by the API or a tool), the fields that kept something they can't see, each as
    ``Type.field``: :func:`kept_said` is what they are told of it."""
    token = _SAVER.set([])
    try:
        yield _SAVER.get()
    finally:
        _SAVER.reset(token)


def kept_said(hub, fields) -> list[str]:
    """What somebody is told who saved ``fields`` (:func:`saver_told`), in which something was kept: that it was, and nothing about it, not how many either."""
    out = []
    for t, _, name in (str(x).partition(".") for x in dict.fromkeys(fields)):
        if (f := rt.field(name) if (rt := hub.record_type_for_reading(t)) is not None else None) is not None:
            out.append(f"A row you can't see was kept in “{f['label']}”." if f["type"] == "table" else f"What “{f['label']}” holds that you can't see was kept.")
    return out


def _is_said(f: dict, was, shut, reach) -> bool:
    """Whether whoever saves the field ``f`` is told that something was kept in it. A row of a table always; any other reference only where a page says
    that there is one: not to a record that a limit keeps from them, which is not there for them (:func:`not_there`)."""
    if f["type"] == "table":
        return any(isinstance(r, dict) and row_shown(f.get("columns") or [], r, shut) is None for r in was or ())
    return any(shut(ref) and not not_there(reach, ref) for ref in _refs_deep(was))


def _refs_deep(v) -> list[str]:
    """The records that a value names, however deep."""
    if ref := _named(v):
        return [ref]
    return [r for x in (v.values() if isinstance(v, dict) else v if isinstance(v, (list, tuple)) else ()) for r in _refs_deep(x)]


# ---------------------------------------------------------------- the rows of a table about a record the member may not open
def row_shown(cols: list[dict], row: dict, shut) -> dict | None:
    """A table's row as it is shown to someone who may not open the records for which ``shut(ref)`` is true. None where the row is about one
    of these (:func:`row_refs`), since its words are about that record; else the row, without the cell of a column that only links to one
    (``row_link``), and with nothing that says there is one. The one question for every place that shows a table's rows."""
    about = getattr(shut, "about", shut)
    if any(about(ref) for ref in row_refs(cols, row)):
        return None
    gone = {c["path"] for c in cols if c.get("row_link") and (ref := _named(schema.first(row, c["path"]))) and about(ref)}
    return {k: v for k, v in row.items() if k not in gone} if gone else row


def row_refs(cols: list[dict], row: dict) -> list[str]:
    """The records a table's row is about: what it refers to, or names whole (``Type/id``) in a text column, but for a column that says
    the row only links to its record (``row_link``)."""
    return [ref for c in cols if not c.get("row_link") for v in schema.get(row, c["path"])
            if (isinstance(v, str) or c["type"] == "reference") and (ref := _named(v))]


def rows_shown(hub, member: dict | None, cols: list[dict], rows: list, reach=None) -> tuple[list, bool]:
    """A table's rows as the member is shown them (:func:`row_shown`), and whether they are told that some were left out: not how many, and not of
    one about a record that a limit keeps from them, which is not there for them (:func:`not_there`)."""
    if _sees_all(member):
        return rows, False
    reach = reach or hub.reach(member)
    shut, out, told = shut_to(hub, member, reach), [], False
    for row in (r for r in rows if isinstance(r, dict)):
        if (shown := row_shown(cols, row, shut)) is not None:
            out.append(_told(hub, shown, shut))   # (nor a link to one in its words)
        elif not any(shut.about(ref) and not_there(reach, ref) for ref in row_refs(cols, row)):
            told = True
    return out, told


def kept_quiet(reach, refs) -> list[str]:
    """Those of ``refs``, which the member may not open, that a page may say there are, without naming them: not one that is not there for them."""
    return [ref for ref in refs if not not_there(reach, ref)]


def not_there(reach, ref: str) -> bool:
    """Whether a record the member may not open is one that is not there for them, so that nothing says of a list, a table or a number that it
    is without it: a limit keeps it from them (``nova/limits.py``)."""
    return reach.kept_by(ref) == "limit"


def unsaid(hub, member: dict | None, refs, at: str) -> set[str]:
    """Of the records ``refs``, those of which words about the record ``at``, made for ``member``, say nothing, not that there are any either: a
    limit keeps the member from them (:func:`not_there`). Words that nobody in particular is given (no member, or Nova's own automation) are
    read by everybody who opens ``at``: those that fewer may see than it (``Hub.kept_closer``)."""
    if not (member and member.get("id")) or member.get("kind") == "automation":
        return hub.kept_closer(refs, at)
    reach = hub.reach(member)
    return {ref for ref in refs if not_there(reach, ref)} if reach.limited_somewhere() else set()


def _named(value) -> str | None:
    """The record ``value`` is a reference to, or is the whole ``Type/id`` of."""
    return schema.ref_of(value) if isinstance(value, dict) else value if isinstance(value, str) and schema.REF_TEXT.fullmatch(value) else None


def _closed(hub, member: dict | None, value, reach) -> bool:
    """Whether ``value`` is a reference, or a text that is one's ``Type/id``, to a record the member may not open."""
    ref = _named(value)
    kind = ref.partition("/")[0] if ref else ""
    return bool(kind) and kind not in hub.member_types() and hub.record_type_for_reading(kind) is not None and (
        member is None or not hub.may_read(member, kind) or hub.kept_from(member, ref, reach=reach))


def _noted(rt) -> list[dict]:
    """The tables and objects of a type that only a workflow writes: a read may leave rows out of these, since nobody saves the rest back."""
    return [f for f in rt.fields if f["type"] in ("table", "object") and "*" not in f["path"]
            and schema.written_by(rt, f) == "workflow"] if rt is not None else []


def without_closed(hub, member: dict | None, f: dict, value, reach) -> tuple:
    """A field's value without the rows about a record the member may not open, and whether they are told that there are such rows; a row that stays is
    without a link to one (:func:`rows_shown`). An object's rows are the items of the lists it holds, however deep, each asked by the values beside each other in it."""
    if f["type"] == "table":
        return rows_shown(hub, member, f.get("columns") or [], value, reach) if isinstance(value, list) else (value, False)
    gone, reach = False, reach or hub.reach(member)

    def walk(v):
        nonlocal gone
        if isinstance(v, dict):
            return {k: walk(x) for k, x in v.items()}
        if not isinstance(v, list):
            return v
        kept = []
        for x in v:
            shut = [_named(y) for y in (x.values() if isinstance(x, dict) else [x]) if _closed(hub, member, y, reach)]
            if not shut:
                kept.append(x)
            elif not any(not_there(reach, ref) for ref in shut):
                gone = True
        return [walk(x) for x in kept]
    return walk(value), gone


def _open_rows(hub, member: dict | None, rt, rec: dict, reach) -> dict:
    """``rec`` without the rows about a record the member may not open, in what only a workflow writes; ``meta.rows_left_out`` names
    these fields, and not how many rows, so that what is handed out is never silently less. (A link left out of a row that stays is not said, nor a row
    about a record that a limit keeps from them.)"""
    left = []
    for f in [] if _sees_all(member) else _noted(rt):
        value = schema.first(rec, f["path"])
        kept, gone = without_closed(hub, member, f, value, reach)
        if kept != value:
            rec = schema.put(rec, f["path"], kept)
        if gone:
            left.append(f["name"])
    return {**rec, "meta": {**(rec.get("meta") or {}), "rows_left_out": sorted({*schema.rows_left_out(rec), *left})}} if left else rec


def _is_view(rt) -> bool:
    return rt is not None and rt.is_a(schema.VIEW_BASE)


def _pictures_told(hub, member: dict | None, rt, rec: dict) -> dict:
    """A view's record, with each picture the member may not open as one that is not open to them (``pictures.told``)."""
    if not _is_view(rt) or not rec.get("widgets"):
        return rec
    from . import pictures
    return {**rec, "widgets": pictures.told(hub, member, rec["id"], rec["widgets"])}


def _places_told(hub, member: dict | None, rt, rec: dict) -> dict:
    """The record of a picture or a view, with each place it names that the member may not open as one that is not open to them
    (``places_told.told``)."""
    from . import places_told
    at = places_told.held_in(rt)
    return {**rec, at: places_told.told(hub, member, str(rec.get("id") or ""), rec[at])} if at and rec.get(at) else rec


_ID = re.compile(r"\b[0-9a-f]{8,}", re.I)   # a word that is a record's id, or begins one


def less_of(rt, reach, text: str) -> list[str]:
    """The paths of the type's fields that hold what a reader may be handed a record without, where a search for ``text`` may find it by that:
    what only a workflow writes (:func:`_open_rows`), what a picture asks for and a view lists, which may name a place (:func:`_places_told`),
    and, where anything is limited, every table and, for a text with an id, every reference (:func:`without_limited`)."""
    from . import places_told
    some = [f["path"] for f in _noted(rt)] + ([at] if (at := places_told.held_in(rt)) else [])
    if rt is not None and reach.limited_somewhere():
        some += [path for path, f in _referring(reach.hub, rt) if f["type"] == "table" or _ID.search(text)]
    return list(dict.fromkeys(some))


def _original_told(hub, member: dict | None, rec: dict, reach) -> dict:
    """A copy as somebody is handed it: without what it was copied from (``schema.COPIED_FROM``) where they may not open that
    (``Hub.ref_told``), with nothing that says so. Nobody writes that field, so nothing is to be put back when they save."""
    ref = None if _sees_all(member) else schema.ref_of(rec.get(schema.COPIED_FROM))
    return {k: v for k, v in rec.items() if k != schema.COPIED_FROM} if ref and hub.ref_told(member, ref, reach) is None else rec


def rows_where(paths: dict[str, list[str]]) -> dict | None:
    """The database condition of the records that hold something at these paths (by type; :func:`less_of`); None when there are none."""
    some = [{"type": t, "$or": [{f"data.{p}": {"$nin": [None, [], {}]}} for p in ps]} for t, ps in paths.items() if ps]
    return {"$or": some} if some else None


def rows_whole(paths: list[str], rec: dict, shown: dict) -> bool:
    """Whether ``shown``, the stored ``rec`` as somebody is handed it, holds all that ``rec`` does at these paths."""
    return all(schema.first(rec, p) == schema.first(shown, p) for p in paths)


def rows_put_back(hub, member: dict | None, rt, before: dict, after: dict) -> dict:
    """``after`` as a member sends it who was handed the record without some rows (:func:`_open_rows`): a field that is as they were
    given it is as it was stored. A picture on a view that was not open to them is there as it was, and so is a place that a picture or a view names."""
    for f in [] if _sees_all(member) else _noted(rt):
        was, sent = schema.first(before, f["path"]), schema.first(after, f["path"])
        if was and sent != was and (sent or None) == (without_closed(hub, member, f, was, None)[0] or None):
            after = schema.put(after, f["path"], was)
    if _is_view(rt):
        from . import pictures
        after = {**after, "widgets": pictures.put_back(hub, before["id"], before.get("widgets"), after.get("widgets"))} if after.get("widgets") else after
    from . import places_told
    if (at := places_told.held_in(rt)) and after.get(at):
        after = {**after, at: places_told.put_back(hub, before["id"], before.get(at), after[at])}
    return after


def withheld(rec: dict | None) -> dict | None:
    """What a record handed out says is withheld from it at its subject's request: ``{"note", "whole", "fields"}``."""
    return ((rec or {}).get("meta") or {}).get("withheld") if isinstance(rec, dict) else None


def kept_by_reach(hub, member: dict | None, ref: str | None, reach=None) -> bool:
    """Whether the record ``ref`` is out of the member's reach: its space does not let them read its type, or a limit keeps them out
    (``nova/reach.py``). Apart from a subject's directive, which ``Hub.kept_from`` asks of together with this.
    ``reach``: the member's :class:`Reach` already built, for a caller that asks of many records in one pass (one
    Reach, and what it has read of the scopes, serves them all); it is for that member and that call only."""
    return bool(ref) and "/" in str(ref) and bool((reach or hub.reach(member)).keeps_from(ref))


_KEY_IN_WORDS = re.compile(r"(?<![\w-])[A-Za-z][A-Za-z0-9]{0,7}(?:-[0-9]{1,9})+(?![\w-])")   # a record's key, or its number


def _keys_in(value) -> list[str]:
    """What may be a record's key or number in ``value``: a text, or lists and objects of them."""
    if isinstance(value, str):
        return list(dict.fromkeys(_KEY_IN_WORDS.findall(value))) if "-" in value else []
    some = value.values() if isinstance(value, dict) else value if isinstance(value, (list, tuple)) else ()
    return list(dict.fromkeys(k for v in some for k in _keys_in(v)))


def _as_key(said: str) -> str:
    """A key as a record's row has it, whatever way it is written: ``doc-012`` is DOC-12."""
    code, _, n = said.partition("-")
    return f"{code.upper()}-{int(n)}" if n.isdigit() else said.upper()


_REF_IN_WORDS = re.compile(r"\b([A-Z][A-Za-z0-9]*)/([A-Za-z0-9][A-Za-z0-9_.-]*)")


def refs_in(words: str) -> set[str]:
    """What stands in a sentence as a reference does (``Type/id``), whether or not there is such a type."""
    return {m.group(0).rstrip("._-") for m in _REF_IN_WORDS.finditer(words)}


def only_names(value) -> bool:
    """Whether a value is a reference and no more (``Type/id``, or ``{"reference": ...}``), or a list of them, or nothing: it names records, and
    says nothing of what is in them."""
    if value in (None, ""):
        return True
    if isinstance(value, list):
        return all(map(only_names, value))
    if isinstance(value, dict):
        return set(value) == {"reference"} and only_names(value["reference"])
    return isinstance(value, str) and bool(_REF_IN_WORDS.fullmatch(value.strip()))


class KeptMemo:
    """A :class:`~nova.reach.Reach` that remembers each record it was asked about, for one page or one pass over many
    events (a record is read once, however many times it is named). Built where the pass starts; it lives no longer."""

    def __init__(self, reach):
        self.reach = reach
        self._asked: dict[str, str | None] = {}

    def __getattr__(self, name: str):
        """What it keeps nothing of is asked of the reach itself: it stands in for one wherever one is given (``Hub.may``)."""
        return getattr(self.reach, name)

    def kept_by(self, ref) -> str | None:
        if not isinstance(ref, str):
            return self.reach.kept_by(ref)
        if ref not in self._asked:
            self._asked[ref] = self.reach.kept_by(ref)
        return self._asked[ref]

    def keeps_from(self, ref) -> bool:
        return self.kept_by(ref) is not None


def _memo(hub, member, reach) -> KeptMemo:
    reach = reach or hub.reach(member)
    return reach if isinstance(reach, KeptMemo) else KeptMemo(reach)


def refs_named(hub, value, limited: bool | None = None) -> list[str]:
    """Every record of a type that falls under a scope named anywhere in ``value`` (a string, or lists and objects of
    them, their keys too): a whole reference (``Type/e8e5``, or a ``{"reference": ...}``) or one inside a
    sentence ("Made it Type/e8e5."). A type that falls under no scope is never out of anyone's reach, so it is not
    looked for (no lookup of types is made per word), unless anything here is limited (``limited``, where the caller knows): a record of
    any type may be. In the order first named."""
    from . import limits
    from .reach import plan_of
    scoped = hub.record_types_for_reading() if (limits.in_use(hub) if limited is None else limited) else plan_of(hub).scoped
    was = {old for old, new in hub.type_renames().items() if new in scoped} if scoped else ()   # what is history says the name it had
    out: dict[str, None] = {}
    if not scoped:
        return []

    def walk(v) -> None:
        if isinstance(v, str):
            if "/" not in v:
                return
            for m in _REF_IN_WORDS.finditer(v):
                if m.group(1) in scoped or m.group(1) in was:
                    out.setdefault(m.group(0).rstrip("._-"))
        elif isinstance(v, dict):
            for k, x in v.items():
                walk(k)
                walk(x)
        elif isinstance(v, (list, tuple)):
            for x in v:
                walk(x)

    walk(value)
    return list(out)


def names_kept(hub, member: dict | None, value, reach=None) -> bool:
    """Whether ``value`` names a record that is out of the member's reach (``kept_by_reach``): the one question to
    ask of any copy of record data made elsewhere (a run's input, a step's output or params, an event's data, a
    sentence a step says) before it is shown, counted or linked. A hub with no scope, and a member who reaches all
    of it, are never kept from anything."""
    reach = _memo(hub, member, reach)
    if reach.sees_all:
        return False
    return any(reach.keeps_from(ref) for ref in refs_named(hub, value, reach.limited_somewhere()))


def without_kept(hub, member: dict | None, value, reach=None):
    """``value`` without what names a record out of the member's reach. A string, or an object, that names one
    goes whole, with what sits beside it (a ``display`` next to the ``reference``, the ``title`` next to the
    ``project``: they are the record's words too); of a list, each item goes whole. ``None`` when all of it goes."""
    reach = _memo(hub, member, reach)
    if reach.sees_all:
        return value
    if isinstance(value, (list, tuple)):
        out = [x for x in value if not names_kept(hub, member, x, reach)]
        return out if out or not value else None
    return None if names_kept(hub, member, value, reach) else value


def scope_word(hub, member: dict | None, ref: str | None, reach=None) -> str:
    """What the scope type of the record ``ref`` is called, in lower case (``team``), for a sentence about a
    member who is not in it; "" when the record, or its scope, cannot be found. It never names the scope itself."""
    try:
        rtype, _, rid = str(ref or "").partition("/")
        rec = hub.records.read(rtype, rid) if rid else None
        scope = (reach or hub.reach(member)).scope_of(rec) if rec else None
        rt = hub.record_type_for_reading(scope.split("/", 1)[0]) if scope else None
        return schema.mid_sentence(rt.label) if rt is not None else ""
    except Exception:  # noqa: BLE001 - words for a refusal: never the reason for another
        return ""


def kept_words(hub, member: dict | None, ref: str | None, reach=None, *, you: bool = False) -> str:
    """Why work about a record is not for the member, as a sentence about them goes on: "may not open it", or "is not a member of this project"
    where it is kept in one that lists who works in it. For whoever may open it, and gives them work about it; ``you``: said to them."""
    reach = reach or hub.reach(member)
    if reach.kept_by(ref):
        return "may not open what it is about" if you else "may not open it"
    return f"{'are' if you else 'is'} not a member of this {scope_word(hub, member, ref, reach) or 'scope'}"


def reach_note(hub, member: dict | None, ref: str | None) -> str:
    """The line shown in place of a record's content when it is out of the member's reach, whatever keeps it from them."""
    return "You may not open the record this is about"


def shown(hub, member: dict | None, rt, fields: list[dict], where=None) -> list[dict]:
    """Of these fields, those the member may read: a column or a row of a field they may not read is left out, never
    shown empty (an empty cell would say nothing is there, or that something is)."""
    gone = {f["name"] for f in hidden_fields(hub, member, rt, where=where)}
    return [f for f in fields if f["name"] not in gone]


def hidden_keys(hub, member: dict | None, rtype: str, *, write: bool = False, where=None) -> set[str]:
    """The top-level keys of ``rtype`` the member sees nothing of (each field there is hidden from them); ``write``:
    those they may not write."""
    rt = hub.record_type_for_reading(rtype)
    hidden = hidden_fields(hub, member, rt, write=write, where=where)
    if not hidden:
        return set()
    gone = {f["name"] for f in hidden}
    seen = {f["path"].split(".")[0] for f in rt.fields if f["name"] not in gone}
    return {f["path"].split(".")[0] for f in hidden} - seen | {
        f["path"] for f in hidden if "." not in f["path"]}


def hides_path(hub, member: dict | None, rtype: str, path: str) -> dict | None:
    """The hidden field a filter or sort on ``path`` would look into, if any."""
    return looks_into(hidden_fields(hub, member, hub.record_type_for_reading(rtype)), path)


def looks_into(fields: list[dict], path: str) -> dict | None:
    """The first of ``fields`` that ``path`` is, is inside, or holds; None: none of them."""
    return next((f for f in fields if path == f["path"] or _inside(path, f["path"]) or _inside(f["path"], path)), None)


def _inside(path: str, outer: str) -> bool:
    a, b = path.split("."), outer.split(".")
    return len(a) > len(b) and all(x == y or "*" in (x, y) for x, y in zip(a, b))


def _at(rec, path: str):
    from .schema import get
    return get(rec, path)


def guard_write(hub, member: dict, rt, before: dict | None, after: dict) -> dict:
    """``after`` as it may be written by the member: a field they may not write keeps its stored value when they
    left it out, and is refused (Denied, naming it) when they set or changed it."""
    from .hub import Denied
    hidden = hidden_fields(hub, member, rt, write=True, where=before or after)
    if before and field_lines.of_type(hub, rt, write=True):   # one that goes to another space keeps to what that space says, too
        there = field_lines.Under(hub.reach(member).follows(after))
        hidden = hidden + [f for f in hidden_fields(hub, member, rt, write=True, where=there) if f not in hidden]
    # what a restriction withholds from them is not theirs to change (adding to the file is: it is withheld too)
    masked = hub.restrictions.mask(member, before) if before and hasattr(hub, "restrictions") else None
    if masked and masked["whole"]:
        raise Denied(f"{member.get('name') or member.get('id')} may not change this {schema.mid_sentence(rt.label)}: "
                     f"{hub.restrictions.note(masked['subject']).lower()}")
    if masked:
        hidden = hidden + [dict(f, data_class=hub.restrictions.note(masked["subject"]).lower()) for f in masked["fields"]]
    if not hidden:
        return after
    before = before or {}
    for f in hidden:
        old, new = _at(before, f["path"]), _at(after, f["path"])
        if new == old:
            continue
        if not [v for v in new if v not in (None, "", [], {})]:  # left out (or emptied by a view without it)
            after = _graft(after, before, f["path"].split("."))
            continue
        why = f"it is {f['data_class']}" if f.get("data_class") else "the permissions of its space say who changes it"
        raise Denied(f"{member.get('name') or member.get('id')} may not set {schema.mid_sentence(rt.label)} {f['label']} ({why})")
    return after


def _graft(after, before, parts: list[str]):
    """``after`` with ``before``'s value at ``parts`` put back (and what holds it, where ``after`` has none)."""
    if not parts or not isinstance(before, (dict, list)):
        return copy.deepcopy(before)
    head, rest = parts[0], parts[1:]
    if isinstance(before, dict):
        if head not in before:
            return after
        out = dict(after) if isinstance(after, dict) else {}
        out[head] = _graft(out.get(head), before[head], rest) if head in out else copy.deepcopy(before[head])
        return out
    if not isinstance(after, list):
        return copy.deepcopy(before)
    out = list(after)
    idx = range(len(before)) if head == "*" else [int(head)] if head.isdigit() else []
    for i in idx:
        if i >= len(before):
            continue
        while len(out) <= i:
            out.append({})
        out[i] = _graft(out[i], before[i], rest)
    return out


def step_classes(wf: Workflow, step: Step, held: dict[str, set[str]], _seen: set | None = None, *, on: bool = False) -> set[str]:
    """The classes that guard what a step answers; ``on``: those that go on with the answer to whatever reads it (of the fields the step was
    given, those a permission specification limits)."""
    # (an automation given an input kept in a scheme of its own is still seen: what it says is not, ``Viewer.own_missing``)
    seen = _seen if _seen is not None else set()
    if step.id in seen:
        return set()
    seen.add(step.id)
    if step.kind == "automation":
        return workflow_classes(wf)
    out = step_classes_own(step) | given_classes(wf, step, held) | set((held or {}).get(f"{'^' if on else '@'}{step.id}", ()))
    if step.review_of:
        try:
            out |= step_classes(wf, wf.step(step.review_of), held, seen, on=True)
        except KeyError:
            pass
    return out


def step_classes_own(step: Step) -> set[str]:
    """The data classes a step's own context reads (``record:<class>``); a ``file:<field>`` entry beside them reads a
    file of a record of one of these."""
    return step.schemes


def workflow_classes(wf: Workflow) -> set[str]:
    return {x for s in wf.steps for x in s.schemes}


def inputs_in(wf: Workflow, value) -> set[str]:
    """The inputs the placeholders in ``value`` read, also by way of a step that keeps one for later (``context.set``)."""
    out, seen, todo = set(), set(), [str(value)]
    while todo:
        for path in {m.group(1) for m in TEMPLATE.finditer(todo.pop())} - seen:
            seen.add(path)
            head, name = [*path.split("."), ""][:2]
            if head == "input":
                out |= {name} if name else {i["name"] for i in wf.inputs}
            todo += [str(s.params.get(name) if name else s.params) for s in wf.steps
                     if s.id == head and s.action == "context.set"]
    return out


def given_classes(wf: Workflow, step: Step, held: dict[str, set[str]]) -> set[str]:
    """The schemes of the inputs (``held``: ``input_classes``) a step is given, wherever it names them."""
    read = [step.params, [f.get("default") for f in step.fields], step.at, step.kind == "automation" and step.for_each,
            *("{{%s}}" % c for c in step.context)]
    return {c for name in inputs_in(wf, read) for c in held.get(name, ())} if held else set()


def input_classes(hub, wf: Workflow) -> dict[str, set[str]]:
    """The inputs that may hold the value of a field kept in a scheme of its own, each with those schemes: its ``default``
    reads the field, a change of the record fills it from the field (``Engine.on_record``), or ``new_record`` or a step writes
    it there. Read from the workflow as written, so it holds for runs already stored; what someone types into any other input
    can't be told apart. A name the record type no longer has counts as every scheme of the type."""
    out: dict[str, set[str]] = {k: set(v) for k, v in step_given(hub, wf).items()}   # its own: what was worked out is kept for the next
    if not wf.inputs:
        return out

    def typed(tid) -> list:  # the type and those under it, as a record of it may be
        return [rt for t in hub.of_base(str(tid or "")) if (rt := hub.record_type_for_reading(t)) is not None]

    def tie(names, types, path: str = "", among=None) -> None:
        found = among or [f for rt in types for f in fields_at(rt, path)] or [f for rt in types for f in (*rt.fields, *field_lines.gone(hub, rt))]
        for rt in types:
            for f in field_lines.guarded(hub, rt):
                if any(f["name"] == g["name"] for g in found):
                    for name in names:
                        out.setdefault(name, set()).add(f["data_class"])
    own, (change, _, of) = typed(wf.record), (wf.event or "").partition(":")
    for i in wf.inputs:
        m = TEMPLATE.fullmatch(str(i.get("default") or "").strip())
        if m and m.group(1).startswith("record.") and m.group(1) not in ("record.id", "record.resourceType"):
            tie({i["name"]}, own, m.group(1)[7:])
        if change.startswith("record.") and (filled := [f for rt in typed(of) for f in rt.fields
                                                        if f["path"].split(".")[0] == i["name"]]):
            tie({i["name"]}, typed(of), among=filled)
    for path, value in wf.new_record.items():
        tie(inputs_in(wf, value), own, path)
    for s in [*wf.steps, *wf.on_cancel]:
        p = s.params or {}
        ref = str(p.get("ref") or "{{run.record}}").replace(" ", "")
        of = {"record.update": wf.record if ref == "{{run.record}}" else ref.split("/")[0], "record.create": p.get("type"),
              "record.child": p.get("type"), "booking.book": p.get("type") or "Booking"}.get(s.action)
        types = of and (typed(of) or list(hub.record_types().values()))  # named by another step or field: of any type
        for t in (p, *p.values()) if types else ():
            for k, names in ((k, inputs_in(wf, v)) for k, v in t.items()) if isinstance(t, dict) else ():
                if t is not p:
                    tie(names, types, k)
                elif core := [n for rt in types for n in (rt.base_map.get(k) or {}).get("fields") or ()]:
                    tie(names, types, among=[f for rt in types for f in rt.fields if f["name"] in core])  # a booking's reason
    return out


def _shown_classes(hub, step, record: str | None) -> set[str]:
    from . import context_actions
    return context_actions.classes(hub, step, record)


def step_given(hub, wf: Workflow) -> dict[str, set[str]]:
    """:func:`_step_given`, worked out once while the definitions stay as they are, by what it is worked out from."""
    if field_lines.supposed():
        return _step_given(hub, wf)
    from_ = repr((wf.record, sorted((t, sorted(v)) for t, v in field_lines.limited(hub).items()), [(s.id, s.kind, sorted(s.schemes), s.context, s.params, [f.get("default") for f in s.fields], s.instructions,
                               s.at, s.for_each, s.screen, s.block, s.outcomes, s.on_edge) for s in wf.steps],
                  [(e.get("id"), e.get("screen")) for e in (wf.shape or {}).get("edges") or []],
                  [(s.id, sorted(_shown_classes(hub, s, wf.record))) for s in wf.steps]))
    kept = hub._worked_out(("steps given",), dict)
    if (got := kept.get(from_)) is None:
        with hub.definitions_read_once():
            got = kept[from_] = _step_given(hub, wf)
    return got


def _step_given(hub, wf: Workflow) -> dict[str, set[str]]:
    """Under ``@<step>``, the classes of the fields kept from some who read their record that the work of a task or a gate is given: the
    records its context names, what its words and starting values read of the record, what its block takes, the record's screens. What it
    answers is read by those who read them (``step_classes``). Under ``^<step>``, those of the fields a permission specification limits,
    which go on with the answer: a step that reads an earlier one whole has that one's too."""
    every = list(hub.record_types_for_reading().values())
    from . import context_actions
    if not field_lines.limited(hub) and not any(field_lines.own_classed(hub, rt) for rt in every) and not any(context_actions.shows(hub, s) for s in wf.steps):
        return {}
    types = [rt for t in hub.of_base(str(wf.record or "")) if (rt := hub.record_type_for_reading(t)) is not None] if wf.record else []

    def kept(rt, fields=None) -> set[tuple[str, bool]]:
        """``(class, is its field one a specification limits)`` for those of ``fields`` (all the type's, unless said) that are kept from some
        who read its records."""
        names = None if fields is None else {f["name"] for f in fields}
        limited = {f["name"] for f in field_lines.of_type(hub, rt)}
        return {(f["data_class"], f["name"] in limited) for f in field_lines.guarded(hub, rt)
                if f["data_class"] != rt.scheme and (names is None or f["name"] in names)}
    ids, out, reads = {s.id for s in wf.steps}, {}, {}
    edges = (wf.shape or {}).get("edges") or []
    for s in wf.steps:
        if s.kind == "automation":
            continue
        found = {c for rt in every if s.schemes and rt.scheme in s.schemes for c in kept(rt)}
        said = json.dumps([s.params, [f.get("default") for f in s.fields], s.instructions, s.at, s.for_each], default=str)
        paths = [m.group(1) for m in TEMPLATE.finditer(said)]
        for path in paths:
            head, _, rest = path.partition(".")
            if head == "run" and rest.partition(".")[0] == "before":
                head, rest = "record", rest.partition(".")[2]
            if head == "record" and rest:
                found |= {c for rt in types for c in kept(rt, fields_at(rt, rest))}
        if s.screen or any(e.get("screen") for e in edges if e.get("id") in (*s.outcomes, s.on_edge)):
            found |= {c for rt in types for c in kept(rt)}
        if s.block and any(kept(rt) for rt in types):
            try:
                block = hub.block(s.block)[0]
            except Exception:  # noqa: BLE001 - not there, or not as it was approved: all it could take
                found |= {c for rt in types for c in kept(rt)}
            else:
                if block.protocol is not None:
                    found |= {c for rt in types for w in block.protocol.fields if (f := rt.field(w.name)) for c in kept(rt, fields_at(rt, f["path"]))}
        if s.kind in ("task", "gate"):
            found |= {(c, c.startswith(field_lines.PREFIX)) for c in context_actions.classes(hub, s, wf.record)}
        out[s.id] = found
        reads[s.id] = {x for x in (*s.context, *(p.partition(".")[0] for p in paths)) if x in ids}
    on = {sid: {c for c, limited in found if limited} for sid, found in out.items()}
    grew = True
    while grew:
        grew = False
        for sid, earlier in reads.items():
            more = set().union(set(), *(on.get(x, ()) for x in earlier)) - on[sid]
            if more:
                on[sid] |= more
                grew = True
    given = {f"@{sid}": {c for c, _ in found} | on[sid] for sid, found in out.items()}
    return {name: found for name, found in (*given.items(), *((f"^{sid}", found) for sid, found in on.items())) if found}


# what the engine itself writes beside a person's answer, over anything the form gave: who did the step and when, never what
# they read
ANSWERED = frozenset({"by", "by_kind", "by_name", "approved_by", "event"})


def fields_at(rt, path: str) -> list[dict]:
    """The fields of a record type that ``record.<path>`` reads: the one of that name, and each whose place in the record is
    at, under or over ``path`` (``priority`` holds the text kept at ``priority.text``)."""
    want = path.split(".")
    return [f for f in rt.fields if f["name"] == path
            or all(a == b or "*" in (a, b) for a, b in zip(f["path"].split("."), want))]


def param_reads(wf: Workflow, step: Step, rt, held=None, hub=None) -> tuple[list[tuple[str, str, set[str]]], list[str]]:
    """What a step's parameters read from the run, as ``(parameter, the path in its {{...}}, the schemes that guard it)``, and
    the paths that name nothing of ``rt``, the type of the workflow's record. A field of the record is guarded by its own
    scheme; what an earlier step gave, by what that step reads (and is given: ``held``, ``input_classes``); the run's input,
    by what the workflow reads (where they name none, by the record's). Who started the run, its record and its dates are read
    by whoever sees the run."""
    ids, out, unknown, held = {s.id: s for s in wf.steps}, [], [], held or {}
    for name, value in (step.params or {}).items():
        for path in dict.fromkeys(m.group(1) for m in TEMPLATE.finditer(str(value))):
            head, _, rest = path.partition(".")
            if head == "run" and rest.partition(".")[0] == "before":  # the fields a change altered, as they were
                head, rest = "record", rest.partition(".")[2]
            if head == "run" or (head == "record" and rest in ("id", "resourceType")):
                continue
            if head == "record":
                if rest and reaches(rt, rest):   # a person it names: a field of theirs is kept with the members' records
                    out.append((name, path, {rt.scheme} | ({MEMBER_SCHEME} if "." in rest else set())))
                    continue
                found = fields_at(rt, rest) if rest else []
                if not found:
                    unknown.append(path)
                    continue
                classes = {c for f in found for c in (field_lines.guards(hub, rt, f) if hub else {rt.field_class(f)})}
            elif (s := ids.get(head)) is not None:
                if s.kind in ("task", "gate") and rest in ANSWERED:
                    continue
                classes = step_classes(wf, s, held, on=True) | given_classes(wf, s, held)
            else:
                classes = workflow_classes(wf)
            out.append((name, path, classes or {rt.scheme}))
    return out, unknown


def own_action_classes(hub, run: dict, wf: Workflow | None, step: Step | None, version: int | None = None) -> set[str] | None:
    """The schemes of what an own action was given at ``step`` of ``run``: its record's (the code is always told the record's
    state), each field's it reads and those of the step's parameters (``param_reads``). ``version``: the action's, else the one
    the run pinned when it started. A name the record type no longer has counts as every scheme of the type. None when it can't
    be known (the version, or the workflow's, can't be read as it was approved)."""
    if wf is None or step is None:
        return None
    version = version or own_pins(run).get(step.action)
    if not version:
        return None
    try:
        a, _ = hub.action(id_of(step.action), version)
    except Exception:  # noqa: BLE001 - not there, or not as it was approved
        return None
    ref = str(run.get("record") or "")
    rt = hub.record_type_for_reading(ref.split("/", 1)[0] if "/" in ref else a.record)
    if rt is None:
        return None
    fields = [rt.field(n) for n in a.reads]
    given, unknown = param_reads(wf, step, rt, input_classes(hub, wf), hub)
    if unknown or None in fields:
        return {rt.scheme, *(f["data_class"] for f in field_lines.guarded(hub, rt)), *asked_schemes(hub, a)}
    return {rt.scheme, *(c for f in fields for c in field_lines.classes(hub, rt, f)), *(c for _, _, classes in given for c in classes), *asked_schemes(hub, a)}


def taken_classes(rt, protocol, hub=None) -> dict[str, set[str]]:
    """The schemes that guard each field a block takes of a record of type ``rt`` (``protocols``), by the field's name."""
    of = (lambda g: field_lines.guards(hub, rt, g)) if hub else (lambda g: {rt.field_class(g)})
    return {w.name: {c for g in fields_at(rt, f["path"]) for c in of(g)} for w in protocol.fields if (f := rt.field(w.name))}


def block_classes(hub, run: dict | None, step: Step | None) -> set[str] | None:
    """The schemes of the record's fields that the block of ``step``, an automation, was given in ``run`` (the version pinned
    when the run started), with its record's: what it answers and says is of them. None when it takes no record. Where that can't be known (its version can't be read as it was approved), every scheme of the type."""
    ref = str((run or {}).get("record") or "")
    if step is None or step.kind != "automation" or not step.block or "/" not in ref:
        return None
    rt = hub.record_type_for_reading(ref.split("/", 1)[0])
    if rt is None:
        return None
    pins = (((run or {}).get("ctx") or {}).get("run") or {}).get("blocks") or {}
    try:
        block, _ = hub.block(step.block, pins.get(step.block))
    except Exception:  # noqa: BLE001 - not there, or not as it was approved
        return {rt.scheme, *(f["data_class"] for f in field_lines.guarded(hub, rt))}
    if block.protocol is None:
        return None
    taken = [g for w in block.protocol.fields if (f := rt.field(w.name)) for g in fields_at(rt, f["path"])]
    return {rt.scheme, *(c for g in taken for c in field_lines.classes(hub, rt, g))}


def own_pins(run: dict | None) -> dict[str, int]:
    """The version of each action that is a record (``nova/actions.py``) and that the run's workflow names, by that name, as pinned when the
    run started."""
    return (((run or {}).get("ctx") or {}).get("run") or {}).get("actions") or {}


def of_kind_unread(hub, me: dict | None, item: dict, run: dict, reach=None) -> bool:
    """Whether the work is about a record that ``me`` is on no View list for (Standard's as another specification's), and is neither
    theirs, assigned or taken, nor work they may take or give to somebody else (whoever hands work out sees that it waits, and on what kind of
    record): then it is in no list of work of theirs, not counted there, and at no address. The
    one question of each of those (``Engine.inbox``, ``Engine.queue``, the board, a view's work, ``may_see_item``)."""
    ref = str(run.get("record") or "")
    if me is None or "/" not in ref or me["id"] in (item.get("assignee"), item.get("claimed_by")) or not hub.closed_record(me, ref, reach):
        return False
    try:
        return not hub.engine.eligibility(me, item, reach)[0] and not hub.engine.may_reassign(me, item)
    except KeyError:   # its step is gone from the workflow: nobody takes it
        return True


def may_see_item(hub, me: dict, item: dict, run: dict, reach=None) -> bool:
    """Whether a member may see a work item: a notice only whom (or whose role) it is for; a step only who may see
    that step on its run's page; neither past a subject's directive on the record it is about, except for whom the
    item is (urgent work on a lockboxed file is not a dead end: its page shows the directive's note in place of the
    content, and points to emergency access). Work about a record out of the member's reach (under a scope they are not
    a member of) is not seen by anyone out of it, the one it is assigned to included; work about one of a type they do not read is
    seen by them only where it is theirs, may be, or is theirs to give to somebody (``of_kind_unread``)."""
    reach = reach or hub.reach(me)
    if acting.is_model(me) and acting.hides_item(hub, me, item, run):
        return False
    if run.get("record") and kept_by_reach(hub, me, run["record"], reach):
        return False  # work about a record out of reach is not theirs to see, even where it is addressed to them
    if space_starts.kept(hub, me, run, reach):
        return False
    if of_kind_unread(hub, me, item, run, reach):
        return False
    if item["kind"] == "notice":
        ok = item.get("assignee") == me.get("id") or (item.get("role") or None) in (me.get("roles") or [])
    else:
        viewer = Viewer(hub, me)
        wf = viewer.workflow_of_run(run["id"])
        ok = item.get("assignee") == me.get("id") or (bool(wf) and (
            viewer.step_visible(wf, item["step_id"], unanswered=item.get("status") in ("open", "claimed"))[0]   # (as the lists that offer it ask)
            if item.get("step_id") else True))  # between steps: the run
    if item["kind"] == "notice" and item.get("assignee") == me.get("id"):
        return True  # told by name (a break-glass review goes to whom it is for)
    if item.get("assignee") == me.get("id") or (ok and item.get("role") and item["role"] in (me.get("roles") or [])):
        return True
    return ok and not hub.kept_from(me, run.get("record"), reach=reach)


def involved_in_run(hub, me: dict, run: dict) -> bool:
    """Whether the work of ``run`` is the member's: they started it, or any of its items is assigned to them or to a
    group they are in."""
    if run.get("started_by") == me.get("id"):
        return True
    groups = list(me.get("roles") or [])
    return bool(hub.db.items.find_one({"run_id": run["id"], "$or": [{"assignee": me.get("id")},
                                                                   {"role": {"$in": groups}}]}, fields=["id"]))


def may_see_run(hub, me: dict, run: dict, reach=None) -> bool:
    """Whether a member may see a run (in a list, a search, or by its address). One about a record out of their reach is
    not seen. The hub's own notices (a mention, a change waiting for approval: runs of version 0) are told to the people
    they are for, and are seen by them (and by whoever started them) and by no one else. Any other work is listed to
    whoever reaches its record: what a member may not read of it is left out of its page, not the whole of it."""
    ref = run.get("record")
    if ref and kept_by_reach(hub, me, ref, reach or hub.reach(me)) or space_starts.kept(hub, me, run, reach):
        return False
    return run.get("version") != 0 or involved_in_run(hub, me, run)


class Viewer:
    """One member's view; caches workflow lookups, and what the member may read, for a page's worth of events (a
    Viewer lives for one page or call, so a grant changed meanwhile applies from the next)."""

    def __init__(self, hub, member: dict | None, reach=None):
        self.hub, self.me = hub, member
        self._wf: dict = {}
        self._runs: dict = {}
        self._owner: bool | None = None
        self._admin: bool | None = None
        self._reads: dict[tuple, bool] = {}
        self._gone: dict[str, set] = {}
        self._by_event: dict[str, tuple[set, dict]] = {}
        self._withheld: dict[str, bool] = {}
        self._withheld_subject: str | None = None
        self._withheld_ref: str | None = None
        self._run_rows: dict[str, dict | None] = {}
        self._run_tainted: dict[str, bool] = {}
        self._run_limited: dict[str, bool] = {}
        self._limited: dict[int | None, bool] = {}
        self._files: dict[str, list[str]] = {}
        self._outbox_rows: dict[int, dict | None] = {}
        self._tells: dict[int | None, bool] = {}
        self._works: dict[str, bool] = {}
        self._items: dict[str, bool] = {}
        self._messages: dict[str, bool] = {}
        self._own: dict[tuple, list[str] | None] = {}
        self._record_shut: dict[str, bool] = {}
        self._keyed: dict[str, list[str]] = {}   # a key or a number in an event's words -> the records that have or had it
        self._actors: dict[str, bool] = {}
        self._reach = _memo(hub, member, reach) if reach else None  # one Reach for this page's worth of events, remembering what it was asked

    def reach(self):
        if self._reach is None:
            self._reach = KeptMemo(self.hub.reach(self.me))
        return self._reach

    def run(self, run_id: str) -> dict | None:
        """The run, read once for this Viewer (None when there is none)."""
        if run_id not in self._run_rows:
            try:
                self._run_rows[run_id] = self.hub.engine.run(run_id)
            except Exception:  # noqa: BLE001
                self._run_rows[run_id] = None
        return self._run_rows[run_id]

    def run_names_kept(self, run) -> bool:
        """Whether a run's input, or anything its steps made, names a record out of the member's reach: then none of
        the run's free words (a title or a note made from it, an error that quotes it, a sentence that tells what was
        done) is theirs to read, and its events keep only their structure. The track's audit (a policy
        owner) is asked apart (``Viewer.events``).
        ``run``: the run, or its id."""
        row = self.run(run) if isinstance(run, str) else run
        if not row or self.reach().sees_all:
            return False
        rid = row.get("id") or row.get("_id")
        if rid not in self._run_tainted:
            self._run_tainted[rid] = names_kept(self.hub, self.me, [row.get("ctx"), row.get("input")], self.reach())
        return self._run_tainted[rid]

    def _stopped_from_elsewhere(self, ev: dict) -> bool:
        """Whether what stopped a run was done to a record that the member may not open; for a policy owner, one that a limit keeps from them."""
        if self._is_owner():
            cause = self.hub.db.events.get(ev["cause"]) if ev.get("cause") and self.reach().limited_somewhere() else None
            return cause is not None and self.limited(cause)
        from .elsewhere import Elsewhere   # (it reads this module)
        return bool(Elsewhere(self.hub, self.me, str((self.run(ev["run_id"]) or {}).get("record") or ""), self.reach()).set_apart([ev]))

    def names_kept_in(self, run_id: str | None) -> bool:
        """Whether what an event of a run says of it is told without the run's free words (:meth:`run_names_kept`): to a policy owner, who audits
        the track, only where it names a record that a limit keeps from them."""
        if not run_id or self.reach().sees_all:
            return False
        if not self._is_owner():
            return self.run_names_kept(run_id)
        if not self.reach().limited_somewhere():
            return False
        if run_id not in self._run_limited:
            row = self.run(run_id)
            self._run_limited[run_id] = row is not None and self._shut(refs_named(self.hub, [row.get("ctx"), row.get("input")], True))
        return self._run_limited[run_id]

    def _is_owner(self) -> bool:
        if self._owner is None:
            self._owner = bool(self.me) and self.hub.is_policy_owner(self.me)
        return self._owner

    def reads(self, dc: str, under: str | None = None) -> bool:
        """Whether the member may read words of a class that were taken from what is kept ``under`` a permission specification (what a run's
        workflow says, or :meth:`under` for a record). None: it is not known which, so only words that every one in use lets them read."""
        if (dc, under) not in self._reads:
            self._reads[dc, under] = bool(self.hub.reads_class(self.me, dc, under=under or EVERYWHERE))
        return self._reads[dc, under]

    def under(self, ref: str | None) -> str:
        """The permission specification that holds for the record ``ref``, and for a run about it."""
        return self.reach().reach.follows(ref if isinstance(ref, str) else "")

    def may_read_classes(self, classes: set[str], under: str | None = None) -> bool:
        return all(self.reads(c, under) for c in classes)

    def missing(self, classes: set[str], under: str | None = None) -> list[str]:
        return sorted(c for c in classes if not self.reads(c, under))

    def _hidden_keys(self, rtype: str) -> set:
        if rtype not in self._gone:
            self._gone[rtype] = hidden_keys(self.hub, self.me, rtype)
        return self._gone[rtype]

    def _event_classes(self, etype) -> tuple[set, dict[str, set[str]]]:
        """What the workflows an event starts read, and the schemes of the inputs it fills (``input_classes``)."""
        if etype not in self._by_event:
            classes, held = set(), {}
            for wf in (w["workflow"] for w in self.hub.workflows() if w["workflow"].event == etype):
                classes |= workflow_classes(wf)
                for name, cs in self.held(wf).items():
                    held.setdefault(name, set()).update(cs)
            self._by_event[etype] = classes, held
        return self._by_event[etype]

    def _trigger_missing(self, ev: dict, data: dict) -> list[str]:
        """The schemes the member lacks to be told what kept a workflow from starting on a record's event: the record's own,
        and those of the inputs the record fills, in the version that did not start; ``[""]`` when that can't be read."""
        try:
            key = ("workflow", data["workflow"], data["version"])
            if key not in self._wf:
                self._wf[key] = self.hub.workflow(data["workflow"], data["version"])[0]
            wf = self._wf[key]
        except Exception:  # noqa: BLE001 - a version that is gone or unreadable: what it said is not shown
            return [""]
        ref = str(ev.get("subject") or "")
        own = self.hub.context_class(ref.split("/")[0])
        return [*([own] if own and self.hub.closed_type(self.me, ref.split("/")[0]) else ()),
                *self.missing({c for n, cs in self.held(wf).items() if n[:1] not in ("@", "^") for c in cs}, self.under(ref))]

    def held(self, wf: Workflow) -> dict[str, set[str]]:
        """``input_classes`` of the workflow, worked out once for this Viewer."""
        key = ("held", id(wf))
        if key not in self._wf:
            self._wf[key] = (wf, input_classes(self.hub, wf))
        return self._wf[key][1]

    def record_kept(self, run: dict | None, sid: str | None = None, actor: str | None = None) -> list[str] | None:
        """The one question for what a step of ``run`` answered, was given or went wrong with, which is told only to whoever may open the
        record the run is about: the class of that record where the member may not and the words are not their own (``actor``: whose event
        holds them; else who answered the step), else None. What else is kept from them is asked apart (``own_missing``)."""
        ref = str((run or {}).get("record") or "")
        if "/" not in ref or not self.me or _sees_all(self.me):
            return None
        if ref not in self._record_shut:
            self._record_shut[ref] = bool(self.hub.closed_record(self.me, ref, self.reach()) or kept_by_reach(self.hub, self.me, ref, self.reach()))
        if not self._record_shut[ref] or actor is not None and actor == self.me.get("id"):
            return None
        for got in ((run.get("ctx") or {}).get(sid), (run.get("steps") or {}).get(sid)):
            if isinstance(got, dict) and got.get("by") == self.me.get("id"):
                return None
        rtype = ref.partition("/")[0]
        return [self.hub.context_class(rtype) or rtype]

    def input_told(self, run: dict) -> tuple[dict, list[str] | None]:
        """The run's input without what may hold a field's value the member may not read (``input_classes``) and did not type;
        and the schemes that needs: None when nothing is left out, an empty list when the workflow's version can't be read."""
        wf, given = self.workflow_of_run(run["id"]), (run.get("ctx") or {}).get("input") or {}
        if given and run.get("started_by") != (self.me or {}).get("id") and (kept := self.record_kept(run)):
            return {}, kept
        if wf is None:
            return {}, [] if given else None
        kept = {n: m for n, cs in self.held(wf).items() if n in given and (m := self.missing(cs, wf.under)) and not self._typed(run, wf, n)}
        shown = {k: v for k, v in given.items() if k not in kept}
        if self.me and not _sees_all(self.me):   # what came from a limited field: its name in its place
            from . import limited_values
            shown = {k: says if (says := limited_values.input_told(self.hub, self.me, run, wf, k)) and not self._typed(run, wf, k) else v
                     for k, v in shown.items()}
        return shown, sorted({c for m in kept.values() for c in m}) or None

    def _typed(self, run: dict, wf: Workflow, name: str) -> bool:
        """Whether the member typed an input: they started the run by hand (such a start reads the record as they may), not by a
        change of the record, another run or the pass before. ``new_record`` fills its own from the record, whoever may read it,
        unless the run made that record (``Engine.start``)."""
        ctx, event = (run.get("ctx") or {}).get("run") or {}, self.hub.db.events.find_one
        cause = event({"seq": (event({"seq": run.get("root_event")}) or {}).get("cause")}) or {}
        if run.get("started_by") != self.me.get("id") or ctx.get("parent") or ctx.get("previous") \
                or str(cause.get("action")).startswith("record."):
            return False
        return name not in inputs_in(wf, wf.new_record) or bool(
            event({"run_id": run["id"], "action": "record.created", "subject": run.get("record")}))

    def workflow_of_run(self, run_id: str) -> Workflow | None:
        if run_id not in self._runs:
            try:
                run = self.run(run_id)
                key = (run["workflow_id"], run["version"])
                if key not in self._wf:
                    self._wf[key] = self.hub.workflow(*key)[0]
                self._runs[run_id] = self.hub.workflow_at(self._wf[key], run.get("record"), self.reach().reach)
            except Exception:
                self._runs[run_id] = None
        return self._runs[run_id]

    def step_visible(self, wf: Workflow, step_id: str, *, unanswered: bool = False) -> tuple[bool, list[str]]:
        """Whether the member may see the step, and the classes they lack for it, in a run about a record that is kept where ``wf`` says
        (``Hub.workflow_of``): read by itself, it says nothing of where, and only what every space lets them see is shown."""
        try:
            step = wf.step(step_id)
        except KeyError:
            return False, ["unknown step"]
        held = self.held(wf)
        if unanswered:   # work that is still to be done holds no answer: what it will be given keeps nobody from opening it
            held = {n: c for n, c in held.items() if n[:1] not in ("@", "^")}
        classes = step_classes(wf, step, held)
        if self.me and self.me.get("kind") == "agent" and step_id not in self._agent_steps(wf):
            return False, [*self.missing(classes, wf.under), self.NOT_ITS_WORK]
        missing = self.missing(classes, wf.under)
        return not missing, missing

    NOT_ITS_WORK = "work that is another's"   # why an agent is not shown a step it does not do

    def _agent_steps(self, wf: Workflow) -> set[str]:
        """The steps an agent may see the data of: those whose work it may take (a task for its groups that agents may do, by a
        skill it has), and those one of them lists whole in its ``context`` or reviews. A ``context`` entry that names one field of
        a step (``review.summary``) discloses that field, which the step's own view gives it, and nothing else of the step."""
        key = ("agent", id(wf))
        if key not in self._wf:
            out: set[str] = set()
            for s in wf.steps:
                if self._agent_takes(s):
                    out |= {s.id, *s.context, *([s.review_of] if s.review_of else [])}
            self._wf[key] = (wf, out)
        return self._wf[key][1]

    def _agent_takes(self, s) -> bool:
        """Whether the step is work this agent may take: a task for its groups that agents may do, by a skill it has."""
        return (s.kind == "task" and self.hub.engine._agent_capability(s) in ((self.me.get("profile") or {}).get("skills") or [])
                and self.hub.takes_work(self.me, s))

    def web_note_given(self, wf: Workflow, step_id: str, answered: str) -> bool:
        """Whether an agent with internet access is handed, at the step ``step_id``, the Note a person gave with their answer to the
        step ``answered``: only when its step names that one in its ``context`` (whole, or a field of it), or that one is work it may
        take itself. What people write to each other about what the organization holds does not go to an agent that searches the
        web unless its step says so."""
        try:
            here, there = wf.step(step_id), wf.step(answered)
        except KeyError:
            return False
        return any(c == answered or c.startswith(answered + ".") for c in here.context) or self._agent_takes(there)

    def full(self, wf: Workflow) -> bool:
        """Whether the member may read everything the workflow reads (then a run's path tells them nothing new); for an agent, also
        whether every step is one it may see."""
        key = ("full", id(wf))
        if key not in self._wf:
            self._wf[key] = (wf, self.may_read_classes(workflow_classes(wf), wf.under) and (
                (self.me or {}).get("kind") != "agent" or all(self.step_visible(wf, s.id)[0] for s in wf.steps)))  # wf kept: its id stays its own
        return self._wf[key][1]

    def edge_visible(self, wf: Workflow, edge_id: str) -> bool:
        """Whether the member may be told that the record left a state by this edge (its label, and the ways out it
        was chosen over). Which way a record went is what the work of the state it left decided: the entry and a
        state's one way out tell nothing; an automated state's choice reads what the workflow reads; a person's
        choice is theirs to know only when they may see every piece of work it was made in."""
        shape = getattr(wf, "shape", None) or {}
        edge = next((x for x in shape.get("edges") or [] if x["id"] == edge_id), None)
        if edge is None or not edge.get("from"):
            return True  # the entry (or no such edge: nothing to name)
        state = next((s for s in shape.get("states") or [] if s["id"] == edge["from"]), None)
        if state is None or len(state.get("out") or []) < 2:
            return True
        if state.get("automated"):
            return self.full(wf)
        return all(self.step_visible(wf, w)[0] for w in state.get("work") or [])

    def conditional(self, wf: Workflow) -> set[str]:
        """Steps that run only under a condition, or after one: whether they ran is the run's path."""
        key = ("cond", id(wf))
        if key not in self._wf:
            out: set[str] = set()
            for s in wf.steps:  # steps come after the steps they follow
                if s.when or any(a in out for a in s.after):
                    out.add(s.id)
            self._wf[key] = (wf, out)
        return self._wf[key][1]

    HIDDEN_STEP = "a step needing access to"

    def step_state(self, wf: Workflow, run: dict, sid: str) -> str | None:
        """A step's state as the member may know it: None when the step itself is not theirs to see (its title, its
        state, whether it ran); ``if-needed`` for a conditional step that has not run, when the member may not read
        what the condition reads (that it was skipped would tell them which way the run went)."""
        if not self.step_visible(wf, sid)[0]:
            return None
        state = (run.get("steps", {}).get(sid) or {}).get("state", "pending")
        if state in ("pending", "skipped") and sid in self.conditional(wf) and not self.full(wf):
            return "if-needed"
        return state

    def again_words(self, wf: Workflow | None, run: dict, sid: str) -> str | None:
        """Why the work of the step ``sid`` is open again, as the member may know it: an action's words of refusal are kept from whoever
        may not read what it read, as its errors are (``own_kept``)."""
        st = (run.get("steps") or {}).get(sid) or {}
        if not st.get("from"):
            return st.get("again")
        return self.own_kept(run, wf, st["from"], {"error": st.get("again"), "action_version": st.get("version")}).get("error")

    def run_steps(self, wf: Workflow | None, run: dict) -> dict:
        """The run's steps as the member may know them: hidden steps left out, conditional ones masked. ``wf`` is None when
        the version of the workflow can't be read: which steps are an own action's isn't known then, so what a step of a run
        with one says (``OWN_SAID``) is withheld from everyone."""
        out = {}
        for sid, st in (run.get("steps") or {}).items():
            shown = self.step_state(wf, run, sid) if wf else st.get("state")
            if shown is None:
                continue
            # which worker has a job, and the token it answers with, are the hub's own
            said = {k: v for k, v in self.own_kept(run, wf, sid, st).items() if k not in ("worker", "job", "kept", "back_to", "from")}
            if st.get("from"):
                said["again"] = self.again_words(wf, run, sid)
            out[sid] = said if shown == st.get("state") else {"state": shown}
        return out

    # what an own action's step or event may say that quotes a value it was given; any automation's, of an input it was given
    OWN_SAID = ("log", "traceback", "error", "params")
    GIVEN_SAID = (*OWN_SAID, "output")
    ANSWERED = ("outcome", "comment", "note", "problems", "reason", "filled", "left_empty")   # what else an answer is told in

    def given_missing(self, run: dict | None, wf: Workflow | None, sid: str | None) -> list[str] | None:
        """The schemes of the inputs the step ``sid`` was given, and of what its block took of the record (``block_classes``), that
        the member may not read, else None. An empty list when they can't be known (the run has a start form, and its
        workflow's version can't be read)."""
        if wf is None:
            return [] if ((run or {}).get("ctx") or {}).get("input") else None
        step = next((s for s in wf.steps if s.id == sid), None)
        if step is None:
            return None
        key = ("block", (run or {}).get("id"), sid)   # (its version is read from its text each time: once for this Viewer)
        if step.block and key not in self._own:
            self._own[key] = self.missing(block_classes(self.hub, run, step) or set(), wf.under)
        return sorted({*self.missing(given_classes(wf, step, self.held(wf)), wf.under), *(self._own.get(key) or ())}) or None

    def own_missing(self, run: dict | None, wf: Workflow | None, sid: str | None, data: dict, actor: str | None = None) -> list[str] | None:
        """The schemes that ``data`` (the state of the step ``sid`` of ``run``, or an event about it) holds words of and the
        member may not read. None when there is nothing to withhold: it holds no such words (``OWN_SAID``), it is no own
        action's and was given no such input (``given_missing``), or they read it all. An empty list when which schemes can't
        be known: withheld from everyone."""
        if kept := self.record_kept(run, sid, actor):
            return kept if any(data.get(k) for k in (*self.GIVEN_SAID, *self.ANSWERED)) else None
        given = self.given_missing(run, wf, sid)
        worked = self.worked_from_missing(run, wf, sid)
        if not any(data.get(k) for k in (self.OWN_SAID if given is None and worked is None else self.GIVEN_SAID)):
            return None
        if worked is not None:
            return sorted({*worked, *(given or ())})
        step = next((s for s in wf.steps if s.id == sid), None) if wf else None
        name = step.action if step else data.get("action") or data.get("block")
        if not ((str(name).startswith(OWN) or name in own_pins(run)) if name or step else bool(own_pins(run))):
            return given
        version = data.get("action_version") or data.get("block_version")   # (a job's start names it as a block's)
        key = ((run or {}).get("id"), sid, name, version)
        if key not in self._own:
            classes = own_action_classes(self.hub, run or {}, wf, step, version)
            self._own[key] = [] if classes is None else self.missing(classes, wf.under) or None
        own = self._own[key]
        return own if given is None or own == [] else sorted({*(own or ()), *given})

    def worked_from_missing(self, run: dict | None, wf: Workflow | None, sid: str | None) -> list[str] | None:
        """For a step whose action read as the workflow: the classes of the records it was given that the member may not read whole, else
        None. Asked of each record, as a space may close one the member's classes otherwise open."""
        held = ((((run or {}).get("ctx") or {}).get("run") or {}).get("read_for") or {}).get(sid)
        if not held or _sees_all(self.me):
            return None
        key = ("worked", run.get("id"), sid)
        if key not in self._own:
            from . import agent_writes
            shut = [ref for ref, names in held.items() if not self.me or agent_writes._closed(self.hub, self.me, ref, names)]
            self._own[key] = sorted({self.hub.context_class(t) or t for t in (r.partition("/")[0] for r in shut)}) or None
        return self._own[key]

    def own_words(self, missing: list[str]) -> str:
        """What is said in place of an automation's error."""
        if not missing:
            return "the reason isn't shown: the version of the action that ran can't be read"
        return f"you need access to {', '.join(self.hub._class_label(c) for c in missing)} to see why"

    def own_kept(self, run: dict | None, wf: Workflow | None, sid: str | None, data: dict, actor: str | None = None) -> dict:
        """``data`` (a step's state, or an event's data) without what an automation says of a value the member may not read
        (``own_missing``); its error, in words that quote nothing."""
        missing = self.own_missing(run, wf, sid, data, actor)
        if missing is None:
            return self._no_limited(run, wf, sid, data)
        gone = self.OWN_SAID if self.given_missing(run, wf, sid) is None and self.worked_from_missing(run, wf, sid) is None else self.GIVEN_SAID
        if self.record_kept(run, sid, actor):
            gone = (*self.GIVEN_SAID, *self.ANSWERED)
        return self._no_limited(run, wf, sid, {k: v for k, v in data.items() if k not in gone}) | \
            ({"error": self.own_words(missing)} if data.get("error") else {})

    def _no_limited(self, run: dict | None, wf: Workflow | None, sid: str | None, data: dict) -> dict:
        """The one place what a run shows of a step loses the values of limited fields (``limited_values.told``)."""
        if not run or not sid or not data or not self.me or _sees_all(self.me):
            return data
        from . import limited_values
        return limited_values.told(self.hub, self.me, run, wf, sid, data)

    def step_output(self, wf: Workflow | None, run: dict, sid: str):
        """What a step of the run gave, as the member may know it (``own_kept``)."""
        return self.own_kept(run, wf, sid, {"output": (run.get("ctx") or {}).get(sid)}).get("output")

    def step_tells(self, wf: Workflow | None, run: dict, sid: str):
        """What a step of the run gave, for the words in it that are meant for whoever set the run going (``say_now``), whose approver read
        that they are told: only the value of a limited field is left out, not what an access class holds (``own_kept``)."""
        return self._no_limited(run, wf, sid, {"output": (run.get("ctx") or {}).get(sid)}).get("output")

    def step_error(self, wf: Workflow | None, run: dict, sid: str) -> str | None:
        """What went wrong at a step of the run, as the member may know it (``own_kept``)."""
        return self.own_kept(run, wf, sid, (run.get("steps") or {}).get(sid) or {}).get("error")

    def _step_of(self, ev: dict) -> str | None:
        data = ev.get("data") or {}
        if isinstance(data.get("step"), str):
            return data["step"]
        subj = ev.get("subject") or ""
        return subj[5:] if subj.startswith("step:") else None

    def item_open(self, item_id: str) -> bool:
        """Whether a work item is one the member may open or take (``Engine.open_to``), asked once for each: an event about any
        other says only that it is about a piece of work."""
        if item_id not in self._items:
            row = self.hub.db.items.get(item_id) if self.me and not _sees_all(self.me) else None
            run = self.run(row["run_id"]) if row else None
            self._items[item_id] = _sees_all(self.me) or bool(run) and self.hub.engine.open_to(self.me, row, run, self.reach())
        return self._items[item_id]

    def work_ahead(self, evs: list[dict]) -> None:
        """Before a page of events is told: the work items they are about, the runs of those and of the events, and the records those walk, each
        read in one query, as every one of them is asked of (``item_open``, ``run``)."""
        if not self.me or _sees_all(self.me):
            return
        db = self.hub.db
        ids = {s[5:] for e in evs if (s := str(e.get("subject") or "")).startswith("item:")} - self._items.keys()
        items = db.items.prefetch(sorted(ids)) if ids else []
        of = {r["run_id"] for r in items or () if r} | {e["run_id"] for e in evs if e.get("run_id")}
        runs = db.runs.prefetch(sorted(of - self._run_rows.keys())) if of else []
        if refs := {r["record"] for r in runs or () if r and "/" in str(r.get("record") or "")}:
            db.records.prefetch(sorted(refs))
        if self.reach().limited_somewhere():
            self._limits_ahead(evs, [r for r in runs or () if r])

    def _limits_ahead(self, evs: list[dict], runs: list[dict]) -> None:
        """Before a page of events is told, where anything is limited: whether a limit keeps from the member any record that they, or the runs they
        are of, are about or name, read for all of them at once."""
        said = [[e.get("subject"), e.get("data")] for e in evs]
        self._find_keys(_keys_in([e.get("data") for e in evs]))
        subjects = [str(e.get("subject") or "") for e in evs]
        held = self._files_held([s[5:] for s in subjects if s.startswith("file:")])
        self._messages_ahead({int(s[7:]) for s in subjects if s.startswith("outbox:") and s[7:].isdigit()})
        refs = refs_named(self.hub, [said, [[r.get("record"), r.get("ctx"), r.get("input")] for r in runs]], True)
        refs = dict.fromkeys([*refs, *(ref for found in (*self._keyed.values(), *held.values()) for ref in found)])
        self.reach().ahead([dict(zip(("resourceType", "id"), ref.split("/", 1))) for ref in refs])

    def event(self, ev: dict) -> dict:
        """The event with record content replaced by a note when the member may not read it, and a work item it is about that is
        not theirs to open by no more than that it is one (``item_open``). Of one about a record that a limit keeps from them (:meth:`limited`) there is
        left that something happened, when and by whom, with what the chain of events is checked by."""
        if self.limited(ev):
            return {**ev, "action": self.HAPPENED, "subject": self.LIMITED, "run_id": None, "cause": None, "data": {"hidden": self.LIMITED_WORDS}}
        subject, run_id = str(ev.get("subject") or ""), self._run_of(ev) if self._is_owner() else ev.get("run_id")
        if subject.startswith("item:") and not self.item_open(subject[5:]):
            ev = {**ev, "subject": "item"}
        data, action = ev.get("data") or {}, ev["action"]
        hidden: list[str] | None = None
        wf = self.workflow_of_run(ev["run_id"]) if ev.get("run_id") else None
        sid = self._step_of(ev) if wf else None
        if sid:  # a step the member may not see: not even which one (the run's path is restricted, say)
            ok, missing = self.step_visible(wf, sid)
            masked = not ok or (action == "step.skipped" and sid in self.conditional(wf) and not self.full(wf))
            if masked:
                missing = missing or self.missing(workflow_classes(wf), wf.under) or [self.NOT_ITS_WORK]
                return {**ev, "subject": "step", "data": {"hidden": f"{self.HIDDEN_STEP}: {', '.join(missing)}"}}
        if data and self._names_kept(run_id, data):
            # the event, or the run it belongs to, names a record out of the member's reach somewhere in its data (an
            # input, a step's params or result, a title made from one): what is left is only that the step happened
            keep = {k: data[k] for k in self.STRUCTURE if k in data and not isinstance(data[k], (dict, list))}
            return {**ev, "data": {**keep, "hidden": "content kept from you"}}
        if action in ("item.completed", "gate.decided", "action.ran", "step.failed", "step.refused", "item.held", "step.started",
                      "step.late") and wf and data.get("step"):
            ok, missing = self.step_visible(wf, data["step"])
            if not ok:
                hidden = missing
        elif action == "run.started" and data.get("input"):
            hidden = self.missing(workflow_classes(wf), wf.under) or None if wf else None
            run = self.run(ev["run_id"]) or {"id": ev["run_id"]}
            shown, kept = self.input_told({**run, "ctx": {**(run.get("ctx") or {}), "input": data["input"]}})
            if hidden is None and kept is not None:
                data = {**data, "input": shown, "hidden": f"content needs access to: {', '.join(kept)}" if kept
                        else "content of a workflow whose version can't be read"}
                ev = {**ev, "data": data}
            elif hidden is None and shown != data["input"]:
                data = {**data, "input": shown}
                ev = {**ev, "data": data}
        elif action == "event.received" or (action == "event.unhandled" and data.get("refused")):
            # what an event carried, and what a workflow's start form said was wrong with it (which quotes it)
            classes, held = self._event_classes(data.get("type"))   # (it came from outside, and from no record)
            if not self.may_read_classes(classes, self.under(None)):
                hidden = self.missing(classes, self.under(None))
            elif ev.get("actor") != self.me.get("id") and (
                    kept := {n: m for n, cs in held.items() if (n in data or "refused" in data) and (m := self.missing(cs, self.under(None)))}):
                data = {**{k: v for k, v in data.items() if k not in kept and k != "refused"}, "hidden":
                        f"content needs access to: {', '.join(sorted({c for m in kept.values() for c in m}))}"}
                ev = {**ev, "data": data}
        elif action == "trigger.failed" and data.get("problems"):  # what the start form said of the record's values quotes them
            if missing := self._trigger_missing(ev, data):
                data = {**{k: v for k, v in data.items() if k != "problems"},
                        "hidden": f"content needs access to: {', '.join(missing)}" if any(missing)
                        else "content of a workflow whose version can't be read"}
                ev = {**ev, "data": data}
        elif action in ("record.created", "record.updated"):
            rtype = (ev.get("subject") or "").split("/")[0]
            if rtype and self.hub.closed_type(self.me, rtype):   # (in this one's space: ``_file_withheld``)
                hidden = [self.hub.context_class(rtype)]
            elif rtype and data.get("changed"):  # a change to a field they may not read is not theirs to know of
                gone = self._hidden_keys(rtype)
                if gone and set(data["changed"]) & gone:
                    data = {**data, "changed": [k for k in data["changed"] if k not in gone]}
                    ev = {**ev, "data": data}
        elif action in ("mcp.refused", "mcp.failed") and ev.get("actor") != self.me.get("id") and not (self._is_owner() and self.reach().on_every_limit()):
            # why a call was refused is in words that may name a record: told to whoever made it, and to a policy owner from whom no limit keeps any
            return {**ev, "data": {**{k: data[k] for k in ("how", "server", "tool") if k in data}, "hidden": "why is told to whoever made the call"}}
        elif action == "file.added":  # a file's name is its hash: only those who read what it was added for see it
            dc = self.hub.context_class(data.get("type") or "")
            if ev.get("actor") != self.me.get("id") and (dc is None or self.hub.closed_type(self.me, data["type"])):
                return {**ev, "subject": "file", "data": {"hidden": f"content needs access to: {dc or 'its records'}"}}
        elif action == "booking.overbooked" and data.get("classes"):  # why it was booked over another: its field's class
            classes, at = set(data["classes"]), self.under(ev.get("subject"))
            if not self.may_read_classes(classes, at) and "reason" in data:
                hidden = self.missing(classes, at)
        elif action == "run.stopped" and data.get("reason") and self._stopped_from_elsewhere(ev):   # it tells of another record (its package)
            ev = {**ev, "data": {k: v for k, v in data.items() if k != "reason"}}
        elif action.startswith("outbox.") and data.get("classes"):  # a connector's reason, a by-hand note
            classes, at = set(data["classes"]), self.under((self.run(ev["run_id"]) or {}).get("record")) if ev.get("run_id") else None
            if not self.may_read_classes(classes, at) and any(k in data for k in ("note", "reason", "reference")):
                hidden = self.missing(classes, at)
        if hidden is None:
            if data and self._file_withheld(ev, data):
                keep = {k: data[k] for k in ("step", "action", "workflow", "version", "how", "status", "signed")
                        if k in data}
                said = (reach_note(self.hub, self.me, self._withheld_ref)
                        if kept_by_reach(self.hub, self.me, self._withheld_ref)
                        else self.hub.restrictions.note(self._withheld_subject))
                return {**ev, "data": {**keep, "hidden": said.lower()}}
            run = self.run(ev["run_id"]) if ev.get("run_id") else None
            missing = self.own_missing(run, wf, sid, data, ev.get("actor")) if run else None
            if missing is not None:  # what an automation said of what it was given
                said = (f"content needs access to: {', '.join(missing)}" if missing
                        else "content of an action whose version can't be read")
                return {**ev, "data": {**self.own_kept(run, wf, sid, data, ev.get("actor")), "hidden": said}}
            # (a version that can't be read names no step to mask, but its values are still a field's)
            step = sid or (self._step_of(ev) if wf is None else None)
            return {**ev, "data": self._no_limited(run, wf, step, data)} if run and step else ev
        keep = {k: data[k] for k in ("step", "action", "workflow", "version", "title", "type", "signed", "message",
                                     "channel", "how", "status", "with", "over") if k in data}
        return {**ev, "data": {**keep, "hidden": f"content needs access to: {', '.join(hidden)}"}}


    # what an event of a run that touches a record out of reach still says of itself: which step, doing what
    STRUCTURE = ("step", "action", "workflow", "version", "how", "status", "signed")

    def _names_kept(self, run_id: str | None, data: dict) -> bool:
        """Whether an event's data, or the run ``run_id`` that it is of, names a record out of the member's reach (not its subject or
        the keys ``in_reach`` asks of: such an event is left out whole); for a policy owner, who audits the track, one that a limit keeps from them."""
        if self.reach().sees_all:
            return False
        if self.reach().limited_somewhere() and self._shut([*refs_named(self.hub, data, True), *self._refs_keyed(data)]):
            return True
        return self.names_kept_in(run_id) or not self._is_owner() and names_kept(self.hub, self.me, data, self.reach())

    # ------------------------------------------------------------------ an event about a record that a limit keeps from the reader
    HAPPENED = "limited"            # what stands for what happened,
    LIMITED = "a limited record"    # for what it happened to,
    LIMITED_WORDS = "only whoever may see the record is told what happened"   # and for what the event says

    def limited(self, ev: dict) -> bool:
        """Whether the event is about a record that a limit on seeing keeps from the member (``nova/limits.py``), a policy owner too: what it is on, what
        its data names as such, and what the run, the work item, the message or the file it is on is about. The one question for each place that
        writes an event out: the track's pages, a member's, a run's, and the API."""
        if not self.me or _sees_all(self.me) or not self.reach().limited_somewhere():
            return False
        if (seq := ev.get("seq")) is None or seq not in self._limited:
            self._limited[seq] = self._about_limited(ev)
        return self._limited[seq]

    def _about_limited(self, ev: dict) -> bool:
        subject, data = str(ev.get("subject") or ""), ev.get("data") or {}
        kind, _, rest = subject.partition(":")
        if kind == "file" and rest:   # it names the file alone: kept from them where each record that has it is
            held = self._files_held([rest])[rest]
            if held and all(self._shut([ref]) for ref in held):
                return True
        run_id = self._run_of(ev)
        if run_id and space_starts.unmade(run := self.run(run_id)) and self.reach().limit_kept_from(run["space"]):
            return True
        named = [subject, self._row_on(subject).get("recipient"), (self.run(run_id) or {}).get("record") if run_id else None,
                 *(v for k, v in data.items() if k in self.EVENT_REF_KEYS or self._a_ref(v) and schema.REF_TEXT.fullmatch(v)),
                 *(d.get("record") for d in (data.get("signed"), data.get("attested")) if isinstance(d, dict))]
        return self._shut(refs_named(self.hub, named, True))

    def _row_on(self, subject: str) -> dict:
        """The work item or the message that an event is on, or {}."""
        kind, _, rest = subject.partition(":")
        return (self._messages_ahead({int(rest)})[int(rest)] if kind == "outbox" and rest.isdigit() else
                self.hub.db.items.get(rest) if kind == "item" and rest else None) or {}

    def _run_of(self, ev: dict) -> str | None:
        """The run that an event is of, or, where it says none, the one it is on, or that of the work item or the message it is on."""
        subject = str(ev.get("subject") or "")
        return ev.get("run_id") or (subject.removeprefix("run:") if subject.startswith(("run:", "run-")) else self._row_on(subject).get("run_id"))

    def _messages_ahead(self, ids: set[int]) -> dict[int, dict | None]:
        """The messages with these numbers, or None for one that is not there."""
        if new := ids - self._outbox_rows.keys():
            self._outbox_rows.update(dict.fromkeys(new))
            self._outbox_rows.update({r["_id"]: r for r in self.hub.db.outbox.find({"_id": {"$in": sorted(new)}}, fields=["recipient", "run_id"])})
        return self._outbox_rows

    def _files_held(self, shas: list[str]) -> dict[str, list[str]]:
        """The records that have each of these files."""
        if new := [x for x in shas if x not in self._files]:
            self._files.update({x: list(meta.get("records") or []) for x, meta in self.hub.db.file_metas(new).items()})
            self._files.update({x: [] for x in new if x not in self._files})
        return self._files

    def _shut(self, refs) -> bool:
        """Whether a limit on seeing keeps one of these records from the member."""
        return any(self.reach().limit_kept_from(ref) for ref in refs)

    def _refs_keyed(self, value) -> list[str]:
        """The records that the words in ``value`` name by a key or a number (DOC-12), also one that a record had before it was moved."""
        keys = _keys_in(value)
        self._find_keys(keys)
        return [ref for k in keys for ref in self._keyed[k]]

    def _find_keys(self, keys: list[str]) -> None:
        from .move_space import KEYED_BY
        if not (new := [k for k in keys if k not in self._keyed]):
            return
        self._keyed.update({k: [] for k in new})
        as_kept: dict[str, list[str]] = {}
        for k in new:
            as_kept.setdefault(_as_key(k), []).append(k)
        for r in self.hub.db.records.find({"$or": [{"key": {"$in": sorted(as_kept)}}, {"number": {"$in": sorted({x for k in new for x in (k, k.upper())})}}]},
                                          fields=["key", "number"]):
            for k in new:
                if _as_key(k) == r.get("key") or k.upper() == str(r.get("number") or "").upper():
                    self._keyed[k].append(r["_id"])
        had = sorted(key for key, some in as_kept.items() if not any(self._keyed[k] for k in some))
        for e in self.hub.db.events.find({"action": {"$in": list(KEYED_BY)}, "data.from_key": {"$in": had}}, fields=["subject", "data.from_key"]) if had else ():
            for k in as_kept[e["data"]["from_key"]]:
                self._keyed[k].append(e["subject"])

    def _file_withheld(self, ev: dict, data: dict) -> bool:
        """Whether the event is about a file a directive withholds from the member: then what it says of it (a
        break-glass reason, a step's output, a change) is not shown, on the track as anywhere else."""
        r = self.hub.restrictions
        if not r.any() and self.reach().sees_all:
            return False
        refs = []
        if isinstance(data.get("subject"), str):
            refs.append(data["subject"])
        subj = ev.get("subject") or ""
        if "/" in subj and ":" not in subj.split("/", 1)[0]:
            refs.append(subj)
        if ev.get("run_id"):
            rid = ev["run_id"]
            rec = (self.run(rid) or {}).get("record")
            if rec:
                refs.append(rec)
        for ref in refs:
            if ref not in self._withheld:
                try:
                    self._withheld[ref] = bool(self.hub.kept_from(self.me, ref, reaching=True))
                except Exception:  # noqa: BLE001
                    self._withheld[ref] = False
            if self._withheld[ref]:
                self._withheld_subject = data.get("subject") if isinstance(data.get("subject"), str) else None
                self._withheld_ref = ref
                return True
        return False

    def run_withheld(self, run: dict) -> str | None:
        """The note shown in place of a run's content (its input, its steps' outputs and drafts, an item's result)
        when a directive on its file withholds from the member what they would otherwise read: the chart shows
        stubs, so the work about that file must not show the content itself. None when nothing is withheld."""
        ref = (run or {}).get("record")
        r = self.hub.restrictions
        if not ref or (not r.any() and self.reach().sees_all):
            return None
        if ref not in self._withheld:
            try:
                self._withheld[ref] = bool(self.hub.kept_from(self.me, ref, reaching=True))
            except Exception:  # noqa: BLE001
                self._withheld[ref] = False
        if not self._withheld[ref]:
            return None
        if kept_by_reach(self.hub, self.me, ref):  # out of reach: the reason is not a directive's
            return reach_note(self.hub, self.me, ref)
        subject = ref
        try:
            rec = self.hub.records.read(*ref.split("/", 1))
            subject = (r.subject_of(rec) if rec else None) or ref
        except Exception:  # noqa: BLE001
            pass
        return r.note(subject)

    ACCESS_EVENTS = frozenset({"record.viewed", "records.exported", "records.listed", "access.reported", "access.asked"})

    # keys of an event's data that name a record, besides the event's own subject
    EVENT_REF_KEYS = ("subject", "ref", "record", "child", "parent")

    def event_refs(self, ev: dict, *, of_run: bool = True) -> list[str]:
        """The records an event is about: its subject, the records its data names, and its run's record (``of_run``)."""
        data = ev.get("data") or {}
        refs = [v for v in (ev.get("subject"), *(data.get(k) for k in self.EVENT_REF_KEYS)) if self._a_ref(v)]
        rid = ev.get("run_id") if of_run else None
        if rid:
            rec = (self.run(rid) or {}).get("record")
            if rec:
                refs.append(rec)
        return refs

    @staticmethod
    def _a_ref(v) -> bool:
        return isinstance(v, str) and "/" in v and ":" not in v.split("/", 1)[0]

    def in_reach(self, ev: dict) -> bool:
        """Whether the member may open the records the event is about: an event about one they may not is not shown at all, as
        its subject, who and when are the record's. Out of their reach under scopes, or of a type they do not read (a step of a
        run on a record of such a type is told by what the step reads, in ``event``). Nor is one that names, whatever for (what it was
        linked to, where it was moved from), a record that a limit keeps from them."""
        if any(self._of_a_type_not_read(ref) for ref in self.event_refs(ev, of_run=False)):
            return False
        reach = self.reach()
        if ev.get("run_id") and space_starts.kept(self.hub, self.me, self.run(ev["run_id"]), reach):
            return False
        of = (ev.get("data") or {}).get("of") if ev.get("action") == "trigger.failed" else None   # a start in a space that made no run
        if of and not space_starts.may_see(self.hub, self.me, of, str(ev.get("subject") or ""), reach):
            return False
        if reach.sees_all:
            return True
        if ev.get("action") == "file.added" and ev.get("actor") != self.me.get("id"):   # it names the file alone: told with a record that has it
            held = self._files_held([sha := str(ev.get("subject") or "").removeprefix("file:")])[sha]
            return any(not reach.keeps_from(ref) for ref in held)
        if any(reach.keeps_from(ref) for ref in self.event_refs(ev)):
            return False
        if str(ev.get("action")).startswith("outbox.") and not self._message_there(ev):
            return False
        return not reach.limited_somewhere() or not any(not_there(reach, v) for v in (ev.get("data") or {}).values()
                                                        if self._a_ref(v) and self.hub.record_type(v.split("/", 1)[0]) is not None)

    def _message_there(self, ev: dict) -> bool:
        """Whether the message an event is of is there for the member (``Hub.messages_there``)."""
        oid = str(ev.get("subject") or "").removeprefix("outbox:")
        if oid not in self._messages:
            row = self.hub.db.outbox.get(int(oid)) if oid.isdigit() else None
            self._messages[oid] = row is None or bool(self.hub.messages_there(self.me, [row], self.reach()))
        return self._messages[oid]

    def _of_a_type_not_read(self, ref: str) -> bool:
        """Whether ``ref`` is a record's, of a type whose records the member may not read (a member's is told by their account)."""
        t = ref.split("/", 1)[0]
        return t not in self.hub.member_types() and self.hub.closed_type(self.me, t)

    def events(self, evs: list[dict]) -> list[dict]:
        """What the member may see of these events. Who opened which file is itself personal health information:
        only a policy owner (the privacy officer) sees views and access reports, wherever events are listed. An
        event about a record the member may not open (a scope they are not in, a type they do not read) is left out, not
        stubbed, and so is one that nothing they may open shows them (:meth:`_shown_to_them`). The policy owner, who audits the whole track, is
        told of them all: of one about a record that a limit keeps from them, that there was one (:meth:`limited`), and of any other what
        it says (what the data classes, and a subject's directive, keep from them is kept all the same)."""
        self.work_ahead(evs)
        return [self.event(e) for e in evs if self._told(e)]

    def found(self, evs: list[dict]) -> list[dict]:
        """Those of ``evs``, which were looked for by what they say (the run they are of, what they are on), that the member is told of, as they are kept
        (:meth:`events` tells them): not one that tells them neither, or how many there are would."""
        self.work_ahead(evs)
        return [e for e in evs if self._told(e) and not self.limited(e)]

    def _told(self, ev: dict) -> bool:
        if self._is_owner():
            return True
        if (seq := ev.get("seq")) is None or seq not in self._tells:
            self._tells[seq] = ev["action"] not in self.ACCESS_EVENTS and self.in_reach(ev) and self._shown_to_them(ev)
        return self._tells[seq]

    def _shown_to_them(self, ev: dict) -> bool:
        """Whether something that a member who does not audit the track may open shows them the event: their own page, what they did and what was
        done to their account; anybody's page, for who administers the members; a piece of work, its own; and a record, its History."""
        me, actor, subject = self.me or {}, str(ev.get("actor") or ""), str(ev.get("subject") or "")
        if _sees_all(self.me) or not me.get("id"):
            return _sees_all(self.me)
        if me["id"] in (actor, subject.removeprefix("member:")):
            return True
        if (subject.startswith("member:") or self._a_member(actor)) and self._administers():
            return True
        if (rid := ev.get("run_id")) and (run := self.run(rid)) is not None:
            if rid not in self._works:
                self._works[rid] = may_see_run(self.hub, me, run, self.reach())
            return self._works[rid]
        if subject.startswith("item:"):
            return self.item_open(subject[5:])
        refs = self._files_held([subject[5:]])[subject[5:]] if subject.startswith("file:") else self.event_refs(ev, of_run=False)
        return any(self.hub.record_type_for_reading(t) is not None and self.hub.may_read(me, t) and not self.reach().keeps_from(ref)
                   for ref in refs for t in [ref.partition("/")[0]])

    def _a_member(self, mid: str) -> bool:
        if mid not in self._actors:
            self._actors[mid] = self.hub.db.members.get(mid) is not None
        return self._actors[mid]

    def _administers(self) -> bool:
        if self._admin is None:
            self._admin = self.hub.can(self.me, "member_admin", "organization:main")
        return self._admin

    def latest(self, limit: int, **which) -> list[dict]:
        """The newest ``limit`` events of those the member is told of (``which``: as ``Track.list`` is asked), as they are kept: they are read on
        past what is left out, so that how many there are says nothing of that (as far back as :data:`LOOKED` times as many). Asked for by a run or by
        what they are on, those that the member is told so of (:meth:`found`)."""
        out, before, by_content = [], None, bool(which.get("run_id") or which.get("subject"))
        for _ in range(self.LOOKED):
            evs = self.hub.track.list(limit=limit, before=before, **which)
            if by_content:
                out += self.found(evs)
            else:
                self.work_ahead(evs)
                out += [e for e in evs if self._told(e)]
            if len(out) >= limit or len(evs) < limit:
                break
            before = evs[-1]["seq"]
        return out[:limit]

    LOOKED = 50

    def chain(self, seq: int) -> list[dict]:
        """An event and what caused it, first cause first, those the member is told of, as they are kept; [] where the event itself is not. What caused one
        on a limited record that is kept from them is not said."""
        out: list[dict] = []
        chain = self.hub.track.chain(seq)[::-1]
        self.work_ahead(chain)
        for ev in chain:
            if self._told(ev):
                out.append(ev)
            elif not out:
                return []
            if self.limited(ev):
                break
        return out[::-1]
