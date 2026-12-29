"""The stand-in database (tests/standin) and MongoDB, asked the same: made-up documents, and hundreds of filters, sorts, updates and
pipelines over them, must have the same answers, byte for byte and in the same order, or the same refusal. The questions are
made from fixed seeds, so they are the same ones every time. What the stand-in doesn't know it refuses (``NotInStandin``); a
question it refuses is counted, and most must be answered."""

import random
import uuid
from datetime import datetime, timedelta
from decimal import Decimal

import bson
import pymongo
import pytest
import standin
from bson import Decimal128, Int64, ObjectId
from pymongo.errors import PyMongoError
from pymongo.write_concern import WriteConcern

pytestmark = pytest.mark.integration   # it asks a real MongoDB

FIELDS = ["a", "b", "c", "n", "s", "d", "l", "o", "o.a", "o.b", "o.l", "l.0", "l.a", "l.b", "o.l.a", "x", "l.1.b", "o.a.b"]
WORDS = ["", "a", "A", "b", "ab", "aB", "item 9", "item 10", "é", "z.z", "10", "9", "a b", "(x"]
DAY = datetime(2026, 12, 8, 14, 0, 0, 123000)


def scalar(r: random.Random):
    return r.choice([
        lambda: None, lambda: r.randint(-3, 12), lambda: r.randint(-3, 12), lambda: Int64(r.randint(-2, 5)), lambda: r.choice([0.0, 1.5, -2.25, 3.0, 1e18, float("inf")]),
        lambda: Decimal128(Decimal(r.choice(["1.50", "3", "-2.25", "10.0", "0"]))), lambda: r.choice(WORDS), lambda: r.choice(WORDS), lambda: r.choice(WORDS),
        lambda: r.random() < .5, lambda: DAY + timedelta(hours=r.randint(-3, 3)), lambda: ObjectId(f"{r.randint(0, 3):024x}"), lambda: r.choice([b"", b"a", b"ab"])])()


def value(r, deep=2):
    k = r.random()
    if deep and k < .16:
        return [value(r, deep - 1) for _ in range(r.randint(0, 3))]
    if deep and k < .32:
        return {f: value(r, deep - 1) for f in r.sample(["a", "b", "l"], r.randint(0, 3))}
    return scalar(r)


def document(r, i) -> dict:
    d = {"_id": i}
    for f in r.sample(["a", "b", "c", "n", "s", "d", "l", "o", "x"], r.randint(2, 9)):
        d[f] = (r.randint(-3, 12) if f == "n" and r.random() < .8 else r.choice(WORDS) if f == "s" and r.random() < .8 else
                [value(r, 1) for _ in range(r.randint(0, 4))] if f == "l" and r.random() < .8 else
                {k: value(r, 1) for k in r.sample(["a", "b", "l"], r.randint(1, 3))} if f == "o" and r.random() < .8 else value(r))
    return d


def condition(r, deep=1):
    ops = {
        "$eq": lambda: value(r, 1), "$ne": lambda: value(r, 1), "$gt": lambda: scalar(r), "$gte": lambda: scalar(r), "$lt": lambda: scalar(r),
        "$lte": lambda: value(r, 1), "$in": lambda: [value(r, 1) for _ in range(r.randint(0, 4))], "$nin": lambda: [value(r, 1) for _ in range(r.randint(0, 3))],
        "$exists": lambda: r.choice([True, False, 1, 0]), "$type": lambda: r.choice(["string", "number", "array", "object", "null", "date", "bool", ["int", "string"]]),
        "$size": lambda: r.randint(0, 3), "$all": lambda: [scalar(r) for _ in range(r.randint(1, 2))],
        "$regex": lambda: r.choice(["^a", "b$", "item", "[0-9]+", "a.b", "^$", "^a.*b$"])}
    k = r.random()
    if k < .3:
        return value(r, 1)
    if deep and k < .38:
        return {"$not": condition_of(r, ops, ["$gt", "$in", "$exists", "$size", "$eq"])}
    if deep and k < .5:
        return {"$elemMatch": r.choice([lambda: condition_of(r, ops, ["$gt", "$lt", "$in", "$eq"]), lambda: query(r, 0, ["a", "b"])])()}
    out = condition_of(r, ops)
    if r.random() < .25:   # a second one beside it
        out.update(condition_of(r, ops))
    return out


def condition_of(r, ops, names=None) -> dict:
    op = r.choice(names or list(ops))
    return {op: ops[op]()}


def query(r, deep=2, fields=None) -> dict:
    q = {}
    for _ in range(r.choice([1, 1, 1, 2, 2, 3])):
        k = r.random()
        if deep and k < .15:
            q[r.choice(["$or", "$and", "$nor"])] = [query(r, deep - 1, fields) for _ in range(r.randint(1, 3))]
        elif deep and fields is None and k < .3:
            q["$expr"] = expression(r)
        else:
            q[r.choice(fields or FIELDS)] = condition(r)
    return q


def path(r) -> str:
    return "$" + r.choice(["a", "b", "c", "n", "s", "d", "l", "o", "o.a", "o.b", "l.a", "x", "o.l", "_id"])


