"""``nova selfcheck``: how a person or an agent who can't open the app learns that it works.

The start script (``scripts/tapas-start.sh``) runs it once Nova answers, and its one line goes to the app's log
(``docs/plans/nova-in-tapas.md``, Phase 3D):

    nova selfcheck: passed (commit <sha>)
    nova selfcheck: failed (commit <sha>)
      <check>: <what is wrong>            one line for each check that failed

Anything worth knowing that is not a failure (a key that is not set, say) follows as ``nova selfcheck: note: ...``.

It only reads. Outside a demo hub it writes nothing: no record, no access request, and it sends no ``X-Tapas-*``
header and renders no page as anyone. On a demo hub two checks write (a stored demo pick, a work item done), and they run
only when this start made the demo (``--fresh``: the start script's own mongod and a new ``nova init``): a demo kept from
an earlier start (the laptop's, in an outside Mongo) is written nothing, and the result says so. It never writes a
secret's value or a record's content: a secret is named and said to be set or missing, and what an error says is scrubbed
of every secret in the environment and of any password in a URL.

What the server alone knows (the prefix the gateway sent, the modules it is not running) comes from its
``/api/selfcheck``: the check runs as a separate process. That endpoint exists only in Tapas mode and answers only a
request that carries the token ``nova serve`` wrote at its start (a 0600 file, ``selfcheck.token``, in the state folder).
Outside Tapas mode the checks that need it (``modules``, ``prefix`` and the demo's two) have nothing to ask and pass
without a word: the prefix and the gateway are Tapas's, and a demo is checked by the start script that makes one. The read-only checks run again every hour in ``nova serve
--agents`` (``start_hourly``), with the same lines.

The checks are a list of named functions, each registered with ``@check("name")``: a check returns a note (or None), or
raises ``CheckFailed`` saying what is wrong. To add one, write a function and register it; nothing else changes.
"""

from __future__ import annotations

import hashlib
import html.parser
import ipaddress
import json
import os
import re
import socket
import ssl
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .integrations import tapas

TIMEOUT = 10.0
SEARCH_TIMEOUT = 25.0
# the outside hosts Nova uses (Google's joins once the Drive phase is in): a TLS handshake each, no key sent
OUTSIDE_HOSTS = ("api.anthropic.com",)
# (name, required): a missing required secret fails the check, a missing optional one is a note
EXPECTED_SECRETS = (("NOVA_SECRET", True), ("ANTHROPIC_API_KEY", False))


class CheckFailed(Exception):
    """A check's way of saying what is wrong, in words that hold no secret."""


class NotInTapas(Exception):
    """A check that needs what only the server's ``/api/selfcheck`` tells, which exists only in Tapas mode."""


@dataclass
class Context:
    env: dict
    port: int = 8200
    fresh: bool = False   # this start made the demo (its own mongod, a new `nova init`): the checks that write may run
    hourly: bool = False  # a re-run inside the server: only the checks that read
    _status: dict | None = None

    def status(self) -> dict:
        """What the running server says of itself (``/api/selfcheck``), asked once for a run. It is there only in Tapas
        mode, and answers only with the token ``nova serve`` wrote at its start in the state folder."""
        if self._status is None:
            if not tapas.enabled(self.env):
                raise NotInTapas
            token = tapas.read_selfcheck_token(self.env.get("NOVA_STATE") or "state")
            if not token:
                raise CheckFailed("no self-check token in the state folder: Nova's server has not started here, or "
                                  "runs as another user")
            code, _, body = fetch(self, "/api/selfcheck", headers={tapas.SELFCHECK_HEADER: token})
            if code != 200:
                raise CheckFailed(f"the server gave no status (/api/selfcheck answered {code}"
                                  + (": it did not take this start's token" if code == 404 else "") + ")")
            try:
                self._status = json.loads(body.decode("utf-8", "replace"))
            except ValueError:
                raise CheckFailed("the server's status is not JSON") from None
        return self._status


@dataclass
class Result:
    name: str
    ok: bool
    detail: str = ""     # why it failed, or a note when it passed
    notes: list[str] = field(default_factory=list)


CHECKS: list[tuple[str, Callable[[Context], "str | None"]]] = []


def check(name: str, writes: bool = False):
    """Register a check: ``fn(ctx)`` returns None or a note, or raises ``CheckFailed``. ``writes``: it writes to the
    database (so it is left out of the hourly run, and decides for itself whether this start may let it)."""
    def register(fn):
        fn.writes = writes
        CHECKS.append((name, fn))
        return fn
    return register


