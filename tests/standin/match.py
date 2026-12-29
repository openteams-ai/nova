"""Filters: ``compiled(filter)`` is a function from a stored document to whether the filter finds it."""

from __future__ import annotations

from pymongo.errors import OperationFailure

from .values import (CODES, MISSING, NAMES, NUMBERS, NUMERIC_NAMES, NotInStandin, Regex, collating, key, options_of, rank,
                     regex)


def bad(words: str, code: int = 2) -> OperationFailure:
    return OperationFailure(words, code, {"ok": 0.0, "errmsg": words, "code": code})


# ---------------------------------------------------------------------------------------------- what a path leads to
def _walk(v, parts, i, out, by_index=False) -> None:
    if i == len(parts):
        out.append((v, by_index))
        return
    p = parts[i]
    t = type(v)
    if t is dict:
        if p in v:
            _walk(v[p], parts, i + 1, out)
        else:
            out.append((MISSING, False))
    elif t is list:
        for x in v:
            if type(x) is dict:
                _walk(x, parts, i, out)
        if p.isdigit() and int(p) < len(v):   # (past the end it leads nowhere, not to a missing field, nor does a plain value there)
            x = v[int(p)]
            if i + 1 == len(parts) or type(x) in (dict, list):
                _walk(x, parts, i + 1, out, True)
    else:
        out.append((MISSING, False))


def reached(doc, parts) -> list:
    """Every value the path leads to, through arrays, each with whether an array's index led there last."""
    out: list = []
    _walk(doc, parts, 0, out)
    return out


def _any(path: str, test, whole=None):
    """A document has a value at ``path`` that passes ``test``: the value itself, or, when it is an array, one of its elements
    or the array. ``whole``: the array itself is put to this instead (None: to ``test`` too)."""
    whole = whole or test
    if "." not in path:
        def one(doc):
            v = doc.get(path, MISSING)
            if type(v) is list:
                for x in v:
                    if test(x):
                        return True
                return whole(v)
            return test(v)
        return one
    parts = path.split(".")

    def far(doc):
        for v, by_index in reached(doc, parts):
            if type(v) is list:
                if whole(v) or (not by_index and any(test(x) for x in v)):
                    return True
            elif test(v):
                return True
        return False
    return far


def _never(_):
    return False


# ------------------------------------------------------------------------------------------------- the operators
def _equals(x):
    t = type(x)
    if x is None:
        return lambda v: v is None or v is MISSING
    words = collating()
    if t is str and words is None:
        return lambda v: v == x and type(v) is str
    if t is bool:
        return lambda v: v is x
    if t is Regex:
        raise NotInStandin("a pattern to be equal to")
    k = key(x, words)
    if t in NUMBERS:
        return lambda v: type(v) in NUMBERS and key(v) == k
    r = rank(x)
    return lambda v: rank(v) == r and key(v, words) == k


def _compares(op: str, x):
    if x is None:   # only null is as great as null, or as small
        return _equals(None) if op in ("$gte", "$lte") else _never
    t = type(x)
    if t is Regex:
        raise NotInStandin(f"{op} of a pattern")
    words = collating()
    r, k = rank(x), key(x, words)
    if t in NUMBERS and x != x:   # not-a-number is as great, and as small, as itself alone
        return _equals(x) if op in ("$gte", "$lte") else _never
    text = t is str and words is None

    def cmp(v):
        if text:
            if type(v) is not str:
                return False
            a, b = v, x
        else:
            if rank(v) != r:
                return False
            a, b = key(v, words), k
            if r == 10 and v != v:
                return False
        return a > b if op == "$gt" else a >= b if op == "$gte" else a < b if op == "$lt" else a <= b
    return cmp


def _pattern(pattern: str, options: str):
    rx = regex(pattern, options).search
    return lambda v: type(v) is str and rx(v) is not None


def _in(xs):
    if type(xs) is not list:
        raise bad("$in needs an array")
    if collating():
        tests = [_pattern(x.pattern, options_of(x)) if type(x) is Regex else _equals(x) for x in xs]
        return lambda v: any(t(v) for t in tests)
    texts = {x for x in xs if type(x) is str}
    rest = [_pattern(x.pattern, options_of(x)) if type(x) is Regex else _equals(x) for x in xs if type(x) is not str]
    if not rest:
        return lambda v: type(v) is str and v in texts
    if len(rest) == 1 and None in xs:
        return lambda v: v is None or v is MISSING or (type(v) is str and v in texts)
    return lambda v: (type(v) is str and v in texts) or any(t(v) for t in rest)


def _types(x):
    names = set()
    for one in x if type(x) is list else [x]:
        if type(one) is str:
            if one == "number":
                names |= NUMERIC_NAMES
            elif one in CODES.values():
                names.add(one)
            else:
                raise bad(f"Unknown type name alias: {one}")
        elif type(one) in NUMBERS and one in CODES:
            names.add(CODES[int(one)])
        else:
            raise bad(f"Invalid numerical type code: {one}")
    return lambda v: v is not MISSING and NAMES[type(v)] in names


