"""Aggregation pipelines: ``run(rows, stages, rows_of)`` gives the documents the stages make of ``rows``. No document that goes in
is changed. ``rows_of(name)``: the documents of another collection, for a ``$lookup``."""

from __future__ import annotations

from . import expr
from .expr import expression, none
from .match import _equals, bad, compiled, ordered, reached
from .values import MISSING, NUMBERS, NotInStandin, collating, hold, key, name


def _env(doc) -> dict:
    return {"ROOT": doc, "CURRENT": doc}


# ------------------------------------------------------------------------------------------------- which fields, and what in them
def _shape(spec: dict, stage: str) -> dict:
    """A projection as a tree: ``{field: True (kept), False (left out), a tree, or an expression's function}``."""
    tree: dict = {}

    def put(at, parts, v):
        for p in parts[:-1]:
            if p not in at:
                at[p] = {}
            at = at[p]
            if type(at) is not dict:
                raise bad(f"Invalid {stage} :: caused by :: Path collision at {'.'.join(parts)}", 31249)
        if parts[-1] in at:
            raise bad(f"Invalid {stage} :: caused by :: Path collision at {'.'.join(parts)}", 31250)
        at[parts[-1]] = v

    def read(at, x):
        for k, v in x.items():
            parts = k.split(".")
            if k.startswith("$") or "" in parts:
                raise bad(f"FieldPath {k!r} is no field", 16410)
            if type(v) is dict and v and not next(iter(v)).startswith("$"):
                sub: dict = {}
                read(sub, v)
                put(at, parts, sub)
            elif type(v) is dict and not v:
                raise NotInStandin(f"an empty object in {stage}")
            elif stage == "$project" and (type(v) is bool or type(v) in NUMBERS):
                put(at, parts, expr.truth(v))
            else:
                put(at, parts, expression(v))
    read(tree, spec)
    return tree


def _leaves(tree):
    for v in tree.values():
        if type(v) is dict:
            yield from _leaves(v)
        else:
            yield v


def kept(v, tree: dict):
    """``v`` with only the fields of ``tree``: in the order it has them; of an array, of each object in it (and an object for what
    is none, where the tree puts something in it)."""
    if type(v) is list:
        made = any(callable(x) for x in _leaves(tree)) and any(type(x) not in (dict, list) for x in v)
        return [kept(x, tree) if type(x) in (dict, list) else {} for x in v if made or type(x) in (dict, list)]
    out = {}
    for k, x in v.items():
        t = tree.get(k)
        if t is True:
            out[k] = x
        elif type(t) is dict and type(x) in (dict, list):
            out[k] = kept(x, t)
        elif type(t) is dict:
            _take_out(k)   # (a path below what holds nothing: the server keeps its place)
    return out


def dropped(v, tree: dict):
    """``v`` without the fields of ``tree``."""
    if type(v) is list:
        return [dropped(x, tree) if type(x) in (dict, list) else x for x in v]
    out = {}
    for k, x in v.items():
        t = tree.get(k)
        if t is False:
            _take_out(k)
            continue
        out[k] = dropped(x, t) if type(t) is dict and type(x) in (dict, list) else x
    return out


def worked(v, tree: dict, env):
    """``v`` with the expressions of ``tree`` worked out and put where they belong."""
    if type(v) is list:
        return [worked(x, tree, env) for x in v]
    out = dict(v) if type(v) is dict else {}
    for k, t in tree.items():
        if t is True or t is False:
            continue
        if type(t) is dict:
            if any(callable(x) for x in _leaves(t)):
                if out and k not in out and k in _GONE[0]:   # (in an object that holds nothing else there is but one place)
                    raise NotInStandin(f"a pipeline that takes the field {k} out and puts it in again")
                out[k] = worked(out.get(k, MISSING), t, env)
        else:
            got = t(env)
            if got is MISSING:
                out.pop(k, None)
                _take_out(k)
            elif out and k not in out and k in _GONE[0]:
                raise NotInStandin(f"a pipeline that takes the field {k} out and puts it in again")
            else:
                if k in out and k in _UNSURE[0]:
                    _AGAIN[0].add(k)
                out[k] = got
    return out


