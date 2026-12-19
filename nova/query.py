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
and ``field is not empty``. Values are data in the pipeline, never text to parse: a string holding ``$where`` or a brace
is only a string to compare with.

Built-in names: ``type`` (a record type, by its name, label or plural), ``key``, ``state`` (the lifecycle state, by
its name or its label), ``updated``, ``text`` (``text ~ "words"``: every word starts a word of what the reader may
read of the record; at the top level, joined to the rest by AND, as the database's words match cannot sit under OR),
``me``, ``today``, ``myGroups()``, ``startOfWeek()`` (a Monday), ``startOfMonth()`` and ``endOfMonth()``. A date
written without a time, compared with a time (``updated <= '2026-01-05'``), is the whole of that day. ``in folder
"<key or name>"`` keeps the records the folder (or space, or package) holds directly, ``under "<key or name>"`` those at
any depth below it, found through the owner chain. A field of a reference is followed once (``owner.name``), for one
type only, and at most three references are followed in a query. A value is on the right of an operator; a field
is never compared with another field.

Not yet: ``state_changed`` (when a record entered its state, which needs the state's own time on the record) and
``created`` (the time of its first version, which its row does not keep yet). A field of a type needs ``type = X`` (or
``type in (X, Y)``, each with the field); with no type, only the built-in names are read.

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
from . import listing
from . import views_query as vq
from . import visibility
from .records import TooCostly  # noqa: F401 - what a caller of ``run`` catches

MAX_LIMIT = 200
MAX_HOPS = 3
MAX_LIST = 100
MAX_FOLDER_RECORDS = 5000
DEFAULT_MAX_MS = 2000
NOT_YET = {"state_changed": "when a record entered its state is not in the language yet",
           "created": "when a record was first made is not in the language yet"}
KEYWORDS = {"and", "or", "not", "in", "is", "empty", "order", "by", "asc", "desc", "under", "folder"}
FUNCTIONS = ("myGroups", "startOfWeek", "startOfMonth", "endOfMonth")
VALUE_WORDS = ("me", "today", "true", "false", "null")
BUILTIN = ("type", "key", "state", "updated")
DAY = re.compile(r"\d{4}-\d{2}-\d{2}")

TOKEN = re.compile(
    r"""\s*(?:(?P<date>\d{4}-\d{2}-\d{2}(?![A-Za-z0-9_]))|(?P<shift>[+-]\s*\d{1,4}\s*[dwmy](?![A-Za-z0-9_]))"""
    r"""|(?P<num>\d+(?:\.\d+)?)|(?P<str>'[^']*'|"[^"]*")"""
    r"""|(?P<op>==|!=|<>|<=|>=|=|<|>|~|\(|\)|\[|\]|,|\+|-|\*|/)"""
    r"""|(?P<word>[A-Za-z_](?:[A-Za-z0-9_]|-(?=[A-Za-z_]))*(?:\.[A-Za-z_](?:[A-Za-z0-9_]|-(?=[A-Za-z_]))*)*))""")


class QueryError(ValueError):
    """A query that cannot be used, in words, with the character offset in the text (``pos``) of what is wrong."""

    def __init__(self, message: str, pos: int = 0):
        super().__init__(message)
        self.message, self.pos = message, pos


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
        if kind == "date":
            kind, val = "str", f"'{text}'"
        elif kind == "op":
            val = {"=": "==", "<>": "!="}.get(text, text)
        out.append((kind, val, m.start(m.lastgroup), text))
        pos = m.end()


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
        at = self.at()
        mode = "under" if self.take()[1].lower() == "under" else "in"
        if mode == "in":
            self.take()  # folder
        kind, val = self.peek()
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
    toks = _tokens(src)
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
    database condition, or None), ``order``, ``text`` (the words, or None) and ``joins`` (the stages that bring in
    the records a reference follows)."""
    kin: list
    match: dict | None
    order: dict | None
    text: str | None
    joins: list | None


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
        self.exprs: dict[str, object] = {"type": "$type", "key": "$key", "updated": "$updated_at", "$id": "$_id"}
        self.infos: dict[str, _Info] = {}
        self.hops: set[str] = set()
        self.joins: list = []

    # ---- types
    def _type(self, text: str, at: int):
        low = text.strip().lower()
        for tid, rt in self.hub.record_types().items():
            if low in (tid.lower(), str(rt.label).lower(), str(rt.plural).lower()) and self.hub.may_read(self.member, tid):
                return rt
        raise QueryError(f"no type {text!r}", at)

    def readable_types(self) -> list[str]:
        return [t for t in self.hub.record_types() if self.hub.may_read(self.member, t)]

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
        key = low if low in BUILTIN else name
        if key in self.infos:
            return self.infos[key]
        if low in NOT_YET:
            raise QueryError(f"`{low}`: {NOT_YET[low]}", at)
        if low in BUILTIN:
            return self._builtin(low)
        if not self.scope:
            raise QueryError(f"`{name}` is a field of a type: start with type = <Type> (without one, only "
                             f"{', '.join(BUILTIN)} and text can be used)", at)
        head, _, rest = name.partition(".")
        if rest:
            return self._followed(name, head, rest, at)
        per, kinds = [], set()
        for rt in self.scope:
            f = listing._find(rt, name)
            if f is None or f["type"] not in listing.FILTER_TYPES or "*" in f["path"] or f.get("show", True) is False \
                    or self.columns(rt).hidden(f):
                raise self._unknown(name, at, rt)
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
            for rt in (self.scope or [self.hub.record_type(t) for t in self.readable_types()]):
                if rt is not None and rt.lifecycle:
                    per[rt.id] = self.columns(rt).status(rt.lifecycle["path"])
            self.exprs["state"] = self.by_type(per) if per else None
        info = _Info(low, "datetime" if low == "updated" else "string", [], {}, False)
        self.infos[low] = info
        return info

    # ---- values
    def _value(self, info: _Info, lit: tuple):
        text, at = lit[1], (lit[2] if len(lit) > 2 else 0)
        if not isinstance(text, str):
            return lit
        if info.name == "type":
            rt = self._type(text, at)
            return ("list", [("lit", k) for k in self.hub.family(rt.id)])
        if info.name == "key":
            return ("lit", text.strip().upper(), at)
        if info.name == "updated":
            if not DAY.match(text.strip()):
                raise QueryError("updated is compared with a date or a time (write it '2026-01-31')", at)
            return ("lit", text.strip(), at)
        if info.name == "state":
            return self._state(text, at)
        reader = next(iter(info.readers.values()))
        if info.kind == "member":
            who = self._member(text)
            if who:
                return ("lit", who, at)
        try:
            return ("lit", reader.value(text), at)
        except listing._Bad as exc:
            raise QueryError(f"{reader.f['label']}: {exc}", at) from None

    def _member(self, text: str) -> str | None:
        """The id of the one person called ``text`` (their name), or None to read it as an id or ``me``."""
        if text.strip().lower() == "me" or self.hub.db.members.get(text.removeprefix("member:")):
            return None
        hits = [m["id"] for m in self.hub.members("person") if m["name"].lower() == text.strip().lower()]
        return hits[0] if len(hits) == 1 else None

    def _state(self, text: str, at: int):
        low = text.strip().lower()
        ids = []
        for rt in (self.scope or [self.hub.record_type(t) for t in self.readable_types()]):
            for st in ((rt.lifecycle or {}).get("states") or []) if rt is not None else []:
                if low in (str(st).lower(), rt.state_label(st).lower()) and st not in ids:
                    ids.append(st)
        if not ids:
            raise QueryError(f"no state is called {text!r}", at)
        return ("lit", ids[0], at) if len(ids) == 1 else ("list", [("lit", s) for s in ids])

    # ---- the rewrite
    def rewrite(self, n):
        op = n[0]
        if op == "path":
            return self.path(n)
        if op in ("and", "or"):
            return (op, self.rewrite(n[1]), self.rewrite(n[2]))
        if op in ("not", "truthy"):
            return (op, self.rewrite(n[1]))
        if op == "empty":
            return self.empty(n[1])
        if op == "folder":
            return self.folder(n)
        if op == "cmp":
            return self.cmp(n)
        if op == "call":
            raise QueryError(f"{n[1]}() is not part of a query", 0)
        if op in ("shift", "neg"):
            return (op, self.rewrite(n[1]), *n[2:])
        if op == "arith":
            return ("arith", n[1], self.rewrite(n[2]), self.rewrite(n[3]))
        if op == "list":
            return ("list", [self.rewrite(x) for x in n[1]])
        return n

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
            return ("cmp", sym, left, self.rewrite(b))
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
        if b[0] == "lit" and isinstance(b[1], str):
            hit = self.revising(info, b)
            if hit is not None:
                return hit if sym != "!=" else ("not", hit)
            b = self._value(info, b)
        else:
            b = self.rewrite(b)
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

    def folder(self, n):
        mode, text, at = n[1], n[2], n[3]
        reader = listing._Reader(self.hub, self.member, SimpleNamespace(lifecycle=None),
                                 {"type": "reference", "target": ["*"], "path": "folder", "label": "folder"},
                                 self.today.isoformat())
        try:
            ref = reader._record(text)
        except listing._Bad as exc:
            raise QueryError(f"folder: {exc}", at) from None
        found: list[str] = []
        todo = [ref]
        while todo:
            below = [r for r in self.hub.owned_directly(todo.pop()) if r not in found]
            found += below
            if len(found) > MAX_FOLDER_RECORDS:
                raise QueryError(f"{text!r} holds more than {MAX_FOLDER_RECORDS} records: say a folder further down", at)
            if mode == "under":
                todo += below
        return ("cmp", "in", ("path", "record.$id"), ("list", [("lit", r) for r in found]))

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
                    raise QueryError("no type here has a state to order by", at)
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


def compile(hub, member, q: Query | str) -> Compiled:  # noqa: A001 - the module's own verb
    """``q`` as the database reads it for ``member``. Raises :class:`QueryError`."""
    q = parse(q) if isinstance(q, str) else q
    c = _Compiler(hub, member, q)
    node = c.rewrite(q.ast) if q.ast is not None else None
    order = c.order()
    match = None
    if node is not None:
        where = vq.Where(c.today.isoformat(), lambda path: c.exprs[path], fixed={"me": member["id"]})
        try:
            match = where.cond(node)
        except vq.Untranslatable as exc:
            raise QueryError(str(exc), 0) from None
    kin = [r.id for r in c.scope] if c.scope else c.readable_types()
    words = " ".join(t for t, _ in q.text) or None
    if words and len(words) > 200:
        raise QueryError("the words to search for are longer than 200 characters", q.text[0][1])
    return Compiled(kin, match, order, words, c.joins or None)


class Result(NamedTuple):
    rows: list
    total: int
    limit: int
    offset: int
    notes: list


def run(hub, member, q: Query | str, *, limit: int = 50, offset: int = 0, max_ms: int = DEFAULT_MAX_MS) -> Result:
    """The page of records ``q`` finds for ``member`` (as they may see them) and how many there are in all. ``limit`` is
    at most :data:`MAX_LIMIT` (``notes`` says when it was cut). Raises :class:`QueryError` and ``TooCostly``."""
    c = compile(hub, member, q)
    notes = []
    if limit > MAX_LIMIT:
        limit = MAX_LIMIT
        notes.append(f"A page is at most {MAX_LIMIT} records.")
    if not c.kin:
        return Result([], 0, limit, offset, notes)
    rows = hub.search_records(member, c.kin, text=c.text, limit=limit, offset=max(offset, 0), match=c.match,
                              order=c.order, joins=c.joins, max_ms=max_ms)
    total = hub.count_records(member, c.kin, text=c.text, match=c.match, joins=c.joins, max_ms=max_ms)
    return Result(rows, total, limit, offset, notes)