def _field(path: str, cond):
    """The test of one field: ``cond`` is a value to equal, a pattern, or an object of operators."""
    if type(cond) is Regex:
        return _any(path, _pattern(cond.pattern, options_of(cond)))
    if type(cond) is not dict or not cond or not next(iter(cond)).startswith("$"):
        if type(cond) is dict and any(k.startswith("$") for k in cond):
            raise bad(f"unknown operator: {next(k for k in cond if k.startswith('$'))}")
        return _any(path, _equals(cond))
    tests = [_operator(path, op, x, cond) for op, x in cond.items() if op != "$options"]
    if "$options" in cond and "$regex" not in cond:
        raise bad("$options needs a $regex")
    if len(tests) == 1:
        return tests[0]
    return lambda doc: all(t(doc) for t in tests)


def _not(test):
    return lambda doc: not test(doc)


def _operator(path: str, op: str, x, cond):
    if op == "$eq":
        return _any(path, _equals(x))
    if op == "$ne":
        return _not(_any(path, _equals(x)))
    if op in ("$gt", "$gte", "$lt", "$lte"):
        return _any(path, _compares(op, x))
    if op == "$in":
        return _any(path, _in(x))
    if op == "$nin":
        if type(x) is not list:
            raise bad("$nin needs an array")
        return _not(_any(path, _in(x)))
    if op == "$exists":
        parts, want = path.split("."), x is not None and x is not False and not (type(x) in NUMBERS and x == 0)
        return lambda doc: any(v is not MISSING for v, _ in reached(doc, parts)) is want
    if op == "$type":
        return _any(path, _types(x))
    if op == "$regex":
        opts = cond.get("$options")
        if type(x) is Regex:
            return _any(path, _pattern(x.pattern, options_of(x) if opts is None else opts))
        if type(x) is not str:
            raise bad("$regex has to be a string")
        return _any(path, _pattern(x, opts or ""))
    if op == "$not":
        if type(x) is Regex:
            return _not(_field(path, x))
        if type(x) is not dict or not x:
            raise bad("$not needs a regex or a document")
        if not all(k.startswith("$") for k in x):
            raise bad(f"unknown operator: {next(iter(x))}")
        return _not(_field(path, x))
    if op == "$size":
        if type(x) not in NUMBERS or x < 0 or x != int(x):
            raise bad(f"Failed to parse $size. Expected a non-negative number in: $size: {x!r}")
        parts = path.split(".")
        return lambda doc: any(type(v) is list and len(v) == x for v, _ in reached(doc, parts))
    if op == "$all":
        if type(x) is not list:
            raise bad("$all needs an array")
        if any(type(one) is dict and any(k.startswith("$") for k in one) for one in x):
            raise NotInStandin("$all with operators in it")
        tests = [_any(path, _pattern(one.pattern, options_of(one)) if type(one) is Regex else _equals(one)) for one in x]
        return (lambda doc: all(t(doc) for t in tests)) if tests else _never
    if op == "$elemMatch":
        if type(x) is not dict:
            raise bad("$elemMatch needs an Object")
        parts = path.split(".")
        if x and next(iter(x)).startswith("$") and next(iter(x)) not in ("$and", "$or", "$nor", "$expr"):
            inner = _field("v", x)

            def fits(e):
                if type(e) is list:
                    raise NotInStandin("$elemMatch over an array in an array")
                return inner({"v": e})
        else:
            each = compiled(x)

            def fits(e):
                if type(e) is list:
                    raise NotInStandin("$elemMatch over an array in an array")
                return type(e) is dict and each(e)
        return lambda doc: any(type(v) is list and any(fits(e) for e in v) for v, _ in reached(doc, parts))
    if op in ("$mod", "$where", "$text", "$jsonSchema", "$geoWithin", "$geoIntersects", "$near", "$nearSphere", "$bitsAllSet",
              "$bitsAnySet", "$bitsAllClear", "$bitsAnyClear", "$comment"):
        raise NotInStandin(f"the query operator {op}")
    raise bad(f"unknown operator: {op}")


def compiled(flt):
    tests = []   # [(test, whether it works out an expression)]
    for k, x in flt.items():
        if not k.startswith("$"):
            tests.append((_field(k, x), False))
        elif k in ("$and", "$or", "$nor"):
            if type(x) is not list or not x:
                raise bad(f"{k} must be a nonempty array")
            if any(type(one) is not dict for one in x):
                raise bad(f"{k} entries need to be full objects")
            parts = [compiled(one) for one in x]
            if k == "$and":
                tests += [(p, _works_out(one)) for p, one in zip(parts, x)]
            else:
                either = (lambda doc, parts=parts: any([t(doc) for t in parts])) if _works_out(x) else lambda doc, parts=parts: any(t(doc) for t in parts)
                tests.append((either if k == "$or" else _not(either), _works_out(x)))
        elif k == "$expr":
            from .expr import expression, truth
            value = expression(x)
            tests.append((lambda doc, value=value: truth(value({"ROOT": doc, "CURRENT": doc})), True))
        elif k in ("$where", "$text", "$jsonSchema", "$comment", "$sampleRate", "$alwaysTrue", "$alwaysFalse"):
            raise NotInStandin(f"{k} in a filter")
        else:
            raise bad(f"unknown top level operator: {k}. If you have a field name that starts with a '$' symbol, consider using "
                      "$getField or $setField.")
    if len(tests) == 1:
        return tests[0][0]
    plain, worked = [t for t, of in tests if not of], [t for t, of in tests if of]
    if worked:   # the server asks in an order of its own, and an expression may fail: each is worked out for every document
        return lambda doc: all([t(doc) for t in worked]) and all(t(doc) for t in plain)
    return lambda doc: all(t(doc) for t in plain)


