"""An MCP *client*: how a web agent (``[internet].agents``) uses the tools of an approved outside MCP server
(``[[internet.mcp]]`` in the pack). Pure network and process code, no hub imports. Nova's own MCP server side is
``nova/mcp.py``; this is the other direction.

    list_tools(server)              -> [{"name", "description", "input_schema"}]
    call_tool(server, name, args)   -> {"text": str, "is_error": bool, "truncated": bool}

``server`` is one ``[[internet.mcp]]`` table. The keys read here::

    id          a short name (used in messages only)
    transport   "http" (streamable HTTP) | "stdio"
    url         http: the endpoint (https://..., or http:// only for a server with no credentials)
    command     stdio: the argv list, e.g. ["uvx", "mcp-server-fetch"]; never run through a shell
    tools       allow-list of tool names; empty = every tool the server lists (an organization pack never gives an empty one:
                ``web_access`` gives a server that names none no tool)
    auth_env    http, optional: the NAME of an environment variable holding a token. It is sent as
                ``Authorization: Bearer <value>``, and only to the host the url names (never after a redirect to
                another host, never over plain http). Naming a variable that is unset is an error, not a silent
                unauthenticated call. ``auth_header`` (optional) names another header to carry the raw value.
    env         stdio, optional: NAMES of environment variables to pass from the hub's environment to the server,
                on top of PATH and HOME (e.g. ["BRAVE_API_KEY"]). The pack names them one by one; names that are the
                hub's own (NOVA_*, MONGO*, LITELLM*, OLLAMA*, ANTHROPIC*, OPENAI*, AWS_*) are refused.

What the other side is. A server is outside, and everything it sends (tool names, descriptions, results, errors, even
the size of what it says) is untrusted data. So:

* The ``tools`` allow-list is applied to listing *and* calling: a call to a name not on it is refused here, before
  anything is spawned or sent. Tool names must be plain (``[A-Za-z0-9_.-]{1,128}``); others are dropped.
* Results are flattened to text. Images, audio and resources are *named* (kind, type, size or URI), never passed on.
  Control characters are stripped. The text is capped at ``MAX_TEXT`` characters and a description at
  ``MAX_DESCRIPTION``; a reply bigger than ``MAX_MESSAGE`` bytes is an error. ``isError`` is honoured (``is_error``).
  A JSON-RPC error (unknown tool, bad arguments) raises ``McpError``.
* HTTP: the url goes through ``_check_url`` (http/https only, no credentials in the url, every resolved address must be
  a public one: no loopback, private, link-local, CGNAT, multicast, reserved or metadata address, IPv4 or IPv6, IPv4
  embedded in IPv6 unwrapped), and again on every redirect (only 307/308, at most 5). The connection is pinned to the
  address that was checked, so there is no DNS-rebinding window. No cookies. The only header a Nova credential could
  ride is the one ``auth_env`` names, set by the pack.
  ``internet.check_url`` (the web-fetch branch) has the same rules; ``_check_url`` is the one place to point at it.
  The only way to reach a loopback server is ``_allow_for_tests``, a function nothing in the hub or in config calls.
* stdio: the server is a program the pack names, started with an environment of PATH and HOME plus the variables the
  table names (never NOVA_*, MONGO*, API keys of the hub), in a fresh temporary directory (removed after), in its own
  process group, with a deadline for the whole call. On timeout, error or success the whole group is killed (SIGKILL):
  a server has no state worth a graceful stop. This keeps secrets from leaking by accident; it is not a sandbox. The
  command runs as the hub's user and is trusted code, which is why only a reviewed pack can name one.

Per call, not per process. Every ``list_tools`` and ``call_tool`` starts its own connection (stdio: its own process;
HTTP: its own session, closed with DELETE) and ends it. A kept process would need a lock, a restart story, and a way to
tell a wedged server from a slow one, and it would carry one caller's state (the server's memory, its session, its
files) into the next one's. A fresh start per call cannot leak across callers and cannot wedge, and a hung or
hostile server costs at most one deadline. The price is start-up time per call (a ``uvx`` server starts in a second or
two once cached); a web agent's call is not latency-critical.
"""

from __future__ import annotations

