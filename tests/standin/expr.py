"""Aggregation expressions: ``expression(e)`` is a function from ``{"ROOT": document, "CURRENT": document, variable: value}`` to
the value MongoDB computes, ``MISSING`` where it computes none."""

from __future__ import annotations

import contextlib
import math
import re
from datetime import datetime, timedelta, timezone
from decimal import ROUND_CEILING, ROUND_FLOOR, ROUND_HALF_EVEN, Decimal, localcontext
from zoneinfo import ZoneInfo

from bson import Decimal128, Int64, ObjectId, Regex, encode
from bson.decimal128 import create_decimal128_context
from pymongo.errors import OperationFailure

from .match import bad
from .update import added
from .values import MISSING, NUMBERS, NotInStandin, collating, key, name, number, options_of, regex

_DECIMAL = create_decimal128_context()


def truth(v) -> bool:
    return not (v is None or v is MISSING or v is False or (type(v) in NUMBERS and number(v) == 0))


def none(v) -> bool:
    return v is None or v is MISSING


def utc(d: datetime) -> datetime:
    """As the database keeps a date: UTC, no zone, whole milliseconds."""
    d = d.astimezone(timezone.utc).replace(tzinfo=None)
    return d.replace(microsecond=d.microsecond // 1000 * 1000)


def now() -> datetime:
    """The server's clock, which is the machine's and never the test's."""
    return utc(datetime.now(timezone.utc))


# ------------------------------------------------------------------------------------------------------------- paths
def follow(v, parts, i=0):
    """What a path leads to in an expression: through an array, the list of what it leads to in each object there."""
    while i < len(parts):
        t = type(v)
        if t is dict:
            v = v.get(parts[i], MISSING)
            i += 1
        elif t is list:
            got = [follow(x, parts, i) for x in v if type(x) is dict]
            return [x for x in got if x is not MISSING]
        else:
            return MISSING
    return v


def _path(text: str):
    if text.startswith("$$"):
        var, _, rest = text[2:].partition(".")
        parts = rest.split(".") if rest else []
        if var == "NOW":
            return lambda env: follow(now(), parts)
        if var == "REMOVE":
            return lambda env: MISSING
        if var not in ("ROOT", "CURRENT") and not re.match(r"[a-z\x80-\U0010ffff]", var):
            raise NotInStandin(f"the variable $${var}")

        def of(env):
            if var not in env:
                raise bad(f"Use of undefined variable: {var}", 17276)
            return follow(env[var], parts) if parts else env[var]
        return of
    parts = text[1:].split(".")
    if "" in parts:
        raise bad("FieldPath field names may not be empty strings.", 15998)
    if len(parts) == 1:
        p = parts[0]
        return lambda env: env["CURRENT"].get(p, MISSING)
    return lambda env: follow(env["CURRENT"], parts)


def _constant(e) -> bool:
    """Whether an expression says the same whatever the document is: also ``{"$ifNull": [3, "$a"]}``, which never gets to ``a``."""
    t = type(e)
    if t is str:
        return not e.startswith("$")
    if t is dict:
        return "$literal" in e or ("$getField" not in e and all(_constant(x) for x in e.values())) or any(_decided(k, x) for k, x in e.items())
    return all(_constant(x) for x in e) if t is list else True


def chosen(k: str, x) -> list:
    """What an operator that leaves some of its operands out chooses by, one after the other."""
    if k == "$cond":
        return [x["if"] if type(x) is dict else x[0]]
    if k == "$switch":
        return [b["case"] for b in x["branches"]]
    return x if k in ("$ifNull", "$and", "$or") and type(x) is list else []


def _decided(k: str, x) -> bool:
    for i, one in enumerate(chosen(k, x)):
        if not _constant(one):
            if k in ("$and", "$or"):   # (the server puts the constants of these together)
                continue
            return False
        with working_out():
            v = expression(one)({})
        if k == "$ifNull" and not none(v) or k == "$and" and not truth(v) or k == "$or" and truth(v):
            return True
        if k == "$cond":
            return _constant((x["then"] if truth(v) else x["else"]) if type(x) is dict else x[1 if truth(v) else 2])
        if k == "$switch" and truth(v):
            return _constant(x["branches"][i]["then"])
    return False


@contextlib.contextmanager
def working_out():
    """An expression that can't be worked out is refused, and no error of the database: which documents the server tries one on,
    and whether it does at all, is its own choice, and it leaves out what nothing asks for."""
    try:
        yield
    except OperationFailure as exc:
        raise NotInStandin(f"an expression or a sort that fails ({exc})") from exc


def _known(answer: bool, parts: list):
    """What a constant decides. The other parts are worked out all the same: one that fails may fail the whole."""
    def of(env):
        if "CURRENT" in env:   # (there is no document yet where a constant is worked out)
            for p in parts:
                p(env)
        return answer
    return of


def expression(e):
    t = type(e)
    if t is str:
        return _path(e) if e.startswith("$") else lambda env: e
    if t is list:
        parts = [expression(x) for x in e]
        return lambda env: [None if (v := p(env)) is MISSING else v for p in parts]
    if t is dict:
        first = next(iter(e), "")
        if first.startswith("$"):
            if len(e) != 1:
                raise bad("an object representing an expression must have exactly one field", 15983)
            make = OPS.get(first)
            if make is None:
                raise NotInStandin(f"the expression {first}")
            got = make(e[first])
            if first in ("$and", "$or") and _decided(first, e[first]):
                return _known(first == "$or", _all_args(e[first]))
            if first != "$literal" and _constant(e):   # the server works this out before it reads a document
                with working_out():
                    got({})
            return got
        if odd := [k for k in e if k.startswith("$") or "." in k]:
            raise NotInStandin(f"an object with the field {odd[0]} in an expression")
        fields = [(k, expression(x)) for k, x in e.items()]
        return lambda env: {k: v for k, p in fields if (v := p(env)) is not MISSING}
    return lambda env: e


# --------------------------------------------------------------------------------------------------------- operators
OPS: dict = {}


def op(*names):
    def put(fn):
        for n in names:
            OPS[n] = fn
        return fn
    return put


def _args(x, least: int, most: int | None = None, what: str = "an expression") -> list:
    """The operands: a list, or one that is not in a list."""
    xs = x if type(x) is list else [x]
    if not least <= len(xs) <= (most or least):
        raise bad(f"Expression {what} takes {least} arguments. {len(xs)} were passed in.", 16020)
    return [expression(a) for a in xs]


def _all_args(x) -> list:
    return [expression(a) for a in (x if type(x) is list else [x])]


def _named(x, what: str, needs: tuple, may: tuple = ()) -> dict:
    if type(x) is not dict:
        raise bad(f"{what} needs an object as its argument")
    if more := set(x) - set(needs) - set(may):
        raise NotInStandin(f"{what} with {', '.join(sorted(more))}")
    if gone := [n for n in needs if n not in x]:
        raise bad(f"Missing '{gone[0]}' parameter to {what}")
    return {k: expression(v) for k, v in x.items()}


def one(least: int, most: int | None = None):
    """An operator that is a function of its operands' values."""
    def put(fn):
        def make(x):
            args = _args(x, least, most)
            return lambda env: fn(*[a(env) for a in args])
        return make
    return put


OPS["$literal"] = lambda x: (lambda env: x)


@op("$let")
def _let(x):
    if set(x) != {"vars", "in"}:
        raise bad("$let needs vars and in")
    sets, inside = [(k, expression(v)) for k, v in x["vars"].items()], expression(x["in"])
    return lambda env: inside({**env, **{k: v(env) for k, v in sets}})


@op("$cond")
def _cond(x):
    if type(x) is dict:
        if set(x) != {"if", "then", "else"}:
            raise bad("$cond needs if, then and else", 17083)
        x = [x["if"], x["then"], x["else"]]
    test, yes, no = _args(x, 3)
    return lambda env: yes(env) if truth(test(env)) else no(env)


@op("$switch")
def _switch(x):
    if more := set(x) - {"branches", "default"}:
        raise bad(f"$switch found an unknown argument: {sorted(more)[0]}", 40067)
    branches = [(expression(b["case"]), expression(b["then"])) for b in x["branches"]]
    last = expression(x["default"]) if "default" in x else None

    def pick(env):
        for case, then in branches:
            if truth(case(env)):
                return then(env)
        if last is None:
            raise bad("$switch could not find a matching branch for an input, and no default was specified.", 40066)
        return last(env)
    return pick


@op("$and")
def _and(x):
    parts = _all_args(x)
    return lambda env: all(truth(p(env)) for p in parts)


@op("$or")
def _or(x):
    parts = _all_args(x)
    return lambda env: any(truth(p(env)) for p in parts)


@op("$not")
def _not(x):
    (part,) = _args(x, 1)
    return lambda env: not truth(part(env))


def _compare(test):
    def make(x):
        a, b = _args(x, 2)
        words = collating()

        def cmp(env):
            u, v = a(env), b(env)
            if type(u) is str and type(v) is str and words is None:
                return test(u, v)
            return test(key(u, words), key(v, words))
        return cmp
    return make


OPS["$eq"] = _compare(lambda a, b: a == b)
OPS["$ne"] = _compare(lambda a, b: a != b)
OPS["$gt"] = _compare(lambda a, b: a > b)
OPS["$gte"] = _compare(lambda a, b: a >= b)
OPS["$lt"] = _compare(lambda a, b: a < b)
OPS["$lte"] = _compare(lambda a, b: a <= b)


@op("$ifNull")
def _if_null(x):
    if type(x) is not list or len(x) < 2:
        raise bad("$ifNull needs at least two arguments", 1257300)
    parts = _all_args(x)

    def pick(env):
        for p in parts:
            v = p(env)
            if not none(v):
                return v
        return v
    return pick


OPS["$type"] = one(1)(name)
OPS["$isArray"] = one(1)(lambda v: type(v) is list)
OPS["$isNumber"] = one(1)(lambda v: type(v) in NUMBERS)


# arrays and objects ------------------------------------------------------------------------------------------------
def _array(v, words: str, code: int) -> list:
    if type(v) is not list:
        raise bad(f"{words}, found: {name(v)}", code)
    return v


@op("$in")
def _in(x):
    a, b = _args(x, 2)
    words = collating()

    def held(env):
        v, xs = a(env), _array(b(env), "$in requires an array as a second argument", 40081)
        if type(v) is str and words is None:
            return any(type(x) is str and x == v for x in xs)
        k = key(v, words)
        return any(key(x, words) == k for x in xs)
    return held


@op("$size")
@one(1)
def _size(v):
    return len(_array(v, "The argument to $size must be an array", 17124))


def _whole(v, what: str, code: int) -> int:
    if type(v) not in NUMBERS or number(v) != int(number(v)):
        raise bad(f"{what} needs a whole number, found {name(v)}", code)
    return int(number(v))


@op("$arrayElemAt")
@one(2)
def _elem(xs, i):
    if none(xs) or none(i):
        return None
    _array(xs, "$arrayElemAt's first argument must be an array", 28689)
    i = _whole(i, "$arrayElemAt", 28690)
    return xs[i] if -len(xs) <= i < len(xs) else MISSING


@op("$indexOfArray")
@one(2)
def _index_of(xs, v):
    if none(xs):
        return None
    _array(xs, "$indexOfArray requires an array as a first argument", 40090)
    k = key(v)
    return next((i for i, x in enumerate(xs) if key(x) == k), -1)


@op("$slice")
@one(2, 3)
def _slice(xs, a, *n):
    if none(xs) or none(a) or any(none(v) for v in n):
        return None
    _array(xs, "First argument to $slice must be an array", 28724)
    a = _whole(a, "$slice", 28725)
    if not n:
        return xs[a:] if a < 0 else xs[:a]
    n = _whole(n[0], "$slice", 28727)
    if n <= 0:
        raise bad("Third argument to $slice must be positive", 28729)
    a = max(len(xs) + a, 0) if a < 0 else a
    return xs[a:a + n]


@op("$concatArrays")
def _concat_arrays(x):
    parts = _all_args(x)

    def put(env):
        out: list = []
        for p in parts:
            v = p(env)
            if none(v):
                return None
            out += _array(v, "$concatArrays only supports arrays", 28664)
        return out
    return put


@op("$filter")
def _filter(x):
    if type(x) is not dict or set(x) - {"input", "as", "cond"}:
        raise NotInStandin("$filter with more than input, as and cond")
    xs, test, var = expression(x["input"]), expression(x["cond"]), x.get("as", "this")

    def pick(env):
        v = xs(env)
        if none(v):
            return None
        return [e for e in _array(v, "input to $filter must be an array", 28651) if truth(test({**env, var: e}))]
    return pick


@op("$map")
def _map(x):
    if type(x) is not dict or set(x) - {"input", "as", "in"}:
        raise bad("$map needs input, as and in", 16879)
    xs, each, var = expression(x["input"]), expression(x["in"]), x.get("as", "this")

    def make(env):
        v = xs(env)
        if none(v):
            return None
        return [None if (g := each({**env, var: e})) is MISSING else g
                for e in _array(v, "input to $map must be an array", 16883)]
    return make


def _has_all(x, what: str, codes: dict, no_object: int, unknown: int) -> None:
    """``x`` says each of ``codes`` (what it needs -> the number of the refusal without it) and nothing else, asked in the server's order."""
    if type(x) is not dict:
        raise bad(f"{what} only supports an object as its argument", no_object)
    for k in x:
        if k not in codes:
            raise bad(f"{what} found an unknown argument: {k}", unknown)
    for k, code in codes.items():
        if k not in x:
            raise bad(f"{what} requires '{k}' to be specified", code)


@op("$reduce")
def _reduce(x):
    _has_all(x, "$reduce", {"input": 40077, "initialValue": 40078, "in": 40079}, 40075, 40076)
    xs, first, each = expression(x["input"]), expression(x["initialValue"]), expression(x["in"])

    def put(env):
        v = xs(env)
        if none(v):
            return None
        got = first(env)
        for e in _array(v, "$reduce requires that 'input' be an array", 40080):
            got = each({**env, "this": e, "value": got})
        return got
    return put


@op("$anyElementTrue")
@one(1)
def _any_true(xs):
    return any(truth(v) for v in _array(xs, "$anyElementTrue's argument must be an array", 17041))


@op("$setIntersection")
def _intersection(x):
    parts, words = _all_args(x), collating()

    def common(env):
        got, held = None, []
        for p in parts:
            v = p(env)
            if none(v):
                return None
            held.append(v)
            have = {key(e, words): e for e in reversed(_array(v, "All operands of $setIntersection must be arrays", 17047))}
            got = have if got is None else {k: e for k, e in got.items() if k in have}
        one_kind([e for v in held for e in v if key(e, words) in got], words)
        return [got[k] for k in sorted(got or ())]
    return common


@op("$setUnion")
def _union(x):
    parts, words = _all_args(x), collating()

    def all_of(env):
        held: list = []
        for p in parts:
            v = p(env)
            if none(v):
                return None
            held += _array(v, "All operands of $setUnion must be arrays", 17043)
        got = {key(e, words): e for e in one_kind(held, words)}
        return [got[k] for k in sorted(got)]
    return all_of


@op("$unsetField")
def _unset_field(x):
    _has_all(x, "$unsetField", {"field": 4161102, "input": 4161109}, 4161100, 4161101)
    f = x["field"]["$literal"] if type(x["field"]) is dict and set(x["field"]) == {"$literal"} else x["field"]
    if type(f) is not str or f is x["field"] and f.startswith("$"):
        raise NotInStandin("$unsetField of a field that is not a constant text")
    of = expression(x["input"])

    def without(env):
        v = of(env)
        if none(v):
            return None
        if type(v) is not dict:
            raise bad(f"$unsetField requires 'input' to evaluate to type Object, but got {name(v)}", 4161105)
        return {k: e for k, e in v.items() if k != f}
    return without


@op("$objectToArray")
@one(1)
def _to_array(v):
    if none(v):
        return None
    if type(v) is not dict:
        raise bad(f"$objectToArray requires a document input, found: {name(v)}", 40390)
    return [{"k": k, "v": x} for k, x in v.items()]


@op("$mergeObjects")
def _merge(x):
    parts, alone = _all_args(x), type(x) is not list

    def merged(env):
        vs = [p(env) for p in parts]
        if alone and type(vs[0]) is list:
            raise NotInStandin("$mergeObjects of one array")
        out: dict = {}
        for v in vs:
            if none(v):
                continue
            if type(v) is not dict:
                raise bad(f"$mergeObjects requires object inputs, but input is of type {name(v)}", 40400)
            out.update(v)
        return out
    return merged


@op("$getField")
def _get_field(x):
    if type(x) is dict and "field" in x:
        parts = _named(x, "$getField", ("field", "input"))
        field, of = parts["field"], parts["input"]
    else:
        field, of = expression(x), _path("$$CURRENT")

    def get(env):
        f, v = field(env), of(env)
        if type(f) is not str:
            raise bad("$getField requires 'field' to evaluate to type String", 3041704)
        if v is None:
            return None
        return v.get(f, MISSING) if type(v) is dict else MISSING
    return get


# text ----------------------------------------------------------------------------------------------------------------
def _text(v, what: str) -> str:
    """A value where a text is wanted: nothing is no text, a whole number is written out."""
    if none(v):
        return ""
    if type(v) is str:
        return v
    if type(v) in (int, Int64):
        return str(int(v))
    raise NotInStandin(f"{what} of a value of the type {name(v)}")


@op("$concat")
def _concat(x):
    parts = _all_args(x)

    def put(env):
        out = []
        for p in parts:
            v = p(env)
            if none(v):
                return None
            if type(v) is not str:
                raise bad(f"$concat only supports strings, not {name(v)}", 16702)
            out.append(v)
        return "".join(out)
    return put


_LOWER = {c: c + 32 for c in range(65, 91)}   # only ASCII letters have a case here
OPS["$toLower"] = one(1)(lambda v: _text(v, "$toLower").translate(_LOWER))


@op("$strLenCP")
@one(1)
def _length(v):
    if type(v) is not str:
        raise bad(f"$strLenCP requires a string argument, found: {name(v)}", 34471)
    return len(v)


@op("$substrCP")
@one(3)
def _substr(v, a, n):
    s = _text(v, "$substrCP")
    if type(a) not in NUMBERS or type(n) not in NUMBERS:
        raise bad("$substrCP: starting index and length must be numeric", 34450)
    a, n = _whole(a, "$substrCP", 34451), _whole(n, "$substrCP", 34453)
    if a < 0 or n < 0:
        raise bad("$substrCP: starting index and length must be non-negative", 34455 if a < 0 else 34454)
    return s[a:a + n]


@op("$indexOfCP")
@one(2)
def _index_cp(s, find):
    if none(s):
        return None
    if type(s) is not str:
        raise bad(f"$indexOfCP requires a string as the first argument, found: {name(s)}", 40093)
    if type(find) is not str:
        raise bad(f"$indexOfCP requires a string as the second argument, found: {name(find)}", 40094)
    return s.find(find)


@op("$split")
@one(2)
def _split(s, by):
    if none(s) or none(by):
        return None
    if type(s) is not str:
        raise bad(f"$split requires an expression that evaluates to a string as a first argument, found: {name(s)}", 40085)
    if type(by) is not str:
        raise bad(f"$split requires an expression that evaluates to a string as a second argument, found: {name(by)}", 40086)
    if not by:
        raise bad("$split requires a non-empty separator", 40087)
    return s.split(by)


@op("$replaceOne")
def _replace_one(x):
    parts = _named(x, "$replaceOne", ("input", "find", "replacement"))
    codes = {"input": 51746, "find": 51745, "replacement": 51744}

    def put(env):
        got = {k: parts[k](env) for k in codes}
        for k, v in got.items():
            if not none(v) and type(v) is not str:
                raise bad(f"$replaceOne requires that '{k}' be a string, found: {name(v)}", codes[k])
        return None if any(map(none, got.values())) else got["input"].replace(got["find"], got["replacement"], 1)
    return put


@op("$regexMatch")
def _regex_match(x):
    parts = _named(x, "$regexMatch", ("input", "regex"), ("options",))

    def found(env):
        s, r, o = parts["input"](env), parts["regex"](env), parts["options"](env) if "options" in parts else ""
        if type(r) is Regex:
            r, o = r.pattern, o or options_of(r)
        if none(s) or none(r):
            return False
        if type(s) is not str:
            raise bad(f"$regexMatch needs 'input' to be of type string, found {name(s)}", 51104)
        if type(r) is not str:
            raise bad("$regexMatch needs 'regex' to be of type string or regex", 51105)
        return regex(r, o or "").search(s) is not None
    return found


# numbers ---------------------------------------------------------------------------------------------------------------
def whole(n: int, long: bool = False):
    if not -(1 << 63) <= n < 1 << 63:
        raise NotInStandin("a whole number past 64 bits")
    return Int64(n) if long or not -(1 << 31) <= n < 1 << 31 else n


def _numeric(v, what: str, code: int):
    if type(v) not in NUMBERS:
        raise bad(f"{what} only supports numeric types, not {name(v)}", code)
    return v


def _rounds(what: str, floats, how):
    @op(what)
    @one(1)
    def rounded(v):
        if none(v):
            return None
        _numeric(v, what, 28765)
        if type(v) in (int, Int64):
            return v
        if type(v) is float:
            return float(floats(v)) if math.isfinite(v) else v
        return Decimal128(v.to_decimal().quantize(Decimal(1), rounding=how, context=_DECIMAL))
    return rounded


_rounds("$ceil", math.ceil, ROUND_CEILING)
_rounds("$floor", math.floor, ROUND_FLOOR)


@op("$add")
def _add(x):
    parts = _all_args(x)

    def summed(env):
        vs = [p(env) for p in parts]
        if any(none(v) for v in vs):
            if any(not none(v) and type(v) is not datetime and type(v) not in NUMBERS for v in vs):
                raise NotInStandin("$add of nothing and of what is no number (null or an error, by which the server looks at first)")
            return None
        dates = [v for v in vs if type(v) is datetime]
        if len(dates) > 1:
            raise bad("only one date allowed in an $add expression", 16612)
        got = 0
        for v in vs:
            if type(v) is not datetime:
                got = added(got, _numeric(v, "$add", 16554))
        if dates:
            if type(got) not in (int, Int64):
                raise NotInStandin("a date and a part of a millisecond")
            return dates[0] + timedelta(milliseconds=int(got))
        return got
    return summed


@op("$subtract")
@one(2)
def _subtract(a, b):
    if none(a) or none(b):
        return None
    if type(a) is datetime:
        if type(b) is datetime:
            return Int64((a - b) // timedelta(milliseconds=1))
        if type(b) in (int, Int64):
            return a - timedelta(milliseconds=int(b))
        raise NotInStandin(f"a date less a {name(b)}")
    if type(a) not in NUMBERS or type(b) not in NUMBERS:
        raise bad(f"can't $subtract {name(b)} from {name(a)}", 16556)
    if type(b) is Decimal128:
        return added(a, Decimal128(_DECIMAL.minus(b.to_decimal())))
    return added(a, -b if type(b) is float else Int64(-b) if type(b) is Int64 else -b)


@op("$divide")
@one(2)
def _divide(a, b):
    if none(a) or none(b):
        return None
    if type(a) not in NUMBERS or type(b) not in NUMBERS:
        raise bad(f"$divide only supports numeric types, not {name(a)} and {name(b)}", 16609)
    if number(b) == 0:
        raise bad("can't $divide by zero", 2)
    if Decimal128 in (type(a), type(b)):
        if float in (type(a), type(b)):
            raise NotInStandin("a double and a decimal in one division")
        return Decimal128(_DECIMAL.divide(Decimal(number(a)), Decimal(number(b))))
    return a / b


def total(vs):
    """``$sum``: of the numbers among the values, as the widest type of them."""
    kinds = {type(v) for v in vs} & NUMBERS
    ns = [v for v in vs if type(v) in NUMBERS]
    if Decimal128 in kinds:
        if float in kinds:
            raise NotInStandin("a sum of doubles and decimals")
        with localcontext(_DECIMAL):
            return Decimal128(sum((Decimal(number(v)) for v in ns), Decimal(0)))
    if float in kinds:
        return math.fsum(ns)
    return whole(sum(int(n) for n in ns), Int64 in kinds)


def one_kind(vs: list, words=None) -> list:
    """``vs``, of which only one of those that are equal is kept: refused where equal ones differ (1 and 1.0, or two words that
    ``words`` makes one), as which of them the server keeps goes by the order it works in."""
    seen: dict = {}
    for v in vs:
        was = seen.setdefault(key(v, words), v)
        if was is not v and (words or type(was) is not type(v) or type(v) in (dict, list, float, Decimal128)) and encode({"v": was}) != encode({"v": v}):
            raise NotInStandin("which one of two equal values of different types is kept")
    return vs


def least(vs, words=None):
    held = [v for v in vs if not none(v)]
    return min(held, key=lambda v: key(v, words)) if held else None


def greatest(vs, words=None):
    held = [v for v in vs if not none(v)]
    return max(held, key=lambda v: key(v, words)) if held else None


def average(vs):
    ns = [v for v in vs if type(v) in NUMBERS]
    if not ns:
        return None
    if any(type(n) is Decimal128 for n in ns):
        return Decimal128(_DECIMAL.divide(total(ns).to_decimal(), Decimal(len(ns))))
    return math.fsum(ns) / len(ns)


def _over(fn):
    def make(x):
        words = collating()
        if fn not in (least, greatest):
            pick = fn
        else:
            def pick(vs):
                return fn(vs, words)
        if type(x) is list and len(x) != 1:
            parts = _all_args(x)
            if fn in (least, greatest):
                return lambda env: pick(one_kind([p(env) for p in parts], words))
            return lambda env: pick([p(env) for p in parts])
        part = expression(x[0] if type(x) is list else x)

        def of(env):
            v = part(env)
            return pick(v if type(v) is list else [v])
        return of
    return make


for _n, _f in (("$sum", total), ("$min", least), ("$max", greatest), ("$avg", average)):
    OPS[_n] = _over(_f)


@op("$toInt")
@one(1)
def _to_int(v):
    if none(v):
        return None
    t = type(v)
    if t is bool:
        return int(v)
    if t is str:
        if not re.fullmatch(r"[+-]?[0-9]+", v):
            raise bad(f"Failed to parse number '{v}' in $convert with no onError value", 241)
        n = int(v)
    elif t in NUMBERS:
        n = number(v)
        if n != n or n in (math.inf, -math.inf):
            raise bad("Attempt to convert NaN or infinity value to integer type in $convert with no onError value", 241)
        n = int(n)
    else:
        raise bad(f"Unsupported conversion from {name(v)} to int in $convert with no onError value", 241)
    if not -(1 << 31) <= n < 1 << 31:
        raise bad("Conversion would overflow target type in $convert with no onError value", 241)
    return n


@op("$toDecimal")
@one(1)
def _to_decimal(v):
    if none(v) or type(v) is Decimal128:
        return None if none(v) else v
    if type(v) is bool or type(v) in (int, Int64):
        return Decimal128(Decimal(int(v)))
    if type(v) is float:   # fifteen digits, always written out: 1.5 is 1.50000000000000
        if not math.isfinite(v):
            raise NotInStandin("an infinite double made a decimal")
        d = Decimal(v)
        if d == 0:
            return Decimal128("0")
        return Decimal128(d.quantize(Decimal((0, (1,), d.adjusted() - 14)), rounding=ROUND_HALF_EVEN, context=_DECIMAL))
    if type(v) is str and re.fullmatch(r"[+-]?[0-9]{1,30}(\.[0-9]{1,30})?", v):
        return Decimal128(v)
    if type(v) is str:
        raise NotInStandin(f"$toDecimal of the text {v!r}")
    raise bad(f"Unsupported conversion from {name(v)} to decimal in $convert with no onError value", 241)


@op("$toString")
@one(1)
def _to_string(v):
    if none(v) or type(v) is str:
        return None if none(v) else v
    if type(v) is bool:
        return "true" if v else "false"
    if type(v) in (int, Int64):
        return str(int(v))
    if type(v) is ObjectId:
        return str(v)
    if type(v) is datetime:
        return _date_text(v, "%Y-%m-%dT%H:%M:%S.%LZ", timezone.utc)
    raise NotInStandin(f"$toString of a value of the type {name(v)}")


# dates --------------------------------------------------------------------------------------------------------------------
def _zone(v):
    if v in ("UTC", "GMT", "Z"):
        return timezone.utc
    if m := re.fullmatch(r"([+-])(\d\d):?(\d\d)?", v):
        away = timedelta(hours=int(m[2]), minutes=int(m[3] or 0))
        return timezone(-away if m[1] == "-" else away)
    try:
        return ZoneInfo(v)
    except (KeyError, ValueError, OSError):
        raise bad(f'unrecognized time zone identifier: "{v}"', 40485) from None


def _date_text(d: datetime, fmt: str, zone) -> str:
    at = d.replace(tzinfo=timezone.utc).astimezone(zone)
    off = at.utcoffset() // timedelta(minutes=1)
    iso = at.isocalendar()
    says = {"Y": f"{at.year:04}", "m": f"{at.month:02}", "d": f"{at.day:02}", "H": f"{at.hour:02}", "M": f"{at.minute:02}",
            "S": f"{at.second:02}", "L": f"{at.microsecond // 1000:03}", "j": f"{at.timetuple().tm_yday:03}", "u": str(iso.weekday),
            "V": f"{iso.week:02}", "G": f"{iso.year:04}", "z": f"{'-' if off < 0 else '+'}{abs(off) // 60:02}{abs(off) % 60:02}",
            "%": "%"}
    out, i = [], 0
    while i < len(fmt):
        if fmt[i] == "%":
            i += 1
            if fmt[i:i + 1] not in says:
                raise NotInStandin(f"%{fmt[i:i + 1]} in a date's format")
            out.append(says[fmt[i]])
        else:
            out.append(fmt[i])
        i += 1
    return "".join(out)


@op("$dateToString")
def _date_to_string(x):
    parts = _named(x, "$dateToString", ("date",), ("format", "timezone", "onNull"))

    def text(env):
        d = parts["date"](env)
        fmt = parts["format"](env) if "format" in parts else "%Y-%m-%dT%H:%M:%S.%LZ"
        zone = parts["timezone"](env) if "timezone" in parts else "UTC"
        if none(d):
            return parts["onNull"](env) if "onNull" in parts else None
        if none(fmt) or none(zone):
            return None
        if type(d) is not datetime:
            raise bad(f"can't convert from BSON type {name(d)} to Date", 16006)
        return _date_text(d, fmt, _zone(zone))
    return text


_ISO = re.compile(r"(\d{4})-(\d\d)-(\d\d)[T ](\d\d):(\d\d)(?::(\d\d)(?:\.(\d{1,9}))?)?(Z|[+-]\d\d:?\d\d)")


@op("$dateFromString")
def _date_from_string(x):
    parts = _named(x, "$dateFromString", ("dateString",), ("format", "onError", "onNull"))

    def read(env):
        s = parts["dateString"](env)
        if none(s):
            return parts["onNull"](env) if "onNull" in parts else None
        fmt = parts["format"](env) if "format" in parts else None
        try:
            if type(s) is not str:
                raise ValueError(f"$dateFromString requires that 'dateString' be a string, found: {name(s)}")
            if fmt == "%Y-%m-%d":
                if not (m := re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})", s)):
                    raise ValueError(f"Error parsing date string '{s}'")
                return datetime(int(m[1]), int(m[2]), int(m[3]))
            if fmt is not None:
                raise NotInStandin(f"the date format {fmt!r} to read by")
            if not (m := _ISO.fullmatch(s)):
                raise NotInStandin(f"the date {s!r} to read without a format")
            hour, minute, second = int(m[4]), int(m[5]), int(m[6] or 0)
            if hour == 24 or second == 60:
                raise NotInStandin(f"the time in {s!r}")
            ms = int((m[7] or "0").ljust(3, "0")[:3])
            return utc(datetime(int(m[1]), int(m[2]), int(m[3]), hour, minute, second, ms * 1000, tzinfo=_zone(m[8])))
        except (ValueError, OverflowError) as exc:
            if "onError" in parts:
                return parts["onError"](env)
            raise bad(str(exc), 241) from None
    return read


@op("$dateTrunc")
def _date_trunc(x):
    parts = _named(x, "$dateTrunc", ("date", "unit"), ("timezone", "startOfWeek"))

    def cut(env):
        d, unit = parts["date"](env), parts["unit"](env)
        zone = parts["timezone"](env) if "timezone" in parts else "UTC"
        if none(d) or none(unit) or none(zone):
            return None
        if type(d) is not datetime:
            raise bad(f"$dateTrunc requires 'date' to be convertible to a date, but got {name(d)}", 5439012)
        at = d.replace(tzinfo=timezone.utc).astimezone(_zone(zone)).replace(hour=0, minute=0, second=0, microsecond=0)
        if unit == "week":
            start = parts["startOfWeek"](env) if "startOfWeek" in parts else "sunday"
            days = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
            if type(start) is not str or start.lower()[:3] not in days:
                raise bad(f"$dateTrunc parameter 'startOfWeek' value cannot be recognized as a day of a week: {start}", 9)
            at -= timedelta(days=(at.weekday() - days.index(start.lower()[:3])) % 7)
        elif unit == "month":
            at = at.replace(day=1)
        elif unit == "year":
            at = at.replace(month=1, day=1)
        elif unit != "day":
            raise NotInStandin(f"$dateTrunc by {unit}")
        return utc(at)
    return cut
