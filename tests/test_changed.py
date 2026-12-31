"""``pytest --record``, ``pytest --changed`` and ``pytest --near`` (tests/uses.py), tried in small repositories of their own."""
import os
import subprocess
import sys
import types
from pathlib import Path

import pytest

import uses

HERE = Path(__file__).resolve().parent
LIB = '''
import functools, json, pathlib
from collections import Counter, OrderedDict
HERE = pathlib.Path(__file__).parent
LIMIT = 3
TWICE = LIMIT * 2
class Base:
    def name(self): return "base"
    def other(self): return "other"
class Thing(Base):
    def size(self): return 1
def build(): return {"n": helper()}
def helper(): return 1
def one():
    """Words."""
    return 1
def two(): return 2
def twice(): return TWICE
@functools.cache
def table(): return json.loads((HERE / "table.json").read_text())["a"]
def names(): return sorted(p.name for p in (HERE / "many").iterdir())
def word(): return "word"
class Side:
    def beside(self): return "beside"
class Named:
    def other(self): return "named"
class Both(Side, Thing): pass
def counted(): return len(Counter("ab"))
def ordered(): return len(OrderedDict(a=1))
def guarded(): return getattr(pathlib, "nothing", None)
def listed(): return globals().get("later")
def own(): later = 1; return later
WORDS = json.dumps([1])
def dumps(): return "mine"
def words(): return WORDS
'''
TESTS = {
    "tests/test_a.py": '''
import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).parents[1] / "scripts"))
import aid, lib, pytest
from conftest import shared
def test_one(): assert lib.one()
def test_aided(): assert aid.aid()
def test_two(): assert lib.two()
def test_twice(): assert lib.twice()
def test_thing(): assert lib.Thing().name()
def test_table_1(): assert lib.table()
def test_table_2(): assert lib.table()
def test_names(): assert lib.names()
def test_kept_1(): assert shared()
def test_kept_2(): assert shared()
@pytest.fixture(scope="module")
def whole(): return lib.two()
def test_whole_1(whole): assert whole
def test_whole_2(whole): assert whole
def test_beside(): assert lib.Both().beside()
def test_other(): assert lib.Both().other()
def test_counted(): assert lib.counted()
def test_ordered(): assert lib.ordered()
def test_guarded(): lib.guarded()
def test_listed(): lib.listed()
def test_own(): assert lib.own()
def test_words(): assert lib.words()
def test_limits(): assert aid.limits()
''',
    "tests/aid.py": "import lib\nWORD = lib.word()\ndef aid(): return WORD\nLIMITS = [lib.LIMIT]\ndef limits(): return LIMITS\n",
    "tests/test_b.py": "def test_named(): assert 'notes.css'\ndef test_alone(): pass\n",
}
CONFTEST = f'''
import importlib.util, sys
spec = importlib.util.spec_from_file_location("theirs", {str(HERE / "conftest.py")!r})
theirs = importlib.util.module_from_spec(spec)
sys.modules["theirs"] = theirs
spec.loader.exec_module(theirs)
globals().update({{k: v for k, v in vars(theirs).items() if k.startswith("pytest_")}})
KEPT = {{}}
def shared():
    import lib
    if theirs.USES:
        theirs.USES.prepared("org")
    if "org" not in KEPT:
        KEPT["org"] = (theirs._recorded("org", lib.build) if theirs.USES else lib.build)()
    return KEPT["org"]
'''


