"""A place that a picture or a view names, told to a reader who may not open it.

What a picture asks for and what a view's widgets list are kept as they were written, and both may name a place: a picture's Place, and the
words after ``under`` and ``in folder`` in a query or a condition. Nothing found is told by that (each reader is answered from what they may
read), but the text itself would name a space or a record that is not there for them. So whoever may not open the place reads
:data:`NOT_OPEN` in its stead, wherever the record is handed to them (``visibility.redact``, ``Hub.view_told``), with a mark that tells
nothing, by which what they save has the place in it as it was (:func:`put_back`). The rest of the text stays its writer's words.

A name that no place has now, for this reader, is told in the same way: a place renamed since is nobody's to recognise.
"""
from __future__ import annotations

import re

from . import acting, schema, visibility

NOT_OPEN = "a place that is not open to you"
NO_PLACE = "the place it is about is not there, or is not one you may open"   # gone, or closed to them: the same words, and it is not named
CONDITIONS = ("where", "sections_where", "done")   # the keys of a view's widget, and of what is in one, whose text is a condition (``nova/expr.py``)
QUERY = "query"                                    # the one whose text is a query (``nova/query.py``), in a picture's request too
PLACE = "place"                                    # the one of a picture's request that is a place and nothing else
NO_RECORD = ("here", "everywhere")                 # what a request's place says that names none

_LETTERS = str.maketrans("0123456789", "ghijklmnop")   # a mark is of letters alone, so no search by a key's number meets one
_TOLD = re.compile(rf"{NOT_OPEN} \(([a-p]{{8}})\)")
_PART = re.compile(r"""(?P<text>'[^']*'|"[^"]*")|(?P<word>[^\s()\[\],'"=<>!~+*]+)|\S""")
_BARE = re.compile(r"[A-Za-z0-9_-]+")   # what a query may say without quotes


def held_in(rt) -> str | None:
    """Where a record of the type keeps texts that may name a place: a picture's requests, a view's widgets, or None."""
    from .pictures import PICTURE
    return None if rt is None else "data" if rt.is_a(PICTURE) else "widgets" if rt.is_a(schema.VIEW_BASE) else None


def is_told(text) -> bool:
    """Whether ``text`` says that there is a place in it which is not open to its reader."""
    return isinstance(text, str) and _TOLD.search(text) is not None


def left(part) -> list[str]:
    """The keys in ``part`` (requests, widgets) that still say so: nothing was kept there under that mark."""
    out: list[str] = []
    _each(part, lambda text, key: out.append(key) if is_told(text) else None)
    return out


def told(hub, member: dict | None, rid: str, part):
    """``part`` of the record with the id ``rid`` (a picture's requests, a view's widgets) as ``member`` is told it."""
    if visibility._sees_all(member):
        return part

    def said(text: str, key: str) -> str:
        if key == PLACE:
            return text if text.strip().lower() in NO_RECORD or not _shut(hub, member, text) else _words(hub, rid, text)
        for m in reversed(_places(text, key)):
            if _shut(hub, member, _unquoted(m.group())):
                text = f'{text[:m.start()]}"{_words(hub, rid, m.group())}"{text[m.end():]}'
        return text
    return _each(part, said)


def put_back(hub, rid: str, stored, sent):
    """``sent`` for the record with the id ``rid`` by somebody who was told ``stored`` so (:func:`told`), with each place where its mark is. A mark
    that nothing there has, or that stands where no place is named, is left as it was sent, and is no place that anybody may open."""
    if not left(sent):
        return sent
    held: dict[str, str] = {}

    def keep(text: str, key: str) -> None:
        held.update({_mark(hub, rid, x): x for x in ([text] if key == PLACE else [m.group() for m in _places(text, key)])})

    def back(text: str, key: str) -> str:
        if key == PLACE:
            m = _TOLD.fullmatch(text.strip())
            return _unquoted(held[m[1]]) if m and m[1] in held else text
        for m in reversed(_places(text, key)):   # only where a place is named, and so told again: nowhere else would it be
            if (mark := _TOLD.fullmatch(_unquoted(m.group()))) and mark[1] in held:
                text = text[:m.start()] + _in_a_text(held[mark[1]], key) + text[m.end():]
        return text
    _each(stored, keep)
    return _each(sent, back)


