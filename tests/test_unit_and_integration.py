"""The two kinds of test (tests/conftest.py): a test that opens no database is given none, and an integration test runs only
when it is asked for."""

import importlib
import inspect
import os
import re
import socketserver
import subprocess
import sys
from types import SimpleNamespace

import conftest
import pytest


def used() -> list:
    return conftest._TEST["used"]


def test_a_test_that_opens_no_database_is_given_none():
    assert os.environ["NOVA_DATABASE_NAME"] == conftest._ASIDE   # its name is known
    assert used() == []                                          # and nothing was asked of the server for it


def test_the_database_a_test_names_is_handed_out_when_a_store_opens_it():
    from nova.store import Store
    st = Store(database=os.environ["NOVA_DATABASE_NAME"])
    assert used() == [conftest._ASIDE]
    assert not [c for c in st.collections() if st[c].count({})]   # empty: an earlier test of this process may have left the collections
    Store(database=os.environ["NOVA_DATABASE_NAME"])
    assert used() == [conftest._ASIDE]                           # once, however often it is opened


def test_a_process_has_one_conftest_by_whichever_name_a_test_file_imports_it():
    assert importlib.import_module("tests.conftest") is conftest


def test_a_new_database_is_never_the_one_set_aside():
    from nova.store import Store
    assert Store(database="nova_0123456789ab").name != conftest._ASIDE
    assert conftest._ASIDE not in used()


@pytest.mark.parametrize("env, given", [
    (None, True),                                                # it has this process's own environment
    ({"NOVA_DATABASE_NAME": conftest._ASIDE}, True),
    ({"PATH": os.environ.get("PATH", "")}, False),               # it is not told the name: a sandbox block, for one
])
def test_a_process_that_is_told_the_name_has_the_database_made_before_it_starts(env, given):
    subprocess.run([sys.executable, "-I", "-S", "-c", ""], env=env, check=True)
    assert (conftest._ASIDE in used()) is given


# ------------------------------------------------------------------------------------------------------ the two kinds
class _Item:
    def __init__(self, name, *marks):
        self.name, self.marks = name, marks

    def get_closest_marker(self, name):
        return name if name in self.marks else None


def _kept(monkeypatch, *, integration: bool, shard: str = "") -> tuple[list, list, dict]:
    monkeypatch.setenv("NOVA_SHARD", shard)
    monkeypatch.setattr(conftest, "_PIECES", {})   # (this run may be in parts itself)
    items, left, stash = [_Item("a"), _Item("b", "integration"), _Item("c"), _Item("d")], [], {}
    config = SimpleNamespace(getoption=lambda name, default=None: {"--integration": integration}.get(name, default), stash=stash,
                             hook=SimpleNamespace(pytest_deselected=lambda items: left.extend(items)))
    conftest.pytest_collection_modifyitems(config, items)
    return [t.name for t in items], [t.name for t in left], stash


def test_an_integration_test_runs_only_when_it_is_asked_for(monkeypatch):
    kept, left, stash = _kept(monkeypatch, integration=False)
    assert kept == ["a", "c", "d"] and left == ["b"] and stash == {conftest._LEFT_OUT: 1}   # and the run says so
    assert _kept(monkeypatch, integration=True) == (["a", "b", "c", "d"], [], {})


def test_the_parts_of_a_run_share_out_only_the_tests_it_has(monkeypatch):
    assert _kept(monkeypatch, integration=False, shard="0/2")[0] == ["a", "d"]
    assert _kept(monkeypatch, integration=False, shard="1/2")[0] == ["c"]


def test_a_server_a_test_started_is_told_to_stop_and_stops_at_once():
    assert inspect.signature(socketserver.BaseServer.serve_forever).parameters["poll_interval"].default < .05   # (Python's own is half a second)


