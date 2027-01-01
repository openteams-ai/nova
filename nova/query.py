"""Advanced search: a query over records, written as a person writes a condition, compiled to the database.

    type = Document AND status != released AND sme = me ORDER BY close_date
    text ~ "thermal sensor" AND updated >= today - 7d
    type in (Task, Bug) AND state in ("In review", "Blocked") AND due <= endOfMonth() ORDER BY due DESC, key
    type = Task AND owner.name = "Website refresh" AND assignee is empty
    type = Task AND in folder "PRJ-1"

It is the condition language of ``expr.py`` (its tokens, its parser and its nodes, which a view's ``where`` is written
in and ``views_query.Where`` turns into a database expression), with a thin front end for people: a field is its bare
name (``due``, not ``record.due``); ``=`` is ``==``; a bare word on the right is a value (``status = released``);
``AND``, ``OR``, ``NOT``, ``IN`` and ``ORDER BY`` are written in any case; ``in (a, b)`` is a list; ``field is empty``
and ``field is not empty``; a date (``2026-01-31``) and a record's key (``PRJ-1``) need no quotes. Values are data in the pipeline, never text to parse: a string holding ``$where`` or a brace
is only a string to compare with.

Built-in names: ``type`` (a record type, by its name, label or plural), ``key``, ``state`` (the lifecycle state, by
its name or its label), ``updated``, ``due`` (the day it is due, in the organization's time zone:
each type says which of its fields holds it), ``finished`` (whether the work on it is, as a view's ``record is finished``: ``NOT finished``), ``text`` (``text ~ "words"``: every word starts a word of what the reader may
read of the record; at the top level, joined to the rest by AND, as the database's words match cannot sit under OR),
``assignee`` and ``reporter`` (who has the record, and who asked for it), ``me``, ``today``, ``myGroups()``, ``startOfWeek()`` (a Monday), ``startOfMonth()`` and ``endOfMonth()``. A date
written without a time, compared with a time (``updated <= '2026-01-05'``), is the whole of that day. ``in folder
"<key or name>"`` keeps the records the folder (or space, or package) holds directly, ``under "<key or name>"`` those at
any depth below it, found through the owner chain; who works here (people, agents and services, and groups) is found in Setup. A field of a reference is followed once (``owner.name``), for one
type only, and at most three references are followed in a query. A person a record names is followed to the record Nova keeps of them
(``assignee.manager = me``, ``reporter.location = Halifax``): ``assignee`` and ``reporter`` over any types, a member field of a type for
that type. The members' own records are found only by a query that names their type, or Setup as the place. A value is on the right of an operator; a field
is never compared with another field.

A record is found, shown and ordered as the reader's own page of it has it. One being revised is, to who has no part in
the revision, the version in force: the draft's words are not matched (``Hub.search_records``' ``as_seen``). What a
pattern holds (a template's contents) is left out, as a list leaves it out, unless the query asks for a folder.

A deleted record (``nova/deletion.py``) is left out, and a deleted folder is not found or walked through. One its lifecycle put
aside is found by a condition that names that state (``status = discarded``), with what is said together with it, and by no
other: ``!=``, ``NOT`` and the word anywhere else ask for nothing that was put aside (``_Compiler.names_aside``).

A query reads at most :data:`MAX_LIMIT` records a page, follows :data:`MAX_HOPS` references, and the database works on it
for at most the organization's ``search_seconds``. What may come next at the cursor, and a query as the rows of a form,
are ``nova/query_help.py``.

Not yet: ``state_changed`` (when a record entered its state, which needs the state's own time on the record) and
``created`` (the time of its first version, which its row does not keep yet). A field of a type needs ``type = X`` (or
``type in (X, Y)``, each with the field); with no type, only the built-in names, ``assignee`` and ``reporter`` are read. Where every type
asked for has a field of its own called ``due`` or ``finished``, that is the one meant.

A field a reader may not read is, to them, a field that does not exist: it gets the same error and is never filtered or
ordered by. Everything is read as the reader reads it: their access to each type, what is out of their reach under
scopes, what a restriction withholds (``listing.Columns``, the one place a field's column is worked out, which the list
filters use too). :func:`parse` makes the query (a :class:`QueryError` carries the character offset of what is wrong),
:func:`compile` resolves it for one reader, :func:`run` lists a page and counts the total.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field as dfield
from datetime import timedelta
from types import SimpleNamespace
from typing import NamedTuple

from . import expr
from . import field_lines
from . import listing
from . import owners
from . import places_told
from . import schema
from . import state_keys
from . import views_query as vq
from . import visibility
from .finished import FINISHED, IN_FORCE, Finished
from .person_paths import BY_NAME, EVERY, MEMBER_TYPE, members_type, person_field
from .records import TooCostly  # noqa: F401 - what a caller of ``run`` catches
from .setup_space import SETUP_REF

MAX_LIMIT = 200
MAX_HOPS = 3
MAX_LIST = 100
MAX_QUERY = 4000       # characters of a query
MAX_CONDITIONS = 100
MAX_DEPTH = 20         # brackets one inside another
NOT_YET = {"state_changed": "when a record entered its state is not in the language yet",
           "created": "when a record was first made is not in the language yet"}
KEYWORDS = {"and", "or", "not", "in", "is", "empty", "order", "by", "asc", "desc", "under", "folder"}
FUNCTIONS = ("myGroups", "startOfWeek", "startOfMonth", "endOfMonth")
VALUE_WORDS = ("me", "today", "true", "false", "null")
BUILTIN = ("type", "key", "state", "updated", "due", "finished", "in_force")
# what every record has too, whatever its type: a field of the type by that name is the one meant
OWN_FIRST = {**BY_NAME, "due": {"name": "due", "path": "", "type": "date", "label": "Due"},
             "finished": {"name": "finished", "path": "", "type": "boolean", "label": "Finished"},
             "in_force": {"name": "in_force", "path": "", "type": "boolean", "label": "In force"}}
DAY = re.compile(r"\d{4}-\d{2}-\d{2}")
DATES = ("date", "datetime")
NUMBERS = ("number", "decimal")
# what a field of each kind is compared with, as an error says it
WANTS = {"string": "words", "choice": "one of its choices", "boolean": "true or false", "number": "a number", "decimal": "a number",
         "date": "a date (2026-01-31, today, today - 7d)", "datetime": "a date or a time (2026-01-31, today, today - 7d)",
         "member": "a person's name, or me", "reference": "the name or the key of a record"}

TOKEN = re.compile(
    r"""\s*(?:(?P<date>\d{4}-\d{2}-\d{2}(?![A-Za-z0-9_]))|(?P<shift>[+-]\s*\d{1,4}\s*[dwmy](?![A-Za-z0-9_]))"""
    r"""|(?P<key>[A-Za-z][A-Za-z0-9]{0,7}-\d{1,9}(?![A-Za-z0-9_]))|(?P<num>\d+(?:\.\d+)?)|(?P<str>'[^']*'|"[^"]*")"""
    r"""|(?P<op>==|!=|<>|<=|>=|=|<|>|~|\(|\)|\[|\]|,|\+|-|\*|/)"""
    r"""|(?P<word>[A-Za-z_](?:[A-Za-z0-9_]|-(?=[A-Za-z_]))*(?:\.[A-Za-z_](?:[A-Za-z0-9_]|-(?=[A-Za-z_]))*)*))""")


