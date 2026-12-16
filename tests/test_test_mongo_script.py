"""scripts/test-mongo.sh starts the test MongoDB (locally and in CI). A machine suspend (WSL) must not cost the tests
their sessions: the server reaps a session idle 30 wall-clock minutes, pymongo's monotonic clock stood still, so a
reused pooled session failed with 11601 "operation was interrupted". The script raises the server's timeout."""
import re
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "test-mongo.sh"


def test_the_test_mongo_keeps_idle_sessions_for_a_day():
    code = "\n".join(line for line in SCRIPT.read_text().splitlines() if not line.lstrip().startswith("#"))
    found = re.search(r"--setParameter\s+localLogicalSessionTimeoutMinutes=(\d+)", code)
    assert found and int(found.group(1)) >= 1440
