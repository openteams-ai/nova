"""The two kinds of test (tests/conftest.py): a test that opens no database is given none, and an integration test runs only
when it is asked for."""

import importlib
import inspect
import os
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


@pytest.mark.parametrize("script", ["scripts/test-parallel.sh", "scripts/ci-shards.sh"])
def test_the_whole_suite_s_scripts_ask_for_both_kinds(script):
    runs = [line for line in (conftest._ROOT / script).read_text().splitlines()
            if "-p no:cacheprovider" in line and not line.lstrip().startswith("#")]
    assert runs and all("--integration" in line for line in runs)