_GONE: list = [set()]   # the fields the pipeline under way took out, or made nothing of: the server puts one that comes back in its old place
_TAKEN: list = [set()]   # and those the stage under way does: no stage does both to one document, and another document may have the field
_PASSING: list = [set()]   # but not these, whose place nobody sees


def _take_out(k: str) -> None:
    if k not in _PASSING[0]:
        _TAKEN[0].add(k)


def _wanted(later: list) -> int | None:
    """How many of the rows a sort gives the stages after it want, where they say so."""
    skipped = 0
    for s in later:
        ((what, x),) = s.items()
        if what == "$limit":
            return skipped + int(x)
        if what == "$skip":
            skipped += int(x)
        elif what not in ("$project", "$set", "$addFields", "$unset", "$lookup"):   # (these give a row for each)
            return None
    return None


def _cut_sorts(stages: list) -> dict:
    """The sorts by a path (``l.a``) that the server does over less than the array: where the pipeline ends in documents of
    named fields it hands them on without the array's elements that are no objects, and sorts otherwise than a search does."""
    out, found = {}, True   # (the first few stages are done by the search itself)
    ends = [i for i, s in enumerate(stages) for what, x in s.items()
            if what in ("$group", "$count", "$replaceRoot") or what == "$project" and any(expr.truth(v) for k, v in x.items() if k != "_id")]
    for i, s in enumerate(stages):
        ((what, x),) = s.items()
        if what == "$sort" and not found and any(e > i for e in ends):
            out[i] = [k.split(".") for k in x if "." in k]
        found = found and what == "$match"
    return out


def _mixed(v, parts: list) -> bool:
    """Whether a path goes through an array that holds something else than objects."""
    if type(v) is list and parts:
        return any(type(x) is not dict or _mixed(x, parts) for x in v)
    return bool(parts) and type(v) is dict and _mixed(v.get(parts[0]), parts[1:])


def _passing(stages: list) -> set:
    """The fields the pipeline's end is without, however often they came and went, where no stage reads a whole document."""
    names, out = set(), set()
    for s in stages:
        ((what, x),) = s.items()
        if None in _fields(x):
            return set()
        if what == "$unset":
            out |= {k for k in ([x] if type(x) is str else x) if "." not in k}
        elif type(x) is dict:
            named = {k.split(".")[0] for k in x} | {x.get("as")}
            out -= named
            names |= named
        if what in ("$group", "$count") or what == "$project" and any(expr.truth(v) for k, v in x.items() if k != "_id"):
            out |= names - ({k.split(".")[0] for k in x} if type(x) is dict else {x})   # (only what these name goes on)
    return out


_AGAIN: list = [set()]   # the fields it gave another value, where it isn't known whether the server read the first (``_reading``)


_UNSURE: list = [set()]


def _fields(x) -> set:
    """The fields an expression reads, by the first part of their path; None in it: the whole document."""
    if type(x) is str:
        return set() if not x.startswith("$") else {x[1:].split(".")[0]} if not x.startswith("$$") else {None} if x[2:].split(".")[0] in ("ROOT", "CURRENT") else set()
    if type(x) is dict:
        if "$getField" in x and (type(f := x["$getField"]) is not dict or "input" not in f):
            return {f} if type(f) is str and not f.startswith("$") else {None}
        return set() if "$literal" in x else set().union(*map(_fields, x.values()))
    return set().union(*map(_fields, x)) if type(x) is list else set()


def _of_the_whole(x) -> bool:
    if type(x) is dict:
        return "$getField" in x and type(x["$getField"]) is str or any(map(_of_the_whole, x.values()))
    return type(x) is list and any(map(_of_the_whole, x))


def _asked(x) -> set:
    """The fields a filter asks about."""
    out = set()
    for k, v in x.items():
        out |= _fields(v) if k == "$expr" else set().union(*map(_asked, v)) if k in ("$and", "$or", "$nor") else {k.split(".")[0]}
    return out


def _settled(x) -> bool:
    """Whether the server may work out part of an expression beforehand, and so not read a field it names."""
    if type(x) is dict:
        return any(k.startswith("$") and k != "$literal" and (not _fields(v) or any(map(expr._constant, expr.chosen(k, v)[:-1 if k == "$ifNull" else None])))
                   or k != "$literal" and _settled(v) for k, v in x.items())
    return type(x) is list and any(map(_settled, x))


