"""NOVA_SHARD: the parts of a run together run every test once, each part loads only its own files, and none is given far more."""
import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import conftest
import pytest
from conftest import _divide, _measured, _times

ROOT = Path(__file__).resolve().parent.parent


@pytest.mark.parametrize("n", [1, 3, 7, 48])
def test_every_piece_of_every_file_is_in_one_part(n):
    files = {f"tests/test_{k}.py": k % 13 + (200 if k == 5 else 0) for k in range(90)}
    parts = _divide(files, n)
    assert len(parts) == n and parts == _divide(dict(files), n)
    for f in files:
        given = [(piece, cut) for part in parts if f in part for pieces, cut in [part[f]] for piece in pieces]
        assert sorted(p for p, _ in given) == list(range(given[0][1])), f"{f} is not run once: {given}"
    share = sum(files.values()) / n
    tests = [sum(files[f] * len(pieces) / cut for f, (pieces, cut) in part.items()) for part in parts]
    assert max(tests) <= 2 * share + 1


def test_parts_are_even_in_time_where_the_files_were_measured(tmp_path, monkeypatch):
    at = lambda k: str(ROOT / "tests" / f"test_{k}.py")   # noqa: E731
    files = {at(k): 10 for k in ("slow", "drag", *range(20))}
    told = {"unit": {"tests/test_slow.py": 200, **{f"tests/test_{k}.py": 5 for k in range(19)}}, "integration": {"tests/test_drag.py": 90, "tests/test_0.py": 3}}
    weights = _times(files, "unit", told)
    assert weights[at("slow")] == 200 and weights[at("drag")] == 0.5   # it has no unit test: it is only loaded
    assert weights[at(19)] == pytest.approx(10 * (200 + 19 * 5 + 0.5) / 210)   # nobody measured it: ten tests of the usual length
    assert _times(files, "integration", told)[at("drag")] == 90 and _times(files, "unit", {}) == files
    parts = _divide(weights, 6, files)
    took = [sum(weights[f] * len(pieces) / cut for f, (pieces, cut) in part.items()) for part in parts]
    assert max(took) <= 1.2 * sum(weights.values()) / 6 and all(cut <= files[f] for part in parts for f, (_, cut) in part.items())
    monkeypatch.setenv("NOVA_TEST_TIMES", str(tmp_path / "times.json"))
    assert _measured() == {}   # not there: the tests are counted, as they always were
    (tmp_path / "times.json").write_text('{"unit": {"tests/test_slow.py": 200}}')
    assert _measured()["unit"] == {"tests/test_slow.py": 200}


@pytest.mark.parametrize("integration, first", [(True, ["test_a.py"]), (False, ["test_a.py", "test_c.py"])])
def test_a_run_of_both_kinds_is_cut_by_the_times_kept_for_it(tmp_path, monkeypatch, integration, first):
    for k in "abc":
        (tmp_path / f"test_{k}.py").write_text("".join(f"def test_{i}(): pass\n" for i in range(3)))
    at = lambda k: os.path.relpath(tmp_path / f"test_{k}.py", ROOT)   # noqa: E731
    (tmp_path / "times.json").write_text(json.dumps({"all": {at("a"): 10, at("b"): 5, at("c"): 5}}))
    monkeypatch.setenv("NOVA_TEST_TIMES", str(tmp_path / "times.json"))
    monkeypatch.setenv("NOVA_SHARD", "0/2")
    monkeypatch.setattr(conftest, "_PIECES", {})   # (this run may be in parts itself)
    config = SimpleNamespace(stash=pytest.Stash(), args=[str(tmp_path)], option=SimpleNamespace(markexpr=""),
                             getoption=lambda name, default=None: integration if name == "--integration" else default)
    conftest.pytest_collection(SimpleNamespace(config=config))
    assert sorted(os.path.basename(f) for f in config.args) == first


def test_the_times_kept_for_a_night_name_files_of_the_suite():
    took = json.loads((ROOT / "tests" / "times.json").read_text())["all"]
    assert len(took) > 900 and all(f.startswith("tests/test_") and s >= 0 for f, s in took.items())


def _run(tmp_path, args, n):
    (tmp_path / "conftest.py").write_text("from tests.conftest import _PIECES, pytest_collection, pytest_collection_modifyitems  # noqa: F401\n")
    said = []
    for i in range(n):
        r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--collect-only", "--rootdir", str(tmp_path), *args],
                           cwd=tmp_path, capture_output=True, text=True, timeout=60,
                           env={**os.environ, "NOVA_SHARD": f"{i}/{n}", "PYTHONPATH": str(ROOT)})
        assert r.returncode in (0, 5), r.stdout + r.stderr
        said.append([line for line in r.stdout.splitlines() if "::" in line])
    return said


def test_a_part_loads_only_its_files_and_a_long_file_is_cut(tmp_path):
    loud = "import pathlib, os\n(pathlib.Path(__file__).parent / f'loaded-{os.environ[\"NOVA_SHARD\"][0]}').open('a').write(__file__ + '\\n')\n"
    for k in range(4):
        (tmp_path / f"test_f{k}.py").write_text(loud + "\ndef test_only(): pass\n")
    (tmp_path / "test_long.py").write_text(loud + "".join(f"\ndef test_{k}(): pass\n" for k in range(20)))
    said = _run(tmp_path, ["."], 3)
    every = [t for part in said for t in part]
    assert len(every) == len(set(every)) == 24
    assert all(any("test_long" in t for t in part) for part in said)
    loaded = [len((tmp_path / f"loaded-{i}").read_text().splitlines()) for i in range(3)]
    assert sum(loaded) == 4 + 3, "a part loaded files that are not its own"


def test_single_tests_are_divided_one_by_one_and_a_part_may_have_none(tmp_path):
    (tmp_path / "test_a.py").write_text("def test_1(): pass\n\ndef test_2(): pass\n\ndef test_3(): pass\n")
    assert [len(p) for p in _run(tmp_path, ["test_a.py::test_1", "test_a.py::test_3"], 3)] == [1, 1, 0]
    assert sorted(len(p) for p in _run(tmp_path, ["test_a.py"], 5)) == [0, 0, 1, 1, 1]
