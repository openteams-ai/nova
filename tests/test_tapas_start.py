"""The start script's seed (``NOVA_SEED``, ``scripts/tapas_seed.py``): ``scripts/tapas-start.sh`` itself is run, as with a
database outside the pod (the test Mongo), with a folder for the app's home. ``nova seed load`` and ``nova serve`` are the
real ones; SearXNG, rclone and the self-check are stubs."""

import json
import os
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest

from conftest import TEST_URI, M, workshop_overlay
from nova import cli, seed as seedmod
from nova.hub import Hub
from nova.store import client_for
from test_seed import FILE, FILE_ID, seeded  # noqa: F401  (``seeded``: a saved seed of a workshop with a record and a file)

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import tapas_seed  # noqa: E402

KEY_ID, KEY_SECRET = "seed-key-id-7f3a", "seed-bucket-secret-91bd"
NEW_SECRET = "the-new-hubs-own-secret"
SEEDED_LINE = "seeded the database"
SKIPPED_LINE = "is not empty: the seed NOVA_SEED names is skipped"


def _script(path: Path, text: str) -> Path:
    path.write_text(text)
    path.chmod(0o755)
    return path


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _database(name: str):
    return client_for(TEST_URI)[name]


def _count(name: str) -> int:
    """How many documents the database holds, in any collection but ``locks`` (the writer's lease stays), and a mark a
    load left there."""
    db = _database(name)
    return (sum(db[c].count_documents({}) for c in db.list_collection_names() if not c.startswith("system.") and c != "locks")
            + db["locks"].count_documents({"_id": "seed-load"}))


class Pod:
    """What the start script finds: a home folder, a scratch folder, a bucket (a folder, reached by a stub rclone), and
    stubs on PATH."""

    def __init__(self, top: Path, seeded):
        self.top, self.seeded = top, seeded
        self.home, self.scratch, self.run = top / "home", top / "scratch", top / "run"
        self.bucket, self.bin, self.state = top / "bucket", top / "bin", top / "state-new"
        for d in (self.home, self.scratch, self.bin, self.bucket / "seeds"):
            d.mkdir(parents=True)
        shutil.copytree(seeded["seed"], self.home / "seeds" / "staging")
        self.database = seeded["target"]()
        self.nova_calls, self.rclone_calls = top / "nova-calls", top / "rclone-calls"
        _script(self.bin / "nova", f'#!/bin/sh\necho "$@" >> "{self.nova_calls}"\n'
                                   f'[ "$1" = selfcheck ] && exec sleep 600\nexec "{sys.executable}" -m nova.cli "$@"\n')
        _script(self.bin / "searx", "#!/bin/sh\nexec sleep 600\n")
        # rclone copy|copyto novaseed:<bucket>/<key> <dest>, from the folder; what it was told is written down
        _script(self.bin / "rclone", f"""#!{sys.executable}
import json, os, shutil, sys
from pathlib import Path
with open({str(self.rclone_calls)!r}, "a") as fh:
    fh.write(json.dumps({{"argv": sys.argv[1:], "env": dict(os.environ)}}) + "\\n")
verb, source, dest = sys.argv[1:4]
source = Path({str(self.bucket)!r}) / source.split(":", 1)[1]
if not source.exists():
    if verb == "copy":   # as rclone on S3: a prefix with nothing under it copies nothing, and is no error
        sys.exit(0)
    print("ERROR : object not found", file=sys.stderr)
    sys.exit(3)
if source.is_dir():
    shutil.copytree(source, dest, dirs_exist_ok=True)
else:
    Path(dest).parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, dest)
""")

    def env(self, seed: str, **extra) -> dict:
        env = {"PATH": f"{self.bin}:{Path(sys.executable).parent}:{os.environ['PATH']}", "HOME": str(self.home),
               "PYTHONPATH": str(ROOT), "PYTHONDONTWRITEBYTECODE": "1", "PYTHONUNBUFFERED": "1",
               "NOVA_DATABASE": TEST_URI, "NOVA_DATABASE_NAME": self.database, "NOVA_STATE": str(self.state),
               "NOVA_SECRET": NEW_SECRET, "NOVA_DEFAULT_MODEL": "standin", "OLLAMA_URL": "http://127.0.0.1:9",
               "NOVA_SEED": seed, "NOVA_SCRATCH": str(self.scratch), "NOVA_RUN_DIR": str(self.run),
               "NOVA_OVERLAYS": str(self.top / "no-overlays"),  # none: the seed runs the overlay it carries
               "NOVA_SEED_SHA256": seedmod.pin_of(self.home / "seeds" / "staging"),  # that overlay holds code
               "NOVA_SEARXNG_PYTHON": str(self.bin / "searx"), "NOVA_PORT": str(_free_port()),
               "NOVA_BACKUP_S3_ENDPOINT": "http://127.0.0.1:9", "NOVA_BACKUP_S3_REGION": "us-east-2",
               "NOVA_BACKUP_S3_PATH_STYLE": "1", "NOVA_BACKUP_S3_KEY_ID": KEY_ID, "NOVA_BACKUP_S3_SECRET": KEY_SECRET}
        env.update(extra)
        return env

    def start(self, seed: str, serving=None, **extra) -> tuple[int, str]:
        """Run the start script: to its end when it stops by itself, else until Nova takes connections, when
        ``serving(env)`` runs and the script is stopped. Returns its exit code and its log."""
        env, log = self.env(seed, **extra), self.top / "start.log"
        with open(log, "w") as out:
            proc = subprocess.Popen(["bash", str(ROOT / "scripts" / "tapas-start.sh")], env=env, stdout=out,
                                    stderr=subprocess.STDOUT, start_new_session=True)
        try:
            deadline = time.monotonic() + 120
            while proc.poll() is None:
                assert time.monotonic() < deadline, log.read_text()
                try:
                    socket.create_connection(("127.0.0.1", int(env["NOVA_PORT"])), timeout=1).close()
                except OSError:
                    time.sleep(0.1)
                    continue
                if serving:
                    serving(env)
                proc.send_signal(signal.SIGTERM)
                proc.wait(timeout=90)
            return proc.returncode, log.read_text()
        finally:
            try:
                os.killpg(proc.pid, signal.SIGKILL)  # whatever a failed test left of this start's own processes
            except ProcessLookupError:
                pass

    def calls(self, path: Path) -> list[str]:
        return path.read_text().splitlines() if path.exists() else []


