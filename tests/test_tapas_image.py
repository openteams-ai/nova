"""The image run the way Tapas runs it (docs/plans/nova-in-tapas.md, Phase 3D): as an arbitrary uid with a read-only
root and only /tmp and /scratch writable. mongod, SearXNG and Nova come up on 127.0.0.1 inside it, SearXNG answers JSON,
an empty organization is set up (the overlay's definitions, no people), the self-check's line reaches the log, and a stop shuts them down in order. With Collabora in the
image (the default; ``--build-arg NOVA_COLLABORA=0`` leaves it out) coolwsd is checked too: it listens only on loopback,
the ``cool`` user is in ``/etc/passwd``, its first-run welcome is off, and each start makes a proof key of its own.

Skipped unless docker is here and the image is built (``docker build -t nova:local .``; ``NOVA_TEST_IMAGE`` names
another). It never pulls or pushes an image."""

import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import time
from pathlib import Path

import pytest

IMAGE = os.environ.get("NOVA_TEST_IMAGE", "nova:local")
PUBLIC = "https://apps.example.org/u/owner/nova"
ROOT = Path(__file__).resolve().parent.parent
OVERLAY = "/overlay/station"   # the invented field station, mounted: the image needs no organization of its own
MOUNT = f"{ROOT}/tests/packs/station:{OVERLAY}:ro"


def _docker(*args, timeout=120, check=True):
    return subprocess.run(["docker", *args], capture_output=True, text=True, timeout=timeout, check=check)


def _have_image() -> bool:
    if not shutil.which("docker"):
        return False
    try:
        return _docker("image", "inspect", IMAGE, check=False, timeout=20).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


pytestmark = pytest.mark.skipif(not _have_image(), reason=f"docker and the image {IMAGE} are needed")


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _listening(name: str) -> dict:
    """{port: address} of the sockets the container listens on, from /proc/net/tcp."""
    out = _docker("exec", name, "python", "-c",
                  "print(open('/proc/net/tcp').read())").stdout
    found = {}
    for line in out.splitlines()[1:]:
        f = line.split()
        if len(f) > 3 and f[3] == "0A":
            addr, port = f[1].split(":")
            found[int(port, 16)] = ".".join(str(int(addr[i:i + 2], 16)) for i in (6, 4, 2, 0))
    return found


def _has_cool(name: str) -> bool:
    """Whether the image holds Collabora (it is built with NOVA_COLLABORA=1)."""
    return _docker("exec", name, "sh", "-c", "command -v coolwsd", check=False).returncode == 0


def _cool_page(name: str) -> str:
    """The page Collabora frames a document with, asked on loopback as the pod's own check does (a POST, like the form
    the office page sends): its text. No document is opened and no token is real."""
    script = (
        "import http.client, re, sys\n"
        "root = sys.argv[1]\n"
        "def ask(method, path, **kw):\n"
        "    c = http.client.HTTPConnection('127.0.0.1', 9982, timeout=20)\n"
        "    c.request(method, path, **kw)\n"
        "    return c.getresponse().read().decode()\n"
        "path = re.search(r'urlsrc=\"https?://[^/\"]+([^\"?]*cool.html)', ask('GET', root + '/hosting/discovery')).group(1)\n"
        "print(ask('POST', path + '?WOPISrc=http%3A%2F%2F127.0.0.1%3A8200%2Fwopi%2Ffiles%2F1', body='access_token=x',\n"
        "          headers={'Content-Type': 'application/x-www-form-urlencoded'}))\n")
    return _docker("exec", name, "python", "-c", script, "/u/owner/nova/cool", timeout=60).stdout