def _each(part, said, key: str = ""):
    """``part`` with each text in it that may name a place as ``said(text, its key)`` gives it."""
    if isinstance(part, list):
        return [_each(x, said, key) for x in part]
    if isinstance(part, dict):
        return {k: _each(v, said, k) for k, v in part.items()}
    return said(part, key) if isinstance(part, str) and key in (PLACE, QUERY, *CONDITIONS) else part


def _places(text: str, key: str) -> list[re.Match]:
    """Each place that a text names, as it is written there: what follows ``under``, and in a query ``in folder`` too. In a query a word
    needs no quotes; in a condition only what is in quotes is a place (``under of`` is the record the view is of), and there may be a list."""
    out, after, many, before, search = [], False, False, "", key == QUERY
    for m in _PART.finditer(text):
        said = m.group().lower() if search else m.group()
        if after and said in ("(", "[", ","):
            many = many or said == "["
        elif after and (m["text"] or search and m["word"]):
            out.append(m)
            after = many
        else:
            after, many = said == "under" or search and before == "in" and said == "folder", False
        before = said
    return out


def _unquoted(text: str) -> str:
    return text[1:-1] if text[:1] in ("'", '"') and text[-1:] == text[:1] and len(text) > 1 else text


def _in_a_text(place: str, key: str) -> str:
    return place if place[:1] in ("'", '"') or key == QUERY and _BARE.fullmatch(place) else f'"{place}"'


def _words(hub, rid: str, place: str) -> str:
    return f"{NOT_OPEN} ({_mark(hub, rid, place)})"


def _mark(hub, rid: str, place: str) -> str:
    return hub.track.seal(f"place:{rid}:{place}")[:8].translate(_LETTERS)


def _shut(hub, member: dict | None, name: str) -> bool:
    name = name.strip()
    if not name or _TOLD.fullmatch(name):   # told already
        return False
    return member is None or hub._row_once(("place shut", member.get("id"), acting.current(), name), lambda: _closed(hub, member, name))


def _closed(hub, member: dict, name: str) -> bool:
    """Whether no place called ``name`` is there for ``member``: by its address, its key, its name or its code, whoever may open it; else by some
    of its words, as a query finds a place."""
    from . import views_access
    from .pictures import PICTURE
    from .records import search_words
    kinds = [t for t in hub.place_types() if not hub.is_a(t, PICTURE) and not hub.is_a(t, schema.VIEW_BASE)]   # (which are told by this)
    if refs := _called(hub, name, kinds):
        return refs <= views_access.rows_shut(hub, member, refs)
    kinds = [t for t in kinds if hub.may_read(member, t)] if search_words(name) else []
    return not kinds or not hub.search_records(member, kinds, text=name, limit=1, as_seen=True)


def _called(hub, name: str, kinds: list[str]) -> set[str]:
    """The records that are called ``name``, whoever may open them: a record of any type by its address or its key, one of ``kinds`` by its name
    or its code."""
    from .records import fold
    if schema.REF_TEXT.fullmatch(name):
        ref, rec = hub.resolve_record(name)
        return {ref} if rec else set()
    found = hub.find_key(None, name)
    out = {found["ref"]} if found and found.get("ref") else set()
    for t in kinds:   # the names of each type are indexed the first time they are asked for
        rt = hub.record_type(t)
        hub._index_titles(rt)
        if rt.code_field:
            out |= {r["_id"] for r in hub.db.records.find({"type": t, f"data.{rt.code_field['path']}": {"$in": sorted({name, name.upper()})}}, fields=["_id"])}
    return out | {r["_id"] for r in hub.db.titles.find({"key": fold(name).strip(), "type": {"$in": kinds}})}
