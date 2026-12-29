"""scripts/test-mongo.sh starts the test MongoDB (locally and in CI). A machine suspend (WSL) must not cost the tests
their sessions or their transactions. The server reaps a session idle 30 wall-clock minutes, pymongo's monotonic clock
stood still, so a reused pooled session failed with 11601 "operation was interrupted". The server aborts a transaction
older than 60 wall-clock seconds, so a step of the clock lost every one open at that moment (251, NoSuchTransaction).
The script raises both limits, and ends what a killed process left open by how long it has been idle, which a step of
the wall clock does not move."""
import os
import re
import secrets
import subprocess
import time
from pathlib import Path

import pymongo
import pytest

from auth_mongo import docker, need_docker

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "test-mongo.sh"
SWEEP = SCRIPT.with_name("test-mongo-sweep.js")


def _parameter(name: str) -> int:
    code = "\n".join(line for line in SCRIPT.read_text().splitlines() if not line.lstrip().startswith("#"))
    found = re.search(rf"--setParameter\s+{name}=(\d+)", code)
    return int(found.group(1)) if found else 0


def test_the_test_mongo_keeps_idle_sessions_for_a_day():
    assert _parameter("localLogicalSessionTimeoutMinutes") >= 1440


def test_without_the_checkout_s_python_the_script_waits_for_the_primary_too():
    fallback = SCRIPT.read_text().split("\nelse\n", 1)[1].split("\nfi\n", 1)[0]
    assert "isWritablePrimary" in fallback and "quit(1)" in fallback


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    """A test MongoDB of this test's own, started by the script, with a short idle limit so the sweep is soon seen. The
    script is run from a copy with no ``.venv`` beside it, so it takes the path this machine's runs do not."""
    need_docker()
    name = f"nova-script-mongo-{secrets.token_hex(3)}"
    scripts = tmp_path_factory.mktemp("checkout") / "scripts"
    scripts.mkdir()
    for file in (SCRIPT, SWEEP):
        (scripts / file.name).write_bytes(file.read_bytes())
    env = {**os.environ, "NOVA_TEST_MONGO": name, "NOVA_TEST_MONGO_PORT": "auto", "NOVA_TEST_MONGO_ABANDONED_SECONDS": "20"}
    try:
        out = subprocess.run(["sh", str(scripts / SCRIPT.name)], env=env, capture_output=True, text=True, timeout=240, check=True).stdout
        port = re.search(r"rs0 on 127\.0\.0\.1:(\d+)", out).group(1)
        client = pymongo.MongoClient(f"mongodb://127.0.0.1:{port}/?directConnection=true")
        yield name, client
        client.close()
    finally:
        docker("rm", "-f", "-v", name, check=False)


def _open_transaction(client, database: str):
    """A session with a transaction that has written to ``database`` and then does nothing more."""
    client[database].things.insert_one({"_id": "before"})
    session = client.start_session()
    session.start_transaction()
    client[database].things.insert_one({"_id": "inside"}, session=session)
    return session


@pytest.mark.integration   # docker
def test_a_transaction_may_outlive_a_step_of_the_clock(server):
    _, client = server
    got = client.admin.command("getParameter", 1, transactionLifetimeLimitSeconds=1)
    assert got["transactionLifetimeLimitSeconds"] >= 86400


@pytest.mark.integration   # docker
def test_the_sweep_leaves_a_transaction_that_has_not_been_idle_that_long(server):
    name, client = server
    session = _open_transaction(client, "in_use")
    docker("exec", name, "mongosh", "--quiet", "--eval", f"const IDLE_SECONDS = 3600; {SWEEP.read_text()}")
    session.commit_transaction()
    assert client.in_use.things.count_documents({}) == 2


@pytest.mark.integration   # docker
def test_a_transaction_left_open_is_ended_and_its_database_can_be_dropped(server):
    _, client = server
    _open_transaction(client, "left_behind")   # and no more: as a process killed here leaves it
    end = time.monotonic() + 90
    while True:
        try:
            client.left_behind.command("dropDatabase", maxTimeMS=1000)
            break
        except pymongo.errors.ExecutionTimeout:
            assert time.monotonic() < end, "the transaction left behind still holds its database"
    assert "left_behind" not in client.list_database_names()