class QueryError(ValueError):
    """A query that cannot be used, in words, with the character offset in the text (``pos``) of what is wrong. ``plain``: the same with
    no record named."""

    def __init__(self, message: str, pos: int = 0, plain: str = ""):
        super().__init__(message)
        self.message, self.pos, self.plain = message, pos, plain or message


class TooMany(QueryError):
    """A place has more places below it than a query walks through (``owners.MAX_PLACES``)."""


@dataclass
class Query:
    """A parsed query. ``ast``: the condition left once ``type`` and ``text`` are taken out (None: none); ``types``: the
    types the top-level ``type =`` or ``type in`` names, ``(text, offset)`` each; ``text``: the words of each
    ``text ~``; ``order``: ``(field, descending, offset)`` each."""
    src: str
    ast: tuple | None = None
    types: list = dfield(default_factory=list)
    text: list = dfield(default_factory=list)
    order: list = dfield(default_factory=list)


# ------------------------------------------------------------------------------------------------ tokens
def _tokens(src: str) -> list[tuple[str, str, int, str]]:
    """``(kind, value for the parser, offset, as written)`` of each token of ``src``."""
    out, pos = [], 0
    while True:
        while pos < len(src) and src[pos].isspace():
            pos += 1
        if pos >= len(src):
            return out
        m = TOKEN.match(src, pos)
        if not m or m.end() == pos:
            if src[pos] in "'\"":
                raise QueryError("a quote is not closed", pos)
            raise QueryError(f"cannot read the query near {src[pos:pos + 12]!r}", pos)
        kind, text = m.lastgroup, m.group(m.lastgroup)
        val = text
        if kind in ("date", "key"):  # neither needs quotes
            kind, val = "str", f"'{text}'"
        elif kind == "op":
            val = {"=": "==", "<>": "!="}.get(text, text)
        out.append((kind, val, m.start(m.lastgroup), text))
        pos = m.end()


def tokens(src: str) -> list[tuple[str, str, int, str]]:
    """The tokens of ``src`` up to the first thing that is none: what completion and an error's place look at."""
    try:
        return _tokens(src)
    except QueryError as exc:
        return _tokens(src[:exc.pos]) if exc.pos else []


NAME = re.compile(r"[A-Za-z_](?:[A-Za-z0-9_]|-(?=[A-Za-z_]))*")  # a field's name, or a value that needs no quotes
PATH = re.compile(rf"{NAME.pattern}(?:\.{NAME.pattern})*")


def word(text: str) -> str | None:
    """``text`` as a value of the language: as it is when it reads as one word (or a number, a date or a key), else in quotes.
    None for a text with both kinds of quote, which cannot be written."""
    text = str(text)
    if NAME.fullmatch(text) and text.lower() not in KEYWORDS and text.lower() not in VALUE_WORDS and text not in expr.CALLS \
            and text not in FUNCTIONS or re.fullmatch(r"\d+(\.\d+)?|\d{4}-\d{2}-\d{2}|[A-Za-z][A-Za-z0-9]{0,7}-\d{1,9}", text):
        return text
    if '"' not in text:
        return f'"{text}"'
    return f"'{text}'" if "'" not in text else None


class _Parser(expr.Parser):
    """``expr.Parser`` with the search front end. Positions are kept for each token, so an error says where."""

    def __init__(self, toks, src: str):
        self.meta, self.src = toks, src
        self.toks = [(k, v) for k, v, _, _ in toks]
        self.i = 0
        self.rhs = False  # reading a value: a bare word is text

    def at(self, i: int | None = None) -> int:
        i = self.i if i is None else i
        return self.meta[i][2] if i < len(self.meta) else len(self.src)

    def fail(self, message: str, i: int | None = None):
        raise QueryError(message, self.at(i))

    def peek(self):
        kind, val = super().peek()
        if kind == "word" and val.lower() in KEYWORDS:
            return kind, val.lower()
        return kind, val

    def _next_is(self, word: str) -> bool:
        j = self.i + 1
        return j < len(self.toks) and self.toks[j][0] == "word" and self.toks[j][1].lower() == word

    # ---- the grammar
    def cmp(self):
        kind, val = self.peek()
        if (kind, val) == ("word", "under") or ((kind, val) == ("word", "in") and self._next_is("folder")):
            return self.folder()
        left = self.sum_()
        kind, val = self.peek()
        if kind == "op" and val in ("==", "!=", "<", "<=", ">", ">="):
            raw = self.meta[self.i][3]
            self.take()
            return ("cmp", val, left, self.value(f"a value is missing after {raw}"))
        if (kind, val) == ("op", "~"):
            at = self.at()
            if left[:2] != ("path", "text"):
                self.fail('~ searches the words of a record: write text ~ "words"')
            self.take()
            if self.peek()[0] != "str":
                self.fail('the words to search for are missing after ~: write text ~ "words"')
            return ("text", self.take()[1][1:-1], at)
        if (kind, val) == ("word", "in") or ((kind, val) == ("word", "not") and self._next_is("in")):
            negated = val == "not"
            if negated:
                self.take()
            self.take()
            node = ("cmp", "in", left, self.listing())
            return ("not", node) if negated else node
        if (kind, val) == ("word", "is"):
            self.take()
            negated = self.peek() == ("word", "not")
            if negated:
                self.take()
            if self.peek() != ("word", "empty"):
                self.fail("is is followed by empty or not empty")
            self.take()
            return ("not", ("empty", left)) if negated else ("empty", left)
        return ("truthy", left)

    def value(self, missing: str):
        if self.i >= len(self.toks):
            self.fail(missing)
        self.rhs = True
        try:
            return self.sum_()
        finally:
            self.rhs = False

    def listing(self):
        """What follows ``in``: ``(a, b)``, or one value (a function that gives a list)."""
        if self.i >= len(self.toks):
            self.fail("a list is missing after in")
        if self.peek() != ("op", "("):
            return self.value("a list is missing after in")
        self.take()
        items = []
        self.rhs = True
        try:
            while self.peek() != ("op", ")"):
                if self.i >= len(self.toks):
                    self.fail("the list is not closed: a ) is missing")
                items.append(self.unary())
                if self.peek() == ("op", ","):
                    self.take()
                elif self.peek() != ("op", ")"):
                    self.fail("the values of a list are separated by commas")
        finally:
            self.rhs = False
        self.take(")")
        if len(items) > MAX_LIST:
            self.fail(f"a list holds at most {MAX_LIST} values")
        return ("list", items)

    def folder(self):
        mode = "under" if self.take()[1].lower() == "under" else "in"
        if mode == "in":
            self.take()  # folder
        kind, val = self.peek()
        at = self.at()
        if kind not in ("str", "word"):
            self.fail(f"the folder is missing after {'under' if mode == 'under' else 'in folder'}: write its key or name "
                      f"in quotes")
        self.take()
        return ("folder", mode, val[1:-1] if kind == "str" else self.toks[self.i - 1][1], at)

    def atom(self):
        i = self.i
        kind, val = self.toks[i] if i < len(self.toks) else (None, None)
        at = self.at()
        if kind == "word":
            if val in FUNCTIONS and i + 1 < len(self.toks) and self.toks[i + 1] == ("op", "("):
                self.take()
                self.take("(")
                self.take(")")
                return ("path", "$" + val, at)
            if self.rhs and val.lower() not in VALUE_WORDS and val not in expr.CALLS:
                self.take()
                return ("lit", val, at)
        if kind == "op" and val not in ("(", "["):  # expr says the text ends too early, of whatever is no value
            self.fail(f"unexpected {self.meta[i][3]!r} in the query")
        node = super().atom()
        return (*node, at) if node[0] in ("lit", "path") else node

    def parse(self):
        node = self.or_()
        if self.i != len(self.toks):
            self.fail(f"unexpected {self.meta[self.i][3]!r} in the query")
        return node