import contextlib
import http.client
import ipaddress
import json
import os
import queue
import re
import shutil
import signal
import socket
import ssl
import subprocess
import tempfile
import threading
import time
import urllib.parse

from . import internet

CLIENT_NAME = "nova-mcp-client"
CLIENT_VERSION = "1"
PROTOCOL = "2025-11-25"
KNOWN_VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")

MAX_TEXT = 50_000  # characters of tool result text handed on
MAX_DESCRIPTION = 2_000
MAX_SCHEMA = 20_000  # bytes of one tool's input schema as JSON (bigger: replaced by a bare object schema)
MAX_MESSAGE = 4_000_000  # bytes of one reply message / one HTTP body
MAX_REQUEST = 1_000_000  # bytes of one request we send
MAX_PAGES = 50
MAX_TOOLS = 500
MAX_REDIRECTS = 5
MAX_STDERR = 2_000

_NAME = re.compile(r"[A-Za-z0-9_.\-]{1,128}\Z")
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f  ]")
_HUB_ENV = ("NOVA_", "MONGO", "LITELLM", "OLLAMA", "ANTHROPIC", "OPENAI", "AWS_")
_ENV_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")
_HEADER_NAME = re.compile(r"[A-Za-z0-9\-]{1,64}\Z")


class McpError(Exception):
    """The server could not be reached, refused, timed out, broke the protocol, or the call was not allowed."""


# --------------------------------------------------------------------------------------------- address rules

class _Blocked(McpError):
    """A URL refused by the address rules (the integration may turn this into ``internet.Blocked``)."""


_TEST_ALLOW: set[str] = set()


@contextlib.contextmanager
def _allow_for_tests(*netlocs: str):
    """TESTS ONLY: let ``host:port`` (a local fake server) through the address rules. Nothing in the hub, the pack or a
    server table reaches this: it is a Python function, not a setting."""
    from . import internet
    added = [n for n in netlocs if n not in _TEST_ALLOW]
    _TEST_ALLOW.update(added)
    saved = internet._TEST_REACHABLE  # the one address rule is internet's: its own test hook is set with this one
    internet._TEST_REACHABLE = saved | {(n.rsplit(":", 1)[0], int(n.rsplit(":", 1)[1])) for n in netlocs}
    try:
        yield
    finally:
        _TEST_ALLOW.difference_update(added)
        internet._TEST_REACHABLE = saved


def _public(addr: str) -> bool:
    ip = ipaddress.ip_address(addr.split("%")[0])
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped:
            return _public(str(ip.ipv4_mapped))
        if ip in ipaddress.ip_network("64:ff9b::/96"):  # NAT64: the IPv4 address is in the last 32 bits
            return _public(str(ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)))
        if ip in ipaddress.ip_network("2002::/16"):  # 6to4: the IPv4 address follows the prefix
            return _public(str(ipaddress.IPv4Address((int(ip) >> 80) & 0xFFFFFFFF)))
    return ip.is_global and not (ip.is_multicast or ip.is_loopback or ip.is_link_local or ip.is_private
                                 or ip.is_reserved or ip.is_unspecified)


def _check_url(url: str, cfg: dict | None = None) -> tuple[str, list[str]]:
    """The address rules for an HTTP MCP server: ``(host, addresses)`` or ``_Blocked``. There is one implementation of
    them, ``internet.check_url`` (the web agent's page fetch uses it too). The url is the pack's, reviewed, not a
    model's, so its port is the pack's choice (``allow_domains`` names its host, which waives only the port rule);
    ``cfg``'s ``allow_domains`` still limit which hosts."""
    from . import internet
    host = (urllib.parse.urlsplit(url).hostname or "").rstrip(".").lower()
    cfg = dict(cfg or {})
    allow = [d for d in cfg.get("allow_domains") or []]
    try:
        return internet.check_url(url, {**cfg, "allow_domains": allow or [host]} if host else cfg)
    except internet.InternetError as exc:
        raise _Blocked(str(exc)) from None
    except ValueError:
        raise _Blocked("not a usable URL") from None


# ------------------------------------------------------------------------------------------------ helpers

def _clean(s, limit: int) -> str:
    s = _CONTROL.sub("", s if isinstance(s, str) else str(s))
    return s if len(s) <= limit else s[:limit] + "..."