class Repo:
    def __init__(self, at: Path, files: dict | None = None):
        self.at = at
        (at / "tests").mkdir(parents=True)
        (at / "scripts" / "many").mkdir(parents=True)
        (at / "tests" / "uses.py").write_text((HERE / "uses.py").read_text())
        (at / "tests" / "conftest.py").write_text(CONFTEST)
        (at / ".gitignore").write_text("__pycache__/\n")
        for name, text in (files or {**TESTS, "scripts/lib.py": LIB, "scripts/table.json": '{"a": 1}', "scripts/many/a.json": "1",
                                     "notes.css": "a", "loose.toml": "a", "words.md": "a"}).items():
            (at / name).write_text(text)
        self.git("init", "-q", "-b", "main")
        self.commit()
        self.git("tag", "start")

    def git(self, *args):
        subprocess.run(["git", "-c", "user.name=T", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false", *args],
                       cwd=self.at, check=True, capture_output=True, timeout=30)

    def commit(self):
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", "x")

    def pytest(self, *args, **env):
        r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--rootdir", str(self.at), *args, "tests"],
                           cwd=self.at, capture_output=True, text=True, timeout=60,
                           env={**{k: v for k, v in os.environ.items() if k not in ("NOVA_SHARD", "NOVA_TEST_RECORD", "PYTEST_ADDOPTS")},
                                "PYTHONPATH": str(HERE.parent), "NOVA_TEST_USES": str(self.at.parent / "uses"),
                                "PYTHONDONTWRITEBYTECODE": "1", **env})
        return r

    def picks(self, *args, **env) -> set:
        r = self.pytest("--collect-only", *(args or ["--changed"]), **env)
        assert r.returncode in (0, 5), r.stdout + r.stderr
        self.said = r.stdout
        return {line.split("::")[1] for line in r.stdout.splitlines() if "::" in line}

    def change(self, name, old, new):
        text = (self.at / name).read_text()
        assert text.count(old) == 1, (text.count(old), old)
        (self.at / name).write_text(text.replace(old, new))


@pytest.fixture(scope="module")
def recorded(tmp_path_factory):
    repo = Repo(tmp_path_factory.mktemp("changed") / "repo")
    r = repo.pytest("--record")
    assert r.returncode == 0 and "23 passed" in r.stdout, r.stdout + r.stderr
    return repo


@pytest.fixture
def repo(recorded):
    yield recorded
    recorded.git("checkout", "-qf", "main")
    recorded.git("reset", "-q", "--hard", "start")
    recorded.git("clean", "-qfd")


IN_A = {"test_one", "test_aided", "test_two", "test_twice", "test_thing", "test_table_1", "test_table_2", "test_names", "test_kept_1",
        "test_kept_2", "test_whole_1", "test_whole_2", "test_beside", "test_other", "test_counted", "test_ordered", "test_guarded",
        "test_listed", "test_own", "test_words", "test_limits"}
ALL = {*IN_A, "test_named", "test_alone"}


@pytest.mark.parametrize("file, old, new, picks", [
    pytest.param("scripts/lib.py", "return 2", "return 3", {"test_two", "test_whole_1", "test_whole_2"}, id="a function, also through a fixture of the whole file"),
    pytest.param("scripts/lib.py", "def helper(): return 1", "def helper(): return 5", {"test_kept_1", "test_kept_2"}, id="what made the organization a test starts from"),
    pytest.param("scripts/lib.py", "LIMIT = 3", "LIMIT = 4", {"test_twice", "test_limits"}, id="a constant, through others made from it, one in another file"),
    pytest.param("scripts/lib.py", 'return "mine"', 'return "other"', set(), id="a function that has the name of another module's"),
    pytest.param("scripts/lib.py", "def size(self): return 1", "def size(self): return 1\n    def name(self): return 'thing'", {"test_thing"},
                 id="a new function in place of an inherited one"),
    pytest.param("scripts/lib.py", 'return "beside"', 'return "beside"\n    def name(self): return "side"', {"test_thing"},
                 id="a new function in place of one of another class that some class is also made from"),
    pytest.param("scripts/lib.py", "class Both(Side, Thing)", "class Both(Named, Side, Thing)", {"test_other"},
                 id="a class made from one more, which brings a function there was already"),
    pytest.param("scripts/lib.py", "class Both(Side, Thing)", "class Both(Thing, Side)", {"test_beside", "test_other"}, id="the order of what a class is made from"),
    pytest.param("scripts/lib.py", "import Counter, OrderedDict", "import Counter, deque, OrderedDict", set(), id="one more name taken from the same place"),
    pytest.param("scripts/lib.py", "import Counter, OrderedDict", "import Counter, UserDict as OrderedDict", {"test_ordered"}, id="another thing under a name"),
    pytest.param("scripts/lib.py", "LIMIT = 3", "LIMIT = 3\nlater = 0", {"test_listed"},
                 id="a new name of a module, looked for in a list by who found none, and no function's own variable"),
    pytest.param("scripts/lib.py", "LIMIT = 3", "LIMIT = 3\ndef nothing(): return 0", {"test_guarded"}, id="a new function, asked for by who found none"),
    pytest.param("scripts/lib.py", "LIMIT = 3", "LIMIT = 3\ndef len(x): return 0", {"test_counted", "test_ordered"}, id="a new function in place of Python's own"),
    pytest.param("scripts/lib.py", "class Thing(Base)", "class Thing(Base, dict)", {"test_thing", "test_beside", "test_other"}, id="what a class is made from"),
    pytest.param("scripts/lib.py", 'return "word"', 'return "other"', IN_A, id="what a helper ran when the first test file imported it"),
    pytest.param("scripts/table.json", "1", "2", {"test_table_1", "test_table_2"}, id="a definition, also one kept for the whole process"),
    pytest.param("notes.css", "a", "b", {"test_named", "test_alone"}, id="a file no test read, named by one"),
    pytest.param("loose.toml", "a", "b", ALL, id="a file nobody read or named"),
    pytest.param("words.md", "a", "b", set(), id="only words"),
    pytest.param("tests/test_b.py", "test_alone(): pass", "test_alone(): assert 1", {"test_named", "test_alone"}, id="a test file"),
    pytest.param("scripts/lib.py", '"""Words."""', '"""Words."""\n    # a remark\n', set(), id="a remark, and every line after it moved"),
])
def test_a_change_runs_the_tests_that_use_it(repo, file, old, new, picks):
    repo.change(file, old, new)
    assert repo.picks() == picks