def _words(message: str) -> str:
    return message.replace("in the condition", "in the query").replace("the condition", "the query")


def _conjuncts(n) -> list:
    while n[0] == "truthy" and n[1][0] in ("and", "or", "not", "cmp", "text", "empty", "folder", "truthy"):
        n = n[1]  # a condition in brackets of its own
    return _conjuncts(n[1]) + _conjuncts(n[2]) if n[0] == "and" else [n]


def _contains(n, kind: str):
    if isinstance(n, tuple) and n:
        if n[0] == kind:
            return n
        for c in n[1:]:
            for x in (c if isinstance(c, list) else [c]):
                hit = _contains(x, kind)
                if hit:
                    return hit
    return None


def parse(src: str) -> Query:
    """The query ``src`` says. Raises :class:`QueryError` (with the offset of what is wrong)."""
    src = src or ""
    if len(src) > MAX_QUERY:
        raise QueryError(f"a query is at most {MAX_QUERY} characters", MAX_QUERY)
    toks = _tokens(src)
    joins = depth = 0
    for kind, val, at, raw in toks:
        joins += kind == "word" and raw.lower() in ("and", "or", "not")
        depth += (val in ("(", "[")) - (val in (")", "]")) if kind == "op" else 0
        if joins >= MAX_CONDITIONS or depth > MAX_DEPTH:
            raise QueryError(f"a query holds at most {MAX_CONDITIONS} conditions" if depth <= MAX_DEPTH else
                             f"brackets go at most {MAX_DEPTH} deep", at)
    cut = next((j for j in range(len(toks) - 1) if toks[j][0] == "word" and toks[j][3].lower() == "order"
                and toks[j + 1][0] == "word" and toks[j + 1][3].lower() == "by"), None)
    where = toks[:cut] if cut is not None else toks
    q = Query(src)
    if where:
        p = _Parser(where, src)
        try:
            node = p.parse()
        except expr.ExprError as exc:
            raise QueryError(_words(str(exc)), p.at()) from None
        rest = []
        for c in _conjuncts(node):
            if c[0] == "text":
                q.text.append((c[1], c[2]))
            elif (types := _types_of(c)) is not None:
                if q.types:
                    raise QueryError("give the type once: type in (A, B) for more than one", types[0][1])
                q.types = types
            else:
                rest.append(c)
        for n in rest:
            bad = _contains(n, "text")
            if bad:
                raise QueryError("text ~ is used only at the top of the query, joined to the rest by AND", bad[2])
        node = None
        for c in rest:
            node = c if node is None else ("and", node, c)
        q.ast = node
    if cut is not None:
        q.order = _order(toks[cut + 2:], src)
    return q


def _types_of(c) -> list | None:
    """``type = X`` or ``type in (X, Y)`` of a top-level condition: ``[(text, offset)]``, else None."""
    if c[0] != "cmp" or c[2][:2] != ("path", "type"):
        return None
    if c[1] == "==" and c[3][0] == "lit" and isinstance(c[3][1], str):
        return [(c[3][1], c[3][2])]
    if c[1] == "in" and c[3][0] == "list" and c[3][1] and all(x[0] == "lit" and isinstance(x[1], str) and len(x) > 2
                                                             for x in c[3][1]):
        return [(x[1], x[2]) for x in c[3][1]]
    return None


def _order(toks, src: str) -> list:
    out, i = [], 0
    if not toks:
        raise QueryError("a field is missing after ORDER BY", len(src))
    while True:
        if i >= len(toks) or toks[i][0] != "word" or toks[i][3].lower() in KEYWORDS - {"empty", "folder"}:
            raise QueryError("a field is missing in ORDER BY", toks[i][2] if i < len(toks) else len(src))
        name, pos, desc = toks[i][3], toks[i][2], False
        i += 1
        if i < len(toks) and toks[i][0] == "word" and toks[i][3].lower() in ("asc", "desc"):
            desc = toks[i][3].lower() == "desc"
            i += 1
        out.append((name, desc, pos))
        if i >= len(toks):
            return out
        if toks[i][1] != ",":
            raise QueryError(f"unexpected {toks[i][3]!r} in ORDER BY: fields are separated by commas", toks[i][2])
        i += 1


# ------------------------------------------------------------------------------------------------ compiling
class Compiled(NamedTuple):
    """What the hub searches with: ``kin`` (the types, readable ones only; empty: nothing to search), ``match`` (a
    database condition, or None), ``order``, ``text`` (the words, or None), ``joins`` (the stages that bring in
    the records a reference follows), ``types`` (the record types the query names, none for every type) and ``aside`` (it
    asks for records put aside by their lifecycle, by the name of that state: ``match`` says which). ``names``: what
    resolved its names, for who reads more fields of what it finds (``nova/data_request.py``); a reference it follows for one
    adds to ``joins``."""
    kin: list
    match: dict | None
    order: dict | None
    text: str | None
    joins: list | None
    types: list = []
    aside: bool = False
    names: object = None


def types_of_any(hub, member) -> list[str]:
    """The types a query that names none asks of, and so those whose records the help offers for one: what the member reads, without the
    definitions' own records, which say what every type is called, also one they may not read (they are asked for by type)."""
    apart = hub.fixed_types()
    return [t for t in hub.record_types() if t not in apart and hub.may_read(member, t)]


def find_type(hub, member, text: str):
    """The record type ``text`` names (its id, else its label or its plural, in any case) among those ``member`` may read, or
    None: a type they may not read is, to them, no type (``Hub.types_called``: also by what it was called before an upgrade)."""
    return next((rt for rt in hub.types_called(text) if hub.may_read(member, rt.id)), None)


def place_of(hub, member, text: str, whole: bool = False) -> str:
    """The address of the one record ``text`` names (by its address, its key or its name) that ``member`` may open and that is
    not put aside; ``whole``: by all of its name, for a place that is kept and found again later. Raises ``listing._Bad``, in the
    same words for one they may not open as for one that is not there."""
    if places_told.is_told(text):
        raise listing._Bad(places_told.NO_PLACE)
    reader = listing._Reader(hub, member, SimpleNamespace(lifecycle=None),
                             {"type": "reference", "target": ["*"], "path": "folder", "label": "folder"}, "")
    return reader._record(text, listed=True, whole=whole)


def below(hub, member, ref: str, direct: bool = False) -> frozenset[str]:
    """The place ``ref`` and, unless ``direct``, every place anywhere below it that ``member`` may open (``Hub.places_under``), by the
    names a record's own field gives them: what is kept in one of these is under ``ref``. Raises :class:`TooMany`."""
    if direct:
        return hub.place_names(member, [ref])
    got = hub.places_under(member, [ref])
    if got is None:
        raise TooMany(f"has more than {owners.MAX_PLACES:,} places below it: say a folder further down")
    return got


class _Info:
    """One field a query reads: its kind, and for each type in scope the field and its reader."""

    def __init__(self, name: str, kind: str, per: list, readers: dict, many: bool):
        self.name, self.kind, self.per, self.readers, self.many = name, kind, per, readers, many