@pytest.fixture(scope="module")
def container(tmp_path_factory):
    name = f"nova-image-test-{secrets.token_hex(4)}"
    port = _free_port()
    secret = secrets.token_hex(16)
    api_key = "sk-ant-dummy-" + secrets.token_hex(8)  # a secret mongod and SearXNG must not inherit
    # Tapas mounts a shared app's home read-only (and ~/.cache with it): HOME here is a folder nothing may write in
    home = tmp_path_factory.mktemp("readonly-home")
    home.chmod(0o755)
    # Tapas mode, as the app runs: the anchors are not given, so the start script makes the anchors database and its user
    args = ["run", "-d", "--name", name, "--user", "150000:100", "--read-only", "--tmpfs", "/tmp",
            "--tmpfs", "/scratch", "-v", f"{home}:/home/tapas:ro", "-e", "HOME=/home/tapas",
            "-p", f"127.0.0.1:{port}:8200", "-e", f"NOVA_SECRET={secret}", "-e", f"ANTHROPIC_API_KEY={api_key}",
            "-v", MOUNT, "-e", f"NOVA_OVERLAY={OVERLAY}",
            "-e", "NOVA_AUTH=tapas", "-e", f"NOVA_PUBLIC_URL={PUBLIC}", "-e", "NOVA_SHARED_ORIGIN_OK=1",  # PUBLIC has a path
            "-e", "NOVA_DEFAULT_MODEL=standin"]  # no model server in the sandbox: an agent would answer from the stand-in
    _docker(*args, IMAGE)
    try:
        deadline = time.time() + 240
        log = ""
        while time.time() < deadline:
            log = _docker("logs", name, check=False).stdout
            if re.search(r"^nova selfcheck: (passed|failed)", log, re.M):
                break
            if _docker("inspect", "-f", "{{.State.Running}}", name, check=False).stdout.strip() != "true":
                break
            time.sleep(2)
        yield {"name": name, "port": port, "secret": secret, "api_key": api_key, "home": home}
    finally:
        _docker("rm", "-f", "-v", name, check=False)


def test_everything_comes_up_on_loopback(container):
    listening = _listening(container["name"])
    assert listening[27017] == "127.0.0.1"
    assert listening[8888] == "127.0.0.1"
    assert listening[8200] == "0.0.0.0"
    if _has_cool(container["name"]):
        assert listening[9982] == "127.0.0.1"  # coolwsd: loopback only, never the pod's address
        # and nothing else it starts (its forks, a second port) listens on the pod's address: only Nova's port does
        assert {p: a for p, a in listening.items() if a != "127.0.0.1"} == {8200: "0.0.0.0"}, listening
    with socket.create_connection(("127.0.0.1", container["port"]), timeout=5):
        pass


def test_it_runs_as_the_given_uid_and_writes_only_to_tmp_and_scratch(container):
    name = container["name"]
    assert _docker("exec", name, "id", "-u").stdout.strip() == "150000"
    assert _docker("exec", name, "sh", "-c", "touch /app/x 2>&1; echo $?").stdout.strip().endswith("1")
    assert _docker("exec", name, "sh", "-c", "touch /tmp/x /scratch/x && echo ok").stdout.strip() == "ok"


def test_collabora_is_in_the_pod_as_the_cool_user_with_its_welcome_off(container):
    name = container["name"]
    if not _has_cool(name):
        pytest.skip("this image was built without Collabora (NOVA_COLLABORA=0)")
    passwd = _docker("exec", name, "cat", "/etc/passwd").stdout
    assert re.search(r"^cool:x:150000:100:", passwd, re.M), passwd
    assert _docker("exec", name, "sh", "-c", "readlink /etc/passwd").stdout.strip() == "/tmp/nova-passwd"
    log = _docker("logs", name, check=False)
    assert "nova start: coolwsd answers" in log.stdout + log.stderr
    page = _cool_page(name)
    # (home_mode is what turns the first-run dialog off in CODE 26.04.5.2: welcome.enable changes nothing, and
    # data-enable-welcome-message stays true, which only keeps the Help menu's entry)
    assert re.search(r'data-auto-show-welcome\s*=\s*"false"', page), "the first-run welcome dialog would show"


def test_an_image_without_collabora_holds_nothing_of_it(container):
    name = container["name"]
    if _has_cool(name):
        pytest.skip("this image holds Collabora")
    assert _docker("exec", name, "sh", "-c", "test -L /etc/passwd; echo $?").stdout.strip() == "1"
    assert _docker("exec", name, "sh", "-c", "ls /etc/coolwsd /opt/cool 2>&1 | head -1").stdout.strip().startswith("ls:")


def test_searxng_answers_json(container):
    out = _docker("exec", container["name"], "python", "-c",
                  "import urllib.request,json;"
                  "print(type(json.load(urllib.request.urlopen('http://127.0.0.1:8888/search?q=nova&format=json',"
                  "timeout=30))['results']).__name__)").stdout.strip()
    assert out == "list"