@pytest.fixture
def pod(seeded, tmp_path, monkeypatch):  # noqa: F811
    return Pod(tmp_path / "pod", seeded)


def _get(env, path: str, token: str) -> dict:
    req = urllib.request.Request(f"http://127.0.0.1:{env['NOVA_PORT']}{path}",
                                 headers={"Authorization": f"Bearer {token}"})
    with urllib.request.urlopen(req, timeout=60) as answer:
        return json.load(answer)


def _serves_the_seed(pod, monkeypatch, seen: dict):
    def look(env):
        monkeypatch.setenv("NOVA_SECRET", NEW_SECRET)
        monkeypatch.setenv("NOVA_DATABASE_NAME", pod.database)
        hub = Hub(pod.state)
        token = hub.issue_token(M(hub, "jo"), "jo", "test")
        seen["me"] = _get(env, "/api/me", token)
        seen["record"] = _get(env, f"/api/records/{pod.seeded['ref']}", token)
        seen["file"] = hub.db.get_file(FILE_ID)[0]
        seen["organization"] = hub.organization.get("name")
    return look


@pytest.mark.integration   # the start script's processes on one database
def test_a_seed_in_the_home_folder_is_loaded_into_an_empty_database_and_served(pod, monkeypatch):
    seen = {}
    pod.home.chmod(0o555)  # as a shared app's home is
    try:
        code, log = pod.start("seeds/staging", _serves_the_seed(pod, monkeypatch, seen),
                              NOVA_OVERLAY=workshop_overlay())
    finally:
        pod.home.chmod(0o755)
    assert code == 0, log
    assert SEEDED_LINE in log and "track verifies" in log, log
    assert seen["me"]["organization"] == seen["organization"] and seen["record"]["id"] in pod.seeded["ref"]
    assert seen["file"] == FILE
    calls = pod.calls(pod.nova_calls)
    # NOVA_OVERLAY is set and is not passed on: the seed's own overlay runs
    assert f"seed load {pod.home}/seeds/staging --sha256 {seedmod.pin_of(pod.home / 'seeds' / 'staging')}" in calls, calls
    assert not [c for c in calls if c.startswith("init")], calls
    assert not pod.calls(pod.rclone_calls)