class _Compiler:
    def __init__(self, hub, member, q: Query):
        self.hub, self.member, self.q = hub, member, q
        self.today = hub.engine.now().date()
        self.scope = [self._type(t, at) for t, at in q.types]
        self.cols: dict[str, listing.Columns] = {}
        self.exprs: dict[str, object] = {"type": "$type", "key": "$key", "updated": "$updated_at"}
        self.infos: dict[str, _Info] = {}
        self.hops: set[str] = set()
        self.named: set[str] = set()   # the types a condition names, wherever it does
        self.joins: list = []
        self._flows: state_keys.Flows | None = None

    # ---- types
    def _type(self, text: str, at: int):
        rt = find_type(self.hub, self.member, text)
        if rt is None:
            raise QueryError(f"no type {text!r}", at)
        return rt

    def readable_types(self) -> list[str]:
        return types_of_any(self.hub, self.member)

    def flows(self) -> state_keys.Flows:
        """The workflows with states of their own that the records asked of follow, as far as the member may see them."""
        if self._flows is None:
            types = [k for rt in self.scope for k in self.hub.family(rt.id)] or self.readable_types()
            self._flows = state_keys.Flows(self.hub, self.member, types)
        return self._flows

    def columns(self, rt) -> listing.Columns:
        if rt.id not in self.cols:
            self.cols[rt.id] = listing.Columns(self.hub, self.member, rt)
        return self.cols[rt.id]

    def by_type(self, per: dict):
        """One expression for each type in scope (by the records' own type), or the only one."""
        if len(per) == 1:
            return next(iter(per.values()))
        return {"$switch": {"branches": [{"case": {"$in": ["$type", self.hub.family(t)]}, "then": e}
                                         for t, e in per.items()], "default": None}}

    # ---- a field
    def _unknown(self, name: str, at: int, rt=None):
        return QueryError(f"no field `{name}` on {(rt or self.scope[0]).label}", at)

    def field(self, name: str, at: int) -> _Info:
        low = name.lower()
        built = low in BUILTIN and not (low in OWN_FIRST and self._each_has(name))
        key = low if built else name
        if key in self.infos:
            return self.infos[key]
        if low in NOT_YET:
            raise QueryError(f"`{low}`: {NOT_YET[low]}", at)
        if built:
            return self._builtin(low)
        head, _, rest = name.partition(".")
        if self._names_person(head, rest):
            return self._of_person(name, head, rest, at)
        if not self.scope:
            raise QueryError(f"`{name}` is a field of a type: start with type = <Type> (without one, only "
                             f"{', '.join(dict.fromkeys((*BUILTIN, *OWN_FIRST)))} and text can be used)", at)
        if rest:
            return self._followed(name, head, rest, at)
        per, kinds = [], set()
        for rt in self.scope:
            f = listing._find(rt, name)
            if f is None or "*" in f["path"] or f.get("show", True) is False or self.columns(rt).hidden(f):
                raise self._unknown(name, at, rt)
            if f["type"] not in listing.FILTER_TYPES:  # one they read, and are told of
                what = ("holds more than one value can be compared with" if f["type"] not in ("text", "markdown")
                        else "holds writing: search its words with text ~ \"words\"" if f.get("search", True) else "holds writing no search looks in")
                raise QueryError(f"`{name}` on {rt.label} {what}", at)
            per.append((rt, f))
            kinds.add((f["type"], bool(f.get("list"))))
        if len(kinds) > 1:
            raise QueryError(f"`{name}` is not the same kind of field on {', '.join(rt.label for rt, _ in per)}", at)
        self.exprs[name] = self.by_type({rt.id: self.columns(rt).column(f)(f["path"]) for rt, f in per})
        today = self.today.isoformat()
        f0 = per[0][1]
        self.infos[name] = _Info(name, f0["type"], per, {rt.id: listing._Reader(self.hub, self.member, rt, f, today)
                                                         for rt, f in per}, bool(f0.get("list")))
        return self.infos[name]

    def _names_person(self, head: str, rest: str) -> bool:
        """Whether ``head`` is a person here: the assignee or the reporter every record has, over any types, or a member field of the
        one type searched."""
        fields = [person_field(rt, head) for rt in self.scope] or [BY_NAME.get(head)]
        return None not in fields and (bool(rest) or not self.scope) and (len(fields) == 1 or all(f in EVERY for f in fields))

    def _of_person(self, name: str, head: str, rest: str, at: int) -> _Info:
        """``assignee`` with no type, and ``assignee.manager``: a field of the record Nova keeps of whom a record names. To who may not
        see the members' records, or that field of them, there is no such field."""
        first = person_field(self.scope[0], head) if self.scope else BY_NAME[head]
        if not rest:
            of, f = SimpleNamespace(id="", lifecycle=None), first
            self.exprs[name] = vq._walk("$data", f["path"], index=False)
        else:
            of = members_type(self.hub.record_type)
            f = listing._find(of, rest) if of else None
            if f is None or f in EVERY or f["type"] not in listing.FILTER_TYPES or "*" in f["path"] or f.get("list") \
                    or f.get("show", True) is False or not self.hub.may_read(self.member, of.id) \
                    or visibility.hides_path(self.hub, self.member, of.id, f["path"]) \
                    or any(self.columns(rt).hidden(first) for rt in self.scope):
                raise self._unknown(name, at) if self.scope else QueryError(f"no field `{name}`", at)
            if head not in self.hops and len(self.hops) >= MAX_HOPS:
                raise QueryError(f"a query follows at most {MAX_HOPS} references", at)
            cols = self.columns(self.scope[0] if self.scope else of)
            before = len(cols.pipe.stages)
            self.exprs[name] = cols.pipe.read(vq.resolve(self.hub.record_type, cols.rt, name))
            self.joins += cols.pipe.stages[before:]   # followed for the first time: the person's own record
            self.hops.add(head)
        self.infos[name] = _Info(name, f["type"], [(of, f)], {of.id: listing._Reader(self.hub, self.member, of, f, self.today.isoformat())}, False)
        return self.infos[name]

    def _each_has(self, name: str) -> bool:
        """Whether every type asked for has a field of this name that the reader may read, and all of one kind."""
        own = [(rt, listing._find(rt, name)) for rt in self.scope]
        return bool(own) and all(f is not None and f.get("show", True) is not False and not self.columns(rt).hidden(f) for rt, f in own) \
            and len({f["type"] for _, f in own}) == 1

    def _followed(self, name: str, head: str, rest: str, at: int) -> _Info:
        """``owner.name``: a field of the record a reference field names, for one type."""
        if len(self.scope) != 1:
            raise QueryError(f"`{name}` follows a reference: it needs one type, type = <Type>", at)
        rt = self.scope[0]
        ref = listing._find(rt, head)
        if ref is None or ref["type"] != "reference" or ref.get("list") or "*" in ref["path"] \
                or self.columns(rt).hidden(ref) or len(ref.get("target") or []) != 1:
            raise self._unknown(name, at, rt)
        target = self.hub.record_type(ref["target"][0])
        if target is None or not all(self.hub.may_read(self.member, k) for k in self.hub.family(target.id)):
            raise self._unknown(name, at, rt)
        inner = listing._find(target, rest)
        if inner is None or inner["type"] not in listing.FILTER_TYPES or "*" in inner["path"] \
                or inner.get("show", True) is False \
                or any(visibility.hides_path(self.hub, self.member, k, inner["path"]) for k in self.hub.family(target.id)):
            raise self._unknown(name, at, rt)
        if head not in self.hops and len(self.hops) >= MAX_HOPS:
            raise QueryError(f"a query follows at most {MAX_HOPS} references", at)
        try:
            col = vq.resolve(self.hub.record_type, rt, name)
        except ValueError as exc:
            raise QueryError(str(exc), at) from None
        pipe = self.columns(rt).pipe
        before = len(pipe.stages)
        self.exprs[name] = pipe.read(col)
        if len(pipe.stages) > before:  # followed for the first time: the record it names, as its own page shows it
            self.joins += pipe.stages[before:]
        self.hops.add(head)
        today = self.today.isoformat()
        self.infos[name] = _Info(name, inner["type"], [(target, inner)],
                                 {target.id: listing._Reader(self.hub, self.member, target, inner, today)},
                                 bool(inner.get("list")))
        return self.infos[name]

    def _builtin(self, low: str) -> _Info:
        if low == "state":
            per = {}
            for rt in self.staged():
                per[rt.id] = self.columns(rt).status(rt.lifecycle["path"])
            self.exprs["state"] = self.by_type(per) if per else None
        readers = {}
        if low in OWN_FIRST:
            kinds = [t for rt in self.scope for t in self.hub.family(rt.id)] or self.readable_types()   # (a type under another may say it otherwise)
            self.exprs[low] = self.due(kinds) if low == "due" else self.finished(kinds) if low == "finished" else \
                {"$eq": [self.live(kinds), IN_FORCE]}
            nothing = SimpleNamespace(id="", lifecycle=None)   # no type's own field: they are read alike of any
            readers = {"": listing._Reader(self.hub, self.member, nothing, OWN_FIRST[low], self.today.isoformat())}
        kind = OWN_FIRST[low]["type"] if low in OWN_FIRST else "datetime" if low == "updated" else "string"
        info = _Info(low, kind, [], readers, False)
        self.infos[low] = info
        return info

    def due(self, kinds):
        """The day each record of ``kinds`` is due on in the organization's time zone, by its own type's field; None for one whose type
        names none, or keeps it from the reader."""
        said: dict[str, list] = {}
        for t in dict.fromkeys(kinds):
            rt = self.hub.record_type(t)
            f = rt.field(rt.due) if rt.due else None
            if f is not None and not self.columns(rt).hidden(f):
                day = vq._bucket_expr(self.columns(rt).column(f)(f["path"]), "day", self.hub.engine.zone().key, f["type"] == "datetime")
                said.setdefault(repr(day), [day, []])[1].append(t)
        return {"$switch": {"branches": [{"case": {"$in": ["$type", ts]}, "then": e} for e, ts in said.values()], "default": None}} \
            if said else None

    def work(self, kinds):
        """Whether the work on each record of ``kinds`` is ``open`` or ``finished`` (``finished.Finished``, the one answer: a view asks it
        too), by the marks of its own type and of the workflow it follows; None for one with no states. ``ends`` says it of a record read."""
        self.ends = Finished(self.hub, self.member, dict.fromkeys(kinds))
        return self.ends.expression(lambda v, rt, path: self.columns(rt).pipe.masked(v, rt, path, "$subject", "$_id"))

    def live(self, kinds):
        """Whether each record of ``kinds`` is ``in force`` (``Finished.in_force``), or null. ``ends`` says it of a record read."""
        self.ends = Finished(self.hub, self.member, dict.fromkeys(kinds))
        return self.ends.live_expression(
            lambda v, rt, path: self.columns(rt).pipe.masked(v, rt, path, "$subject", "$_id"))

    def finished(self, kinds):
        """The same as yes or no: one whose type has no states never is finished."""
        return {"$eq": [self.work(kinds), FINISHED]}

    def staged(self) -> list:
        """The types in scope (all they may read, with none) whose records have a state. It is read by whoever reads the
        type: a state has no scheme of its own (``schema``)."""
        types = self.scope or [self.hub.record_type(t) for t in self.readable_types()]
        flows = self.flows().of
        return [rt if rt.lifecycle else next(iter(flows[rt.id].values())) for rt in types
                if rt is not None and (rt.lifecycle or rt.id in flows)]

    # ---- values
    def _value(self, info: _Info, lit: tuple):
        text, at = lit[1], (lit[2] if len(lit) > 2 else 0)
        if text is None or not isinstance(text, (str, bool)) and info.kind in NUMBERS:
            return lit
        if not isinstance(text, str):  # title = 5: the words as they were written
            text = next((t[3] for t in tokens(self.q.src) if t[2] == at), str(text))
        if info.name == "type":
            kin = self.hub.family(self._type(text, at).id)
            self.named.update(kin)
            return ("list", [("lit", k) for k in kin])
        if info.name == "key":
            return ("lit", text.strip().upper(), at)
        if info.name == "updated":
            if not DAY.match(text.strip()):
                raise QueryError("updated is compared with a date or a time (write it '2026-01-31')", at)
            try:
                listing._day(text.strip()[:10])
            except listing._Bad as exc:
                raise QueryError(f"updated: {exc}", at) from None
            return ("lit", text.strip(), at)
        if info.name == "state" or any(rt.lifecycle and f["path"] == rt.lifecycle["path"] for rt, f in info.per) and (self.flows() or "/" in text):
            return self._state(text, at)
        reader = next(iter(info.readers.values()))
        if info.kind == "member":
            who = self._member(text)
            if who:
                return ("lit", who, at)
        if info.kind == "choice":
            text = self._choice(info, text)
        try:
            return ("lit", reader.value(text), at)
        except listing._Bad as exc:
            raise QueryError(f"{reader.f['label']}: {exc}", at, f"{reader.f['label']}: {exc.plain}") from None

    def _choice(self, info: _Info, text: str) -> str:
        """A choice as it is kept, from the words a page says it in ("In review"); as typed when it is no such words."""
        low = text.strip().lower()
        for rt, f in info.per:
            choices = f.get("choices") or []
            if low in (str(c).lower() for c in choices):
                return text
            state = bool(rt.lifecycle) and f["path"] == rt.lifecycle["path"]
            for c in choices:
                if low == (rt.state_label(c) if state else schema.choice_label(f, c)).lower():
                    return c
        return text

    def _member(self, text: str) -> str | None:
        """The id of the one person called ``text`` (their name), or None to read it as an id or ``me``."""
        if text.strip().lower() == "me" or self.hub.db.members.get(text.removeprefix("member:")):
            return None
        hits = [m["id"] for m in self.hub.members("person") if m["name"].lower() == text.strip().lower()]
        return hits[0] if len(hits) == 1 else None

    def _state(self, text: str, at: int):
        try:
            ids = self.flows().resolve(text, self.staged())
        except state_keys.Ambiguous as exc:
            raise QueryError(str(exc), at) from None
        if not ids:
            has = sorted({k for k, *_ in self.flows().options(self.staged())})
            raise QueryError(f"no state is called {text!r}" + (f": say {' or '.join(has)}" if has else ""), at)
        return ("lit", ids[0], at) if len(ids) == 1 else ("list", [("lit", s) for s in ids])

    # ---- the rewrite
    def rewrite(self, n):
        op = n[0]
        if op == "path":
            return self.path(n)
        if op in ("and", "or"):
            return (op, self.rewrite(n[1]), self.rewrite(n[2]))
        if op == "truthy":
            return self.alone(n[1])
        if op == "not":
            return (op, self.rewrite(n[1]))
        if op == "empty":
            return self.empty(n[1])
        if op == "folder":
            return self.folder(n)
        if op == "cmp":
            return self.cmp(n)
        if op == "call":
            raise QueryError(f"{n[1]}() is not part of a query", next((t[2] for t in tokens(self.q.src) if t[3] == n[1]), 0))
        if op in ("shift", "neg"):
            return (op, self.rewrite(n[1]), *n[2:])
        if op == "arith":
            return ("arith", n[1], self.rewrite(n[2]), self.rewrite(n[3]))
        if op == "list":
            return ("list", [self.rewrite(x) for x in n[1]])
        return n

    def alone(self, n):
        """What stands with no operator: a condition in brackets, or a yes or no field (``flag``: it is yes)."""
        if n[0] in ("and", "or", "not", "cmp", "empty", "folder", "truthy"):
            return self.rewrite(n)
        info = self.info_of(self.rewrite(n)) if n[0] == "path" else None
        if info is None:
            raise QueryError("a condition is a field, an operator and a value: state = open", _at(n))
        if info.kind != "boolean" or info.many:
            raise QueryError(f"what `{info.name}` is compared with is missing: write {info.name} = a value, or {info.name} is not empty", _at(n))
        return ("truthy", self.rewrite(n))

    def path(self, n):
        name = n[1]
        at = n[2] if len(n) > 2 else 0
        if name.lower() in ("me", "today"):
            return ("path", name.lower())
        if name.startswith("$"):
            return self.function(name[1:])
        if name.lower() == "text":
            raise QueryError('text is searched with ~: text ~ "words"', at)
        info = self.field(name, at)
        return ("path", "record." + info.name, at)

    def function(self, name: str):
        t = self.today
        if name == "myGroups":
            return ("list", [("lit", g) for g in (self.member.get("roles") or [])])
        if name == "startOfWeek":
            return ("lit", (t - timedelta(days=t.weekday())).isoformat())
        if name == "startOfMonth":
            return ("lit", t.replace(day=1).isoformat())
        return ("lit", ((t.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)).isoformat())

    def info_of(self, n) -> _Info | None:
        if n[0] == "path" and n[1].startswith("record."):
            return self.infos.get(n[1][7:])
        return None

    def empty(self, left):
        node = self.rewrite(left)
        info = self.info_of(node)
        if info is None:
            raise QueryError("is empty is asked of a field", left[2] if len(left) > 2 else 0)
        gone = ("list", []) if info.many else ("lit", "")
        return ("or", ("cmp", "==", node, ("lit", None)), ("cmp", "==", node, gone))

    def revising(self, info: _Info, lit) -> tuple | None:
        """``status = revising`` (a record whose draft is being revised): the same column the list filter reads."""
        reader = next(iter(info.readers.values()), None)
        if reader is None or not reader.revisable or not isinstance(lit[1], str) \
                or lit[1].strip().lower() not in listing.REVISING_WORDS:
            return None
        rt = info.per[0][0]
        self.exprs[listing.REVISING] = self.columns(rt).column(info.per[0][1])(listing.REVISING)
        return ("cmp", "==", ("path", "record." + listing.REVISING), ("lit", True))

    def cmp(self, n):
        sym, a, b = n[1], n[2], n[3]
        left = self.rewrite(a)
        info = self.info_of(left)
        if info is None:
            raise QueryError("a condition starts with the name of a field: state = open", _at(a))
        at = a[2] if len(a) > 2 else 0
        if sym == "in":
            items = b[1] if b[0] == "list" else [b]
            nodes = [self.one(info, left, "==", x, at) for x in items]
            if not nodes:
                return ("cmp", "in", left, ("list", []))
            node = nodes[0]
            for x in nodes[1:]:
                node = ("or", node, x)
            return node
        return self.one(info, left, sym, b, at)

    def one(self, info: _Info, left, sym: str, b, at: int):
        """``left sym b`` for one value (a value of an ``in`` is ``==``)."""
        if b[0] == "lit":
            hit = self.revising(info, b)
            if hit is not None:
                return hit if sym != "!=" else ("not", hit)
            b = self._value(info, b)
        else:
            b = self.worked_out(info, b)
        if info.name in ("type", "state") or info.many:
            if sym not in ("==", "!="):
                raise QueryError(f"{info.name} is compared with = or in, not {sym}", at)
            if b[0] == "list" and info.many:
                parts = [("cmp", "in", x, left) for x in b[1]] or [("lit", False)]
                node = parts[0]
                for x in parts[1:]:
                    node = ("or", node, x)
            elif info.many:
                node = ("cmp", "in", b, left)
            elif b[0] == "list":
                node = ("cmp", "in", left, b)
            else:
                node = ("cmp", "==", left, b)
            return ("not", node) if sym == "!=" else node
        if b[0] == "list":  # a function's list on the right of =: any of them
            parts = [("cmp", "==", left, x) for x in b[1]]
            node = parts[0] if parts else ("cmp", "in", left, ("list", []))
            for x in parts[1:]:
                node = ("or", node, x)
            return ("not", node) if sym == "!=" else node
        if info.kind == "datetime" and _is_day(b):
            return _on_day(sym, left, b)
        return ("cmp", sym, left, b)

    def worked_out(self, info: _Info, b):
        """A value the query works out (``me``, ``today - 7d``, ``myGroups()``, ``3 * 4``), when it is of the field's kind."""
        n = b
        while n[0] in ("shift", "neg"):
            n = n[1]
        name = n[1].lower() if n[0] == "path" else ""
        dated = b[0] in ("path", "shift") and name in ("today", "$startofweek", "$startofmonth", "$endofmonth")
        fits = (False if info.name in ("type", "key", "state") else
                dated if info.kind in DATES else
                b[0] in ("neg", "arith", "list") and not name if info.kind in NUMBERS else
                name in ("me", "$mygroups") and b[0] == "path" or b[0] == "list" if info.kind in ("string", "choice", "member", "reference") else
                False)
        if b[0] == "call" or b[0] == "list" and fits:
            return self.rewrite(b)
        if fits and name == "me" and info.kind == "reference":  # a record of the reader: how a reference names a person
            whose = [t for _, f in info.per for t in f.get("target") or [] if t in self.hub.member_types()]
            if whose:
                return ("lit", self.hub.own_ref(f"{whose[0]}/{self.member['id']}"), _at(n))
            fits = False
        if not fits:
            what = {"type": "the name of a type", "key": "a key, like ENG-12", "state": "the name of a state"}.get(info.name) or WANTS[info.kind]
            raise QueryError(f"`{info.name}` is compared with {what}", _at(b))
        return self.rewrite(b)

    def folder(self, n):
        mode, text, at = n[1], n[2], n[3]
        try:
            names = below(self.hub, self.member, place_of(self.hub, self.member, text), direct=mode == "in")
        except listing._Bad as exc:
            raise QueryError(f"folder: {exc}", at, f"folder: {exc.plain}") from None
        except TooMany as exc:
            raise QueryError(f"{text!r} {exc.message}", at) from None
        return self.kept(names)

    def kept(self, names):
        """The condition that a record is kept in one of the places ``names`` (None: in none at all), read from its own field for
        where it is kept, by its type; a person's, an agent's and a group's are found in Setup, which no field says (``Hub.found_where``), and so
        is one that no space holds and that nothing owns. One whose field the reader may not read says to them that it is kept nowhere."""
        if names and SETUP_REF in names:
            self.named.update(t for t in self.hub.types_of_members() if self.hub.found_in_setup(f"{t}/"))   # what is in Setup is asked for, and they are
        if "$place" not in self.exprs:
            said: dict[str, list] = {}   # each way a type says it: most say it in the one field, so the database tries few
            apart = self.hub.types_in_no_space()
            for t in self.placed():
                rt = self.hub.record_type(t)
                f = rt.field(rt.owner["field"]) if rt is not None and rt.owner else None
                if f is None and self.hub.found_in_setup(f"{t}/"):
                    said.setdefault("setup", [{"$literal": SETUP_REF}, []])[1].append(t)
                elif f is not None and not self.columns(rt).hidden(f):
                    e = self.columns(rt).column(f)(f["path"])
                    if t in apart and self.hub.found_in_setup(f"{t}/"):
                        e = {"$ifNull": [e, SETUP_REF]}
                    said.setdefault(repr(e), [e, []])[1].append(t)
            self.exprs["$place"] = {"$switch": {"branches": [{"case": {"$in": ["$type", ts]}, "then": e} for e, ts in said.values()],
                                                "default": None}} if said else None
        at = ("path", "record.$place")
        return ("cmp", "==", at, ("lit", None)) if names is None else ("cmp", "in", at, ("lit", names))

    def placed(self) -> list[str]:
        """The types of the records that are asked where they are kept."""
        return list(dict.fromkeys(k for t in ([r.id for r in self.scope] or self.readable_types()) for k in self.hub.family(t)))

    # ---- what is put aside
    def put_aside(self) -> dict[str, dict]:
        """The lifecycle of each type searched that puts a record aside (``gone``: a draft discarded, a folder removed)."""
        kinds = dict.fromkeys(k for t in ([r.id for r in self.scope] or self.readable_types()) for k in self.hub.family(t))
        rts = ((k, self.hub.record_type_for_reading(k)) for k in kinds)
        return {k: rt.lifecycle for k, rt in rts if rt is not None and (rt.lifecycle or {}).get("gone")}

    def names_aside(self, n, states: set, neg: bool = False):
        """The part of a condition that asks for records put aside, or None: what it says by naming the state they are in
        (``states``), with all that is said together with it. ``status = discarded AND owner = me`` asks for them;
        ``status != draft`` and ``NOT (status = draft)`` name no such state, so nothing deleted comes back by them.
        ``neg``: the condition stands under a NOT."""
        op = n[0]
        if op == "not":
            return self.names_aside(n[1], states, not neg)
        if op in ("and", "or"):
            named, todo = None, [n]
            while todo:   # a chain of them side by side, as ``Where.cond`` takes it
                x = todo.pop()
                if x[0] == op:
                    todo += [x[2], x[1]]
                elif part := self.names_aside(x, states, neg):
                    named = ("or", named, part) if named else part
            return ("and", ("not", n) if neg else n, named) if named else None   # it holds, and by a part that names the state
        if op != "cmp" or n[1] not in (("!=",) if neg else ("==", "in")):
            return None
        info = self.info_of(n[2])
        if info is None or "." in info.name or not (   # (owner.status is the state of another record)
                info.name == "state" or any(rt.lifecycle and f["path"] == rt.lifecycle["path"] for rt, f in info.per)):
            return None
        said = n[3][1] if n[3][0] == "list" else [n[3]]
        named = [x for x in said if x[0] == "lit" and x[1] in states]
        return ("cmp", "in", n[2], ("list", named)) if named else None

    # ---- the order
    def order(self) -> dict | None:
        keys = []
        for name, desc, at in self.q.order:
            if name.lower() == "text":
                raise QueryError("the words of a record are not ordered by", at)
            info = self.field(name, at)
            d = -1 if desc else 1
            if info.name in BUILTIN:
                e = self.exprs[info.name]
                if e is None:
                    raise QueryError("no type here has a state to order by" if info.name == "state" else "no type here says when it is due", at)
                keys.append({"_k": e, "dir": d, **({"text": True} if info.name in ("key", "type", "state") else {})})
            elif "." in info.name:
                if info.kind not in listing.SORT_TYPES or info.many:
                    raise QueryError(f"`{name}` cannot be ordered by", at)
                keys.append({"_k": self.exprs[info.name], "dir": d, **({"text": True} if info.kind == "string" else {})})
            else:
                per = {}
                for rt, f in info.per:
                    if f["type"] not in listing.SORT_TYPES or f.get("list"):
                        raise QueryError(f"`{name}` cannot be ordered by", at)
                    per[rt.id] = self.columns(rt).order(f, desc)
                keys.append({"_k": self.by_type({t: o["_k"] for t, o in per.items()}), "dir": d,
                             **({"text": True} if any(o.get("text") for o in per.values()) else {})})
        if not keys:
            return None
        return {**keys[0], **({"then": keys[1:]} if len(keys) > 1 else {})}