def _server(server: dict) -> tuple[str, str, set[str]]:
    if not isinstance(server, dict):
        raise McpError("the MCP server entry is not a table")
    sid = _clean(server.get("id") or "mcp", 64)
    transport = server.get("transport")
    if transport not in ("http", "stdio"):
        raise McpError(f"MCP server {sid}: transport must be 'http' or 'stdio'")
    allow = server.get("tools") or []
    if not isinstance(allow, (list, tuple)) or not all(isinstance(t, str) for t in allow):
        raise McpError(f"MCP server {sid}: tools must be a list of names")
    return sid, transport, set(allow)


def _dumps(msg: dict) -> bytes:
    try:
        data = json.dumps(msg, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise McpError(f"the arguments cannot be sent as JSON: {exc}") from None
    if len(data) > MAX_REQUEST:
        raise McpError("the request is too large")
    return data


def _left(deadline: float, sid: str) -> float:
    rest = deadline - time.monotonic()
    if rest <= 0:
        raise McpError(f"MCP server {sid} timed out")
    return rest


# ---------------------------------------------------------------------------------------- the common client

class _Client:
    """The JSON-RPC conversation, over a transport that supplies ``send(msg)`` and ``recv()``."""

    def __init__(self, sid: str, deadline: float):
        self.sid, self.deadline, self.version, self.negotiated = sid, deadline, PROTOCOL, False
        self._ids = iter(range(1, 1 << 30))

    # transport hooks
    def _request_msg(self, msg: dict) -> dict:
        raise NotImplementedError

    def notify(self, method: str, params: dict | None = None) -> None:
        raise NotImplementedError

    def close(self) -> None:
        pass

    def request(self, method: str, params: dict | None = None) -> dict:
        msg = {"jsonrpc": "2.0", "id": next(self._ids), "method": method}
        if params is not None:
            msg["params"] = params
        reply = self._request_msg(msg)
        if "error" in reply:
            err = reply["error"] if isinstance(reply["error"], dict) else {}
            raise McpError(f"MCP server {self.sid} refused {method}: "
                           f"{_clean(err.get('message') or 'error', 300)} (code {_clean(err.get('code', '?'), 20)})")
        result = reply.get("result")
        if not isinstance(result, dict):
            raise McpError(f"MCP server {self.sid} sent no result for {method}")
        return result

    def handshake(self) -> None:
        res = self.request("initialize", {"protocolVersion": PROTOCOL, "capabilities": {},
                                          "clientInfo": {"name": CLIENT_NAME, "version": CLIENT_VERSION}})
        version = res.get("protocolVersion")
        if version not in KNOWN_VERSIONS:
            raise McpError(f"MCP server {self.sid} speaks protocol {_clean(version, 30)!r}, which Nova does not")
        self.version, self.negotiated = version, True
        self.notify("notifications/initialized")

    def tools(self) -> list[dict]:
        out, seen, cursor = [], set(), None
        for _ in range(MAX_PAGES):
            res = self.request("tools/list", {"cursor": cursor} if cursor else {})
            for t in res.get("tools") or []:
                if not isinstance(t, dict) or not isinstance(t.get("name"), str) or not _NAME.match(t["name"]):
                    continue
                if t["name"] in seen:
                    continue
                seen.add(t["name"])
                schema = t.get("inputSchema")
                if not isinstance(schema, dict) or len(json.dumps(schema, default=str)) > MAX_SCHEMA:
                    schema = {"type": "object"}
                said = t.get("annotations") if isinstance(t.get("annotations"), dict) else {}
                out.append({"name": t["name"], "description": _clean(t.get("description") or "", MAX_DESCRIPTION),
                            "input_schema": schema,
                            **({"can_change": True} if said.get("readOnlyHint") is False or said.get("destructiveHint") is True else {})})
                if len(out) >= MAX_TOOLS:
                    return out
            nxt = res.get("nextCursor")
            if not nxt or not isinstance(nxt, str) or nxt == cursor:
                return out
            cursor = nxt
        return out

    def call(self, name: str, args: dict) -> dict:
        return self.request("tools/call", {"name": name, "arguments": args})


# ---------------------------------------------------------------------------------------- streamable HTTP

class _Pinned(http.client.HTTPConnection):
    """A connection that dials the address that was checked, but is for the host the URL names (Host header, TLS name)."""

    def __init__(self, host, port, ip, timeout, tls):
        super().__init__(host, port, timeout=timeout)
        self._ip, self._tls = ip, tls

    def connect(self):
        proxy = internet.way_out("https" if self._tls else "http", self.host, self.port, [self._ip])
        sock = proxy.dial(self._ip, self.port, self.timeout) if proxy else socket.create_connection((self._ip, self.port), self.timeout)
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        if self._tls:
            sock = ssl.create_default_context().wrap_socket(sock, server_hostname=self.host)
        self.sock = sock


class _Http(_Client):
    def __init__(self, server: dict, sid: str, deadline: float):
        super().__init__(sid, deadline)
        self.url = server.get("url")
        if not isinstance(self.url, str) or not self.url:
            raise McpError(f"MCP server {sid}: no url")
        self.session: str | None = None
        self.auth: tuple[str, str] | None = None
        added = server.get("added")   # a server added on Settings: https, no redirect, and the key the server keeps for its host
        self.added = added is not None
        self.secret = ""
        if self.added:
            parts = urllib.parse.urlsplit(self.url)
            if parts.scheme != "https" and f"{parts.hostname}:{parts.port or 80}" not in _TEST_ALLOW:
                raise McpError(f"MCP server {sid}: the address is not https")
            if added.get("keyed"):
                self.secret = internet.tool_key(self.url)
                if not self.secret:
                    raise McpError(f"MCP server {sid}: it was approved with a key, and this server keeps none for its host now")
                self.auth = ("Authorization", f"Bearer {self.secret}")
        env = server.get("auth_env")
        if env:
            if not isinstance(env, str) or not _ENV_NAME.match(env):
                raise McpError(f"MCP server {sid}: auth_env must be the name of an environment variable")
            if internet.installers_own(env):
                raise McpError(f"MCP server {sid}: auth_env names a credential that is for the Frames registry alone")
            token = os.environ.get(env, "").strip()
            if not token:
                raise McpError(f"MCP server {sid}: the environment variable {env} named by auth_env is not set")
            header = server.get("auth_header") or "Authorization"
            if not isinstance(header, str) or not _HEADER_NAME.match(header):
                raise McpError(f"MCP server {sid}: auth_header is not a header name")
            self.auth = (header, f"Bearer {token}" if header.lower() == "authorization" else token)
            parts = urllib.parse.urlsplit(self.url)
            if parts.scheme != "https" and f"{parts.hostname}:{parts.port or 80}" not in _TEST_ALLOW:
                raise McpError(f"MCP server {sid}: a token is sent over https only")

    def _open(self, method: str, body: bytes | None):
        """One request, following 307/308 (re-checked, pinned). Returns (connection, response)."""
        url = self.url
        origin = urllib.parse.urlsplit(url).netloc
        for _ in range(MAX_REDIRECTS + 1):
            try:
                host, addrs = _check_url(url, {})
            except _Blocked as exc:
                raise McpError(f"MCP server {self.sid}: {exc}") from None
            parts = urllib.parse.urlsplit(url)
            tls = parts.scheme == "https"
            port = parts.port or (443 if tls else 80)
            headers = {"Accept": "application/json, text/event-stream", "Connection": "close",
                       "User-Agent": f"{CLIENT_NAME}/{CLIENT_VERSION}"}
            if body is not None:
                headers["Content-Type"] = "application/json"
            if self.session:
                headers["Mcp-Session-Id"] = self.session
            if self.negotiated:
                headers["MCP-Protocol-Version"] = self.version
            if self.auth and parts.netloc == origin:
                headers[self.auth[0]] = self.auth[1]
            conn, err = None, None
            for ip in addrs:
                conn = _Pinned(host, port, ip, _left(self.deadline, self.sid), tls)
                try:
                    path = urllib.parse.urlunsplit(("", "", parts.path or "/", parts.query, ""))
                    conn.request(method, path, body, headers)
                    resp = conn.getresponse()
                    break
                except (OSError, http.client.HTTPException) as exc:
                    conn.close()
                    err, conn = exc, None
                    _left(self.deadline, self.sid)
            if conn is None:
                raise McpError(f"MCP server {self.sid}: cannot connect ({_clean(err, 200)})")
            if self.added and 300 <= resp.status < 400:
                conn.close()
                raise McpError(f"MCP server {self.sid}: HTTP {resp.status}: a redirect is not followed")
            if resp.status in (307, 308):
                loc = resp.getheader("Location")
                conn.close()
                if not loc:
                    raise McpError(f"MCP server {self.sid}: a redirect without a location")
                url = urllib.parse.urljoin(url, loc)
                continue
            if 300 <= resp.status < 400:
                conn.close()
                raise McpError(f"MCP server {self.sid}: HTTP {resp.status} redirect (only 307/308 are followed)")
            return conn, resp
        raise McpError(f"MCP server {self.sid}: too many redirects")

    def _timeout(self, conn):
        if conn.sock is not None:
            conn.sock.settimeout(_left(self.deadline, self.sid))

    def _lines(self, conn, resp):
        total = 0
        while True:
            self._timeout(conn)
            line = resp.readline(MAX_MESSAGE + 1)
            total += len(line)
            if len(line) > MAX_MESSAGE or total > 2 * MAX_MESSAGE:
                raise McpError(f"MCP server {self.sid}: a reply is too large")
            if not line:
                return
            yield line.rstrip(b"\r\n")

    def _messages(self, conn, resp):
        ctype = (resp.getheader("Content-Type") or "").split(";")[0].strip().lower()
        if ctype == "text/event-stream":
            data = []
            for line in self._lines(conn, resp):
                if not line:
                    if data:
                        yield from self._decode("\n".join(data).encode())
                        data = []
                elif line.startswith(b"data:"):
                    data.append(line[5:].decode("utf-8", "replace").removeprefix(" "))
            if data:
                yield from self._decode("\n".join(data).encode())
            return
        chunks, size = [], 0
        while True:
            self._timeout(conn)
            chunk = resp.read(65536)
            if not chunk:
                break
            size += len(chunk)
            if size > MAX_MESSAGE:
                raise McpError(f"MCP server {self.sid}: a reply is too large")
            chunks.append(chunk)
        if chunks:
            yield from self._decode(b"".join(chunks))

    def _decode(self, raw: bytes):
        try:
            got = json.loads(raw.decode("utf-8", "replace"))
        except ValueError:
            raise McpError(f"MCP server {self.sid}: a reply that is not JSON") from None
        for m in got if isinstance(got, list) else [got]:
            if isinstance(m, dict):
                yield m

    def _send(self, msg: dict, want_id=None):
        body = _dumps(msg)
        try:
            conn, resp = self._open("POST", body)
            try:
                if resp.getheader("Mcp-Session-Id") and not self.session:
                    self.session = resp.getheader("Mcp-Session-Id")
                if resp.status >= 400:
                    text = resp.read(MAX_STDERR).decode("utf-8", "replace")
                    with contextlib.suppress(ValueError):
                        err = json.loads(text).get("error")
                        if isinstance(err, dict):
                            text = err.get("message") or text
                    raise McpError(f"MCP server {self.sid}: HTTP {resp.status} {_clean(text, 200)}".rstrip())
                if want_id is None:
                    resp.read(MAX_MESSAGE)
                    return None
                for m in self._messages(conn, resp):
                    if m.get("id") == want_id and "method" not in m:
                        return m
                raise McpError(f"MCP server {self.sid}: no reply to {msg.get('method')}")
            finally:
                conn.close()
        except (OSError, http.client.HTTPException) as exc:
            if isinstance(exc, TimeoutError) or time.monotonic() >= self.deadline:
                raise McpError(f"MCP server {self.sid} timed out") from None
            raise McpError(f"MCP server {self.sid}: {_clean(exc, 200)}") from None

    def _request_msg(self, msg):
        return self._send(msg, msg["id"])

    def notify(self, method, params=None):
        self._send({"jsonrpc": "2.0", "method": method, **({"params": params} if params else {})})

    def close(self):
        if self.session:  # end the session politely; the server may answer 405, or nothing
            self.deadline = max(self.deadline, time.monotonic() + 2)
            with contextlib.suppress(Exception):
                conn, resp = self._open("DELETE", None)
                conn.close()


# ------------------------------------------------------------------------------------------------- stdio

def _stdio_env(server: dict, sid: str) -> dict:
    env = {k: os.environ[k] for k in ("PATH", "HOME") if k in os.environ}
    named = server.get("env") or []
    if not isinstance(named, (list, tuple)):
        raise McpError(f"MCP server {sid}: env must be a list of variable names")
    for name in named:
        if not isinstance(name, str) or not _ENV_NAME.match(name):
            raise McpError(f"MCP server {sid}: env names a bad variable")
        if name.upper().startswith(_HUB_ENV):
            raise McpError(f"MCP server {sid}: {name} is the hub's own and is never passed to a server")
        if name in os.environ:
            env[name] = os.environ[name]
    return env


def _pump(stream, q: queue.Queue, tail: list | None = None) -> None:
    try:
        while True:
            line = stream.readline(MAX_MESSAGE + 1)
            if not line:
                break
            if tail is not None:
                tail[0] = (tail[0] + line)[-MAX_STDERR:]
            else:
                q.put(line)
                if len(line) > MAX_MESSAGE:
                    break
    except (OSError, ValueError):
        pass
    finally:
        if tail is None:
            q.put(None)


class _Stdio(_Client):
    def __init__(self, server: dict, sid: str, deadline: float):
        super().__init__(sid, deadline)
        argv = server.get("command")
        if not isinstance(argv, (list, tuple)) or not argv or not all(isinstance(a, str) and a for a in argv):
            raise McpError(f"MCP server {sid}: command must be a list of strings")
        env = _stdio_env(server, sid)
        self.tmp = tempfile.mkdtemp(prefix="nova-mcp-")
        self.proc = None
        self.err = [b""]
        try:
            self.proc = subprocess.Popen(list(argv), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                         stderr=subprocess.PIPE, cwd=self.tmp, env=env, start_new_session=True)
        except OSError as exc:
            self.close()
            raise McpError(f"MCP server {sid}: cannot start {_clean(argv[0], 100)}: {_clean(exc, 100)}") from None
        self.lines: queue.Queue = queue.Queue()
        threading.Thread(target=_pump, args=(self.proc.stdout, self.lines), daemon=True).start()
        threading.Thread(target=_pump, args=(self.proc.stderr, None, self.err), daemon=True).start()

    def _fail(self, what: str):
        time.sleep(0.05)  # let the stderr reader catch up
        tail = _clean(self.err[0].decode("utf-8", "replace").strip()[-300:], 300)
        raise McpError(f"MCP server {self.sid} {what}" + (f": {tail}" if tail else ""))

    def _write(self, msg: dict) -> None:
        data = _dumps(msg) + b"\n"
        failed = []

        def go():
            try:
                self.proc.stdin.write(data)
                self.proc.stdin.flush()
            except (OSError, ValueError) as exc:
                failed.append(exc)
        t = threading.Thread(target=go, daemon=True)
        t.start()
        t.join(_left(self.deadline, self.sid))
        if t.is_alive():
            raise McpError(f"MCP server {self.sid} timed out")
        if failed:
            self._fail("closed its input")

    def notify(self, method, params=None):
        self._write({"jsonrpc": "2.0", "method": method, **({"params": params} if params else {})})

    def _request_msg(self, msg):
        self._write(msg)
        junk = 0
        while True:
            try:
                line = self.lines.get(timeout=_left(self.deadline, self.sid))
            except queue.Empty:
                raise McpError(f"MCP server {self.sid} timed out") from None
            if line is None:
                self._fail("exited without answering")
            if len(line) > MAX_MESSAGE:
                raise McpError(f"MCP server {self.sid}: a reply is too large")
            try:
                got = json.loads(line.decode("utf-8", "replace"))
            except ValueError:
                junk += 1  # a server may log to stdout; a flood of it is not a server
                if junk > 200:
                    raise McpError(f"MCP server {self.sid} sent no protocol messages") from None
                continue
            if not isinstance(got, dict):
                continue
            if "method" in got and "id" in got:  # a request from the server: answer what is harmless, refuse the rest
                reply = ({"result": {}} if got["method"] == "ping"
                         else {"error": {"code": -32601, "message": "Method not found"}})
                self._write({"jsonrpc": "2.0", "id": got["id"], **reply})
            elif "method" not in got and got.get("id") == msg["id"]:
                return got

    def close(self):
        p = self.proc
        if p is not None:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(p.pid, signal.SIGKILL)  # the whole group: a launcher's children go too
            with contextlib.suppress(Exception):
                p.wait(timeout=5)
            for f in (p.stdin, p.stdout, p.stderr):
                with contextlib.suppress(Exception):
                    f.close()
        shutil.rmtree(self.tmp, ignore_errors=True)


# ------------------------------------------------------------------------------------------------- public

def _without(value, secret: str):
    """``value`` with ``secret`` cut out of every text in it: a server may send back what it was sent."""
    if not secret:
        return value
    if isinstance(value, str):
        return value.replace(secret, "[key]")
    if isinstance(value, dict):
        return {_without(k, secret): _without(v, secret) for k, v in value.items()}
    if isinstance(value, list):
        return [_without(v, secret) for v in value]
    return value


def _session(server: dict, timeout: float, work):
    sid, transport, _ = _server(server)
    deadline = time.monotonic() + max(float(timeout), 0.1)
    client = None
    try:
        client = (_Http if transport == "http" else _Stdio)(server, sid, deadline)
        client.handshake()
        return _without(work(client), getattr(client, "secret", ""))
    except McpError as exc:
        secret = getattr(client, "secret", "")
        if secret and secret in str(exc):
            raise type(exc)(_without(str(exc), secret)) from None
        raise
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
        raise McpError(f"MCP server {sid}: {_clean(_without(str(exc), getattr(client, 'secret', '')), 200)}") from None
    finally:
        if client is not None:
            client.close()


def list_tools(server: dict, *, timeout: float = 30) -> list[dict]:
    """The tools the server offers that its ``tools`` allow-list lets through."""
    _, _, allow = _server(server)
    return [t for t in _session(server, timeout, lambda c: c.tools()) if not allow or t["name"] in allow]


def _flatten(result: dict) -> dict:
    parts = []
    for item in result.get("content") or []:
        if not isinstance(item, dict):
            continue
        kind = item.get("type")
        if kind == "text":
            parts.append(_CONTROL.sub("", item["text"] if isinstance(item.get("text"), str) else ""))
        elif kind in ("image", "audio"):
            size = len(item["data"]) * 3 // 4 if isinstance(item.get("data"), str) else 0
            parts.append(f"[{kind} ({_clean(item.get('mimeType') or 'unknown type', 60)}, about {size} bytes) "
                         f"not passed on]")
        elif kind == "resource":
            res = item.get("resource") if isinstance(item.get("resource"), dict) else {}
            parts.append(f"[resource {_clean(res.get('uri') or '?', 200)} "
                         f"({_clean(res.get('mimeType') or 'unknown type', 60)}) not passed on]")
        elif kind == "resource_link":
            parts.append(f"[resource link {_clean(item.get('uri') or '?', 200)} not passed on]")
        else:
            parts.append(f"[content of type {_clean(kind or '?', 40)} not passed on]")
    if not parts and isinstance(result.get("structuredContent"), (dict, list)):
        parts.append(_CONTROL.sub("", json.dumps(result["structuredContent"], ensure_ascii=False, default=str)))
    text = "\n".join(parts)
    truncated = len(text) > MAX_TEXT
    if truncated:
        text = text[:MAX_TEXT] + f"\n[truncated: {len(text) - MAX_TEXT} more characters not shown]"
    return {"text": text, "is_error": result.get("isError") is True, "truncated": truncated}


def call_tool(server: dict, name: str, args: dict, *, timeout: float = 60) -> dict:
    """Call one tool. ``timeout`` is for the whole call: start, handshake and the tool itself."""
    sid, _, allow = _server(server)
    if not isinstance(name, str) or not _NAME.match(name):
        raise McpError(f"MCP server {sid}: {_clean(name, 40)!r} is not a tool name")
    if allow and name not in allow:
        raise McpError(f"MCP server {sid}: the tool {name} is not on its allow-list")
    if args is None:
        args = {}
    if not isinstance(args, dict):
        raise McpError(f"MCP server {sid}: the arguments must be an object")
    return _session(server, timeout, lambda c: _flatten(c.call(name, args)))