def _script(tmp_path, script, *args) -> list[str]:
    """What the script starts, a line each: "MongoDB", and pytest as "<the database it is given>|<its arguments>"."""
    (tmp_path / "scripts").mkdir()
    for name, does in (("scripts/test-mongo.sh", 'echo MongoDB >>"$SAID"; echo "MongoDB replica set rs0 on 127.0.0.1:9"'), ("docker", "exit 1"),
                       ("python", 'case "$*" in "-m pytest"*) echo "${NOVA_TEST_DATABASE:-none}|$*" >>"$SAID" ;; *) cat >/dev/null ;; esac')):
        (tmp_path / name).write_text(f"#!/bin/sh\n{does}\n")
        (tmp_path / name).chmod(0o755)
    (tmp_path / ".venv").mkdir()
    (tmp_path / ".venv" / "bin").symlink_to(tmp_path)
    env = {"PATH": f"{tmp_path}:{os.environ['PATH']}", "SAID": str(tmp_path / "said"), "HOME": str(tmp_path), "TMPDIR": str(tmp_path), "NOVA_TEST_LOCKED": "1",
           "XDG_RUNTIME_DIR": str(tmp_path)}
    done = subprocess.run(["sh", str(conftest._ROOT / script), *args], cwd=tmp_path, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    return (tmp_path / "said").read_text().splitlines()


@pytest.mark.parametrize("given, mongo, pytest_is_given", [
    ([], False, "-m pytest -q -p no:cacheprovider"),
    (["1", "--integration"], True, "-m pytest -q -p no:cacheprovider --integration"),   # every test: to the end, too
    (["1", "tests/test_a.py"], False, "-m pytest -q -p no:cacheprovider -x tests/test_a.py"),
    (["--integration", "tests/test_a.py"], True, "-m pytest -q -p no:cacheprovider -x --integration tests/test_a.py"),
    (["1", "--critical", "--integration"], True, "-m pytest -q -p no:cacheprovider --critical --integration"),   # before a merge: to the end
])
def test_the_script_that_runs_them_in_parts_starts_mongodb_only_for_integration_tests(tmp_path, given, mongo, pytest_is_given):
    said = _script(tmp_path, "scripts/test-parallel.sh", *given)
    where = "mongodb://127.0.0.1:9/?replicaSet=rs0&directConnection=true" if mongo else "none"
    assert said.count("MongoDB") == mongo
    assert {line for line in said if line != "MongoDB"} == {f"{where}|{pytest_is_given}"}


@pytest.mark.parametrize("given", [[], ["--integration"], ["--integration", "--critical", "--since", "HEAD"]])
def test_a_job_on_github_runs_the_kind_it_is_told_to(tmp_path, given):
    said = _script(tmp_path, "scripts/ci-shards.sh", "0", "1", "2", str(tmp_path / "logs"), *given)
    assert said == [f"none|{' '.join(['-m pytest -q -rfE -p no:cacheprovider -x', *given, 'tests'])}"] * 2


def test_github_runs_the_critical_tests_of_a_change_and_every_test_each_night():
    said = (conftest._ROOT / ".github/workflows/tests.yml").read_text()
    assert "EVERY: ${{ github.event_name == 'schedule' || github.event_name == 'workflow_dispatch' }}" in said
    assert 'cron: "17 5 * * *"' in said and 'chosen="--critical --since $BEFORE"' in said and "fetch-depth: 0" in said
    assert said.count('"$RUNNER_TEMP/logs" --integration $chosen\n') == 1
    assert "if: env.EVERY == 'true' && !inputs.coverage" in said and "name: test-uses-${{ matrix.job }}" in said   # for `pytest --near`
    # every test, each night: 16 jobs of 90 minutes, and the issue is told of as many parts as there are
    jobs = re.search(r"workflow_dispatch'\) && '\[([0-9, ]+)\]'", said)[1].split(",")
    assert jobs == [f"{' ' if i else ''}{i}" for i in range(16)] and f"JOBS: {len(jobs)} " in said
    assert "SHARDS_PER_JOB: 4    #" in said and 'scripts/ci-issue.sh logs "$JOBS" "$SHARDS_PER_JOB"' in said and "SHARDS_PER_JOB: 4\n" in said
    assert "&& 90 || 40 }}" in said
    assert 'if [ "$EVERY" = true ]; then export NOVA_TEST_TIMES="$PWD/tests/times.json"; fi' in said
    # a job cut off at its time limit is neither a success nor a failure: its logs are kept all the same
    assert "- name: Keep the logs\n        if: always()\n" in said and "/logs/shard-*.ran" in said


# The run a job makes, for real, on two small files: one part runs to its end and one dies in a test, as when a job is cut off.
def test_a_job_that_was_cut_off_still_says_what_failed_and_how_far_it_got(tmp_path):
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_a.py").write_text("def test_passes():\n    pass\n\ndef test_fails():\n    assert not 'words of the log'\n")
    (tmp_path / "tests" / "test_b.py").write_text(
        "import os, pytest\n\n@pytest.mark.parametrize('what', ['made by the test'])\ndef test_fails_early(what):\n    assert False\n\n"
        "def test_dies():\n    os._exit(1)\n\ndef test_never_reached():\n    pass\n")
    (tmp_path / "pytest.ini").write_text("[pytest]\n")
    env = {k: v for k, v in os.environ.items() if k not in ("NOVA_SHARD", "NOVA_DATABASE_NAME", "NOVA_TEST_RECORD", "NOVA_CI_COVERAGE", "PYTEST_ADDOPTS")}
    env.update(PATH=f"{os.path.dirname(sys.executable)}:{env['PATH']}", PYTHONPATH=str(conftest._ROOT / "tests"), NOVA_TEST_ALL="1")

    def run(*command) -> str:
        return subprocess.run(["sh", *command], cwd=tmp_path, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120).stdout

    run(str(conftest._ROOT / "scripts/ci-shards.sh"), "0", "1", "2", "logs", "-p", "conftest")
    told = run(str(conftest._ROOT / "scripts/ci-issue.sh"), "logs", "2", "2")
    ran = {p.stem: p.read_text() for p in (tmp_path / "logs").glob("*.ran")}
    cut = next(k for k, v in ran.items() if "test_b.py" in v).split("-")[1]
    assert told.splitlines() == [
        "Not every part finished, so there may be more failures than those named here:", "",
        f"- shard {cut} of 4 (job 0): stopped after 1 of 3 tests, while on `tests/test_b.py::test_dies`",
        "- shard 2 of 4 (job 1): left no log", "- shard 3 of 4 (job 1): left no log", "",
        "```", "FAILED tests/test_a.py::test_fails", "FAILED tests/test_b.py::test_fails_early", "```"], ran
    summary = run(str(conftest._ROOT / "scripts/ci-summary.sh"), "logs")
    assert f"shard-{cut}: stopped before the end, after 1 of 3 tests\n" in summary
    assert "FAILED tests/test_b.py::test_fails_early[made by the test]" in summary


def test_the_issue_of_a_night_whose_parts_all_finished_says_so(tmp_path):
    for i in range(2):
        (tmp_path / f"shard-{i}.ran").write_text("of 1\non t\nran\nend 0\n")
    said = subprocess.run(["sh", str(conftest._ROOT / "scripts/ci-issue.sh"), str(tmp_path), "1", "2"], capture_output=True, text=True, check=True).stdout
    assert said == "Every part finished and no test failed: something else did, see the run.\n"
    (tmp_path / "shard-1.ran").write_text("of 3\non t\nran\nend 2\n")   # interrupted: pytest ended, its tests did not
    said = subprocess.run(["sh", str(conftest._ROOT / "scripts/ci-issue.sh"), str(tmp_path), "1", "2"], capture_output=True, text=True, check=True).stdout
    assert "- shard 1 of 2 (job 0): stopped after 1 of 3 tests\n" in said
