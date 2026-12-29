"""The stand-in database of the unit tests (tests/standin) by itself. That it answers as MongoDB does is tests/test_standin_same_answers.py's."""

import os
import random
import re
import subprocess
import sys
from pathlib import Path

import chrome_helper
import conftest
import pymongo
import pytest
import standin
from bson import Decimal128, Int64
from nova.store import Store
from pymongo import IndexModel
from pymongo.errors import ServerSelectionTimeoutError
from pymongo.write_concern import WriteConcern

ROOT = Path(__file__).resolve().parent.parent


@pytest.mark.parametrize("seed", range(8))
def test_a_search_for_a_text_finds_what_looking_at_every_row_finds(seed):
    """It goes by the rows that hold the text, kept through every write and transaction, and the order stays the one they came in."""
    r, client, words = random.Random(seed), standin.Client(), "abcde"
    c = client["d"]["c"]

    def value():
        return r.choice([r.choice(words), [r.choice(words) for _ in range(r.randrange(3))], None, 3, {"y": r.choice(words)}, [{"y": r.choice(words)}, "a"]])

    def step(s):
        i, k = r.randrange(60), r.random()
        if k < .5:
            if not c.find_one({"_id": i}, session=s):
                c.insert_one({"_id": i, **{f: value() for f in "xz" if r.random() < .8}}, session=s)
        elif k < .7:
            c.update_one({"_id": i}, {"$set": {r.choice("xz"): value()}}, session=s)
        elif k < .8:
            c.delete_one({"_id": i}, session=s)
        else:
            c.update_many({"x": r.choice(words)}, {"$set": {"z": value()}}, session=s)
        for asked in ({"x": r.choice(words)}, {"x": {"$in": [r.choice(words), r.choice(words)]}, "z": r.choice(words)}, {"x.y": r.choice(words)},
                      {"z.0": r.choice(words), "x": {"$ne": "a"}}, {"z.1.y": "a"}):
            holds, state = c._filter(asked)[1], c._state(s)
            assert [row.raw for row in c._found(s, asked)] == [row.raw for row in state.rows.values() if holds(row.doc)] if state else True, asked
    for _ in range(25):
        if r.random() < .5:
            step(None)
            continue
        with client.start_session() as s:
            s.start_transaction()
            for _ in range(r.randrange(1, 6)):
                step(s)
            s.commit_transaction() if r.random() < .7 else s.abort_transaction()