def _settled_filter(x) -> bool:
    """The same of a filter, whose conditions are no expressions but for what an ``$expr`` holds."""
    return any(_settled(v) if k == "$expr" else any(not _fields(p) or _settled_filter(p) for p in v) if k in ("$and", "$or", "$nor") else
               type(v) is dict and any(o.startswith("$") for o in v) for k, v in x.items())


def _reading(stages: list) -> tuple[set, set]:
    """The fields the server leaves out when it reads the documents for these stages, since they write them before they look at
    them (one that is written then comes last, not where it was); and those of which that isn't sure. Only stages that end in
    a document of named fields read less than whole documents. A ``$getField`` that names no input may make it read whole ones."""
    read, unsure, written, first = set(), set(), set(), ["$match", "$sort", "$skip", "$limit"]
    for s in stages:
        ((what, x),) = s.items()
        while first and what != first[0] and what in first:
            first.pop(0)
        at_first = bool(first) and what == first[0]   # (the query that finds the documents does it, and hands on only what is needed)
        if not at_first:
            first = []
        now, puts, ends = set(), set(), False
        if what in ("$match", "$sort"):
            now = _asked(x) if what == "$match" else {k.split(".")[0] for k in x}
            if not at_first:   # (it may be done earlier than it stands)
                unsure |= now - written
            now = set()
        elif what in ("$set", "$addFields"):
            now, puts = _fields(x), {k for k, v in x.items() if "." not in k and not (type(v) is dict and v and not next(iter(v)).startswith("$"))}
            unsure |= {k.split(".")[0] for k in x} - puts - written
        elif what == "$project":
            ends = any(expr.truth(v) for k, v in x.items() if k != "_id")
            now = _fields(x) | ({k.split(".")[0] for k in x} if ends else set())
        elif what in ("$group", "$replaceRoot"):
            now, ends = _fields(x), True
        elif what == "$unwind":
            now = _fields(x if type(x) is str else x["path"])
        elif what == "$lookup":
            now, puts = _fields(x.get("let") or {}), {x["as"]}
            unsure |= {x.get("localField", "_id").split(".")[0]} - written   # (one whose finds nobody asks for may be left out)
        elif what == "$count":
            ends = True
        if _settled_filter(x) if what == "$match" else _settled(x):
            unsure |= now - written
        else:
            read |= now - written
        if None in now:
            return set(), unsure - read - {None}
        written |= puts
        if ends:
            return (set(), (written | unsure) - read) if any(map(_of_the_whole, stages)) else (written - read - unsure, unsure - read)
    return set(), set()


def projection(spec: dict):
    """A ``$project``: only some fields (and new ones), or all but some."""
    if type(spec) is not dict or not spec:
        raise bad("Invalid $project :: caused by :: projection specification must have at least one field", 51272)
    tree = _shape(spec, "$project")
    own_id = tree.get("_id", True)
    rest = {k: v for k, v in tree.items() if k != "_id"}
    leaves = list(_leaves(rest))
    if any(v is False for v in leaves):
        if any(v is not False for v in leaves):
            raise bad("Invalid $project :: caused by :: Cannot do inclusion in exclusion projection", 31253 if leaves[0] is False else 31254)
        if own_id is not True and own_id is not False:
            raise NotInStandin("a computed _id beside fields left out")
        out = tree if own_id is False else rest
        return lambda doc: dropped(doc, out)
    if own_id is False and not rest:
        return lambda doc: dropped(doc, tree)
    if own_id is True:
        tree = {"_id": True, **rest}
    computes = any(callable(v) and v is not True for v in _leaves(tree))

    ours = [k for k in tree if k != "_id"]

    def of(doc):
        if len(ours) > 1 and not _AGAIN[0].isdisjoint(ours):
            raise NotInStandin("the order of the fields a $project keeps, when the pipeline gave one another value before")
        out = kept(doc, tree)
        if computes:
            out = worked(out, tree, _env(doc))
            if "_id" in out and next(iter(out)) != "_id":
                out = {"_id": out["_id"], **out}
        return out
    return of


# ---------------------------------------------------------------------------------------------------------------- the stages
def _match(x, rows_of):
    test = compiled(x)
    return lambda rows: [d for d in rows if test(d)]