@pytest.mark.parametrize("argv, may", [
    (["python3", "-I", "-S", "-B", "-c", "import nova"], False), (["/usr/bin/unshare", "--net", "/x/python3.14", "-I", "-S", "-c", "1"], False),
    (["python3", "-I", "-c", "1"], True), (["python3", "-S", "-c", "1"], True), (["python3", "-I", "-S", "job.py"], True),
    (["python3", "-m", "nova", "-I", "-S", "-c"], True), (["/x/bin/nova", "serve"], True), (["git", "log"], False)])
def test_a_process_may_run_the_repository_s_code_unless_it_can_import_none(argv, may):
    assert uses._may_run_nova(argv[0], argv) is may


def test_the_core_s_contract_number_is_asked_for_by_the_tests_that_name_it():
    """It goes up with every kind of change, and nothing that loaded with the lower number fails with the higher one."""
    asked = []
    record = types.SimpleNamespace(users=lambda used: asked.append(used) or 0, tests=(), of_file=lambda f: 0)
    f = "nova/contract.py"
    now = uses.all_units()[f]
    uses.Choice(record, {f: ({**now, "=CORE_CONTRACT": "lower"}, now)})
    assert {u for u in asked if "::" in u} == {k for k in uses.Says().who(f, "CORE_CONTRACT") if k.startswith("tests/")} != set()


def test_nothing_changed_runs_nothing_and_a_new_test_runs(repo):
    assert repo.picks() == set()
    (repo.at / "tests" / "test_new.py").write_text("def test_new(): pass\n")
    assert repo.picks() == {"test_new"}


def test_a_new_file_in_a_directory_a_test_lists_and_a_file_taken_away(repo):
    (repo.at / "scripts" / "many" / "b.json").write_text("1")
    assert repo.picks() == {"test_names"}
    (repo.at / "scripts" / "many" / "b.json").unlink()
    (repo.at / "scripts" / "table.json").unlink()
    assert repo.picks() >= {"test_table_1", "test_table_2"}


def test_a_branch_is_compared_with_where_it_left_main(repo):
    repo.git("checkout", "-q", "-b", "mine")
    repo.change("scripts/lib.py", "return 2", "return 3")
    repo.commit()
    repo.git("checkout", "-q", "main")
    repo.change("scripts/lib.py", "LIMIT = 3", "LIMIT = 4")
    repo.commit()
    repo.git("checkout", "-q", "mine")
    assert repo.picks() == {"test_two", "test_whole_1", "test_whole_2"}       # not what main changed since
    assert repo.picks("--changed", "--since", "main") == {"test_two", "test_whole_1", "test_whole_2", "test_twice", "test_limits"}
    assert "there is no such commit here" in repo.pytest("--changed", "--since", "nowhere").stderr