def number(r, deep):
    k = r.random()
    if not deep or k < .4:
        return r.choice(["$n", "$n", r.randint(-3, 5), 1.5, {"$ifNull": ["$n", 0]}])
    return r.choice([lambda: {"$add": [number(r, deep - 1) for _ in range(r.randint(1, 3))]},
                     lambda: {"$subtract": [number(r, deep - 1), number(r, deep - 1)]},
                     lambda: {"$size": {"$cond": [{"$isArray": "$l"}, "$l", []]}}, lambda: {"$strLenCP": text(r, deep - 1)},
                     lambda: {"$max": [number(r, deep - 1), number(r, deep - 1)]}, lambda: {r.choice(["$sum", "$avg", "$min"]): path(r)},
                     lambda: {r.choice(["$ceil", "$floor", "$toInt", "$toDecimal"]): number(r, deep - 1)}, lambda: {"$indexOfCP": [text(r, deep - 1), r.choice(["a", "b", ""])]},
                     lambda: {"$indexOfArray": [{"$cond": [{"$isArray": "$l"}, "$l", []]}, scalar(r)]}, lambda: {"$toInt": {"$cond": [{"$in": ["$s", ["10", "9"]]}, "$s", "x"]}},
                     lambda: {"$divide": [number(r, deep - 1), 2]}])()


def text(r, deep):
    k = r.random()
    if not deep or k < .4:
        return r.choice(["$s", {"$ifNull": ["$s", ""]}, "ab", "Item"])
    return r.choice([lambda: {"$toLower": text(r, deep - 1)}, lambda: {"$concat": [text(r, deep - 1), text(r, deep - 1)]},
                     lambda: {"$substrCP": [{"$ifNull": ["$s", ""]}, r.randint(0, 2), r.randint(0, 3)]}, lambda: {"$toString": r.choice(["$n", "$d", "$_id", "$s"])},
                     lambda: {"$type": path(r)}])()


def expression(r, deep=2):
    k = r.random()
    if not deep or k < .2:
        return r.choice([path(r), path(r), scalar(r) if r.random() < .5 else r.randint(0, 5), {"$literal": value(r, 1)}])
    sub = lambda: expression(r, deep - 1)   # noqa: E731
    items = lambda: {"$cond": [{"$isArray": "$l"}, "$l", []]}   # noqa: E731
    return r.choice([
        lambda: {r.choice(["$eq", "$ne", "$gt", "$gte", "$lt", "$lte"]): [sub(), sub()]}, lambda: {r.choice(["$and", "$or"]): [sub() for _ in range(r.randint(0, 3))]},
        lambda: {"$not": [sub()]}, lambda: {"$cond": [sub(), sub(), sub()]}, lambda: {"$ifNull": [sub(), sub()]}, lambda: {"$in": [sub(), items()]},
        lambda: {"$switch": {"branches": [{"case": sub(), "then": sub()}], "default": sub()}}, lambda: number(r, deep), lambda: text(r, deep),
        lambda: {"$map": {"input": items(), "as": "i", "in": r.choice(["$$i", {"$type": "$$i"}, {"$ifNull": ["$$i.a", "$$i"]}])}},
        lambda: {"$filter": {"input": items(), "as": "i", "cond": {r.choice(["$gt", "$eq", "$ne"]): ["$$i", sub()]}}},
        lambda: {"$arrayElemAt": [items(), r.randint(-2, 2)]}, lambda: {"$concatArrays": [items(), items()]},
        lambda: {"$regexMatch": {"input": text(r, 1), "regex": r.choice(["^a", "b", "[0-9]"])}}, lambda: {"$isArray": path(r)}, lambda: {"$type": path(r)},
        lambda: {"$let": {"vars": {"v": sub()}, "in": {"$eq": ["$$v", sub()]}}}, lambda: {"a": sub(), "b": sub()}, lambda: [sub(), sub()],
        lambda: {"$dateToString": {"date": {"$cond": [{"$eq": [{"$type": "$d"}, "date"]}, "$d", None]}, "format": "%Y-%m-%dT%H:%M", "timezone": "America/Halifax"}},
        lambda: {"$dateTrunc": {"date": {"$cond": [{"$eq": [{"$type": "$d"}, "date"]}, "$d", None]}, "unit": r.choice(["day", "week", "month", "year", "hour"]), "timezone": "America/Halifax"}},
        lambda: {"$dateFromString": {"dateString": r.choice(["2026-12-08", "2026-12-08T14:00:00Z", "$s", None, "2026-02-30"]), "onError": None, "onNull": 0}},
        lambda: {"$anyElementTrue": [items()]}, lambda: {"$setIntersection": [items(), [1, "a", None, 3]]}, lambda: {"$setUnion": [items(), r.choice([items(), [3, "a", None], path(r)])]},
        lambda: {"$reduce": {"input": r.choice([items(), path(r)]), "initialValue": sub(), "in": r.choice([{"$cond": [{"$gt": ["$$this", "$$value"]}, "$$this", "$$value"]}, "$$this.a",
                             {"$setUnion": [{"$cond": [{"$isArray": "$$value"}, "$$value", []]}, ["$$this"]]}, {"$ifNull": ["$$value", sub()]}])}},
        lambda: {"$unsetField": {"field": r.choice(["a", {"$literal": "b"}, "o.a", "zz"]), "input": r.choice(["$o", "$$ROOT", {"a": sub(), "b": 1}, path(r)])}}, lambda: {"$slice": [items(), r.choice([1, 2, -1])]},
        lambda: {"$split": [text(r, 1), r.choice([" ", ".", "a"])]}, lambda: {"$mergeObjects": [{"$cond": [{"$eq": [{"$type": "$o"}, "object"]}, "$o", None]}, {"a": sub()}]},
        lambda: {"$getField": {"field": r.choice(["a", "o.a", "zz"]), "input": "$o"}}, lambda: {"$getField": "a"},
        lambda: {"$toString": sub()}, lambda: {"$objectToArray": {"$cond": [{"$eq": [{"$type": "$o"}, "object"]}, "$o", {}]}}])()