# ------------------------------------------------------------------------------------------------------- reading
def commit(env=None) -> str:
    """The commit the image was built from: ``NOVA_COMMIT``, else the ``COMMIT`` file the image holds."""
    env = os.environ if env is None else env
    sha = str(env.get("NOVA_COMMIT", "")).strip()
    if not sha or sha == "unknown":
        here = Path(__file__).resolve().parent.parent
        for where in (Path(env.get("NOVA_COMMIT_FILE", "/app/COMMIT")), here / "COMMIT"):
            try:
                sha = where.read_text().strip() or sha
                break
            except OSError:
                continue
    return sha or "unknown"


_SECRETISH = re.compile(r"SECRET|KEY|TOKEN|PASSWORD|PASSPHRASE|DATABASE|ANCHORS", re.I)
_URL_PASSWORD = re.compile(r"(\w[\w+.-]*://[^/\s:@]*):[^@\s/]*@")


def scrub(text: str, env: dict) -> str:
    """``text`` without any password in a URL, and without the value of any variable that may be a secret."""
    text = _URL_PASSWORD.sub(r"\1:***@", str(text))
    for name, value in env.items():
        value = str(value)
        if _SECRETISH.search(name) and len(value) >= 6:
            text = text.replace(value, "***")
    return text


def _mongo_uri(env: dict) -> str:
    from .store import DEFAULT_URI
    return env.get("NOVA_DATABASE") or DEFAULT_URI


# ------------------------------------------------------------------------------------------------------- the checks
class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


@check("nova answers")
def nova_answers(ctx: Context):
    """Nova's server answers on its port. Any answer counts but a server error: a page is not fetched as anyone."""
    opener = urllib.request.build_opener(_NoRedirect)
    try:
        opener.open(f"http://127.0.0.1:{ctx.port}/", timeout=TIMEOUT).close()
    except urllib.error.HTTPError as exc:  # 3xx, 401, 404: it answered
        if exc.code >= 500:
            raise CheckFailed(f"the server answered {exc.code}") from None
    except (OSError, ValueError) as exc:
        raise CheckFailed(f"nothing answers on port {ctx.port} ({type(exc).__name__})") from None


@check("mongo")
def mongo_transaction(ctx: Context):
    """MongoDB is a replica set and completes a transaction (a read, so nothing is written)."""
    import pymongo
    uri = _mongo_uri(ctx.env)
    client = pymongo.MongoClient(uri, serverSelectionTimeoutMS=int(TIMEOUT * 1000))
    try:
        hello = client.admin.command("hello")
        if not hello.get("setName"):
            raise CheckFailed("the database is not a replica set, so it has no transactions")
        name = (pymongo.uri_parser.parse_uri(uri).get("database") or ctx.env.get("NOVA_DATABASE_NAME") or "nova")
        with client.start_session() as session:
            session.with_transaction(lambda s: client[name]["settings"].find_one({}, session=s))
    except CheckFailed:
        raise
    except pymongo.errors.PyMongoError as exc:
        raise CheckFailed(f"{type(exc).__name__}: {scrub(str(exc), ctx.env)[:200]}") from None
    finally:
        client.close()


@check("secrets")
def secrets_set(ctx: Context):
    """Each secret Nova expects is set. Named, never shown; a missing optional one is a note."""
    missing = [n for n, required in EXPECTED_SECRETS if required and not str(ctx.env.get(n, "")).strip()]
    if missing:
        raise CheckFailed(", ".join(missing) + (" is" if len(missing) == 1 else " are") + " not set")
    absent = [n for n, required in EXPECTED_SECRETS if not required and not str(ctx.env.get(n, "")).strip()]
    if absent:
        return ", ".join(absent) + (" is" if len(absent) == 1 else " are") + " not set"


@check("search")
def search_answers(ctx: Context):
    """SearXNG answers a query in JSON."""
    base = str(ctx.env.get("NOVA_SEARCH_URL", "")).strip()
    if not base:
        return "NOVA_SEARCH_URL is not set: no search to check"
    url = base.rstrip("/").split("?", 1)[0] + "/search?q=nova&format=json"
    try:
        with urllib.request.urlopen(url, timeout=SEARCH_TIMEOUT) as r:
            body = json.loads(r.read(4_000_000).decode("utf-8", "replace"))
    except (OSError, ValueError) as exc:
        raise CheckFailed(f"no JSON answer ({type(exc).__name__})") from None
    if not isinstance(body, dict) or not isinstance(body.get("results"), list):
        raise CheckFailed("the answer is JSON but has no results list")