class Resolver(_Compiler):
    """The names a query over ``types`` may use, resolved as the query itself resolves them."""

    def __init__(self, hub, member, types: list):
        super().__init__(hub, member, Query(""))
        self.scope = list(types)

    def has(self, name: str) -> bool:
        try:
            self.field(name, 0)
        except QueryError:
            return False
        return True


def _at(n) -> int:
    """Where a node of the query was written: its own place, or that of the first thing in it that has one."""
    if n[0] in ("lit", "path"):
        return n[2] if len(n) > 2 else 0
    for x in n[1:]:
        for y in (x if isinstance(x, list) else [x]):
            if isinstance(y, tuple) and y and isinstance(y[0], str) and (at := _at(y)):
                return at
    return 0


def _is_day(v) -> bool:
    if v[0] == "lit":
        return isinstance(v[1], str) and bool(DAY.fullmatch(v[1]))
    if v[0] == "path":
        return v[1] == "today"
    return v[0] == "shift" and _is_day(v[1])


def _on_day(sym: str, left, day):
    """A time compared with a whole day: ``= D`` is from D up to the next day; ``<= D`` is before the next day."""
    nxt = ("shift", day, "+", 1, "d")
    whole = ("and", ("cmp", ">=", left, day), ("cmp", "<", left, nxt))
    if sym == "==":
        return whole
    if sym == "!=":
        return ("not", whole)
    if sym == "<=":
        return ("cmp", "<", left, nxt)
    if sym == ">":
        return ("cmp", ">=", left, nxt)
    return ("cmp", sym, left, day)