def change(r):
    if r.random() < .2:
        return [r.choice([lambda: {"$set": {r.choice(["a", "o.a", "new", "o.new.x"]): expression(r)}}, lambda: {"$unset": r.choice(["a", ["a", "o.b"], "l.a"])},
                          lambda: {"$set": {"a": "$b", "b": "$a"}}])() for _ in range(r.randint(1, 2))]
    out = {}
    fields = r.sample(["a", "b", "n", "l", "o", "o.a", "o.b", "o.new.deep", "l.0", "l.2", "l.5", "o.l", "x", "new", "l.0.a"], 6)
    for op in r.sample(["$set", "$unset", "$inc", "$push", "$addToSet", "$pull", "$min", "$max", "$setOnInsert"], r.choice([1, 1, 2, 3])):
        f = fields.pop()
        out[op] = {f: {"$set": lambda: value(r), "$unset": lambda: "", "$inc": lambda: r.choice([1, -2, 1.5, Int64(3), Decimal128("0.10")]),
                       "$push": lambda: r.choice([value(r, 1), {"$each": [scalar(r), scalar(r)]}, {"$each": [scalar(r)], "$slice": r.choice([-2, 2, 0])}]),
                       "$addToSet": lambda: r.choice([value(r, 1), {"$each": [scalar(r), scalar(r)]}]),
                       "$pull": lambda: r.choice([scalar(r), {"$in": [scalar(r), scalar(r)]}, {"a": scalar(r)}, {"$gt": r.randint(0, 5)}]),
                       "$min": lambda: scalar(r), "$max": lambda: scalar(r), "$setOnInsert": lambda: value(r, 1)}[op]()}
    if "$set" in out and fields and r.random() < .4:
        out["$set"][fields.pop()] = value(r)
    return out


def sort(r) -> list:
    return [*[(f, r.choice([1, -1])) for f in r.sample(["a", "n", "s", "l", "o", "o.a", "l.a", "d", "x"], r.randint(1, 3))], ("_id", 1)]


def stages(r) -> list:
    out = []
    for _ in range(r.randint(1, 3)):
        out.append(r.choice([
            lambda: {"$match": query(r, 1)}, lambda: {"$sort": dict(sort(r))}, lambda: {"$set": {r.choice(["k", "a", "o.k"]): expression(r)}},
            lambda: {"$project": r.choice([{"a": 1, "o.a": 1}, {"l": 0, "o.b": 0}, {"_id": 0, "k": expression(r), "s": 1}])}, lambda: {"$unset": ["a", "l.a"]},
            lambda: {"$set": {r.choice("abno"): r.choice([path(r), 7])}}, lambda: {"$project": {"a": 1, "b": 1, "n": 1, "o": 1}},
            lambda: {"$unwind": r.choice(["$l", {"path": "$l", "preserveNullAndEmptyArrays": True}, "$o.l"])}, lambda: {"$limit": r.randint(1, 20)}, lambda: {"$skip": r.randint(0, 9)},
            lambda: {"$lookup": {"from": "other", "localField": r.choice(["a", "l", "n", "o.a"]), "foreignField": r.choice(["_id", "a", "l"]), "as": "k"}},
            lambda: {"$lookup": {"from": "other", "let": {"v": path(r)}, "pipeline": [{"$match": {"$expr": {"$eq": ["$n", "$$v"]}}}, {"$sort": {"_id": 1}}, {"$project": {"n": 1}}], "as": "k"}}])())
    out = [s for before, s in zip([{"$sort": 0}, *out], out) if not ("$sort" in s and "$sort" in before)]   # (two in a row are refused)
    if r.random() < .2:   # a field that comes and goes, twice
        a, b = ([{"$set": {"t": expression(r, 1)}}, {"$set": {r.choice("abk"): "$t"}}, {"$unset": "t"}] for _ in range(2))
        out = [*a, *out, *b]
        if r.random() < .5:
            out += [{"$set": {"t": path(r)}}, {"$set": {"t": {"$arrayElemAt": [[], 0]}}}, {"$set": {"t.a": path(r)}},
                    *r.choice([[{"$group": {"_id": "$t.a", "c": {"$sum": 1}}}, {"$sort": {"_id": 1}}], [{"$match": {"t.a": value(r)}}, {"$project": {"a": 1, "k": 1}}]])]
            return out
    if r.random() < .4:
        out += [*([{"$sort": {"_id": 1}}] if out and "$sort" not in out[-1] else []), {"$group": {"_id": r.choice([None, "$s", {"n": "$n"}, {"n": "$n", "m": {"a": "$a"}}, {"a": "$l.a", "b": "$x"}, expression(r, 1)]), "c": {"$sum": 1}, "v": {r.choice(["$sum", "$min", "$max", "$avg", "$first", "$last", "$push"]): path(r)}}},
                {"$sort": {"_id": 1}}]
    return out


# -------------------------------------------------------------------------------------------------------- asking both
@pytest.fixture(scope="module")
def both():
    from conftest import TEST_URI
    name = f"nova_same_{uuid.uuid4().hex[:8]}"
    clients = pymongo.MongoClient(TEST_URI), standin.Client()
    yield [c[name] for c in clients]
    clients[0].drop_database(name)
    clients[0].close()


REFUSED = object()
WRONG_KIND = {16007, 31252, 31253, 31254, 31310, 14, 241, 16020, 50723, 16554, 16555, 16556, 16609, 16611, 16702, 28680, 28689, 28690, 28691, 28765, 34471, 34473, 40085, 51104, 5073001, 5154400}


def told(ask, db):
    try:
        return bson.encode({"r": ask(db)})
    except standin.NotInStandin:
        return REFUSED
    except PyMongoError as exc:   # (too many values for an expression, or one of the wrong kind, or a projection that is none, has another number in each of the server's two engines)
        code = getattr(exc, "code", None)
        return type(exc).__name__, "wrong kind" if isinstance(exc, pymongo.errors.OperationFailure) and code in WRONG_KIND else code
    except (bson.errors.BSONError, OverflowError) as exc:
        return type(exc).__name__