@check("collabora")
def collabora_answers(ctx: Context):
    """When Collabora runs in the pod (``NOVA_COLLABORA_LOCAL``, set by the start script once coolwsd answered): it answers
    on this machine's loopback address, and its discovery offers to view .docx and .xlsx. It only reads discovery (a public
    list of what it opens, which holds its public proof key) and prints none of it. Without Collabora in the pod there is
    nothing to check, unless the start script turned it off, which is said as a note."""
    local = str(ctx.env.get("NOVA_COLLABORA_LOCAL", "")).strip()
    if not local:
        off = str(ctx.env.get("NOVA_COLLABORA_OFF", "")).strip()
        return f"Collabora is off in this pod: {off}" if off else None
    host, _, port = local.rpartition(":")
    try:
        loopback = ipaddress.ip_address(host).is_loopback
    except ValueError:
        loopback = False
    if not loopback or not port.isdigit():
        raise CheckFailed(f"NOVA_COLLABORA_LOCAL ({local}) is not a loopback address and a port")
    base = str(ctx.env.get("NOVA_COLLABORA_DISCOVERY_URL", "")).strip().rstrip("/")
    if not base.startswith(f"http://{local}"):
        raise CheckFailed(f"NOVA_COLLABORA_DISCOVERY_URL does not point at {local}")
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(base + "/hosting/discovery", timeout=TIMEOUT) as r:
            body = r.read(4_000_000)
    except (OSError, ValueError) as exc:
        raise CheckFailed(f"coolwsd does not answer on {local} ({type(exc).__name__})") from None
    from .integrations import collabora as cool
    try:
        found = cool.parse_discovery(body, str(ctx.env.get("NOVA_COLLABORA_URL", "")).strip() or base)
    except Exception:  # noqa: BLE001 - not XML, or not discovery
        raise CheckFailed(f"coolwsd's discovery on {local} is not readable") from None
    lacking = [e for e in ("docx", "xlsx") if not found.action(e, "view")]
    if lacking:
        raise CheckFailed("coolwsd's discovery does not offer to view " + " and ".join("." + e for e in lacking))
    return f"coolwsd answers on {local}, and its discovery offers to view .docx and .xlsx"


@check("outside hosts")
def outside_hosts(ctx: Context):
    """The hosts Nova calls answer a TLS handshake. Nothing is sent after it, so no key goes out."""
    bad = []
    context = ssl.create_default_context()
    for host in OUTSIDE_HOSTS:
        try:
            with socket.create_connection((host, 443), timeout=TIMEOUT) as raw:
                with context.wrap_socket(raw, server_hostname=host):
                    pass
        except (OSError, ssl.SSLError) as exc:
            bad.append(f"{host} ({type(exc).__name__})")
    if bad:
        raise CheckFailed("no TLS handshake with " + ", ".join(bad))


# ------------------------------------------------------------------------------------------- asking the server
def fetch(ctx: Context, path: str, *, headers: dict | None = None, data: bytes | None = None,
          timeout: float | None = None) -> tuple[int, dict, bytes]:
    """One request to the server on this machine, redirects not followed: ``(status, headers, body)``. An error status
    is an answer, not a failure; a server that does not answer raises ``CheckFailed``."""
    req = urllib.request.Request(f"http://127.0.0.1:{ctx.port}{path}", data=data, headers=headers or {})
    try:
        with urllib.request.build_opener(_NoRedirect).open(req, timeout=timeout or TIMEOUT) as r:
            return r.status, dict(r.headers), r.read(4_000_000)
    except urllib.error.HTTPError as exc:
        return exc.code, dict(exc.headers), exc.read(4_000_000)
    except (OSError, ValueError) as exc:
        raise CheckFailed(f"nothing answers on port {ctx.port} ({type(exc).__name__})") from None


@check("no viewer is refused")
def no_viewer_is_refused(ctx: Context):
    """As a Tapas app, a request with no ``X-Tapas-Id`` (nobody signed in) is a 401. No header of Tapas's is sent."""
    if not tapas.enabled(ctx.env):
        return None
    code, _, _ = fetch(ctx, "/")
    if code != 401:
        raise CheckFailed(f"a request with no viewer was answered {code}, not 401")
    code, _, _ = fetch(ctx, "/api/me")
    if code != 401:
        raise CheckFailed(f"an API call with no viewer was answered {code}, not 401")


