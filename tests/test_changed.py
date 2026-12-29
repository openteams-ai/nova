"""``pytest --record`` and ``pytest --changed`` (tests/uses.py), tried in a small repository of their own."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
LIB = '''
import functools, json, pathlib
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
''',
    "tests/aid.py": "import lib\nWORD = lib.word()\ndef aid(): return WORD\n",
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
    def __init__(self, at: Path):
        self.at = at
        (at / "tests").mkdir(parents=True)
        (at / "scripts" / "many").mkdir(parents=True)
        (at / "tests" / "uses.py").write_text((HERE / "uses.py").read_text())
        (at / "tests" / "conftest.py").write_text(CONFTEST)
        (at / ".gitignore").write_text("__pycache__/\n")
        for name, text in {**TESTS, "scripts/lib.py": LIB, "scripts/table.json": '{"a": 1}', "scripts/many/a.json": "1",
                           "notes.css": "a", "loose.toml": "a", "words.md": "a"}.items():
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
    assert r.returncode == 0 and "14 passed" in r.stdout, r.stdout + r.stderr
    return repo


@pytest.fixture
def repo(recorded):
    yield recorded
    recorded.git("checkout", "-qf", "main")
    recorded.git("reset", "-q", "--hard", "start")
    recorded.git("clean", "-qfd")


IN_A = {"test_one", "test_aided", "test_two", "test_twice", "test_thing", "test_table_1", "test_table_2", "test_names", "test_kept_1",
        "test_kept_2", "test_whole_1", "test_whole_2"}
ALL = {*IN_A, "test_named", "test_alone"}


@pytest.mark.parametrize("file, old, new, picks", [
    pytest.param("scripts/lib.py", "return 2", "return 3", {"test_two", "test_whole_1", "test_whole_2"}, id="a function, also through a fixture of the whole file"),
    pytest.param("scripts/lib.py", "def helper(): return 1", "def helper(): return 5", {"test_kept_1", "test_kept_2"}, id="what made the organization a test starts from"),
    pytest.param("scripts/lib.py", "LIMIT = 3", "LIMIT = 4", {"test_twice"}, id="a constant, through another made from it"),
    pytest.param("scripts/lib.py", "def size(self): return 1", "def size(self): return 1\n    def name(self): return 'thing'", {"test_thing"},
                 id="a new function in place of an inherited one"),
    pytest.param("scripts/lib.py", "class Thing(Base)", "class Thing(Base, dict)", {"test_thing"}, id="what a class is made from"),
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
    assert repo.picks("--changed", "--since", "main") == {"test_two", "test_whole_1", "test_whole_2", "test_twice"}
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
