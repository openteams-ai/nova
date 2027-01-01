#!/usr/bin/env python3
"""Write tests/times.json, the seconds of each test file, from the records a run of every test kept:
``scripts/test-times.py DIR``, where DIR holds the artifacts of one night
(``gh run download <run> --pattern 'test-uses-*' --dir DIR``). The night's parts are cut by it (tests/conftest.py,
``_times``), so that they take about as long as each other. A file it does not name is counted by its tests; write it anew
when the parts of a night are far apart."""
import collections
import gzip
import json
import sys
from pathlib import Path

root = Path(__file__).resolve().parent.parent
took = collections.Counter()
for record in sorted(Path(sys.argv[1]).rglob("*.json.gz")):
    with gzip.open(record, "rt") as f:
        for test, seconds in json.load(f)["times"].items():
            took[test.split("::", 1)[0]] += seconds
if not took:
    sys.exit(f"no record with times in {sys.argv[1]}")
said = {"all": {f: round(s, 1) for f, s in sorted(took.items()) if (root / f).exists()}}
(root / "tests" / "times.json").write_text(json.dumps(said, indent=1) + "\n")