def compile(hub, member, q: Query | str, place: frozenset | None = None, *, by=None) -> Compiled:  # noqa: A001 - the module's own verb
    """``q`` as the database reads it for ``member``. ``place``: only of what is kept in one of these (:func:`below`), beside what the
    query says, and still without what a pattern under it holds. ``by``: the compiler, when it isn't a query a person typed (a
    view's widget: ``nova/any_record.py``). Raises :class:`QueryError`."""
    q = parse(q) if isinstance(q, str) else q
    c = (by or _Compiler)(hub, member, q)
    node = c.rewrite(q.ast) if q.ast is not None else None
    order = c.order()
    match = asked = None
    if node is not None:
        put_aside = c.put_aside()
        asked = c.names_aside(node, {s for lc in put_aside.values() for s in lc["gone"]})
        where = vq.Where(c.today.isoformat(), lambda path: c.exprs[path], fixed={"me": member["id"]})
        try:
            match = where.cond(node)
            if asked:  # what is put aside is found by the name of that state alone, and left out of all the rest
                is_aside = [{"$and": [{"$eq": ["$type", t]}, {"$in": [f"$data.{lc['path']}", {"$literal": list(lc["gone"])}]}]}
                            for t, lc in put_aside.items()]
                match = {"$and": [match, {"$or": [{"$not": [{"$or": is_aside}]}, where.cond(asked)]}]}
        except vq.Untranslatable as exc:
            raise QueryError(str(exc), 0) from None
    words = " ".join(t for t, _ in q.text) or None
    there = c.kept(place) if place is not None else None
    # a view is no part of what a list or a total of records holds: it is found by its words, or when its type is asked for
    kin = [r.id for r in c.scope] if c.scope else [t for t in c.readable_types() if words or t != hub.view_type()]
    if not c.scope and MEMBER_TYPE not in c.named:   # a member's own record is asked for by its type, as in any search of everything
        kin = [t for t in kin if t in c.named or t not in hub.types_of_members()]
    if words and len(words) > 200:
        raise QueryError("the words to search for are longer than 200 characters", q.text[0][1])
    held = [] if q.ast is not None and _contains(q.ast, "folder") else hub.held_by_patterns()
    if held:  # what a pattern holds is there to copy, so no list has it: it is found by asking for the pattern's contents
        out = {"$not": [{"$in": ["$_id", {"$literal": held}]}]}
        match = {"$and": [match, out]} if match is not None else out
    if place is not None:
        there = vq.Where(c.today.isoformat(), lambda path: c.exprs[path]).cond(there)
        match = {"$and": [match, there]} if match is not None else there
    return Compiled(kin, match, order, words, c.joins or None, c.scope, bool(asked), c)