@pytest.mark.parametrize("ask, named", [
    (lambda c: c.find_one({"$where": "true"}), "$where"),
    (lambda c: c.find_one({"a": {"$near": [1, 2]}}), "$near"),
    (lambda c: list(c.aggregate([{"$graphLookup": {}}])), "$graphLookup"),
    (lambda c: list(c.aggregate([{"$set": {"a": {"$sampleRate": 1}}}])), "$sampleRate"),
    (lambda c: c.update_one({}, {"$bit": {"a": {"and": 1}}}), "$bit"),
    (lambda c: c.create_index("a", expireAfterSeconds=5), "expireAfterSeconds"),
    (lambda c: c.create_indexes([IndexModel([("a", "2dsphere")])]), "2dsphere"),
    (lambda c: (c.insert_one({"l": [3, {"a": 5}]}), list(c.aggregate([{"$skip": 0}, {"$sort": {"l.a": 1}}, {"$count": "n"}]))), "a sort by l.a"),
    (lambda c: (c.insert_one({"a": 1}), c.find_one(sort=[("a", 1)])), "the first 1 by a where some tie"),
    (lambda c: (c.insert_one({"a": 1}), list(c.aggregate([{"$sort": {"a": 1}}, {"$project": {"a": 1}}, {"$limit": 1}]))), "the first 1 by a where some tie"),
    (lambda c: list(c.aggregate([{"$unset": "a"}, {"$set": {"b": 1}}, {"$set": {"a": 1}}])), "takes the field a out and puts it in again"),
    (lambda c: (c.insert_one({"l": [3, 5]}), list(c.aggregate([{"$set": {"n": "$l"}}, {"$sort": {"l": 1, "n": 1}}]))), "parallel arrays"),
    (lambda c: list(c.aggregate([{"$set": {"t": {"$getField": "_id"}}}, {"$set": {"a": "$t"}}, {"$project": {"a": 1, "b": 1}}])), "the order of the fields a $project keeps"),
    (lambda c: (c.insert_one({"n": Decimal128("1.0")}), list(c.aggregate([{"$project": {"k": {"$max": [1.0, "$n"]}}}]))), "two equal values of different types"),
    (lambda c: (c.insert_one({"l": [Int64(1)]}), list(c.aggregate([{"$project": {"k": {"$setIntersection": ["$l", [1]]}}}]))), "two equal values of different types"),
    (lambda c: (c.insert_one({"l": [Int64(1)]}), list(c.aggregate([{"$project": {"k": {"$setUnion": ["$l", [1]]}}}]))), "two equal values of different types"),
    (lambda c: (c.insert_one({"l": ["a1"]}), list(c.aggregate([{"$project": {"k": {"$setUnion": ["$l", ["a01"]]}}}], collation={"locale": "en", "numericOrdering": True}))), "two equal values of different types"),
    (lambda c: (c.insert_one({"o": {}}), list(c.aggregate([{"$project": {"k": {"$unsetField": {"field": "$f", "input": "$o"}}}}]))), "a field that is not a constant text"),
    (lambda c: (c.insert_one({"o": 5, "a": 4}), list(c.aggregate([{"$project": {"a": 1, "o.a": 1}}, {"$set": {"o.k": 1}}]))), "takes the field o out and puts it in again"),
    (lambda c: (c.insert_one({"s": 7}), list(c.find({"s": 1, "$expr": {"$gt": [{"$indexOfCP": ["$s", ""]}, 0]}}))), "an expression or a sort that fails"),
    (lambda c: list(c.aggregate([{"$project": {"k": {"$cond": ["$a", 1, {"$toString": {"$ifNull": [{"$literal": [3]}, "$b"]}}]}}}])), "$toString of a value of the type array"),
    (lambda c: list(c.aggregate([{"$set": {"a": {"$ifNull": [3, "$a"]}}}, {"$project": {"a": 1, "b": 1}}])), "the order of the fields a $project keeps"),
    (lambda c: (c.insert_one({"s": "x"}), list(c.aggregate([{"$project": {"k": {"$add": ["$none", "$s"]}}}]))), "$add of nothing and of what is no number"),
    (lambda c: list(c.aggregate([{"$set": {"a": "$b"}}, {"$match": {"c": 1, "$expr": "$a"}}])), "only the path of the field a"),
    (lambda c: (c.insert_one({"s": 7}), list(c.aggregate([{"$project": {"k": {"$and": [{"$regexMatch": {"input": "$s", "regex": "b"}}, False]}}}]))), "an expression or a sort that fails"),
    (lambda c: c.with_options(write_concern=WriteConcern(w=0)).insert_one({}), "a write that is not acknowledged"),
    (lambda c: c.database.client.get_database("d", write_concern=WriteConcern(w=0)), "a write that is not acknowledged"),
    (lambda c: c.watch(), "watch"),
    (lambda c: c.database.command("explain"), "explain"),
])
def test_what_it_does_not_know_it_refuses_by_name(ask, named):
    c = standin.Client()["d"]["c"]
    c.insert_one({"_id": 1, "a": 1})
    with pytest.raises(standin.NotInStandin, match=re.escape(named)):
        ask(c)
    standin.NotInStandin.said.clear()   # (or this test would fail for it)


def test_a_refusal_fails_the_test_also_when_the_code_under_test_goes_on(tmp_path):
    (tmp_path / "conftest.py").write_text("from tests.conftest import *  # noqa: F403\nfrom tests.conftest import _database  # noqa: F401\n"
                                          "import tests.conftest as c\nglobals().update({k: v for k, v in vars(c).items() if k.startswith('pytest_')})\n")
    (tmp_path / "test_it.py").write_text("import standin\ndef test_it():\n    try:\n        standin.Client()['d']['c'].find_one({'$where': '1'})\n"
                                         "    except BaseException:\n        pass\n")
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--rootdir", str(tmp_path), "test_it.py"], cwd=tmp_path,
                       capture_output=True, text=True, timeout=60, env={k: v for k, v in os.environ.items() if k != "NOVA_SHARD"} | {"PYTHONPATH": str(ROOT)})   # (all of it, whichever part this is)
    assert r.returncode == 1 and "the stand-in database does not do this" in r.stdout and "$where" in r.stdout, r.stdout + r.stderr