@pytest.mark.integration   # the start script's processes on one database
@pytest.mark.parametrize("seed", ["seeds/staging", "s3://nova-backups/seeds/staging/"])
def test_a_database_that_is_not_empty_is_neither_fetched_for_nor_loaded(pod, seed):
    _database(pod.database)["of_its_own"].insert_one({"_id": "kept"})
    shutil.copytree(pod.seeded["seed"], pod.bucket / "nova-backups" / "seeds" / "staging")
    code, log = pod.start(seed, lambda env: None, NOVA_OVERLAY=workshop_overlay())
    assert code == 0 and SKIPPED_LINE in log, log
    assert not pod.calls(pod.rclone_calls), log
    calls = pod.calls(pod.nova_calls)
    assert not [c for c in calls if c.startswith("seed")], calls
    assert [c for c in calls if c.startswith("init --if-new")] and [c for c in calls if c.startswith("serve")], calls
    assert _database(pod.database)["of_its_own"].find_one({"_id": "kept"})


@pytest.mark.integration   # the start script's processes on one database
def test_a_seeded_database_is_started_again_as_it_is(pod):
    code, log = pod.start("seeds/staging", lambda env: None)
    assert code == 0 and SEEDED_LINE in log, log
    _database(pod.database)["of_its_own"].insert_one({"_id": "made-since"})
    code, log = pod.start("seeds/staging", lambda env: None)
    assert code == 0 and SKIPPED_LINE in log and SEEDED_LINE not in log, log
    assert _database(pod.database)["of_its_own"].find_one({"_id": "made-since"})


@pytest.mark.integration   # the start script's processes on one database
def test_a_start_with_an_empty_database_gives_the_starting_state_and_no_demo_setting_is_read(pod, monkeypatch):
    """The overlay's definitions in force and nothing else: its groups and workflows, no people, no records. NOVA_DEMO is
    not read any more: set, it changes nothing."""
    seen = {}
    overlay = str(ROOT / "tests" / "packs" / "station")

    def look(env):
        monkeypatch.setenv("NOVA_SECRET", NEW_SECRET)
        monkeypatch.setenv("NOVA_DATABASE_NAME", pod.database)
        hub = Hub(pod.state)
        seen.update(members=hub.db.members.count({}), groups=set(hub.db.roles.distinct("_id")),
                    workflows=len(hub.workflows()), types=[t for t in ("Site", "Briefing", "Document", "Space")
                                                         if hub.record_type(t) is not None],
                    records={t: len(hub.records.search(t, limit=None)) for t in ("Site", "Briefing", "Document", "Space")},
                    owners=hub.policy_owner_count(), verify=hub.track.verify()["ok"])
    code, log = pod.start("", look, NOVA_OVERLAY=overlay, NOVA_DEMO="1")
    assert code == 0, log
    calls = pod.calls(pod.nova_calls)
    assert f"init --if-new --overlay {overlay}" in calls, calls   # exactly this, with no --demo
    assert "0 members" in log and "--demo" not in log and "demo records" not in log, log
    assert seen["members"] == 0 and seen["owners"] == 0 and seen["verify"], seen
    assert {"station-lead", "station-manager", "station-member", "scout", "director"} <= seen["groups"], seen
    assert seen["workflows"] > 0 and len(seen["types"]) == 4, seen
    assert not any(seen["records"].values()), seen


@pytest.mark.integration   # the start script's processes on one database
@pytest.mark.parametrize("right", [True, False])
def test_the_start_loads_only_the_seed_nova_seed_sha256_names(pod, right):
    pin = seedmod.pin_of(pod.home / "seeds" / "staging") if right else "0" * 64
    code, log = pod.start("seeds/staging", lambda env: None, NOVA_SEED_SHA256=pin, NOVA_OVERLAY=workshop_overlay())
    if right:
        assert code == 0 and SEEDED_LINE in log, log
    else:
        assert code != 0 and "is not the seed that was pinned" in log and "starting nova" not in log, log
        assert _count(pod.database) == 0


@pytest.mark.integration   # the start script's processes on one database
def test_a_changed_seed_stops_the_start(pod):
    events = pod.home / "seeds" / "staging" / "events.jsonl"
    events.write_text(events.read_text() + "\n")
    code, log = pod.start("seeds/staging", NOVA_OVERLAY=workshop_overlay())
    assert code != 0 and "does not match its manifest's digest" in log, log
    assert "the seed was not loaded: Nova does not start" in log and "starting nova" not in log, log
    assert _count(pod.database) == 0


@pytest.mark.integration   # the start script's processes on one database
@pytest.mark.parametrize("seed,words", [("seeds/not-there", "there is no seed at {home}/seeds/not-there"),
                                        ("../home/seeds/staging", "it is a path inside the app's home folder"),
                                        ("{home}/seeds/staging", "it is a path inside the app's home folder")])