class Result(NamedTuple):
    """A page of what a query finds. ``total``: how many in all, or None when counting them took too long; ``notes``: each
    limit that was met, in words; ``types``: the record types it names (none: every type)."""
    rows: list
    total: int | None
    limit: int
    offset: int
    notes: list
    types: list = []


def seconds(ms: int) -> str:
    """``2 seconds``, ``1 second``, ``0.5 seconds``: a time limit as a page says it."""
    return f"{ms / 1000:g} second{'' if ms == 1000 else 's'}"


def run(hub, member, q: Query | str, *, limit: int = 50, offset: int = 0, max_ms: int | None = None,
        place: frozenset | None = None, most: int = MAX_LIMIT) -> Result:
    """The page of records ``q`` finds for ``member`` (as they may see them) and how many there are in all. ``limit`` is
    at most ``most`` (``notes`` says when it was cut). ``place``: see :func:`compile`. ``max_ms``: the longest the database may work on the page,
    and again on the total; the organization's setting (``Hub.search_ms``) unless one is given. Raises :class:`QueryError`,
    and ``TooCostly`` when the page itself took too long (a total that did is said in ``notes``, beside the rows)."""
    max_ms = hub.search_ms() if max_ms is None else max_ms
    c = compile(hub, member, q, place)
    notes = []
    if limit > most:
        limit = most
        notes.append(f"A page is at most {most} records.")
    if not c.kin:
        return Result([], 0, limit, offset, notes, c.types)
    asked = {"text": c.text, "match": c.match, "joins": c.joins, "max_ms": max_ms, "as_seen": True, "aside": c.aside}
    rows = hub.search_records(member, c.kin, limit=limit, offset=max(offset, 0), order=c.order, **asked)
    try:
        total = hub.count_records(member, c.kin, **asked)
    except TooCostly:
        total = None
        notes.append(f"Counting every record this query finds took longer than {seconds(max_ms)}, so there is no total. "
                     f"Narrow the query to have one.")
    return Result(rows, total, limit, offset, notes, c.types)