def test_an_empty_organization_is_set_up_and_the_self_check_line_is_in_the_log(container):
    logs = _docker("logs", container["name"], check=False)
    log = logs.stdout + logs.stderr
    # the starting state: the overlay's definitions, no people (they come from Tapas) and no records or demo work
    assert re.search(r" is set up in the database \S+ .*overlay: 0 members, \d+ workflows\.$", log, re.M), log[-2000:]
    assert "demo records and work" not in log and f"nova init --if-new --overlay {OVERLAY}\n" in log
    line = re.search(r"^nova selfcheck: (passed|failed) \(commit (\S+)\)$", log, re.M)
    assert line, log[-2000:]
    # a failed outside host is the sandbox's network, not the image: only the checks of the image itself are asserted
    after = log[line.end():].split("nova stop")[0]
    failed = re.findall(r"^  (\S[^:]*):", after, re.M) if line.group(1) == "failed" else []
    assert not [f for f in failed if f != "outside hosts"], log[-2000:]
    if _has_cool(container["name"]):
        assert re.search(r"^nova selfcheck: note: collabora: coolwsd answers on 127.0.0.1:9982, and its discovery offers to "
                         r"view .docx and .xlsx$", log, re.M), log[-2000:]
    assert container["secret"] not in log
    assert not re.search(r"mongodb://[^\s'\"]*:[^\s'\"@]+@", log)
    # nothing wrote to the organization: no check walks a demo's pages or items
    assert not re.search(r"^nova selfcheck: note: demo (pages|item)", log, re.M), log[-2000:]


def test_the_anchors_are_in_mongo_and_nothing_was_written_under_home(container):
    log = _docker("logs", container["name"], check=False)
    text = log.stdout + log.stderr
    assert "NOVA_ANCHORS must be" not in text and "SetupError" not in text
    assert not list(container["home"].iterdir())  # the read-only home: not a file, not even ~/.cache
    assert "Read-only file system" not in text and "Permission denied" not in text


_ENVIRON = """
import os, sys
for pid in filter(str.isdigit, os.listdir('/proc')):
    try:
        cmd = open(f'/proc/{pid}/cmdline', 'rb').read().replace(b'\\0', b' ').decode()
        env = open(f'/proc/{pid}/environ', 'rb').read().split(b'\\0')
    except OSError:
        continue
    if 'python -c' in cmd:
        continue
    for needle in sys.argv[1:]:
        if needle in cmd:
            print(needle + '|' + ','.join(sorted(e.split(b'=')[0].decode() for e in env if e)))
"""


def _environ_names(name: str, *needles: str) -> dict[str, list[set]]:
    """{needle: [the variable NAMES of each process whose command line holds it]}, read from /proc (never a value)."""
    out = _docker("exec", name, "python", "-c", _ENVIRON, *needles).stdout
    found: dict[str, list[set]] = {}
    for line in out.splitlines():
        needle, names = line.split("|", 1)
        found.setdefault(needle, []).append(set(names.split(",")))
    return found


def test_mongod_and_searxng_do_not_inherit_secrets(container):
    name = container["name"]
    found = _environ_names(name, "mongod --replSet", "searx.webapp", "nova serve")
    assert found.get("mongod --replSet") and found.get("searx.webapp") and found.get("nova serve"), found
    for needle in ("mongod --replSet", "searx.webapp"):
        for names in found[needle]:
            assert not {"NOVA_SECRET", "ANTHROPIC_API_KEY", "NOVA_DATABASE", "NOVA_ANCHORS", "NOVA_BACKUP_DATABASE"} & names, \
                (needle, sorted(names))
            assert "PATH" in names and "HOME" in names
    assert any("SEARXNG_SECRET" in names for names in found["searx.webapp"])
    # Nova itself holds what it needs, and not the backup user's address (a 0600 file in the run folder, for a backup job)
    for names in found["nova serve"]:
        assert {"NOVA_SECRET", "NOVA_DATABASE", "NOVA_ANCHORS"} <= names
        assert "NOVA_BACKUP_DATABASE" not in names
    mode = _docker("exec", name, "stat", "-c", "%a", "/tmp/nova-run/backup-database").stdout.strip()
    assert mode == "600"