def same(both, ask, question):
    real, ours = [told(ask, db) for db in both]
    if ours is REFUSED:
        return False
    if real == ("OperationFailure", "wrong kind") and "$expr" in repr(question):
        return False   # an expression some document can't take: which documents a filter tries it on is the server's own choice
    if real != ours:
        show = [bson.decode(x)["r"] if isinstance(x, bytes) else x for x in (real, ours)]
        if all(isinstance(x, list) for x in show):
            show = [next((p for p in zip(*show) if p[0] != p[1] or bson.encode({"r": p[0]}) != bson.encode({"r": p[1]})), ("as many as", [len(x) for x in show]))]
        pytest.fail(f"MongoDB and the stand-in differ over {question!r}:\n{show!r}"[:3000])
    return True


def fill(both, r, n=60):
    docs, others = [document(r, i) for i in range(n)], [document(r, i) for i in range(12)]
    for db in both:
        for coll, rows in (("t", docs), ("other", others)):
            db[coll].delete_many({})
            db[coll].insert_many(rows)


def answered(got: list, least: float) -> None:
    assert sum(got) >= least * len(got), f"the stand-in answered only {sum(got)} of {len(got)}"


@pytest.mark.parametrize("seed", range(6))
def test_filters_sorts_and_what_is_found(both, seed):
    r = random.Random(seed)
    fill(both, r)
    got = []
    for _ in range(80):
        q, s, skip, most = query(r), sort(r), r.choice([0, 0, 3]), r.choice([0, 0, 5])
        got.append(same(both, lambda db: list(db.t.find(q, sort=s, skip=skip, limit=most)), (q, s, skip, most)))
        got.append(same(both, lambda db: [db.t.count_documents(q)], q))
    for f in FIELDS:
        got.append(same(both, lambda db: db.t.distinct(f), f))
    answered(got, .85)


@pytest.mark.parametrize("seed", range(6))
def test_what_an_expression_says(both, seed):
    r = random.Random(100 + seed)
    fill(both, r, 25)
    got = []
    for _ in range(120):
        e = expression(r, 3)
        for i in range(0, 25, 6):   # each document by itself: an expression one of them can't take is refused for all
            p = [{"$match": {"_id": {"$gte": i, "$lt": i + 2}}}, {"$project": {"k": e}}]
            got.append(same(both, lambda db: list(db.t.aggregate(p)), p))
    answered(got, .85)


@pytest.mark.parametrize("seed", range(6))
def test_pipelines(both, seed):
    r = random.Random(200 + seed)
    fill(both, r)
    got = []
    for _ in range(100):
        p = [{"$sort": {"_id": 1}}, *stages(r)]
        got.append(same(both, lambda db: list(db.t.aggregate(p)), p))
    answered(got, .55)


@pytest.mark.parametrize("seed", range(8))
def test_updates_and_what_they_leave(both, seed):
    r = random.Random(300 + seed)
    fill(both, r, 30)
    got = []
    for n in range(120):
        q = r.choice([lambda: {"_id": r.randint(0, 32)}, lambda: {"_id": r.randint(0, 32)}, lambda: {"_id": {"$in": [r.randint(0, 29) for _ in range(3)]}}])()
        c, upsert = change(r), r.random() < .3
        if upsert:
            q = {"_id": q["_id"] if isinstance(q["_id"], int) else 100 + n}
        how = r.choice(["update_one", "update_many", "find_one_and_update"])

        def ask(db):
            x = getattr(db.t, how)(q, c, upsert=upsert)
            return [x] if how == "find_one_and_update" else [x.matched_count, x.modified_count, x.upserted_id]
        ok = same(both, ask, (how, q, c, upsert))
        got.append(ok)
        if not ok:   # the real one has it and the stand-in refused: both as they were
            fill(both, r, 30)
        else:
            same(both, lambda db: list(db.t.find(sort=[("_id", 1)])), (how, q, c, upsert, "and what it left"))
    answered(got, .85)


# ------------------------------------------------------------------------------- what is not a matter of single questions
def tell(both, *asks):
    """Each step asked of both in turn; every answer must be the same, and none refused."""
    for n, ask in enumerate(asks):
        assert same(both, ask, f"step {n}"), f"the stand-in refused step {n}: {standin.NotInStandin.said[-1:]}"


@pytest.fixture
def empty(both):
    for db in both:
        for c in db.list_collection_names():
            db.drop_collection(c)
    return both