# ------------------------------------------------------------------------------------------------ the columns
MAX_COLUMNS = 12
UPDATED = {"name": "updated", "path": "meta.lastUpdated", "type": "datetime", "label": "Updated"}


@dataclass
class Column:
    """A column of a list of records: its label and, for each type the list is of, the field it shows (``""``: whatever
    the type)."""
    name: str
    label: str
    fields: dict

    def field_of(self, hub, rec: dict) -> dict | None:
        """The field this column shows of ``rec``, by the record's own type; None when that type has no such field."""
        t = rec.get("resourceType") or ""
        if not t or t in self.fields:
            return self.fields.get(t) or next(iter(self.fields.values()))
        rt = hub.record_type_for_reading(t)
        for of, f in self.fields.items():
            if not of or rt is not None and rt.is_a(of) and any(x["path"] == f["path"] for x in rt.fields):
                return f
        return None


def columns_of(hub, member, rt) -> list[Column]:
    """The columns a list of ``rt``'s records has beside their name and status, those the reader may read."""
    return [Column(f["name"], f["label"], {rt.id: f}) for f in visibility.shown(hub, member, rt, schema.list_columns(rt), field_lines.SOMEWHERE)]


def offered_columns(hub, member, types: list) -> list[Column]:
    """The columns a reader may choose for a list of records of ``types``: the fields every one of them has and they may
    read, in the first type's order, and when each record is due and last changed. With no types: who has each, and who asked for it."""
    out = [] if types else [Column(f["name"], f["label"], {"": f}) for f in EVERY]
    for f in (listing.filterable(hub, member, types[0]) if types else []):
        same = [(rt, listing._find(rt, f["name"])) for rt in types]
        if all(g is not None and g in listing.filterable(hub, member, rt) for rt, g in same) \
                and not any(rt.lifecycle and g["path"] == rt.lifecycle["path"] for rt, g in same):
            out.append(Column(f["name"], f["label"], {rt.id: g for rt, g in same}))
    if "due" not in {c.name for c in out}:
        kinds = [hub.record_type(t) for rt in types for t in hub.family(rt.id)] or [hub.record_type(t) for t in hub.record_types() if hub.may_read(member, t)]
        dates = {rt.id: f for rt in kinds for f in visibility.shown(hub, member, rt, [rt.field(rt.due)] if rt.due else [], field_lines.SOMEWHERE)}
        if dates:
            out.append(Column("due", OWN_FIRST["due"]["label"], dates))
    return [*out, Column("updated", UPDATED["label"], {"": UPDATED})]


def choose(hub, member, types: list, names: list[str]) -> tuple[list[Column], list[str]]:
    """``(columns, problems)`` of the columns asked for by name over records of ``types``: with none asked for, those a
    list of the one type has, or when each was last changed. A name that is no field, or one the reader may not read, is
    left out and said, both in the same words. A record's key, name, type and state are always in its list."""
    names = [n for n in dict.fromkeys(n.strip() for n in names) if n]
    if not names:
        return (columns_of(hub, member, types[0]) if len(types) == 1 else offered_columns(hub, member, [])[-1:]), []
    offered = {c.name: c for c in offered_columns(hub, member, types)}
    always = {"key", "type", "state"} | {rt.lifecycle["field"] for rt in types if rt.lifecycle and rt.lifecycle.get("field")}
    got, problems = [], []
    for n in names:
        if n in offered:
            got.append(offered[n])
        elif n not in always:
            problems.append(f"no field `{n}` on {', '.join(rt.label for rt in types)}: that column is left out" if types else
                            f"`{n}` is a field of a type: name one in the query (type = <Type>) to have it as a column")
    if len(got) > MAX_COLUMNS:
        got = got[:MAX_COLUMNS]
        problems.append(f"A list has at most {MAX_COLUMNS} columns beside each record's name.")
    return got, problems