def test_a_missing_or_outside_seed_stops_the_start(pod, seed, words):
    code, log = pod.start(seed.format(home=pod.home), NOVA_OVERLAY=workshop_overlay())
    assert code != 0 and words.format(home=pod.home) in log, log
    assert "starting nova" not in log and _count(pod.database) == 0


@pytest.mark.integration   # the start script's processes on one database
def test_a_load_that_does_not_verify_leaves_the_database_empty(pod, monkeypatch):
    """A failure after ``seed load`` has put everything in (here: the state folder holds another track's anchors)."""
    other = pod.top / "state-other"
    monkeypatch.setenv("NOVA_DATABASE_NAME", pod.seeded["target"]())
    cli.main(["--state", str(other), "init", "--overlay", workshop_overlay()])
    Hub(other).track.anchor()
    pod.state.mkdir()
    shutil.copy(other / "track.anchors", pod.state / "track.anchors")
    code, log = pod.start("seeds/staging")
    assert code != 0 and "the track does NOT verify" in log, log
    assert "is empty again" in log and "starting nova" not in log, log  # ``seed load`` empties it itself
    assert _count(pod.database) == 0


@pytest.mark.integration   # the start script's processes on one database
def test_a_seed_folder_in_a_bucket_is_fetched_loaded_and_removed(pod):
    shutil.copytree(pod.seeded["seed"], pod.bucket / "nova-backups" / "seeds" / "staging")
    left = pod.scratch / "seed" / "staging"   # a download an earlier, failed start left
    left.mkdir(parents=True)
    (left / "stale").write_text("stale")
    code, log = pod.start("s3://nova-backups/seeds/staging/", lambda env: None)
    assert code == 0 and SEEDED_LINE in log and "track verifies" in log, log
    assert _count(pod.database) > 0 and not (pod.scratch / "seed").exists()
    (call,) = [json.loads(line) for line in pod.calls(pod.rclone_calls)]
    assert call["argv"] == ["copy", "novaseed:nova-backups/seeds/staging/", f"{pod.scratch}/seed/staging"]
    told = call["env"]
    assert told["RCLONE_CONFIG_NOVASEED_ACCESS_KEY_ID"] == KEY_ID
    assert told["RCLONE_CONFIG_NOVASEED_SECRET_ACCESS_KEY"] == KEY_SECRET
    assert told["RCLONE_CONFIG_NOVASEED_ENDPOINT"] == "http://127.0.0.1:9"
    assert told["RCLONE_CONFIG_NOVASEED_REGION"] == "us-east-2"
    assert told["RCLONE_CONFIG_NOVASEED_FORCE_PATH_STYLE"] == "true"
    assert "NOVA_SECRET" not in told and "NOVA_DATABASE" not in told
    assert KEY_SECRET not in log and KEY_ID not in log


@pytest.mark.integration   # the start script's processes on one database
def test_a_single_file_in_a_bucket_is_fetched_and_handed_to_seed_load(pod):
    (pod.bucket / "nova-backups" / "seeds").mkdir(parents=True)
    (pod.bucket / "nova-backups" / "seeds" / "staging.h5").write_bytes(b"one file")
    kept = pod.top / "kept"
    # the load here only keeps what it was given: what a single file holds is `seed load`'s affair
    _script(pod.bin / "nova", f'#!/bin/sh\necho "$@" >> "{pod.nova_calls}"\n'
                              f'if [ "$1" = seed ]; then cp "$3" "{kept}"; fi\n')   # `serve` ends at once
    code, log = pod.start("s3://nova-backups/seeds/staging.h5", NOVA_SEED_SHA256="")
    assert "the seed is loaded" in log, log
    assert kept.read_bytes() == b"one file"
    assert f"seed load {pod.scratch}/seed/staging.h5" in pod.calls(pod.nova_calls)
    assert json.loads(pod.calls(pod.rclone_calls)[0])["argv"][0] == "copyto"


@pytest.mark.integration   # the start script's processes on one database
@pytest.mark.parametrize("seed,words", [
    ("s3://nova-backups/seeds/nothing", "the seed could not be fetched from s3://nova-backups/seeds/nothing"),
    ("s3://nova-backups/seeds/nothing/", "there is no seed at s3://nova-backups/seeds/nothing/"),
    ("s3://nova-backups/seeds", "there is no file at s3://nova-backups/seeds")])   # a folder, named with no /