def test_contents_put_into_two_databases_are_never_changed_through_one_of_them():
    client = standin.Client()
    a, b = client["a"]["c"], client["b"]["c"]
    a.create_index("n", unique=True)
    a.insert_many([{"_id": i, "n": i} for i in range(3)])
    kept = client.of("a").snapshot()
    client.of("b").put_back(kept)
    b.insert_one({"_id": 9, "n": 9})
    a.update_one({"_id": 0}, {"$set": {"n": 7}})
    a.delete_one({"_id": 1})
    client.of("c").put_back(kept)
    assert [d["n"] for d in client["c"]["c"].find()] == [0, 1, 2] and [d["n"] for d in b.find()] == [0, 1, 2, 9] and [d["n"] for d in a.find()] == [7, 2]
    client.of("a").put_back(kept)
    assert [d["n"] for d in a.find()] == [0, 1, 2]


def test_the_tests_open_the_stand_in_unless_the_real_database_is_asked_for(request):
    asked = request.config.getoption("--integration")
    assert (type(Store(conftest.TEST_URI, "nova_0123456789ab").client) is standin.Client) == (not asked)
    assert (pymongo.MongoClient is conftest._RealClient) == (not asked)
    assert ("stand-in.invalid" in conftest.TEST_URI) == (not asked)   # an address that leads nowhere, for whoever opens it another way


def test_a_unit_test_starts_no_browser_docker_or_helm(monkeypatch):
    with monkeypatch.context() as m:
        m.setattr(conftest, "STANDIN", standin.Client())
        with pytest.raises(standin.NotInStandin, match="what a test with helm needs"):
            subprocess.run(["/opt/not-here/helm", "version"], check=False)
        with pytest.raises(standin.NotInStandin, match="what a test with chrome-headless-shell needs"):
            subprocess.run([sys.executable, "-c", "started by another program", "/opt/not-here/chrome-headless-shell"], check=False)
    standin.NotInStandin.said.clear()


def test_a_browser_is_refused_before_the_first_test_of_a_file_and_where_there_is_none(monkeypatch):
    """A fixture of a whole file starts one before any test is under way, and a machine without one would only leave the test out."""
    with monkeypatch.context() as m:
        m.setattr(conftest, "STANDIN", standin.Client())
        m.setattr(conftest, "_TEST", {})
        with pytest.raises(standin.NotInStandin, match="what a test with chrome-headless-shell needs"):
            subprocess.run(["/opt/not-here/chrome-headless-shell"], check=False)
        for name in ("NOVA_TEST_CHROME", "CI"):   # (a Chrome is expected where one is set)
            m.delenv(name, raising=False)
        m.setenv("PATH", "")
        m.setenv("HOME", "/opt/not-here")
        with pytest.raises(standin.NotInStandin, match="what a test with Chrome needs"):
            chrome_helper.find_chrome()
        m.setattr(conftest, "_UNDER_WAY", [])   # as while the files are loaded: one asks there whether its image is built
        assert chrome_helper.find_chrome() is None
        with pytest.raises(FileNotFoundError):
            subprocess.run(["/opt/not-here/docker", "image", "inspect", "nova"], check=False)
    standin.NotInStandin.said.clear()


def test_a_client_opened_another_way_is_told_at_once_that_nobody_answers():
    with pytest.raises(ServerSelectionTimeoutError, match=r"Timeout: 0\.05s"):   # (Nova gives a server ten seconds)
        conftest._RealClient("mongodb://stand-in.invalid/", serverSelectionTimeoutMS=10000).admin.command("ping")


def test_nova_knows_nothing_of_it():
    for d in ("nova", "modules", "connectors", "overlays", "base", "scripts"):
        for p in (ROOT / d).rglob("*.py"):
            assert not re.search(r"^\s*(import|from)\s+(tests\.)?standin\b|stand-in\.invalid", p.read_text(), re.M), p