def test_unique_and_partial_indexes(empty):
    one, two = pymongo.IndexModel([("k", 1)], unique=True), pymongo.IndexModel([("a", 1), ("b", 1)], unique=True, partialFilterExpression={"a": {"$exists": True}})
    keyed = pymongo.IndexModel([("p", 1)], unique=True, partialFilterExpression={"p": {"$type": "string"}})
    tell(empty,
         lambda db: db.u.create_indexes([one]), lambda db: db.v.create_indexes([two, keyed]),
         lambda db: [i.to_dict() if hasattr(i, "to_dict") else dict(i) for i in db.v.list_indexes()],
         lambda db: db.u.insert_one({"_id": 1, "k": 1}).inserted_id, lambda db: db.u.insert_one({"_id": 2, "k": Int64(1)}).inserted_id,
         lambda db: db.u.insert_one({"_id": 3}).inserted_id, lambda db: db.u.insert_one({"_id": 4, "k": None}).inserted_id,        # not there is null
         lambda db: db.u.insert_one({"_id": 5, "k": [7, 8]}).inserted_id, lambda db: db.u.insert_one({"_id": 6, "k": 8}).inserted_id,  # each element
         lambda db: db.u.insert_one({"_id": 7, "k": [9, 9]}).inserted_id, lambda db: db.u.insert_one({"_id": 1, "k": 50}).inserted_id,
         lambda db: db.u.insert_one({"_id": 8, "k": []}).inserted_id, lambda db: db.u.insert_one({"_id": 9, "k": []}).inserted_id,
         lambda db: [db.v.insert_one({"_id": i, "b": 1}).inserted_id for i in range(3)],                                             # not in the index
         lambda db: db.v.insert_one({"_id": 10, "a": 1, "b": 1}).inserted_id, lambda db: db.v.insert_one({"_id": 11, "a": 1, "b": 1}).inserted_id,
         lambda db: db.v.insert_one({"_id": 12, "a": 1}).inserted_id, lambda db: db.v.insert_one({"_id": 13, "a": 1, "b": None}).inserted_id,
         lambda db: db.v.insert_one({"_id": 14, "a": [1, 2], "b": [1, 2]}).inserted_id,
         lambda db: db.v.update_one({"_id": 0}, {"$set": {"a": 1}}).modified_count, lambda db: db.v.update_one({"_id": 0}, {"$set": {"a": 2}}).modified_count,
         lambda db: db.v.find_one_and_update({"_id": 1}, {"$set": {"a": 2}}), lambda db: db.v.replace_one({"_id": 1}, {"a": 2, "b": 1}).modified_count,
         lambda db: [db.v.insert_one({"_id": 20 + i, "p": 5}).inserted_id for i in range(2)],
         lambda db: [db.v.insert_one({"_id": 30 + i, "p": "x"}).inserted_id for i in range(2)],
         lambda db: db.v.delete_one({"_id": 30}).deleted_count, lambda db: db.v.insert_one({"_id": 31, "p": "x"}).inserted_id,
         lambda db: list(db.v.find(sort=[("_id", 1)])), lambda db: list(db.u.find(sort=[("_id", 1)])),
         lambda db: db.v.create_indexes([pymongo.IndexModel([("b", 1)], unique=True)]),                                                # it holds two already
         lambda db: db.u.create_indexes([one]), lambda db: db.u.create_indexes([pymongo.IndexModel([("k", 1)])]),
         lambda db: sorted(db.v.index_information()))


def test_an_index_dropped_by_its_name_or_its_fields(empty):
    """What it held apart is no longer held apart; one that isn't there is refused, but nothing is said where there is no such collection."""
    one, pair = pymongo.IndexModel([("k", 1)], unique=True), pymongo.IndexModel([("a", 1), ("b", -1)], unique=True)
    names = lambda db: sorted(db.u.index_information())   # noqa: E731
    tell(empty,
         lambda db: db.nothing.drop_index("k_1"), lambda db: sorted(db.list_collection_names()),
         lambda db: db.u.create_indexes([one, pair]), lambda db: db.u.insert_one({"_id": 1, "k": 1, "a": 1, "b": 1}).inserted_id,
         lambda db: db.u.insert_one({"_id": 2, "k": 1, "a": 2, "b": 1}).inserted_id, lambda db: db.u.drop_index("k_1"), names,
         lambda db: db.u.insert_one({"_id": 2, "k": 1, "a": 2, "b": 1}).inserted_id,                                                    # two with the same k now
         lambda db: db.u.insert_one({"_id": 3, "k": 1, "a": 2, "b": 1}).inserted_id, lambda db: db.u.drop_index("k_1"),                  # it is gone already
         lambda db: db.u.create_indexes([one]), lambda db: db.u.drop_index([("a", 1), ("b", -1)]), names,                                # it holds two already
         lambda db: db.u.delete_one({"_id": 2}).deleted_count, lambda db: db.u.create_indexes([one]),
         lambda db: db.u.insert_one({"_id": 4, "k": 1}).inserted_id, names,                                                              # it holds them apart again
         lambda db: db.u.drop_index("_id_"), lambda db: db.u.drop_index("a_1"), names)


def test_inserts_in_bulk_and_what_one_that_fails_leaves(empty):
    def many(rows, **k):
        def ask(db):
            try:
                return db.b.insert_many([dict(r) for r in rows], **k).inserted_ids
            except pymongo.errors.BulkWriteError as exc:
                return [exc.details["nInserted"], [[e["index"], e["code"]] for e in exc.details["writeErrors"]]]
        return ask
    tell(empty, many([{"_id": i} for i in range(4)]), many([{"_id": 9}, {"_id": 2}, {"_id": 10}]), lambda db: list(db.b.find()),
         many([{"_id": 11}, {"_id": 2}, {"_id": 12}, {"_id": 3}], ordered=False), lambda db: list(db.b.find()),
         lambda db: db.b.delete_many({"_id": {"$gt": 2}}).deleted_count, lambda db: db.b.insert_one({"_id": 3}).inserted_id, lambda db: list(db.b.find()))


