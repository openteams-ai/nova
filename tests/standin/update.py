"""Updates: ``changed(document, change)`` is a new document, the change made to it as MongoDB makes it."""

from __future__ import annotations

from bson import Decimal128, Int64
from pymongo.errors import WriteError

from .match import _field, compiled
from .values import MISSING, NAMES, NUMBERS, NotInStandin, key, number

KNOWN = {"$set", "$unset", "$inc", "$push", "$addToSet", "$pull", "$setOnInsert", "$min", "$max"}
SERVERS = {"$mul", "$rename", "$currentDate", "$bit", "$pop", "$pullAll", "$pushAll"}   # real ones the stand-in was never asked for


def refused(words: str, code: int) -> WriteError:
    return WriteError(words, code, {"index": 0, "code": code, "errmsg": words})


def _steps(part: str):
    return (0, int(part), "") if part.isdigit() else (1, 0, part)


def added(a, b):
    """The sum of two numbers, of the type MongoDB gives it: the widest of the two, a long where an int would not hold it."""
    ta, tb = type(a), type(b)
    if Decimal128 in (ta, tb):
        if float in (ta, tb):
            raise NotInStandin("a double added to a decimal")
        return Decimal128(number(a) + number(b))
    if float in (ta, tb):
        return float(a) + float(b)
    n = int(a) + int(b)
    if not -(1 << 63) <= n < 1 << 63:
        raise NotInStandin("a sum past 64 bits")
    return Int64(n) if Int64 in (ta, tb) or not -(1 << 31) <= n < 1 << 31 else n


def plan(change: dict, *, any_element: bool = False) -> list:
    """The change's parts, ``[(path, operator, value)]``, in the order MongoDB makes them: by path, numbers by their value.
    ``any_element``: only whether it can be read, so ``$`` stands for whichever element."""
    parts = []
    for op, sets in change.items():
        if op not in KNOWN:
            if op in SERVERS:
                raise NotInStandin(f"the update operator {op}")
            raise refused(f"Unknown modifier: {op}. Expected a valid update modifier or pipeline-style update specified as an array", 9)
        if type(sets) is not dict:
            raise refused(f"Modifiers operate on fields but we found type {NAMES[type(sets)]} instead", 9)
        for path, x in sets.items():
            steps = ["0" if s == "$" and i and any_element else s for i, s in enumerate(path.split("."))]
            if "" in steps:
                raise refused(f"The update path '{path}' contains an empty field name, which is not allowed.", 56)
            if any(s.startswith("$") for s in steps):
                raise NotInStandin(f"a positional update ({path})")
            parts.append((steps, op, x))
    parts.sort(key=lambda p: [_steps(s) for s in p[0]])
    for (a, _, _), (b, _, _) in zip(parts, parts[1:]):
        if b[:len(a)] == a:
            raise refused(f"Updating the path '{'.'.join(b)}' would create a conflict at '{'.'.join(a)}'", 40)
    return parts


def _place(doc, steps, make: bool, must: bool = False):
    """The container a path's last step is in, and that step in it; ``(None, None)`` where there is none and none is to be made.
    ``must``: also then a value that can hold no field on the way there is an error."""
    at = doc
    for i, s in enumerate(steps):
        last = i == len(steps) - 1
        if type(at) is list:
            if not s.isdigit():
                if make or must:
                    raise refused(f"Cannot create field '{s}' in element {{{steps[i - 1]}: ...}}", 28)
                return None, None
            s = int(s)
            if s >= len(at):
                if not make:
                    return None, None
                if s > len(at) + 1500000:
                    raise refused("can't backfill more than 1500000 elements", 2)
                if last:
                    return at, s
                at.extend([None] * (s - len(at)) + [{}])
            elif last:
                return at, s
        elif type(at) is dict:
            if last:
                return at, s
            if s not in at:
                if not make:
                    return None, None
                at[s] = {}
        else:
            if make or must:
                raise refused(f"Cannot create field '{s}' in element {{{steps[i - 1]}: ...}}", 28)
            return None, None
        at = at[s]
    return None, None


def _now(at, s):
    if type(at) is list:
        return at[s] if s < len(at) else MISSING
    return at.get(s, MISSING)


def _put(at, s, v) -> None:
    if type(at) is list and s >= len(at):
        at.extend([None] * (s - len(at)) + [v])
    else:
        at[s] = v


def _each(op: str, x, allowed: tuple) -> tuple:
    if type(x) is dict and "$each" in x:
        if more := set(x) - {"$each", *allowed}:
            raise NotInStandin(f"{op} with {', '.join(sorted(more))}")
        if type(x["$each"]) is not list:
            raise refused(f"The argument to $each in {op} must be an array but it was of type: {NAMES[type(x['$each'])]}", 2)
        return x["$each"], x.get("$slice")
    if type(x) is dict and x and next(iter(x)).startswith("$"):
        raise NotInStandin(f"{op} with {next(iter(x))}")
    return [x], None


def _pulls(x):
    """Which elements ``$pull`` takes out."""
    if type(x) is dict and x and next(iter(x)).startswith("$"):
        test = _field("v", x)
        return lambda e: _alone(e) and test({"v": e})
    if type(x) is dict:
        test = compiled(x)
        return lambda e: type(e) is dict and test(e)
    k = key(x)
    return lambda e: key(e) == k


def _alone(e) -> bool:
    if type(e) is list:
        raise NotInStandin("$pull by operators over an array in an array")
    return True