def _project(x, rows_of):
    of = projection(x)
    return lambda rows: [of(d) for d in rows]


def _set(x, rows_of):
    tree = _shape(x, "$set")
    return lambda rows: [worked(d, tree, _env(d)) for d in rows]


def _unset(x, rows_of):
    tree = _shape({k: 0 for k in (x if type(x) is list else [x])}, "$project")
    return lambda rows: [dropped(d, tree) for d in rows]


def _sort(x, rows_of):
    if type(x) is not dict or not x:
        raise bad("$sort stage must have at least one sort key", 15976)
    if any(type(v) is dict for v in x.values()):
        raise NotInStandin("a $sort by what is not a field")
    words = collating()
    return lambda rows, most=None: ordered(rows, x.items(), words=words, most=most)


def _count_of(x, stage: str, least: int) -> int:
    if type(x) not in NUMBERS or x != int(x) or x < least:
        raise bad(f"invalid argument to {stage} stage: {x!r}", 5107200 if stage == "$skip" else 15958)
    return int(x)


def _skip(x, rows_of):
    n = _count_of(x, "$skip", 0)
    return lambda rows: rows[n:]


def _limit(x, rows_of):
    n = _count_of(x, "$limit", 1)
    return lambda rows: rows[:n]


def _count(x, rows_of):
    if type(x) is not str or not x or x.startswith("$") or "." in x:
        raise bad("the count field must be a non-empty string", 40156)
    return lambda rows: [{x: len(rows)}] if rows else []


def _unwind(x, rows_of):
    given = x if type(x) is dict else {"path": x}
    if more := set(given) - {"path", "preserveNullAndEmptyArrays"}:
        raise NotInStandin(f"$unwind with {', '.join(sorted(more))}")
    path, keep = given["path"], bool(given.get("preserveNullAndEmptyArrays"))
    if type(path) is not str or not path.startswith("$"):
        raise bad("path option to $unwind stage should be prefixed with a '$'", 28818)
    parts = path[1:].split(".")

    def put(doc, v, i=0):
        p = parts[i]
        out = dict(doc)
        if i < len(parts) - 1:
            out[p] = put(doc[p], v, i + 1)
        elif v is MISSING:
            out.pop(p, None)
        else:
            out[p] = v
        return out

    def split(rows):
        out = []
        for d in rows:
            v = d
            for p in parts:
                v = v.get(p, MISSING) if type(v) is dict else MISSING
            if type(v) is list and v:
                out += [put(d, e) for e in v]
            elif type(v) is list:
                if keep:
                    out.append(put(d, MISSING))
            elif not none(v) or keep:
                out.append(d)
        return out
    return split


_GATHERS = {"$sum": expr.total, "$min": expr.least, "$max": expr.greatest, "$avg": expr.average,
            "$first": lambda vs: None if vs[0] is MISSING else vs[0], "$last": lambda vs: None if vs[-1] is MISSING else vs[-1],
            "$push": lambda vs: [v for v in vs if v is not MISSING],
            "$addToSet": lambda vs: list({key(v): v for v in expr.one_kind([v for v in reversed(vs) if v is not MISSING])}.values())}


def _by(x):
    """What a ``$group`` goes by. An object of one field that is not there has null in it; one of several is without it."""
    if type(x) is not dict or not x or next(iter(x)).startswith("$"):
        return expression(x)
    if any("." in k for k in x):
        raise bad("FieldPath field names may not contain '.'", 16412)
    if any(expr._constant(v) for v in x.values()):
        raise NotInStandin("a $group by an object with a constant in it (the server may fail)")
    ((k, v), *more) = x.items()
    if more or (type(v) is dict and v and not next(iter(v)).startswith("$")):
        return expression(x)
    alone = expression(v)
    return lambda env: {k: None if (v := alone(env)) is MISSING else v}