@check("anchors")
def anchors_answer(ctx: Context):
    """The anchor store ``NOVA_ANCHORS`` names (else the state folder's file) answers a find. As a Tapas app a store that
    is not a Mongo address is refused where it is chosen, and said here in the same words."""
    from . import anchors
    state = Path(ctx.env.get("NOVA_STATE") or "state")
    try:
        store = anchors.choose(state, ctx.env)
        if store is not None:
            store.exists()
    except anchors.SetupError as exc:
        raise CheckFailed(str(exc)) from None
    except Exception as exc:  # noqa: BLE001 - an unreachable or refusing database, named
        raise CheckFailed(f"{type(exc).__name__}: {scrub(str(exc), ctx.env)[:200]}") from None


@check("prefix")
def prefix_seen(ctx: Context):
    """As a Tapas app: whether a request has come through the gateway yet, and whether its ``X-Forwarded-Prefix`` is the
    path of ``NOVA_PUBLIC_URL`` (a different one fails: every link Nova writes would lead somewhere else). A request
    from this machine, such as this check's, never counts as the gateway's."""
    if not tapas.enabled(ctx.env):
        return None
    status = ctx.status()
    p = status.get("prefix") or {}
    expected = p.get("expected") or ""
    if p.get("seen") and not p.get("matches"):
        got = ", ".join([p.get("prefix", "")] + list(p.get("others") or []))
        raise CheckFailed(f"the gateway sent the prefix {got}, which differs from NOVA_PUBLIC_URL "
                          f"({expected or 'no path'})")
    if p.get("seen"):
        return f"a request has come through the gateway: its prefix {p['prefix']} matches NOVA_PUBLIC_URL"
    if p.get("bare"):
        return ("a request has come through the gateway with no prefix"
                + (", as NOVA_PUBLIC_URL has no path" if not expected else f", but NOVA_PUBLIC_URL's path is {expected}"))
    return f"no request has come through the gateway yet (NOVA_PUBLIC_URL's prefix is {expected or 'none'})"


@check("modules")
def modules_match(ctx: Context):
    """The installed modules and connectors are the files their reviewers signed in: one that is not running (changed
    on disk since, or never signed in) is named with why, and so is the organization's own pack."""
    status = ctx.status()
    bad = [f"the {what} {name} is not running: {why}"
           for key, what in (("modules_not_running", "module"), ("connectors_not_running", "connector"))
           for name, why in (status.get(key) or {}).items()]
    if status.get("organization_not_running"):
        bad.insert(0, f"the organization pack is not running: {status['organization_not_running']}")
    if bad:
        raise CheckFailed("; ".join(bad)[:600])


# ------------------------------------------------------------------------------------------------------ a demo hub
# Only a demo hub (made by `nova init --demo`) has these. They write (a stored pick, a work item done), so they run
# only when this start made the demo: a demo kept from an earlier start is written nothing.
DEMO_PAGES = ("/", "/board", "/records", "/team")
_ADDRESSES = {"href", "src", "action", "formaction", "poster"}