def _copy(x):
    if type(x) is dict:
        return {k: _copy(v) for k, v in x.items()}
    if type(x) is list:
        return [_copy(v) for v in x]
    return x


def pointed(doc: dict, change, asked: dict):
    """The change with the element ``$`` stands for in its paths (``replies.$.text``): the first one the filter found. Only of a
    filter that names one field of the array's elements beside the ``_id``: which one the server takes else is its own choice."""
    if type(change) is not dict or not any("$" in p.split(".") for sets in change.values() if type(sets) is dict for p in sets):
        return change
    (name, v), *more = [(k, v) for k, v in asked.items() if k != "_id"] or [("", None)]

    def one(path):
        steps = path.split(".")
        if "$" not in steps:
            return path
        at = steps.index("$")
        rows, _ = _place(doc, steps[:at], False)
        rows = rows and rows.get(steps[at - 1]) if type(rows) is dict else None
        if more or not at or name.split(".")[:at] != steps[:at] or type(rows) is not list or (type(v) is dict and v and next(iter(v)).startswith("$")):
            raise NotInStandin(f"the element {path} is about, with the filter {asked!r}")
        test = compiled({".".join(["v", *name.split(".")[at:]]): v})
        return ".".join([*steps[:at], str(next(i for i, e in enumerate(rows) if test({"v": e}))), *steps[at + 1:]])
    return {op: {one(p): x for p, x in sets.items()} if type(sets) is dict else sets for op, sets in change.items()}


def changed(doc: dict, change, *, inserting: bool = False) -> dict:
    return made(doc, change, inserting=inserting)[0]


def made(doc: dict, change, *, inserting: bool = False) -> tuple[dict, bool]:
    """The document changed, and whether the server counts it as changed when it says what it said before (a ``$push``, an element of an array
    taken out)."""
    if type(change) is list:
        from .pipeline import run_update
        return run_update(doc, change), False
    counted = False
    new = _copy(doc)
    for steps, op, x in plan(change):
        if op == "$setOnInsert":
            if not inserting:
                continue
            op = "$set"
        path = ".".join(steps)
        at, s = _place(new, steps, op not in ("$unset", "$pull"), must=op == "$pull")
        if at is None:
            continue
        was = _now(at, s)
        if op == "$set":
            _put(at, s, _copy(x))
        elif op == "$unset":
            if was is not MISSING:
                if type(at) is list:
                    at[s], counted = None, True
                else:
                    del at[s]
        elif op == "$inc":
            if type(x) not in NUMBERS:
                raise refused(f"Cannot increment with non-numeric argument: {{{path}: {x!r}}}", 14)
            if was is not MISSING and type(was) not in NUMBERS:
                raise refused(f"Cannot apply $inc to a value of non-numeric type. The document has the field '{path}' of non-numeric "
                              f"type {NAMES[type(was)]}", 14)
            _put(at, s, x if was is MISSING else added(was, x))
        elif op in ("$min", "$max"):
            if was is MISSING or (key(x) < key(was) if op == "$min" else key(x) > key(was)):
                _put(at, s, _copy(x))
        elif op == "$push":
            if was is not MISSING and type(was) is not list:
                raise refused(f"The field '{path}' must be an array but is of type {NAMES[type(was)]} in document", 2)
            items, cut = _each(op, x, ("$slice",))
            counted = counted or bool(items)
            got = [*([] if was is MISSING else was), *_copy(items)]
            if cut is not None:
                if type(cut) not in (int, Int64):
                    raise refused("The value for $slice must be an integer value", 2)
                got = got[cut:] if cut < 0 else got[:cut]
            _put(at, s, got)
        elif op == "$addToSet":
            if was is not MISSING and type(was) is not list:
                raise refused(f"Cannot apply $addToSet to non-array field. Field named '{path}' has non-array type "
                              f"{NAMES[type(was)]}", 2)
            got = [] if was is MISSING else list(was)
            have = {key(v) for v in got}
            for v in _each(op, x, ())[0]:
                if (k := key(v)) not in have:
                    have.add(k)
                    got.append(_copy(v))
            _put(at, s, got)
        elif op == "$pull":
            if was is MISSING:
                continue
            if type(was) is not list:
                raise refused("Cannot apply $pull to a non-array value", 2)
            out = _pulls(x)
            _put(at, s, [v for v in was if not out(v)])
    return new, counted


def seeded(flt: dict) -> dict:
    """What an upsert that finds nothing starts from: the values the filter says fields are equal to."""
    sets: dict = {}

    def read(f):
        for k, x in f.items():
            if k == "$and" or (k == "$or" and len(x) == 1):
                for one in x:
                    read(one)
            elif k.startswith("$"):
                continue
            elif type(x) is dict and x and next(iter(x)).startswith("$"):
                if "$eq" in x:
                    put(k, x["$eq"])
                elif type(x.get("$in")) is list and len(x["$in"]) == 1:
                    put(k, x["$in"][0])
                elif "$all" in x:
                    raise NotInStandin("an upsert whose filter has $all")
            else:
                put(k, x)

    def put(k, x):
        if any(k == o or k.startswith(o + ".") or o.startswith(k + ".") for o in sets):
            raise NotInStandin(f"an upsert whose filter names {k} twice")
        sets[k] = x
    read(flt)
    doc: dict = {}
    for k in sets:
        at, s = _place(doc, k.split("."), True)
        _put(at, s, _copy(sets[k]))
    return doc
