"""A video's own hub: a scratch database and a free port, so several videos can be recorded at once.

- The database is scratch_video_<slug> (``init --force`` drops whatever database it is given, so only a name of
  that form is ever used; a rehearsal's is scratch_rehearse_<slug>, and the pipeline's own tests use scratch_pipe_*).
  The state folder is out/<slug>/state (a rehearsal's: ~/.cache/practicehub-video/rehearse/<slug>/state).
- A shared install (``install="cmp1"``) is one demo several videos record from, one after another: the database
  scratch_video_cmp1 and the state out/installs/cmp1/state. It is set up once (``init`` skips it while it stands)
  and is dropped only when asked.
- The port is the first free one from 8340 to 8399, held for the build's life by a lock file
  (~/.cache/practicehub-video/ports/<port>.lock), so builds and rehearsals started together never pick the same one.
  8311 to 8339 are left for testing the pipeline itself (--port). 8080, 9980 and 11434 belong to other services and
  8200 and 8310 to other hubs; none of them is ever bound.
- The hub is the product as it is, run with the project's own Python (.venv), in dev mode (sign-in by member, on
  127.0.0.1 only), or as it is used (``dev=False``: people sign in with their passphrase), with the portal beside it
  when a scene is on the portal.
- The organization is built from an overlay (``init --overlay <overlay> --owner <name>``, from the directions' [org]
  table), with no demo. Its people are added afterwards (hubctl people). Agents use the model their profiles name (the local Ollama default): NOVA_DEFAULT_MODEL is
  removed from the hub's environment, so a stand-in model cannot be set by accident. A rehearsal asks for the stand-in
  (``model="standin"``): its demo's agents are made with it, so nothing reaches Ollama or the GPU.
"""
from __future__ import annotations

import fcntl
import json
import os
import re
import socket
import subprocess
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
NEVER = {8080, 8200, 8310, 9980, 11434}
PORTS = range(8340, 8400)
DEFAULT_DB = "mongodb://127.0.0.1:27118/?replicaSet=rs0&directConnection=true"
DATABASES = ("scratch_video_", "scratch_rehearse_", "scratch_pipe_")  # the only names a build may init and drop
CACHE = Path.home() / ".cache" / "practicehub-video"
_held: dict[int, int] = {}  # port: the open lock file that holds it for this process