def test_the_element_a_filter_found_is_the_one_an_update_changes(empty):
    replies = [{"id": "a", "n": 1}, {"id": "b", "n": 1}, 3, {"id": ["b", "c"]}, {"id": "b", "s": {"t": 1}}]
    changes = [{"$set": {"r.$.n": 5, "r.$.s.by": "x"}}, {"$unset": {"r.$.n": ""}}, {"$inc": {"r.$.k": 2}, "$set": {"r.$.id": "z", "at": 1}}, {"$set": {"r.$": "all"}}]
    asks = [lambda db: db.c.insert_many([{"_id": i, "r": replies, "o": {"r": replies}} for i in range(3)]).inserted_ids]
    for want in ("a", "b", "c", "nobody"):
        for c in changes:
            asks += [lambda db, w=want, c=c: db.c.update_one({"_id": 1, "r.id": w}, c).raw_result["nModified"],
                     lambda db, w=want, c=c: db.c.update_one({"o.r.id": w}, {k: {f"o.{p}" if p != "at" else p: v for p, v in x.items()} for k, x in c.items()}).modified_count,
                     lambda db: list(db.c.find(sort=[("_id", 1)])), lambda db: db.c.update_many({}, {"$set": {"r": replies, "o.r": replies}}).matched_count]
    tell(empty, *asks, lambda db: db.c.update_many({"r": 3}, {"$set": {"r.$": 4}}).modified_count, lambda db: list(db.c.find(sort=[("_id", 1)])))


def test_an_element_taken_out_of_an_array_counts_as_a_change_each_time(empty):
    def counts(db):
        x = db.t.update_one({"_id": 1}, {"$unset": {"l.1": ""}})
        return [x.matched_count, x.modified_count, db.t.find_one({"_id": 1})]
    tell(empty, lambda db: db.t.insert_one({"_id": 1, "l": [1, 2]}).inserted_id, counts, counts,
         lambda db: db.t.update_one({"_id": 1}, {"$unset": {"l.5": "", "k": ""}}).modified_count)


def test_sizes_names_and_what_may_be_stored(empty):
    big = "x" * (16 * 1024 * 1024)
    tell(empty,
         lambda db: db.s.insert_one({"_id": 1, "x": big[:-100]}).inserted_id, lambda db: db.s.insert_one({"_id": 2, "x": big}).inserted_id,
         lambda db: db.s.insert_one({"_id": 3, "x": big + big}).inserted_id, lambda db: db.s.update_one({"_id": 1}, {"$set": {"y": big[:200]}}).modified_count,
         lambda db: db.s.delete_many({}).deleted_count, lambda db: db.s.insert_one({"_id": [1]}).inserted_id,
         lambda db: db.s.insert_one({"_id": 4, "a.b": 1, "a": {"b": 2}}).inserted_id, lambda db: list(db.s.find({"a.b": 1})), lambda db: list(db.s.find({"a.b": 2})),
         lambda db: db.s.insert_one({"x": 1, "_id": 5}).inserted_id, lambda db: list(db.s.find({"_id": 5})),
         lambda db: db.s.insert_one({"_id": 6, "x": 1 << 70}).inserted_id, lambda db: db.s.insert_one({"_id": 7, "x": 1 << 40, "d": DAY}).inserted_id,
         lambda db: list(db.s.find({"x": 1 << 40})), lambda db: db.s.insert_one({"_id": 8, "x\0y": 1}).inserted_id)


def test_the_words_a_sort_goes_by_when_asked(empty):
    r = random.Random(5)
    words = {"".join(r.choice("aAbBeEéÉèç0123459 -_.,;:'’\"()/&#z…") for _ in range(r.randint(0, 7))) for _ in range(500)}
    by = {"locale": "en", "numericOrdering": True}
    tell(empty, lambda db: len(db.w.insert_many([{"_id": i, "s": w, "t": [w[:2], w[2:]]} for i, w in enumerate(sorted(words))]).inserted_ids),
         lambda db: [d["_id"] for d in db.w.aggregate([{"$sort": {"s": 1, "_id": 1}}], collation=by)],
         lambda db: [d["_id"] for d in db.w.aggregate([{"$sort": {"t": -1, "_id": 1}}], collation=by)],
         lambda db: list(db.w.aggregate([{"$match": {"s": {"$gte": "b"}}}, {"$sort": {"s": 1, "_id": 1}}, {"$limit": 9}], collation=by)))


def test_a_filter_with_the_start_of_a_word_beside_an_expression(empty):
    """As a search for words asks, in an order: the conditions beside the ``$expr`` are not read as expressions."""
    def asked(*conditions, by="$n"):
        return lambda db: list(db.t.aggregate([{"$match": {"t": "D", "$and": [*conditions], "$expr": {"$gt": ["$n", 1]}}}, {"$set": {"k": by}},
                                               {"$sort": {"k": 1, "_id": 1}}, {"$limit": 5}, {"$project": {"n": 1, "k": 1}}]))
    old = {"w": {"$regex": "^old"}}
    tell(empty, lambda db: len(db.t.insert_many([{"_id": i, "t": "D", "n": 7 - i, "w": w, "o": {"a": i}} for i, w in enumerate(
        [["older", "x"], ["new"], ["bold"], ["old"], "older", None])]).inserted_ids),
        asked(old), asked(old, {"w": {"$regex": "^x"}}), asked({"$or": [old, {"_id": {"$in": [1]}}]}, by="$o.a"),
        asked({"$or": [{"_id": {"$in": [2]}}, {"$and": [old, {"_id": {"$nin": [0]}}]}]}), asked({"$expr": {"$lt": ["$n", 5]}}, old))