def test_the_parts_of_a_run_record_and_choose_together(repo, tmp_path):
    env = {"NOVA_TEST_USES": str(tmp_path / "uses")}
    assert "Run the whole suite once with --record" in repo.pytest("--changed", **env).stderr
    repo.pytest("--record", NOVA_SHARD="0/3", **env)
    known = repo.picks("--strict-markers", NOVA_SHARD="0/3")
    assert set() < known < ALL and repo.picks(**env) == ALL - known   # of the parts that recorded nothing yet, every test runs
    assert "has only 1 of its run's 3 parts" in repo.said
    for i in (1, 2):
        repo.pytest("--record", NOVA_SHARD=f"{i}/3", **env)
    assert len(list((tmp_path / "uses").glob("*/*.json.gz"))) == 3
    repo.change("scripts/lib.py", "return 2", "return 3")
    repo.change("tests/test_b.py", "def test_alone(): pass", "def test_alone(): assert 1")
    parts = [repo.picks(NOVA_SHARD=f"{i}/2", **env) for i in range(2)]
    assert sorted([*parts[0], *parts[1]]) == ["test_alone", "test_named", "test_two", "test_whole_1", "test_whole_2"]


def test_a_record_is_never_of_some_tests_and_never_mixes_two_runs_of_the_same_code(repo, tmp_path):
    env = {"NOVA_TEST_USES": str(tmp_path / "uses")}
    for some in (["-k", "one"], ["-m", "integration"], ["tests/test_a.py"], ["tests/test_a.py::test_one"]):
        assert "a record is of every test there is" in repo.pytest("--record", *some, **env).stderr
    assert not (tmp_path / "uses").exists()
    for part in ("0/2", "1/2", "0/3"):
        repo.pytest("--record", NOVA_SHARD=part, **env)
    repo.picks(**env)
    assert sorted(len(list(d.glob("*.json.gz"))) for d in (tmp_path / "uses").iterdir()) == [1, 2]
    assert "has only 1 of its run's 3 parts" in repo.said


def test_a_copy_without_history_is_compared_with_the_recorded_files(repo):
    (repo.at / ".git").rename(repo.at / "kept.git")
    try:
        subprocess.run(["git", "init", "-q", str(repo.at)], check=True, timeout=30)
        (repo.at / ".git" / "info" / "exclude").write_text("kept.git\n")
        assert repo.picks() == set()
        repo.change("scripts/lib.py", "return 2", "return 3")
        assert repo.picks() == {"test_two", "test_whole_1", "test_whole_2"}
    finally:
        import shutil
        shutil.rmtree(repo.at / ".git")
        (repo.at / "kept.git").rename(repo.at / ".git")


# ------------------------------------------------------------------------------------------------------------------ --near
def _tests(n: int, file: str, does: str) -> str:
    return "".join(f"def test_{file}_{i}(): assert {does}\n" for i in range(n))


USE = """
import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).parents[1] / "scripts"))
import lib
"""
WIDE = {
    "scripts/lib.py": "def common(): return 1\ndef rare(): return 2\ndef shape(): return 3\n",
    "scripts/form.json": '{"fields": [{"name": "colour"}, {"name": "weight"}]}',
    "notes.toml": "a",
    "tests/aid.py": "def painted(): return 'colour'\n",
    "tests/test_one.py": USE + _tests(4, "one", "lib.common()") + "def test_rare(): assert lib.rare()\n",
    "tests/test_two.py": USE + "from aid import painted\n" + _tests(4, "two", "lib.common() and painted()")
                         + "def test_two_rare(): assert lib.rare() == 2\n",
    "tests/test_three.py": USE + "from aid import painted\n" + _tests(4, "three", "lib.common()")
                           + "def test_painted(): assert painted() and lib.shape()\n"
                           + "def test_later(): assert getattr(lib, 'fresh', 1)\n",
    "tests/test_long.py": USE + "def number(): return 1\n" + _tests(15, "long", "lib.shape()") + "def test_helped(): assert number()\n",
}


@pytest.fixture(scope="module")
def recorded_wide(tmp_path_factory):
    repo = Repo(tmp_path_factory.mktemp("near") / "repo", WIDE)
    r = repo.pytest("--record")
    assert r.returncode == 0, r.stdout + r.stderr
    return repo


@pytest.fixture
def wide(recorded_wide):
    yield recorded_wide
    recorded_wide.git("checkout", "-qf", "main")
    recorded_wide.git("reset", "-q", "--hard", "start")
    recorded_wide.git("clean", "-qfd")


def test_near_runs_all_that_use_a_function_few_use(wide):
    wide.change("scripts/lib.py", "def rare(): return 2", "def rare(): return 4 - 2")
    assert wide.picks("--near") == {"test_rare", "test_two_rare"}
    assert "--near: 2 tests: 0 of changed test files, 2 for 1 changed function (against" in wide.said