def _works_out(x) -> bool:
    if type(x) is dict:
        return "$expr" in x or any(_works_out(v) for k, v in x.items() if k in ("$and", "$or", "$nor"))
    return type(x) is list and any(map(_works_out, x))


# ------------------------------------------------------------------------------------------------------------ order
_EMPTY = (0,)   # what an empty array is in an index and a sort: below null
_NULL = (5,)    # what a field that is not there is


def entries(doc, paths: list[list[str]], words=None) -> list[tuple]:
    """What an index over ``paths`` holds a document under, and a sort by them goes by: a key for each path, once for every
    element of the array on the way (one array: two at once are refused, as the server does)."""
    out: list = []
    _entries(doc, [list(p) for p in paths], [None] * len(paths), out, words)
    return out


def _entries(doc: dict, left: list, held: list, out: list, words) -> None:
    array, where, at = None, [], []
    left, held = list(left), list(held)
    for i, parts in enumerate(left):
        if held[i] is not None:
            continue
        v, n = doc, 0
        if parts == ["_id"] and type(doc.get("_id")) is list:
            raise NotInStandin("a sort by an _id that is an array")
        while n < len(parts) and type(v) is dict:
            v = v.get(parts[n], MISSING)
            n += 1
        if type(v) is list:
            if array is not None and parts[:n] != where:   # (not "another array": a pipeline may have put one in two places)
                raise bad("cannot sort with keys that are parallel arrays")
            if n < len(parts) and parts[n].isdigit():
                raise NotInStandin("a sort or an index by a place in an array")
            array, where, left[i] = v, parts[:n], parts[n:]
            at.append(i)
        else:
            held[i] = _NULL if v is MISSING or n < len(parts) else key(v, words)
    if array is None:
        out.append(tuple(held))
        return
    for x in array or [MISSING]:
        now = list(held)
        for i in at:
            if not left[i]:
                now[i] = _EMPTY if x is MISSING else key(x, words)
        _entries(x if type(x) is dict else {}, left, now, out, words)


class _Down:
    """A key that sorts the other way."""
    __slots__ = ("k",)

    def __init__(self, k):
        self.k = k

    def __lt__(self, other):
        return other.k < self.k

    def __eq__(self, other):
        return other.k == self.k


def ordered(rows: list, spec, doc_of=lambda r: r, words=None, most: int | None = None) -> list:
    """``rows`` in the order ``spec`` (``[(path, 1 or -1), ...]``) gives, steady: ties stay as they were. With only the first
    ``most`` of them wanted the server keeps no more than those as it goes, and which of two that tie it keeps, and where, is not said."""
    spec = list(spec)
    for path, way in spec:
        if way not in (1, -1) or type(way) is bool:
            raise NotInStandin(f"a sort by {way!r}")
    paths, down = [p.split(".") for p, _ in spec], [w < 0 for _, w in spec]
    plain = [p for p, _ in spec] if words is None and all(len(p) == 1 for p in paths) else None
    alone = down[0] if len(set(down)) == 1 else None    # all the same way: turned round as a whole

    def by(r):
        doc = doc_of(r)
        if plain is not None:   # only whole fields, and texts or numbers in them
            got = []
            for p in plain:
                v = doc.get(p, MISSING)
                if type(v) is list:
                    break
                got.append((15, v) if type(v) is str else _NULL if v is MISSING else key(v))
            else:
                return tuple(got) if alone is not None else tuple([_Down(k) if d else k for k, d in zip(got, down)])
        many = entries(doc, paths, words)
        if alone is not None:
            return max(many) if alone else min(many)
        return min(tuple([_Down(k) if d else k for k, d in zip(m, down)]) for m in many)
    if most is None or most >= len(rows):
        return sorted(rows, key=by, reverse=bool(alone))
    held = sorted(((by(r), i, r) for i, r in enumerate(rows)), key=lambda x: x[0], reverse=bool(alone))
    if any(a[0] == b[0] for a, b in zip(held[:most], held[1:most + 1])):
        raise NotInStandin(f"the first {most} by {', '.join(p for p, _ in spec)} where some tie (the server says not which comes first: sort by the _id as well)")
    return [r for _, _, r in held]