def test_a_fetch_that_fails_stops_the_start_in_words(pod, seed, words):
    (pod.bucket / "nova-backups" / "seeds").mkdir(parents=True)
    (pod.bucket / "nova-backups" / "seeds" / "a-file").write_text("x")
    code, log = pod.start(seed, NOVA_OVERLAY=workshop_overlay())
    assert code != 0 and words in log, log
    assert "starting nova" not in log and not [c for c in pod.calls(pod.nova_calls) if c.startswith("seed")], log
    assert _count(pod.database) == 0 and KEY_SECRET not in log


@pytest.mark.integration   # the start script's processes on one database
def test_a_bucket_needs_its_key_pair(pod):
    code, log = pod.start("s3://nova-backups/seeds/staging/", NOVA_BACKUP_S3_SECRET="")
    assert code != 0 and "are not both set" in log and not pod.calls(pod.rclone_calls), log


def test_a_bucket_on_aws_is_asked_by_its_own_addresses():
    env = tapas_seed.rclone_env({"NOVA_BACKUP_S3_KEY_ID": "a", "NOVA_BACKUP_S3_SECRET": "b", "PATH": "/bin",
                                 "ANTHROPIC_API_KEY": "c"})
    assert env["RCLONE_CONFIG_NOVASEED_PROVIDER"] == "AWS"
    assert env["RCLONE_CONFIG_NOVASEED_FORCE_PATH_STYLE"] == "false"  # rclone's own default is true
    assert "RCLONE_CONFIG_NOVASEED_ENDPOINT" not in env and "ANTHROPIC_API_KEY" not in env


@pytest.mark.parametrize("seed", ["/etc/passwd", "../elsewhere", "seeds/../../x", "https://example.org/seed",
                                  "s3://bucket-only", "s3:///no-bucket"])
def test_a_seed_name_that_leaves_the_home_folder_or_is_no_address_is_refused(seed):
    with pytest.raises(tapas_seed.Refused):
        tapas_seed.check_name(seed)


@pytest.mark.parametrize("held", [0, 1], ids=["only the mark", "half a seed"])
def test_a_database_that_holds_half_a_load_stops_the_start_and_says_what_to_do(seeded, monkeypatch, tmp_path, held):  # noqa: F811
    name = seeded["target"]()
    monkeypatch.setenv("NOVA_DATABASE_NAME", name)
    _database(name)["locks"].insert_one({"_id": "seed-load", "token": "another"})
    if held:
        _database(name)["records"].insert_one({"_id": "half"})
    with pytest.raises(tapas_seed.Refused) as why:
        tapas_seed.seed("seeds/staging", tmp_path / "scratch", str(tmp_path))
    said = str(why.value)
    assert "did not finish" in said and "empty the database NOVA_DATABASE names" in said and name in said
    assert _database(name)["records"].count_documents({}) == held


def test_a_database_is_emptied_without_dropping_it(seeded, monkeypatch):  # noqa: F811
    """The app's database user may write and drop collections, and may not drop the database."""
    def refused(*_):
        raise AssertionError("not authorized to drop the database")
    monkeypatch.setenv("NOVA_DATABASE_NAME", seeded["target"]())
    with cli.database() as store, monkeypatch.context() as patched:  # the client is shared: put back at once
        store.db["records"].insert_one({"_id": "half"})
        store.put_file(FILE_ID, FILE, {"filename": "a.txt"})
        patched.setattr(store.client, "drop_database", refused, raising=False)
        store.db["locks"].insert_one({"_id": "another", "owner": "the writer's lease, say"})
        tapas_seed.clear(store)
        assert cli._is_empty(store) and store.db["locks"].find_one({"_id": "another"})


