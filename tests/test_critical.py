"""``pytest --critical``: the files of tests/critical.txt and those a branch added or changed, what runs before a merge."""

import os
import subprocess
import sys

import pytest

import uses

LIST = "# Access\ntests/test_one.py\n\n# Data\ntests/test_two.py\n"


def test_every_line_of_critical_txt_is_a_test_file_named_once():
    files, said = uses.critical(None)   # it raises for a line that is wrong
    assert files and "test files of tests/critical.txt" in said


@pytest.mark.parametrize("part", [{}, {"NOVA_SHARD": "0/1"}], ids=["whole", "in parts"])
def test_pytest_runs_the_chosen_files_and_no_others(part):
    given = ["tests/test_csrf.py", "tests/test_pdf.py"]   # the first is critical; the second only where the branch changed it
    env = {k: v for k, v in os.environ.items() if k not in ("NOVA_SHARD", "NOVA_TEST_RECORD", "PYTEST_ADDOPTS")}
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--collect-only", "--critical", *given],
                       cwd=uses.ROOT, env={**env, **part}, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr
    assert {x.split("::")[0] for x in r.stdout.splitlines() if "::" in x} == set(given) & uses.critical(None)[0]
    assert "--critical: " in r.stdout


@pytest.fixture
def copy(tmp_path, monkeypatch):
    """A repository of its own, with three tests on main, two of them critical."""
    (tmp_path / "tests").mkdir()
    for name in ("one", "two", "other"):
        (tmp_path / "tests" / f"test_{name}.py").write_text("def test_x():\n    pass\n")
    (tmp_path / "tests" / "critical.txt").write_text(LIST)
    monkeypatch.setattr(uses, "ROOT", tmp_path)

    def git(*args):
        subprocess.run(["git", "-c", "user.name=T", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false", *args],
                       cwd=tmp_path, check=True, capture_output=True, timeout=30)

    git("init", "-q", "-b", "main")
    git("add", "-A")
    git("commit", "-q", "-m", "x")
    git("checkout", "-q", "-b", "mine")
    return tmp_path, git


def test_the_tests_a_branch_added_or_changed_run_too(copy):
    at, git = copy
    assert uses.critical(None)[0] == {"tests/test_one.py", "tests/test_two.py"}
    (at / "tests" / "test_other.py").write_text("def test_y():\n    pass\n")
    (at / "tests" / "test_one.py").write_text("def test_y():\n    pass\n")
    git("commit", "-q", "-a", "-m", "y")
    (at / "tests" / "test_new.py").write_text("")   # not committed yet
    (at / "tests" / "helper.py").write_text("")
    files, said = uses.critical(None)
    assert files == {f"tests/test_{n}.py" for n in ("one", "two", "other", "new")}
    assert said == "--critical: 2 test files of tests/critical.txt and 2 more that the branch added or changed"
    assert uses.critical("HEAD")[0] == {f"tests/test_{n}.py" for n in ("one", "two", "new")}


def test_without_history_the_critical_ones_run_alone_and_it_is_said(copy, monkeypatch):
    monkeypatch.setattr(uses, "_git", lambda *args: None)
    files, said = uses.critical(None)
    assert files == {"tests/test_one.py", "tests/test_two.py"} and "no git history" in said


@pytest.mark.parametrize("line, why", [("tests/test_gone.py", "not there: tests/test_gone.py"),
                                       ("tests/test_one.py", "a file twice: tests/test_one.py")])
def test_a_wrong_line_of_critical_txt_is_refused_by_its_name(copy, line, why):
    at, _ = copy
    (at / "tests" / "critical.txt").write_text(f"{LIST}{line}\n")
    with pytest.raises(ValueError, match=why):
        uses.critical(None)