def _group(x, rows_of):
    if type(x) is not dict or "_id" not in x:
        raise bad("a group specification must include an _id", 15955)
    by, outs, words = _by(x["_id"]), [], collating()
    for k, acc in x.items():
        if k == "_id":
            continue
        if type(acc) is not dict or len(acc) != 1:
            raise bad(f"The field '{k}' must specify one accumulator", 40238)
        ((what, e),) = acc.items()
        if what == "$count":
            what, e = "$sum", 1
        if what == "$firstN" and type(e) is dict and set(e) == {"input", "n"} and type(e["n"]) is int and e["n"] > 0:   # (a value that is not there is null)
            outs.append((k, expression(e["input"]), lambda vs, n=e["n"]: [None if v is MISSING else v for v in vs[:n]]))
            continue
        if what not in _GATHERS:
            raise NotInStandin(f"the accumulator {what}")
        gather = _GATHERS[what]
        if words and what in ("$min", "$max"):
            gather = (lambda vs, f=gather: f(vs, words))
        elif words and what == "$addToSet":
            raise NotInStandin("$addToSet under a collation")
        outs.append((k, expression(e), gather))

    def grouped(rows):
        groups: dict = {}
        for d in rows:
            env = _env(d)
            g = by(env)
            g = None if g is MISSING else g
            groups.setdefault(key(g, words), (g, []))[1].append([value(env) for _, value, _ in outs])
        return [{"_id": g, **{k: gather([m[i] for m in made]) for i, (k, _, gather) in enumerate(outs)}}
                for g, made in groups.values()]
    return grouped


def _lookup(x, rows_of):
    if more := set(x) - {"from", "localField", "foreignField", "as", "let", "pipeline"}:
        raise bad(f"unknown argument to $lookup: {sorted(more)[0]}", 9)
    if type(x.get("from")) is not str or "as" not in x or "." in x["as"]:
        raise NotInStandin("a $lookup with no collection to look in, or an `as` that is a path")
    if ("localField" in x) is not ("foreignField" in x):
        raise bad("$lookup requires both or neither of 'localField' and 'foreignField' to be specified", 9)
    lets = [(k, expression(v)) for k, v in (x.get("let") or {}).items()]
    stages, local, foreign = x.get("pipeline"), x.get("localField"), x.get("foreignField")
    if local is None and stages is None:
        raise bad("$lookup requires either 'pipeline' or both 'localField' and 'foreignField' to be specified", 9)
    if lets and stages is None:
        raise bad("$lookup with a 'let' argument must also specify 'pipeline'", 9)
    if stages:
        later = stages_of(stages, rows_of)

    def joined(rows):
        them = rows_of(x["from"])
        ids = {hold(d["_id"]): d for d in them} if foreign == "_id" and collating() is None else None
        out = []
        for d in rows:
            found = them
            if local is not None:
                vs = []
                for v, _ in reached(d, local.split(".")):
                    vs += (v if type(v) is list else [v])
                there = [v for v in vs if v is not MISSING]
                if there and len(there) < len(vs) and any(type(o) is dict and MISSING in (w for w, _ in reached(o, local.split(".")[-1:]))
                                                          for o, _ in reached(d, local.split(".")[:-1]) for o in (o if type(o) is list else [o])):
                    raise NotInStandin("a $lookup by a field that only some objects of an array have")
                vs = there or [None]   # (an array with nothing in it, too, is looked up as null)
                if any(type(v) is list for v in vs):
                    raise NotInStandin("a $lookup by an array in an array")
                if ids is not None:
                    keys = {hold(v) for v in vs}
                    found = [ids[k] for k in keys if k in ids]
                    if len(found) > 1:
                        found = [f for f in them if hold(f["_id"]) in keys]
                else:
                    tests = [_equals(v) for v in vs]
                    parts = foreign.split(".")
                    found = [f for f in them if any(t(w) for w in _spread(f, parts) for t in tests)]
            if stages:
                env = _env(d)
                found = later(found, {k: v(env) for k, v in lets})
            if x["as"] not in d and x["as"] in _GONE[0]:
                raise NotInStandin(f"a pipeline that takes the field {x['as']} out and puts it in again")
            out.append({**d, x["as"]: list(found)})
        return out
    return joined


def _spread(doc, parts) -> list:
    out = []
    for v, _ in reached(doc, parts):
        out += [*v, v] if type(v) is list else [v]
    return out


def _replace_root(x, rows_of):
    of = expression(x["newRoot"])
    return lambda rows: [_an_object(of(_env(d))) for d in rows]


def _an_object(v) -> dict:
    if type(v) is not dict:
        raise bad(f"'newRoot' expression must evaluate to an object, but resulting value was of type {name(v)}", 40228)
    return v