def test_a_stop_shuts_nova_then_searxng_then_mongod_down(container):
    _docker("stop", "-t", "60", container["name"], timeout=90)
    log = _docker("logs", container["name"], check=False).stdout
    expected = ["nova", "coolwsd", "searxng", "mongod"] if "nova start: coolwsd answers" in log else ["nova", "searxng", "mongod"]
    order = [m for m in re.findall(r"^nova start: (nova|coolwsd|searxng|mongod) stopped$", log, re.M)]
    assert order == expected, log[-1500:]
    assert json.loads(_docker("inspect", "-f", "{{json .State.ExitCode}}", container["name"]).stdout) == 0


@pytest.fixture
def restarted():
    """A container started, stopped and started again with /tmp and /scratch kept (volumes, as Tapas's emptyDirs are)."""
    tag = secrets.token_hex(4)
    name, tmp, scratch = f"nova-image-restart-{tag}", f"nova-image-tmp-{tag}", f"nova-image-scratch-{tag}"
    port = _free_port()
    for volume in (tmp, scratch):
        _docker("volume", "create", volume)
        _docker("run", "--rm", "--user", "0", "--entrypoint", "chmod", "-v", f"{volume}:/v", IMAGE, "1777", "/v")
    _docker("run", "-d", "--name", name, "--user", "150000:100", "--read-only", "-v", f"{tmp}:/tmp", "-v", f"{scratch}:/scratch",
            "-p", f"127.0.0.1:{port}:8200", "-e", f"NOVA_SECRET={secrets.token_hex(16)}",
            "-v", MOUNT, "-e", f"NOVA_OVERLAY={OVERLAY}", "-e", "NOVA_AUTH=tapas", "-e", f"NOVA_PUBLIC_URL={PUBLIC}",
            "-e", "NOVA_SHARED_ORIGIN_OK=1", "-e", "NOVA_DEFAULT_MODEL=standin", IMAGE)
    try:
        yield name
    finally:
        _docker("rm", "-f", "-v", name, check=False)
        _docker("volume", "rm", "-f", tmp, scratch, check=False)


def _wait_for_selfchecks(name: str, count: int, seconds: float = 240) -> str:
    deadline = time.time() + seconds
    log = ""
    while time.time() < deadline:
        logs = _docker("logs", name, check=False)
        log = logs.stdout + logs.stderr
        if len(re.findall(r"^nova selfcheck: (?:passed|failed)", log, re.M)) >= count:
            break
        time.sleep(2)
    return log


def _proof_key_hash(name: str) -> str:
    """A hash of the proof key (never the key): two starts that made two keys differ."""
    return _docker("exec", name, "python", "-c",
                   "import hashlib; print(hashlib.sha256(open('/tmp/nova-cool/proof_key','rb').read()).hexdigest())"
                   ).stdout.strip()


def test_a_restart_in_the_same_pod_starts_clean(restarted):
    """Tapas keeps /tmp and /scratch across a container restart: the 0400 keyfile and the old data folder are there."""
    first = _wait_for_selfchecks(restarted, 1)
    assert re.search(r"^nova selfcheck: passed", first, re.M), first[-2000:]
    cool = _has_cool(restarted)
    key = _proof_key_hash(restarted) if cool else ""
    _docker("stop", "-t", "60", restarted, timeout=90)
    _docker("start", restarted)
    log = _wait_for_selfchecks(restarted, 2)
    assert len(re.findall(r"^nova selfcheck: passed \(commit", log, re.M)) == 2, log[-3000:]
    # (a note of the self-check may say Unauthorized of a getParameter the app's user may not run: not the start's concern)
    assert not re.search(r"^nova start: (no keyfile|the replica set could not be set up|nova init failed)", log, re.M), log[-3000:]
    assert "Permission denied" not in log
    assert len(re.findall(r" is set up in the database ", log)) == 2  # the second start set the organization up again, in a clean mongod
    if cool:  # a proof key at each start, never the image's one nor the last start's
        assert len(re.findall(r"^nova start: coolwsd answers$", log, re.M)) == 2, log[-3000:]
        again = _proof_key_hash(restarted)
        assert re.fullmatch(r"[0-9a-f]{64}", key) and re.fullmatch(r"[0-9a-f]{64}", again) and again != key
        assert _docker("exec", restarted, "sh", "-c", "ls /etc/coolwsd/proof_key.pub 2>&1 | head -1").stdout.startswith("ls:")