@pytest.mark.integration   # the start script's processes on one database
@pytest.mark.parametrize("mark,left", [("this start's", 0), ("another's", 1), ("none", 1)])
def test_after_a_load_that_was_killed_only_what_it_put_there_is_taken_out(seeded, monkeypatch, tmp_path, mark, left):  # noqa: F811
    """A ``seed load`` that could not undo itself leaves its mark and documents behind; without this start's mark,
    whatever is there is someone else's, and nothing is taken out."""
    name = seeded["target"]()
    monkeypatch.setenv("NOVA_DATABASE_NAME", name)
    token = {"this start's": 'os.environ["NOVA_SEED_LOAD_TOKEN"]', "another's": '"another"', "none": "None"}[mark]
    failing = tmp_path / "nova"
    _script(failing, f"""#!{sys.executable}
import os
import pymongo
db = pymongo.MongoClient({TEST_URI!r})[{name!r}]
if {token}:
    db["locks"].insert_one({{"_id": "seed-load", "token": {token}}})
db["records"].insert_one({{"_id": "there"}})
os.kill(os.getpid(), 9)
""")
    monkeypatch.setenv("PATH", f"{tmp_path}:{os.environ['PATH']}")
    with pytest.raises(tapas_seed.Refused):
        tapas_seed.load(seeded["seed"])
    # (NOVA_DATABASE_NAME is one of this process's databases, by the name the stub was given)
    assert _database(name)["records"].count_documents({}) == left
    assert _database(name)["locks"].count_documents({"_id": "seed-load"}) == (1 if mark == "another's" else 0)


@pytest.mark.integration   # the start script's processes on one database
def test_the_start_links_the_named_owner_and_leaves_names_alone_without_one(pod):
    owner = "new-owner-1a2b3c4d"
    code, log = pod.start("seeds/staging", lambda env: None, NOVA_SEED_OWNER="rana", NOVA_TAPAS_OWNER=owner)
    assert code == 0 and f"linked the Tapas name {owner} to Rana Haddad (member rana)" in log, log
    assert _database(pod.database)["members"].find_one({"_id": "rana"})["external_id"] == owner
    pin = seedmod.pin_of(pod.home / "seeds" / "staging")
    assert f"seed load {pod.home}/seeds/staging --sha256 {pin} --owner=rana" in pod.calls(pod.nova_calls)


@pytest.mark.integration   # the start script's processes on one database
def test_a_seed_owner_without_a_tapas_owner_stops_the_start_with_the_database_empty(pod):
    code, log = pod.start("seeds/staging", NOVA_SEED_OWNER="rana")
    assert code != 0 and "NOVA_SEED_OWNER is set and NOVA_TAPAS_OWNER is not" in log, log
    assert "starting nova" not in log and _count(pod.database) == 0
    assert not [c for c in pod.calls(pod.nova_calls) if c.startswith("seed")]


@pytest.mark.integration   # the start script's processes on one database
def test_the_start_makes_the_owner_a_member_of_their_own_when_asked(pod):
    owner = "new-owner-1a2b3c4d"
    code, log = pod.start("seeds/staging", lambda env: None, NOVA_SEED_NEW_OWNER="1", NOVA_TAPAS_OWNER=owner)
    assert code == 0 and f"made New Owner (member {owner}) the owner, by the Tapas name {owner}" in log, log
    members = _database(pod.database)["members"]
    assert members.find_one({"_id": owner})["external_id"] == owner
    assert {m["_id"] for m in members.find({"kind": "person", "status": "active"})} == {owner}
    assert [c for c in pod.calls(pod.nova_calls) if c.startswith("seed load") and c.endswith(" --new-owner")]


@pytest.mark.integration   # the start script's processes on one database
@pytest.mark.parametrize("settings,words", [
    ({"NOVA_SEED_NEW_OWNER": "1"}, "NOVA_SEED_NEW_OWNER is set and NOVA_TAPAS_OWNER is not"),
    ({"NOVA_SEED_NEW_OWNER": "1", "NOVA_SEED_OWNER": "rana", "NOVA_TAPAS_OWNER": "new-owner-1a2b3c4d"},
     "NOVA_SEED_OWNER and NOVA_SEED_NEW_OWNER are both set"),
    ({"NOVA_SEED_NEW_OWNER": "rana", "NOVA_TAPAS_OWNER": "new-owner-1a2b3c4d"}, "NOVA_SEED_NEW_OWNER is 1")])
def test_owner_settings_that_make_no_sense_stop_the_start_before_the_seed_is_read(pod, settings, words):
    code, log = pod.start("seeds/staging", **settings)
    assert code != 0 and words in log, log
    assert "starting nova" not in log and _count(pod.database) == 0
    assert not [c for c in pod.calls(pod.nova_calls) if c.startswith("seed")]


@pytest.mark.integration   # the start script's processes on one database
def test_a_seed_owner_who_is_not_there_stops_the_start_with_the_database_empty(pod):
    code, log = pod.start("seeds/staging", NOVA_SEED_OWNER="nobody-here", NOVA_TAPAS_OWNER="new-owner-1a2b3c4d")
    assert code != 0 and "has no member 'nobody-here'" in log, log
    assert "starting nova" not in log and _count(pod.database) == 0