def test_near_runs_the_nearest_of_a_function_many_use_from_different_files(wide):
    wide.change("scripts/lib.py", "def common(): return 1", "def common(): return 5")
    got = wide.picks("--near")
    assert len(got) == 8 and {name.split("_")[1] for name in got} == {"one", "two", "three"}    # (twice 4: all name it)
    assert "1 of them used by more than 8 tests" in wide.said
    assert len(wide.picks("--changed")) == 12


def test_near_goes_by_imports_and_names_where_no_run_has_made_a_record(wide, tmp_path):
    wide.change("scripts/lib.py", "def rare(): return 2", "def rare(): return 4 - 2")
    env = {"NOVA_TEST_USES": str(tmp_path / "uses")}
    got = wide.picks("--near", **env)
    assert {"test_rare", "test_two_rare"} <= got and len(got) == 4
    assert "no record of which test uses what" in wide.said
    assert "Run the whole suite once with --record" in wide.pytest("--changed", **env).stderr


def test_near_looks_for_a_new_function_by_its_name(wide):
    wide.change("scripts/lib.py", "def rare(): return 2", "def rare(): return 2\ndef fresh(): return 0")
    assert wide.picks("--near") == {"test_later"}


def test_near_never_runs_every_test_for_a_file_nobody_reads(wide):
    wide.change("notes.toml", "a", "b")
    assert wide.picks("--near") == set()


def test_near_runs_one_test_of_each_file_that_still_says_a_name_a_definition_no_longer_has(wide):
    wide.change("scripts/form.json", '{"name": "colour"}, ', "")
    got = wide.picks("--near")
    assert {name.split("_")[1] for name in got} == {"two", "painted"} and len(got) == 2
    assert "1 name gone from a definition" in wide.said


@pytest.mark.parametrize("old, new, picks", [
    pytest.param("def test_long_3(): assert lib.shape()", "def test_long_3(): assert lib.shape() == 3", {"test_long_3"}, id="one test"),
    pytest.param("def number(): return 1", "def number(): return 2", {"test_helped"}, id="a helper"),
    pytest.param("def test_helped(): assert number()", "def test_helped(): assert number()\ndef test_added(): pass", {"test_added"}, id="a new test"),
])
def test_near_runs_of_a_long_test_file_only_what_the_change_is_about(wide, old, new, picks):
    wide.change("tests/test_long.py", old, new)
    assert wide.picks("--near") == picks


def test_near_runs_a_short_test_file_whole_and_goes_alone(wide):
    wide.change("tests/test_one.py", "def test_rare(): assert lib.rare()", "def test_rare(): assert lib.rare() == 2")
    assert wide.picks("--near") == {"test_one_0", "test_one_1", "test_one_2", "test_one_3", "test_rare"}
    assert "give one of them" in wide.pytest("--near", "--changed").stderr


def test_the_newest_record_of_a_run_is_fetched_and_copied_to_where_tests_run(tmp_path):
    """With ``gh``, ``ssh`` and ``scp`` standing in: what the script downloads and where it takes it."""
    said = tmp_path / "said"
    for name, does in (("gh", 'case $1 in api) echo 42;; *) while [ "$1" != --dir ]; do shift; done; mkdir -p "$2/test-uses-0/abc-32" '
                              '"$2/test-uses-1/abc-32"; : >"$2/test-uses-0/abc-32/0-of-32.json.gz"; : >"$2/test-uses-1/abc-32/4-of-32.json.gz";; esac'),
                       ("ssh", f'echo "ssh $*" >>{said}'), ("scp", f'echo "scp $*" >>{said}')):
        (tmp_path / name).write_text(f"#!/bin/sh\n{does}\n")
        (tmp_path / name).chmod(0o755)
    env = {"PATH": f"{tmp_path}:{os.environ['PATH']}", "HOME": str(tmp_path), "NOVA_TEST_USES": str(tmp_path / "uses"), "TMPDIR": str(tmp_path)}
    done = subprocess.run(["sh", str(HERE.parent / "scripts" / "fetch-test-record.sh"), "me@one:2221", "me@two"], env=env,
                          capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    assert sorted(p.name for p in (tmp_path / "uses" / "run-42").iterdir()) == ["0-of-32.json.gz", "4-of-32.json.gz"]
    assert [line.split()[-2 if line.startswith("scp") else 5] for line in said.read_text().splitlines()] == \
        ["2221", str(tmp_path / "uses" / "run-42"), "22", str(tmp_path / "uses" / "run-42")]