def test_the_rows_of_a_table_without_what_a_reader_may_not_open(empty):
    """As a view leaves rows out: what they name put together from all of them, and one place of a row emptied."""
    rows = [{"about": "Job/a", "see": "Job/x"}, {"about": ["Job/b", "Job/a"], "see": "Job/y", "n": 2}, {"n": 3}, 7]
    named = {"$let": {"vars": {"v": "$$this.about"}, "in": {"$cond": [{"$isArray": "$$v"}, "$$v", ["$$v"]]}}}
    all_named = {"$reduce": {"input": "$rows", "initialValue": {"$literal": []}, "in": {"$setUnion": ["$$value", named]}}}
    less = {"$cond": [{"$in": ["$$r.see", {"$literal": ["Job/x"]}]}, {"$unsetField": {"field": {"$literal": "see"}, "input": "$$r"}}, "$$r"]}
    ask = lambda x, **k: lambda db: list(db.t.aggregate([{"$sort": {"_id": 1}}, {"$project": {"k": x}}], **k))   # noqa: E731
    one = lambda x: lambda db: list(db.t.aggregate([{"$match": {"_id": 1}}, {"$project": {"k": x}}]))   # noqa: E731
    words = {"locale": "en", "numericOrdering": True}
    tell(empty, lambda db: len(db.t.insert_many([{"_id": 1, "rows": rows, "w": ["b", "B", "a"], "m": "a10", "two": ["a10", "a9"], "o": {"a": 1, "b": 2}}, {"_id": 2, "rows": []}, {"_id": 3, "rows": None}, {"_id": 4}]).inserted_ids),
         ask(all_named), ask({"$map": {"input": "$rows", "as": "r", "in": less}}),
         ask({"$filter": {"input": "$rows", "as": "r", "cond": {"$eq": [{"$setIntersection": [[{"$ifNull": ["$$r.n", 0]}], {"$literal": [3]}]}, {"$literal": []}]}}}),
         ask({"$setUnion": ["$rows.n", "$w"]}), ask({"$setUnion": []}), ask({"$setUnion": [["b", "a", "b"]]}), ask({"$setUnion": [["a10", "a9"], ["B", "a9"]]}, collation=words),
         ask({"$setIntersection": [["a10", "a9", "B"], ["a9", "a10"]]}, collation=words),
         ask({"$max": ["$m", "a9"]}, collation=words), ask({"$min": "$two"}, collation=words),
         one({"$reduce": {"input": "$rows", "initialValue": "$zz", "in": "$$value"}}), one({"$reduce": {"input": "$rows", "initialValue": 0, "in": "$$this.zz"}}),
         one({"$unsetField": {"field": "a", "input": "$o"}}), one({"$unsetField": {"field": "a.b", "input": "$o"}}), one({"$unsetField": {"field": "a", "input": "$zz"}}),
         one({"$unsetField": {"field": "rows", "input": "$$ROOT"}}), one({"$unsetField": {"field": "a"}}), one({"$unsetField": {}}), one({"$unsetField": "a"}),
         one({"$unsetField": {"field": "a", "input": "$o", "x": 1}}), one({"$reduce": {"input": "$rows", "initialValue": 0}}), one({"$reduce": {"input": "$rows", "in": 0}}),
         one({"$reduce": {}}), one({"$reduce": "a"}), one({"$reduce": {"input": "$rows", "as": "x"}}))


def test_a_part_of_a_text_put_in_place_of_another(empty):
    """The first place it is found, or none, and nothing where any of the three is missing. (One that is no text fails: the stand-in refuses that.)"""
    def put(input="$s", find="b", replacement="X"):   # noqa: A002
        return lambda db: list(db.t.aggregate([{"$project": {"r": {"$replaceOne": {"input": input, "find": find, "replacement": replacement}}}}]))
    tell(empty, lambda db: db.t.insert_one({"_id": 1, "s": "abcbé", "n": 3, "none": None}).inserted_id, put(), put(find="zz"), put(find=""), put(find="é"),
         put(replacement=""), put(input="$gone"), put(input="$none"), put(find="$none"), put(replacement="$gone"))


def test_the_first_few_of_each_group(empty):
    """In the order they come in; one with no such value has null there."""
    docs = [{"_id": i, "p": "ab"[i % 2], **({"v": 9 - i} if i % 3 else {})} for i in range(9)]
    ask = lambda n, of: lambda db: list(db.t.aggregate([{"$sort": {"_id": -1}}, {"$group": {"_id": "$p", "r": {"$firstN": {"input": of, "n": n}}}}, {"$sort": {"_id": 1}}]))   # noqa: E731
    tell(empty, lambda db: len(db.t.insert_many(docs).inserted_ids), ask(1, "$v"), ask(3, "$v"), ask(50, "$v"), ask(3, {"at": "$_id", "v": "$v"}))


def test_what_only_some_documents_have_is_kept_aside_and_put_back(empty):
    """As a view shows a record's revision in force with the place it is in today."""
    docs = [{"_id": 1, "d": {"t": "new", "by": "x", "up": "y"}}, {"_id": 2, "d": {"t": "b", "up": "z"}}, {"_id": 3, "d": {"t": "c", "by": "w"}}, {"_id": 4, "d": {}},
            {"_id": 5, "d": {"t": "e", "by": "v", "up": "u"}}]
    old = [{"_id": "one", "d": {"t": "old", "by": "gone", "up": "gone"}}, {"_id": "two", "d": {"t": "older"}}]
    tell(empty, lambda db: len(db.t.insert_many(docs).inserted_ids), lambda db: len(db.old.insert_many(old).inserted_ids),
         lambda db: list(db.t.aggregate([
             {"$set": {"f": {"$cond": [{"$eq": ["$_id", 1]}, "one", {"$cond": [{"$eq": ["$_id", 5]}, "two", ""]}]}, "k": {"p0": "$d.by", "p1": "$d.up"}}},
             {"$lookup": {"from": "old", "localField": "f", "foreignField": "_id", "pipeline": [{"$project": {"d": 1}}], "as": "f"}},
             {"$set": {"d": {"$cond": [{"$gt": [{"$size": "$f"}, 0]}, {"$arrayElemAt": ["$f.d", 0]}, "$d"]}}},
             {"$set": {"d.by": "$k.p0", "d.up": "$k.p1"}}, {"$unset": ["f", "k"]}, {"$sort": {"_id": 1}}])),
         lambda db: list(db.t.aggregate([   # and of a record it names, which may not be there
             {"$lookup": {"from": "old", "localField": "d.t", "foreignField": "d.t", "as": "h"}}, {"$set": {"h": {"$arrayElemAt": ["$h", 0]}}},
             {"$set": {"h.d": {"$cond": [{"$eq": ["$_id", 1]}, "$d", "$h.d"]}}}, {"$set": {"h.d.by": "$h.d.by", "h.d.up": "$d.up"}}, {"$sort": {"_id": 1}}, {"$project": {"of": "$h.d", "its": "$h.d.up"}}])))