def reserve(port: int) -> bool:
    """Hold `port` for this process (a lock file another build's reserve() respects); False if another holds it."""
    if port in NEVER:
        raise SystemExit(f"port {port} is not ours to use")
    if port in _held:
        return True
    (CACHE / "ports").mkdir(parents=True, exist_ok=True)
    fd = os.open(CACHE / "ports" / f"{port}.lock", os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        return False
    _held[port] = fd
    return True


def release(port: int):
    fd = _held.pop(port, None)
    if fd is not None:
        os.close(fd)


def free_port(taken: set[int] = frozenset()) -> int:
    """The first port from 8340 that no other build holds and nothing is bound to; held until release()."""
    for port in PORTS:
        if port in NEVER or port in taken or port in _held or not reserve(port):
            continue
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", port))
            except OSError:
                release(port)
                continue
        return port
    raise RuntimeError(f"no free port from {PORTS.start} to {PORTS.stop - 1}")


ROUNDS, PASSES = 10, 30   # the rounds `nova agents run --once` stops after, and the most times a step runs it


class ScratchHub:
    def __init__(self, slug: str, overlay: str, out: Path, log=print, port: int | None = None,
                 install: str | None = None, db: str | None = None, state: Path | None = None,
                 model: str | None = None, owner: str = "", owner_id: str = ""):
        """overlay, owner: the overlay `init` sets up and the first owner's name and the id the directions expect for them (the directions' [org]; `init` makes the id from the
        name, and a different one stops the build);
        db, state: another database (a name DATABASES allows) and state folder than a video's own;
        model: the model the demo's agents are made with (a rehearsal's "standin"), instead of their profiles'."""
        self.slug = re.sub(r"[^a-z0-9_]", "_", (install or slug).lower())
        self.overlay, self.owner, self.owner_id, self.log, self.want_port = overlay, owner, owner_id, log, port
        self.shared = bool(install)
        self.state = Path(state) if state else (out.parent / "installs" / self.slug / "state") if install \
            else out / "state"
        self.state.mkdir(parents=True, exist_ok=True)
        self.db_name = db or f"scratch_video_{self.slug}"
        if not self.db_name.startswith(DATABASES) or not re.fullmatch(r"[a-z0-9_]+", self.db_name):
            raise SystemExit(f"refusing the database {self.db_name!r}: a build inits and drops only "
                             f"{', '.join(x + '*' for x in DATABASES)}")
        if port is not None and not reserve(port):
            raise SystemExit(f"port {port} is held by another build or rehearsal")
        self.python = str(ROOT / ".venv" / "bin" / "python")
        env = {k: v for k, v in os.environ.items() if k not in ("NOVA_DEFAULT_MODEL", "PYTHONPATH")}
        env.setdefault("NOVA_DATABASE", DEFAULT_DB)
        env.update(NOVA_DATABASE_NAME=self.db_name, PYTHONUNBUFFERED="1")
        if model:
            env["NOVA_DEFAULT_MODEL"] = model
        self.env = env
        self.proc: subprocess.Popen | None = None
        self.page_proc: subprocess.Popen | None = None  # the stand-in for an outside page (serve(reach=True))
        self.page_port = 0
        self.reach = ""  # "127.0.0.1:<page_port>" once the hub is served through serve_reachable.py
        self.portal_proc: subprocess.Popen | None = None
        self.port = self.portal_port = 0
        self.dev = True
        self.lines: list[str] = []

    @property
    def portal_base(self) -> str:
        return f"http://127.0.0.1:{self.portal_port}"

    @property
    def base(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def _nova(self) -> list[str]:
        """The command that runs `nova`: through serve_reachable.py (one loopback port, the stand-in page's, let through
        the address rules) when the hub was served with reach, else plain `nova.cli`."""
        if self.reach:
            return [self.python, str(Path(__file__).with_name("serve_reachable.py")), "--reach", self.reach]
        return [self.python, "-m", "nova.cli"]

    def _cli(self, *args: str, timeout: float | None = None) -> str:
        p = subprocess.run([*self._nova(), "--state", str(self.state), *args], cwd=ROOT,
                           env=self.env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=timeout)
        if p.returncode:
            raise RuntimeError(f"nova {' '.join(args)} failed:\n{p.stdout[-3000:]}")
        return p.stdout

    def ctl(self, cmd: str, *args: str, stdin: str | None = None):
        p = subprocess.run([self.python, str(Path(__file__).with_name("hubctl.py")), "--state", str(self.state), cmd,
                            *args], cwd=ROOT, env=self.env, input=stdin, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, text=True)
        if p.returncode:
            raise RuntimeError(f"hubctl {cmd} failed:\n{p.stderr[-3000:]}")
        return json.loads(p.stdout.strip().splitlines()[-1])

    @property
    def marker(self) -> Path:
        return self.state.parent / "installed"

    def init(self, fresh: bool = False, seed: tuple[Path, str] | None = None) -> bool:
        """A fresh organization from the overlay, its first owner named (True); a shared install that stands (its
        marker, for this overlay) is used as it is (False). ``seed``: a kept setup and its sha256 (seedcache.Cache.found),
        which the organization is made from instead."""
        if self.shared and not fresh and self.marker.exists() and self.marker.read_text().strip() == self.overlay:
            self.log(f"[hub] the shared {self.overlay} organization in {self.db_name}, as the earlier recordings left it")
            return False
        if not self.owner.strip():
            raise SystemExit("the directions' [org] names no owner: init needs the first owner's name")
        self.log(f"[hub] a fresh {self.overlay} organization in {self.db_name}")
        self.marker.unlink(missing_ok=True)
        # The state folder keeps the track's anchors, taken while the last organization served. A new database under
        # the same name would not verify against them ("events were removed or the database was replaced").
        for f in self.state.iterdir():
            if f.is_file():
                f.unlink()
        # a seed carries its overlay and its people, the first owner among them
        made_from = ("--seed", str(seed[0]), "--sha256", seed[1]) if seed else ("--overlay", self.overlay, "--owner", self.owner)
        for line in self._cli("init", "--force", *made_from).strip().splitlines():
            self.log("[hub] " + line)
        got = self.ctl("owner")
        if self.owner_id and got != self.owner_id:
            raise SystemExit(f"init made the first owner {got!r} from the name {self.owner!r}; the directions' "
                             f"[org] owner id is {self.owner_id!r}: change one to match")
        if not seed and self.env.get("NOVA_COLLABORA_URL"):   # the editor is a connector (#771): a film that edits installs it
            self._cli("module", "review", "--as", got, "collabora")
            self._cli("module", "install", "--as", got, "--alone", "the film's office documents are edited", "collabora")
        self.marker.write_text(self.overlay)
        return True

    def people(self, people: list[dict], theme: str | None = None) -> list[str]:
        """The people the directions list, added by the owner (hubctl people): their groups, held-back ones approved,
        each one's theme. The list goes to hubctl on its stdin; nothing in it is secret."""
        done = self.ctl("people", stdin=json.dumps({"people": people, "theme": theme}))
        self.log(f"[hub] people added: {', '.join(done['added']) or 'none'}; theme set for {len(done['themed'])}")
        return done["added"]

    def passphrases(self, members: list[str]) -> dict[str, str]:
        """Each member's passphrase for this recording: made inside hubctl from a setup code (issued by an installer
        actor, as the server holder does, and redeemed at once) and handed back on its stdout pipe, so the words exist
        only in this process's memory: never in argv, the environment, a file, the log or the state folder. The
        Recorder types them at sign-in."""
        return self.ctl("passphrases", *members)["words"]

    def load(self, plan: dict) -> dict:
        """The documents and template the directions' [load] names (loading.plan), loaded by the two generic scripts."""
        if not plan:
            return {"loaded": []}
        got = self.ctl("load", json.dumps(plan))
        self.log(f"[hub] loaded local data: {', '.join(got['loaded'])}")
        return got

    def save_seed(self, dest: Path) -> str:
        """The organization as it is now, saved as a seed in the folder ``dest`` (`nova seed save`): the sha256 to pin it with."""
        out = self._cli("seed", "save", str(dest))
        self.log(f"[hub] the setup kept as a seed: {dest.parent}")
        return re.search(r"--sha256 ([0-9a-f]{64})", out)[1]

    def _start(self, args: list[str], ready_line: str, what: str, port_of) -> subprocess.Popen:
        for attempt in range(5):
            port = port_of()
            if port in NEVER:
                raise SystemExit(f"port {port} is not ours to use")
            proc = subprocess.Popen([*self._nova(), *args(port)], cwd=ROOT, env=self.env,
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            ready = threading.Event()

            def read(p=proc):
                for line in p.stdout:
                    self.lines.append(line.rstrip())
                    if line.startswith(ready_line):
                        ready.set()
            threading.Thread(target=read, daemon=True).start()
            t = time.time()
            while time.time() - t < 90 and proc.poll() is None and not ready.wait(0.2):
                pass
            if ready.is_set():
                return proc, port
            proc.kill()
            if port != self.want_port:
                release(port)
            self.log(f"[hub] {what} on port {port} did not come up; trying another")
        raise RuntimeError(f"the {what} did not start:\n" + "\n".join(self.lines[-30:]))

    def serve_page(self):
        """The stand-in for an outside agency's page (tools/watched_page.py) on a free port, starting as its RFI."""
        port = free_port({self.port})
        self.page_proc = subprocess.Popen([self.python, str(ROOT / "marketing" / "videos" / "tools" / "watched_page.py"),
                                           "--port", str(port)], cwd=ROOT, stdout=subprocess.PIPE, text=True)
        if not (self.page_proc.stdout.readline() or "").startswith("Watched page on http://"):
            self.page_proc.kill()
            release(port)
            raise RuntimeError("the stand-in page did not start")
        self.page_port, self.reach = port, f"127.0.0.1:{port}"
        self.log(f"[hub] the stand-in page on http://{self.reach}/")

    def page(self, stage: str):
        """Move the stand-in page to a stage (rfi, draft-rfp, draft-rfp-reflowed or final-rfp), as a person publishing a change would, and let
        the hub's next tick read it."""
        if not self.page_port:
            raise RuntimeError("no stand-in page: serve the hub with reach=True")
        subprocess.run([self.python, str(ROOT / "marketing" / "videos" / "tools" / "watched_page.py"),
                        "--port", str(self.page_port), "--switch", stage], cwd=ROOT, check=True,
                       stdout=subprocess.DEVNULL)
        self.ctl("retry", "pages")   # the clock reads watched pages every 15 minutes: the next tick of the scene reads this one
        self.log(f"[hub] the stand-in page is now the {stage}")

    def serve(self, dev: bool = True, reach: bool = False):
        """The hub, in dev mode (sign-in by member) or as it is used (sign-in with a passphrase). reach: also start the
        stand-in page and run nova (this serve, `tick`, `agents`) through serve_reachable.py so that one port can be
        read as an outside page; nothing else is let through."""
        self.dev = dev
        if reach and not self.page_proc:
            self.serve_page()
        def args(port):
            # Office documents: with NOVA_COLLABORA_URL set (a Collabora the machine already runs, e.g. scripts/test-collabora.sh on
            # 19981), Collabora reaches this hub through the docker bridge's address (NOVA_VIDEO_WOPI_HOST, 172.17.0.1)
            wopi = []
            if self.env.get("NOVA_COLLABORA_URL"):
                host = os.environ.get("NOVA_VIDEO_WOPI_HOST", "172.17.0.1")
                self.env["NOVA_WOPI_BASE"] = f"http://{host}:{port}"
                self.env.setdefault("NOVA_COLLABORA_CONVERT_URL", self.env["NOVA_COLLABORA_URL"])
                wopi = ["--route-host", host]
            return ["--state", str(self.state), "serve", *(["--dev"] if dev else []), "--port", str(port),
                    "--tick-interval", "0", *wopi]
        self.proc, self.port = self._start(
            args,
            "Nova on http://", "hub", lambda: self.want_port or free_port())
        self.log(f"[hub] serving on {self.base}" + ("" if dev else " (no dev sign-in: passphrases)"))

    def serve_portal(self, member: str, issuer: str):
        """The portal beside the hub, as it is used (no --dev): its own process with a portal token of the
        organization's portal member, in a file only this user reads."""
        token = self.state / "portal.token"
        out = self._cli("token", member, "--as", issuer, "--portal", "--label", "video-portal")
        fd = os.open(token, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(out.strip().splitlines()[-1].strip())
        self.portal_proc, self.portal_port = self._start(
            lambda port: ["portal", "serve", "--hub", self.base, "--token-file", str(token), "--port", str(port)],
            "Organization portal on http://", "portal", lambda: free_port({self.port}))
        self.log(f"[hub] the portal on {self.portal_base}, using the hub at {self.base}")

    def agents(self, agent: str | None = None, timeout: float = 1800) -> str:
        """The agents work, in-process, with the models their profiles name (real local models), until they have nothing left. One
        `nova agents run --once` stops after ROUNDS rounds of at least one item each, whether or not work is left: one that handled as
        many as that is run again (at most PASSES times). One agent alone is one visit."""
        t, out = time.time(), ""
        for _ in range(1 if agent else PASSES):
            said = self._cli("agents", "run", "--once", *(["--agent", agent] if agent else []), timeout=timeout)
            out += said if said.endswith("\n") else said + "\n"
            n = re.findall(r"agents handled (\d+) item", said)
            if not n or int(n[-1]) < ROUNDS:
                break
        else:
            if not agent:
                raise SystemExit(f"the agents still had work after {PASSES} passes of `nova agents run --once`")
        self.log(f"[hub] agents ran in {time.time() - t:.0f}s: " + " | ".join(out.strip().splitlines()[-4:]))
        return out

    def tick(self) -> dict:
        """The hub's schedules and timers, run once as cron runs them (`nova tick`; the served hub's own clock
        is off in a recording): {started, flagged, line}, the counts None if its line reads otherwise."""
        out = self._cli("tick", timeout=1800)
        line = (out.strip().splitlines() or [""])[-1]
        m = re.search(r"started (\d+) scheduled run\(s\); flagged (\d+) overdue", line)
        self.log(f"[hub] tick: {line}")
        return {"started": int(m[1]) if m else None, "flagged": int(m[2]) if m else None, "line": line}

    def assign(self, key: str, picks: list[str]) -> None:
        self.ctl("assign", key, *picks)

    def finish(self, key: str, sme: str, manager: str) -> None:
        self.ctl("finish", key, sme, manager)

    def propose(self, member: str, change: dict) -> dict:
        return self.ctl("propose", member, json.dumps(change))

    def record(self, key: str) -> dict | None:
        return self.ctl("record", key)

    def stop(self, drop: bool = True):
        for proc in (self.portal_proc, self.proc):
            if proc and proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(10)
                except subprocess.TimeoutExpired:
                    proc.kill()
        if self.page_proc and self.page_proc.poll() is None:
            self.page_proc.terminate()
            try:
                self.page_proc.wait(10)
            except subprocess.TimeoutExpired:
                self.page_proc.kill()
        self.page_proc, page_port, self.page_port, self.reach = None, self.page_port, 0, ""
        (self.state / "portal.token").unlink(missing_ok=True)
        for port in (self.port, self.portal_port, page_port):
            release(port)
        if drop:
            self.ctl("drop")
            self.marker.unlink(missing_ok=True)
            self.log(f"[hub] stopped; {self.db_name} dropped")
        else:
            self.log(f"[hub] stopped; {self.db_name} kept")