class _Addresses(html.parser.HTMLParser):
    """The addresses a page writes (links, forms, scripts, stylesheets, pictures), read the way a browser does."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.found: list[tuple[str, str]] = []

    def handle_starttag(self, tag, attrs):
        self.found += [(tag, v) for k, v in attrs if k in _ADDRESSES and v]


def _off_prefix(page: str, prefix: str) -> list[str]:
    """The addresses on ``page`` that start with one ``/`` and not with ``prefix``."""
    parser = _Addresses()
    parser.feed(page)
    return [f"<{tag}> {v[:80]}" for tag, v in parser.found
            if v.startswith("/") and not v.startswith("//") and not (v == prefix or v.startswith(
                (prefix + "/", prefix + "?", prefix + "#")))]


def _gateway_headers(ctx: Context, viewer: str, prefix: str) -> dict:
    """What Tapas's gateway would send with a request for this viewer (the address people reach the app by, the prefix it
    took off, who is signed in): the self-check asks as the gateway does, from this machine, which never counts as it."""
    url = urllib.parse.urlsplit(tapas.public_url(ctx.env))
    host = url.netloc or f"127.0.0.1:{ctx.port}"
    return {"Host": host, "X-Forwarded-Proto": url.scheme or "http", "X-Forwarded-Prefix": prefix,
            "Origin": f"{url.scheme or 'http'}://{host}", "X-Tapas-Id": viewer}


@check("demo pages", writes=True)
def demo_pages(ctx: Context):
    """A demo hub's pages, fetched as one of the demo's people (picked through the picker), carry the prefix
    ``NOVA_PUBLIC_URL`` names on every link, form action, script and stylesheet."""
    status = ctx.status()
    if not (status.get("tapas") and status.get("demo")):
        return None
    if not status.get("picker"):
        return "NOVA_DEMO_PICKER is not set: no page is fetched as a demo person"
    if not ctx.fresh:
        return None if ctx.hourly else ("this demo was kept from an earlier start, and the check writes nothing there: "
                                        "no page is fetched as a demo person (it would store a pick)")
    prefix = tapas.expected_prefix(ctx.env)
    if not prefix:
        return "NOVA_PUBLIC_URL has no path: there is no prefix to look for"
    viewer = "nova-selfcheck-" + hashlib.sha256(ctx.env.get("NOVA_SECRET", "x").encode()).hexdigest()[:8]
    head = _gateway_headers(ctx, viewer, prefix)
    code, _, body = fetch(ctx, "/pick", headers=head)
    people = re.findall(r'name="member"\s+value="([^"]+)"', body.decode("utf-8", "replace"))
    if code != 200 or not people:
        raise CheckFailed(f"the picker answered {code} and listed {len(people)} people")
    form = urllib.parse.urlencode({"member": people[0]}).encode()
    code, _, _ = fetch(ctx, "/pick", headers={**head, "Content-Type": "application/x-www-form-urlencoded"}, data=form)
    if code not in (200, 303):
        raise CheckFailed(f"picking a demo person was answered {code}")
    try:
        problems, counted = [], 0
        for path in DEMO_PAGES:
            code, _, body = fetch(ctx, path, headers=head)
            if code != 200:
                problems.append(f"{path} answered {code}")
                continue
            off = _off_prefix(body.decode("utf-8", "replace"), prefix)
            counted += 1
            problems += [f"{path} has {x}" for x in off[:3]]
    finally:
        fetch(ctx, "/logout", headers={**head, "Content-Type": "application/x-www-form-urlencoded"},
              data=b"")  # signing out (a POST) clears the pick
    if problems:
        raise CheckFailed("; ".join(problems)[:600])
    return f"{counted} pages carry the prefix {prefix}"


@check("demo item", writes=True)
def demo_item_walked(ctx: Context):
    """One demo item is walked by its agent, on the model its profile names (the stand-in, in tests): the agent takes
    it, is asked, and answers in a way the hub accepts."""
    status = ctx.status()
    if not status.get("demo"):
        return None
    if not ctx.fresh:
        return None if ctx.hourly else ("this demo was kept from an earlier start, and the check writes nothing there: "
                                        "no item is walked")
    import argparse
    from . import cli
    from .agents.runner import AgentRunner, LocalClient, Refused
    hub = cli.build_hub(argparse.Namespace(state=ctx.env.get("NOVA_STATE") or None))
    chosen = None
    for agent in hub.members("agent"):
        if agent["status"] != "active" or hub.is_web_agent(agent):
            continue
        try:
            items = [i for i in LocalClient(hub, agent["id"]).inbox() if i.get("kind") != "notice"]
        except Refused:
            continue
        if items:
            chosen = (agent, items[0])
            break
    if chosen is None:
        done = hub.db.events.find_one({"action": "item.completed", "actor_kind": "agent"})
        if done:
            return "the agents had already worked the demo's items: none was left to walk"
        raise CheckFailed("the demo has no work for an agent to walk")
    agent, item = chosen
    gateway, used, said = hub.models, [], []
    ask = gateway.answer

    def answer(*a, **k):
        out = ask(*a, **k)
        used.append(str(out.get("model") or ""))
        return out

    gateway.answer = answer
    try:
        got = AgentRunner(LocalClient(hub, agent["id"]), gateway, said.append).handle(
            LocalClient(hub, agent["id"]).me(), item)
    finally:
        gateway.answer = ask
    spec = gateway.spec_of(agent)
    if got != "done":
        raise CheckFailed(f"{agent['id']} did not finish its item on {spec}: {(said[-1] if said else got)[:200]}")
    if used != [spec] * len(used) or not used:
        raise CheckFailed(f"{agent['id']}'s profile names {spec}, and the item was answered by {', '.join(used) or 'none'}")
    return f"the {agent['id']} agent walked one demo item on {spec}"


# ----------------------------------------------------------------------------------------------------- running them
def module_checks(ctx: Context, modules=None) -> list[tuple[str, Callable]]:
    """The checks the installed modules add (``SELFCHECKS`` in a module's pack.py, ``nova/hooks.py``). ``modules``: the parts
    to ask; none given, the modules the running server names (``/api/selfcheck``, in Tapas mode), read from the files."""
    if modules is None:
        modules = []
        try:
            status = ctx.status()
            # only what the server runs: a module whose files changed since they were reviewed is not run here either
            ids = [m for m in status.get("modules") or [] if m not in (status.get("modules_not_running") or {})]
        except (NotInTapas, CheckFailed):
            ids = []
        from . import pack as packmod
        for mid in ids:
            try:
                modules.append(packmod.load_module(mid))
            except Exception:  # noqa: BLE001 - a module that does not load is the "modules" check's to say
                continue
    return [(name, fn) for m in modules for name, fn in (getattr(m, "selfchecks", None) or {}).items()]


def run_checks(env=None, port: int = 8200, *, fresh: bool = False, hourly: bool = False, modules=None) -> list[Result]:
    """Every check, in order, then the installed modules' own; one that raises anything but ``CheckFailed`` fails too, named and
    scrubbed. ``fresh``: this start made the demo, so the checks that write may. ``hourly``: a re-run in the server, which
    leaves them out. ``modules``: the parts whose ``SELFCHECKS`` also run (default: those the server says are installed)."""
    env = dict(os.environ if env is None else env)
    ctx = Context(env, port, fresh=fresh, hourly=hourly)
    results = []
    for name, fn in [*CHECKS, *module_checks(ctx, modules)]:
        if hourly and getattr(fn, "writes", False):
            continue
        try:
            note = fn(ctx)
            results.append(Result(name, True, note or ""))
        except CheckFailed as exc:
            results.append(Result(name, False, scrub(str(exc), env)))
        except NotInTapas:
            results.append(Result(name, True))  # nothing to say: not in Tapas mode, the server has no status to give
        except Exception as exc:  # a check that breaks is a failed check, never a crash
            results.append(Result(name, False, f"{type(exc).__name__}: {scrub(str(exc), env)[:200]}"))
    return results


def render(results: list[Result], sha: str) -> list[str]:
    failed = [r for r in results if not r.ok]
    lines = [f"nova selfcheck: {'failed' if failed else 'passed'} (commit {sha})"]
    lines += [f"  {r.name}: {r.detail}" for r in failed]
    lines += [f"nova selfcheck: note: {r.name}: {r.detail}" for r in results if r.ok and r.detail]
    return lines


def main(port: int = 8200, env=None, out=None, *, fresh: bool = False, hourly: bool = False, modules=None) -> int:
    """Run every check and write the result; the exit status is 0 when they all pass."""
    out = out or sys.stdout
    env = dict(os.environ if env is None else env)
    results = run_checks(env, port, fresh=fresh, hourly=hourly, modules=modules)
    for line in render(results, commit(env)):
        print(line, file=out)
    out.flush()
    return 0 if all(r.ok for r in results) else 1


def start_hourly(port: int, interval: float = 3600.0, env=None, out=None) -> threading.Thread | None:
    """In ``nova serve --agents``: the read-only checks again every ``interval`` seconds (an hour), the same lines to the
    log. It asks the server it lives in by its port, as the check at the start does. ``interval`` 0 or less: none.
    The thread carries a ``stop`` event: set it (and join) and the clock ends at once."""
    if interval <= 0 or not port:
        return None

    stop = threading.Event()

    def loop():
        while not stop.wait(interval):
            try:
                main(port=port, env=env, out=out, hourly=True)
            except Exception as exc:  # noqa: BLE001 - the clock goes on; a check that cannot run says so
                print(f"nova selfcheck: could not run: {type(exc).__name__}", file=out or sys.stdout, flush=True)

    t = threading.Thread(target=loop, name="selfcheck", daemon=True)
    t.stop = stop  # type: ignore[attr-defined]
    t.start()
    return t