STAGES = {"$match": _match, "$project": _project, "$set": _set, "$addFields": _set, "$unset": _unset, "$sort": _sort, "$skip": _skip,
          "$limit": _limit, "$count": _count, "$unwind": _unwind, "$group": _group, "$lookup": _lookup,
          "$replaceRoot": _replace_root}


def stages_of(stages, rows_of):
    """The stages of a ``$lookup``'s pipeline as one function of the rows and the variables its ``let`` names."""
    if any(next(iter(s), "") != "$match" and "$$" in repr(s) for s in stages):
        raise NotInStandin("a $lookup's variables outside a $match")

    def through(rows, variables: dict):
        for s in stages:
            ((what, x),) = s.items()
            if what == "$match" and variables:
                if set(x) != {"$expr"}:
                    raise NotInStandin("a $lookup's variables beside another condition than $expr")
                test = expression(x["$expr"])
                rows = [d for d in rows if expr.truth(test({**variables, **_env(d)}))]
            else:
                rows = _stage(s, rows_of)(rows)
        return rows
    return through


def _stage(s, rows_of):
    if type(s) is not dict or len(s) != 1:
        raise bad("A pipeline stage specification object must contain exactly one field.", 40323)
    ((what, x),) = s.items()
    if what not in STAGES:
        raise NotInStandin(f"the pipeline stage {what}")
    return STAGES[what](x, rows_of)


def _paths_alone(x) -> set:
    """The fields a filter asks for by a path that is all of its ``$expr``."""
    if type(x) is dict:
        return set().union(*({v[1:].split(".")[0]} if k == "$expr" and type(v) is str else _paths_alone(v) for k, v in x.items()))
    return set().union(*map(_paths_alone, x)) if type(x) is list else set()


def run(rows: list, stages: list, rows_of) -> list:
    given: set = set()
    for s in stages:
        ((what, x),) = s.items()
        if what == "$match" and (k := _paths_alone(x) & given):   # (MongoDB 7.0 moves it before the $set and reads the old value)
            raise NotInStandin(f"an $expr that is only the path of the field {min(k)}, which a stage before it gave its value")
        if what in ("$set", "$addFields", "$project"):
            given |= {k.split(".")[0] for k in x}
    for a, b in zip(stages, stages[1:]):
        if type(a) is dict and type(b) is dict and "$sort" in a and "$sort" in b:
            raise NotInStandin("two sorts in a row (the server leaves the first out)")
    steps = [_stage(s, rows_of) for s in stages]   # (a stage that can't be read is refused before any runs)
    was, (left, unsure) = (_GONE[0], _TAKEN[0], _AGAIN[0], _UNSURE[0]), _reading(stages)
    passed, _PASSING[0] = _PASSING[0], _passing(stages)
    _GONE[0], _TAKEN[0], _AGAIN[0], _UNSURE[0] = set(), set(), set(), unsure
    if left:
        rows = [{k: v for k, v in d.items() if k not in left} for d in rows]
    try:
        with expr.working_out():
            cut = _cut_sorts(stages)
            for i, step in enumerate(steps):
                for path in cut.get(i, ()):
                    if any(_mixed(d, path) for d in rows):
                        raise NotInStandin(f"a sort by {'.'.join(path)} through an array of more than objects, with less than whole documents after it")
                if "$unwind" in stages[i]:   # (the server may sort before it unwinds: a sort that fails then is refused)
                    for later in range(i + 1, len(steps)):
                        if "$sort" in stages[later]:
                            steps[later](rows)
                rows = step(rows, _wanted(stages[i + 1:])) if "$sort" in stages[i] else step(rows)
                _GONE[0] |= _TAKEN[0]
                _TAKEN[0] = set()
    finally:
        (_GONE[0], _TAKEN[0], _AGAIN[0], _UNSURE[0]), _PASSING[0] = was, passed
    return rows


def run_update(doc: dict, stages: list) -> dict:
    for s in stages:
        if type(s) is dict and next(iter(s), None) not in ("$set", "$addFields", "$unset", "$project", "$replaceRoot"):
            raise bad(f"{next(iter(s), None)} is not allowed to be used within an update", 72)

    def nothing(coll):
        raise NotInStandin("another collection in an update")
    (new,) = run([doc], stages, nothing)
    return new