def test_a_mark_kept_for_certain_with_the_time_it_holds_until(empty):
    """As an upgrade locks everyone out: a write that most servers must have, and a time by the database's own clock."""
    def marks(db):
        return db.client.get_database(db.name, write_concern=WriteConcern("majority"))["marks"]
    until = [{"$set": {"until": {"$add": ["$$NOW", 60_000]}}}]
    tell(empty, lambda db: marks(db).insert_one({"_id": "shut", "by": "me"}).acknowledged, lambda db: marks(db).update_one({"_id": "shut", "by": "me"}, until).matched_count,
         lambda db: marks(db).update_one({"_id": "shut", "by": "another"}, until).matched_count,
         lambda db: [marks(db).find_one({"_id": "shut", "$expr": {op: ["$until", "$$NOW"]}}, {"by": 1}) for op in ("$lt", "$gt")],
         lambda db: marks(db).insert_one({"_id": "shut"}), lambda db: marks(db).delete_one({"_id": "shut", "by": "me"}).deleted_count)


def test_transactions_see_one_moment_and_lose_a_conflict(empty):
    """Two writers at once, step by step: what each reads, who is refused, and what stays."""
    def script(db):
        said, client = [], db.client
        db.t.insert_many([{"_id": i, "n": 0} for i in range(4)])
        db.t.create_indexes([pymongo.IndexModel([("k", 1)], unique=True, partialFilterExpression={"k": {"$exists": True}})])

        def step(ask):
            try:
                said.append(ask())
            except PyMongoError as exc:
                said.append([type(exc).__name__, getattr(exc, "code", None), exc.has_error_label("TransientTransactionError")])
        rows = lambda s=None: [[d["_id"], d["n"]] for d in db.t.find(sort=[("_id", 1)], session=s)]   # noqa: E731
        with client.start_session() as a, client.start_session() as b:
            a.start_transaction()
            b.start_transaction()
            step(lambda: rows(a))
            step(lambda: rows(b))
            step(lambda: db.t.update_one({"_id": 1}, {"$inc": {"n": 1}}, session=a).modified_count)
            step(lambda: [rows(a), rows(b), rows()])                                                   # its own writes, and nobody else's
            step(lambda: db.t.update_one({"_id": 2}, {"$inc": {"n": 5}}, session=b).modified_count)     # another row
            step(a.commit_transaction)
            step(lambda: [rows(b), rows()])                                                            # still the moment it began at
            step(b.commit_transaction)
            step(rows)
            a.start_transaction()
            b.start_transaction()
            step(lambda: [rows(a), rows(b)])
            step(lambda: db.t.update_one({"_id": 1}, {"$inc": {"n": 1}}, session=a).modified_count)
            step(lambda: db.t.update_one({"_id": 1}, {"$inc": {"n": 1}}, session=b).modified_count)     # the same row: lost
            step(lambda: rows(b))
            step(b.commit_transaction)
            step(a.abort_transaction)
            step(rows)
            a.start_transaction()
            step(lambda: rows(a))
            step(lambda: db.t.update_one({"_id": 3}, {"$set": {"n": 9}}).modified_count)               # someone writes past it
            step(lambda: db.t.update_one({"_id": 3}, {"$set": {"n": 8}}, session=a).modified_count)
            step(a.commit_transaction)
            a.start_transaction()
            step(lambda: db.t.insert_one({"_id": 0}, session=a).inserted_id)                           # an error ends it
            step(lambda: rows(a))
            step(a.commit_transaction)
            a.start_transaction()
            b.start_transaction()
            step(lambda: db.t.insert_one({"_id": 10, "k": "x", "n": 0}, session=a).inserted_id)
            step(lambda: db.t.insert_one({"_id": 11, "k": "x", "n": 0}, session=b).inserted_id)         # the same key in a unique index
            step(a.commit_transaction)
            step(rows)
            a.start_transaction()
            step(lambda: db.t.delete_many({"n": {"$gte": 0}}, session=a).deleted_count)
            step(lambda: [rows(a), rows()])
            step(a.abort_transaction)
            step(rows)
            step(a.abort_transaction)
        return said
    tell(empty, script)


def test_files_in_gridfs(empty):
    import gridfs

    def script(db):
        fs, data = gridfs.GridFSBucket(db, bucket_name="files"), bytes(range(256)) * 3000
        with db.client.start_session() as s, s.start_transaction():
            fs.upload_from_stream_with_id("a", "one.bin", data, metadata={"k": 1}, session=s)
        with db.client.start_session() as s:
            s.start_transaction()
            fs.upload_from_stream_with_id("b", "two.bin", data, session=s)
            s.abort_transaction()
        out = [fs.open_download_stream("a").read() == data, [[f._id, f.length, f.metadata] for f in fs.find()], db["files.chunks"].count_documents({})]
        try:
            fs.open_download_stream("b")
        except gridfs.errors.NoFile:
            out.append("none")
        fs.delete("a")
        return [*out, db["files.chunks"].count_documents({}), db["files.files"].count_documents({})]
    tell(empty, script)
