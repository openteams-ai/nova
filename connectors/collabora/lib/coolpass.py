"""Collabora's pages, assets and websocket passed through Nova under the app's own address.

When Collabora (coolwsd) runs beside Nova in its pod, on 127.0.0.1 only (``NOVA_COLLABORA_LOCAL``, ``host:port``), the
browser reaches it through Nova at ``<prefix>/cool/...``: the gateway takes ``<prefix>`` off, Nova sees ``/cool/...``
and hands the connection to coolwsd at ``<prefix>/cool/...``, because coolwsd's ``net.service_root`` is
``<prefix>/cool`` (it writes that path into every page, asset and websocket address it gives the browser).

One request is read, checked, and sent on; the answer comes back as bytes, and the connection is closed after it. A
websocket (``Upgrade``) is piped both ways after coolwsd's ``101``. What is checked, before anything reaches coolwsd:

* the method (``GET`` and ``POST``), the path (printable ASCII, no ``;`` or ``\\``) and every header (a name that is a
  token, a value with no line break or NUL: a folded header would otherwise put a line of the sender's into the
  request we write);
* the framing: a body is a ``Content-Length`` of digits and at most ``MAX_BODY`` (never ``Transfer-Encoding``, and never
  both: that is how a request is smuggled); a websocket upgrade has no body;
* the path decoded the way coolwsd will read it (percent-encoding undone until it stops changing, slashes collapsed,
  case ignored): a ``.`` or ``..`` segment is refused, and only what the viewer needs is passed (``passed``): the
  editor's own files under ``browser/`` (not its admin pages), the clipboard, the capabilities, and a document's
  addresses, whose first part is the document's WOPI source at Nova (``NOVA_WOPI_BASE``), or, for the websocket
  coolwsd's viewer opens first (``/cool/ws``), whose one ``WOPISrc`` query value is. Everything else is a 404:
  coolwsd's REST and admin endpoints (conversion, the admin console, metrics, discovery, and their old ``/lool/``
  spellings) are for Nova alone, and coolwsd would take any request from Nova's own address as local;
* in Tapas mode, a viewer: the gateway's ``X-Tapas-Id``, as for every page of Nova's;
* behind a cluster's gateway (``NOVA_AUTH=gateway``), a viewer: its token, checked as for every page, and for a
  websocket or a ``POST``, which another site can make a browser send with that token on it, that a page of Nova's own
  address asked (``App.same_origin``).

Nothing of Nova's own is sent on: no cookie, no ``Authorization``, no ``X-Tapas-*``, ``X-Javo-*`` or ``X-Nova-*``
header, and no forwarding header that says who the client is (coolwsd trusts the peer, which is Nova).

A websocket stays open as long as the document does, so whoever has one is asked about again while it lasts (``still``, every
``ASK_EVERY`` seconds): once they may not have it open any more, or not change what they opened to change, both sockets are closed.
Collabora then asks Nova for the file again, which refuses it, or gives it to read.

Every wait has a time limit, and both sockets are closed whatever happens. The one change made to Collabora's answers:
``Referrer-Policy: no-referrer`` becomes ``same-origin``. In path mode the gateway lets a frame or a subresource of an
app through only when its ``Referer`` is a page of that app.
"""

from __future__ import annotations

import logging
import os
import re
import socket
import threading
import urllib.parse

from nova.integrations import gateway, tapas
from nova.web import prefix as prefixmod

log = logging.getLogger(__name__)
ROOT = "/cool"
CONNECT_TIMEOUT = 5.0      # seconds to reach coolwsd
SEND_TIMEOUT = 60.0        # seconds a write to either side may wait
HEAD_TIMEOUT = 120.0       # seconds for coolwsd's answer to begin, and for the browser's body to arrive
IDLE_TIMEOUT = 120.0       # seconds without a byte, in a plain answer
SOCKET_IDLE = 3600.0       # seconds without a byte, in a websocket
ASK_EVERY = 5.0            # seconds between two looks at whether what somebody has open may still be shown to them
MAX_HEAD = 65536           # bytes of coolwsd's answer head
MAX_BODY = 64 * 1024 * 1024
MAX_PATH = 8192
_METHODS = ("GET", "POST")
_HOP = {"connection", "keep-alive", "proxy-connection", "proxy-authorization", "te", "trailer", "upgrade",
        "transfer-encoding", "expect", "cookie", "authorization", "host", "content-length",
        # who the client is: coolwsd must see Nova's own address, never a claim (``net.post_allow`` trusts the peer)
        "forwarded", "x-forwarded-for", "x-real-ip", "x-client-ip", "true-client-ip"}
_DROP_PREFIXES = ("x-tapas-", "x-javo-", "x-nova-")
_TOKEN = re.compile(r"[!#$%&'*+.^_`|~0-9A-Za-z-]+")
_HOST = re.compile(r"[A-Za-z0-9.\-\[\]:]{1,255}")
_PRINTABLE = re.compile(r"/[\x21-\x7e]*")
# what the viewer needs, as Nova sees it (decoded, lower case): the editor's files, which are any file of ``browser/``
# but its admin console's; the clipboard; the capabilities. A document's addresses are checked in ``passed``.
_PASSED = re.compile(r"^/cool/browser/[^/]+(/[^/]+)*$|^/cool/cool/clipboard$|^/cool/hosting/capabilities$")
_ADMIN = re.compile(r"^/cool/browser/([^/]+/)*admin")
# the websocket address the viewer tries first: the document is not in the path but in the query (``WOPISrc``); the
# older ``/cool/<WOPISrc>/ws`` is what it falls back to, after five refusals
_WS = "/cool/cool/ws"


def upstream() -> tuple[str, int] | None:
    v = os.environ.get("NOVA_COLLABORA_LOCAL", "").strip()
    if not v:
        return None
    host, _, port = v.rpartition(":")
    try:
        return (host or "127.0.0.1", int(port))
    except ValueError:
        return None


def service_root() -> str:
    """coolwsd's ``net.service_root``: the app's prefix (the path of NOVA_PUBLIC_URL) and ``/cool``."""
    return tapas.expected_prefix() + ROOT


def wants(path: str) -> bool:
    return upstream() is not None and (path == ROOT or path.startswith(ROOT + "/"))


def decoded(path: str) -> str | None:
    """The path as coolwsd will read it: percent-encoding undone until it stops changing (at most four rounds: more is
    an attempt), slashes collapsed, lower case. None when it is not a path to pass: not printable ASCII, a ``;``, a
    backslash, a NUL, or a ``.`` or ``..`` segment at any depth of decoding."""
    if len(path) > MAX_PATH or not _PRINTABLE.fullmatch(path):
        return None
    cur = path
    for _ in range(5):
        try:
            nxt = urllib.parse.unquote(cur, errors="strict")
        except UnicodeDecodeError:
            return None
        if nxt == cur:
            break
        cur = nxt
    else:
        return None  # still changing after four rounds
    if any(c in cur for c in ";\\\x00") or any(ord(c) < 0x20 or ord(c) == 0x7f for c in cur):
        return None
    cur = re.sub(r"/{2,}", "/", cur.lower())
    if any(seg in (".", "..") for seg in cur.split("/")):
        return None
    return cur


def _document_root() -> str:
    """The start of a document's addresses, as ``decoded`` gives them: coolwsd names a document by its WOPI source,
    which is Nova's (``NOVA_WOPI_BASE``) ``/wopi/``, URL-encoded into one segment of the path."""
    base = (os.environ.get("NOVA_WOPI_BASE", "").strip() or "http://127.0.0.1:8200").rstrip("/")
    return "/cool/cool/" + re.sub(r"/{2,}", "/", (base + "/wopi/").lower())


def passed(norm: str) -> bool:
    """Whether a decoded path is one the viewer needs (module docstring); anything else is never passed."""
    if _ADMIN.search(norm):
        return False
    return bool(_PASSED.search(norm)) or norm.startswith(_document_root())


def _named(query: str) -> str | None:
    """The document a query names, as a document's path is read: exactly one ``WOPISrc`` (in any case or spelling of the name, so
    coolwsd can't read another one than the one checked here), or None."""
    srcs = [v for k, _, v in (part.partition("=") for part in query.split("&"))
            if (decoded("/" + k) or "").lower() == "/wopisrc"]
    return decoded("/cool/cool/" + srcs[0]) if len(srcs) == 1 else None


def query_document(query: str) -> bool:
    """Whether a query names one document, and it is at Nova."""
    return (_named(query) or "").startswith(_document_root())


def refused(path: str, query: str = "") -> bool:
    """Whether this path is one that is never passed: undecodable or odd, or not one the viewer needs. The query is read
    only for ``/cool/ws``, whose document it names."""
    norm = decoded(path)
    if norm == _WS:
        return not query_document(query)
    return norm is None or not passed(norm)


def _refuse(handler, code: int) -> None:
    try:
        handler.send_response(code)
        handler.send_header("Content-Length", "0")
        handler.send_header("Connection", "close")
        handler.end_headers()
    except OSError:
        pass
    handler.close_connection = True


def _clean(value: str) -> bool:
    return not any(c in value for c in "\r\n\x00") and all(ord(c) < 256 for c in value)


def _fix_head(head: bytes) -> bytes:
    lines = head.split(b"\r\n")
    for i, ln in enumerate(lines[1:], 1):
        if ln.lower().startswith(b"referrer-policy:"):
            lines[i] = b"Referrer-Policy: same-origin"
    return b"\r\n".join(lines)


def _close(sock) -> None:
    for step in (lambda: sock.shutdown(socket.SHUT_RDWR), sock.close):
        try:
            step()
        except OSError:
            pass


def _pump(read, dst) -> None:
    """Bytes from ``read()`` to ``dst`` until either side ends; then ``dst`` is told no more is coming."""
    try:
        while True:
            chunk = read()
            if not chunk:
                break
            dst.sendall(chunk)
    except (OSError, ValueError):   # (ValueError: the connection was closed meanwhile)
        pass
    finally:
        try:
            dst.shutdown(socket.SHUT_WR)
        except OSError:
            pass


def document_id(raw: str) -> str | None:
    """The id of the file a document's address names, as Nova gave it to Collabora (``.../wopi/files/<id>``)."""
    path, _, query = raw.partition("?")
    norm = decoded(path)
    m = re.search(r"/wopi/files/([0-9a-f]+)", (_named(query) if norm == _WS else norm) or "")
    return m[1] if m else None


def _watch(still, over, *socks) -> None:
    """Close the sockets once ``still()`` says no; ``over`` is set when the connection has ended by itself."""
    while not over.wait(ASK_EVERY):
        try:
            if still():
                continue
        except Exception:  # noqa: BLE001 - it could not be asked just now (the database): asked again, and Nova refuses what is saved
            log.warning("whether an open document may still be shown could not be asked", exc_info=True)
            continue
        for sock in socks:
            _close(sock)
        return


def _refused_by_the_gateways_token(command: str, headers) -> int:
    """The status to refuse with where a cluster's gateway signs people in, or 0: nobody it signed in, or a websocket or a
    ``POST`` that no page of Nova's own address made."""
    from nova.web.server import PROXIED_HEADER, App
    try:
        gateway.verified(headers.get("Authorization"))
    except gateway.Refused:
        return 401
    said = {**{k.lower(): v for k, v in headers.items()}, PROXIED_HEADER: "1"}
    return 0 if command == "GET" and "upgrade" not in said or App.same_origin(said) else 403


def _request_head(handler) -> tuple[bytes, int, bool] | int:
    """The request to send to coolwsd, as head bytes with the body length and whether it is a websocket upgrade; or the
    status to refuse with."""
    command, path = handler.command, handler.path
    if command not in _METHODS:
        return 405
    raw_path, _, query = path.partition("?")
    if not wants(raw_path) or refused(raw_path, query):
        return 404
    if not _clean(query) or any(ord(c) < 0x21 or ord(c) > 0x7e for c in query):
        return 400
    headers = handler.headers
    expected = tapas.expected_prefix()
    if tapas.enabled():
        if not (headers.get("X-Tapas-Id") or "").strip():
            return 401  # not through the gateway, or nobody signed in
        given = headers.get(prefixmod.HEADER)
        # coolwsd's service root is the prefix it was started with: another prefix is another app's address
        if given is not None and (not prefixmod.plain_path(given) or prefixmod.plain_path(given) != expected):
            return 421
    if gateway.enabled() and (code := _refused_by_the_gateways_token(command, headers)):
        return code
    names = [k.lower() for k in headers.keys()]
    for k, v in headers.items():
        if not _TOKEN.fullmatch(k) or not _clean(v):
            return 400
    if "transfer-encoding" in names:
        return 501 if "content-length" not in names else 400  # never both, and never chunked: the body's end must be known
    if names.count("content-length") > 1 or names.count("host") > 1:
        return 400
    n = 0
    if "content-length" in names:
        raw = (headers.get("Content-Length") or "").strip()
        if not raw.isascii() or not raw.isdigit():
            return 400
        n = int(raw)
        if n > MAX_BODY:
            return 413
    upgrade = [v.strip().lower() for k, v in headers.items() if k.lower() == "upgrade"]
    want_ws = bool(upgrade)
    if want_ws and (upgrade != ["websocket"] or n or command != "GET"):
        return 400
    if not want_ws and decoded(raw_path) == _WS:
        return 404  # that address is only ever a websocket
    host = headers.get("X-Forwarded-Host") or headers.get("Host") or ""
    host = host.split(",")[0].strip()
    if not _HOST.fullmatch(host):
        return 400
    lines = [f"{command} {expected}{path} HTTP/1.1", f"Host: {host}"]
    for k, v in headers.items():
        lk = k.lower()
        if lk in _HOP or lk.startswith(_DROP_PREFIXES):
            continue
        lines.append(f"{k}: {v.strip()}")
    lines.append("Connection: Upgrade" if want_ws else "Connection: close")
    if want_ws:
        lines.append("Upgrade: websocket")
    if n:
        lines.append(f"Content-Length: {n}")
    return ("\r\n".join(lines) + "\r\n\r\n").encode("latin-1"), n, want_ws


def pass_through(handler, watch=None) -> None:
    """Answer this request (headers read, body not) by passing it to coolwsd. ``handler`` is Nova's
    BaseHTTPRequestHandler; its connection is closed afterwards. ``watch(document id)``: for a websocket, a function that says whether
    whoever has it open may still be shown the document (``Wopi.still_shown``), or None where that is not known."""
    asked = _request_head(handler)
    if isinstance(asked, int):
        return _refuse(handler, asked)
    head, n, want_ws = asked
    client = handler.connection
    handler.close_connection = True
    up = None
    over = threading.Event()
    answered = False  # the browser has been sent the head of an answer: no status can be given any more
    try:
        try:
            up = socket.create_connection(upstream(), timeout=CONNECT_TIMEOUT)
        except OSError:
            return _refuse(handler, 502)
        up.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
        up.settimeout(SEND_TIMEOUT)
        client.settimeout(HEAD_TIMEOUT)
        up.sendall(head)
        left = n
        while left:  # the body is read to its length from what the handler has buffered, and no further
            chunk = handler.rfile.read(min(left, 65536))
            if not chunk:
                return  # the browser went away mid-body: nothing to answer
            up.sendall(chunk)
            left -= len(chunk)
        # the answer's head, with the one header changed, then the rest as it comes
        up.settimeout(HEAD_TIMEOUT)
        buf = b""
        while b"\r\n\r\n" not in buf:
            if len(buf) > MAX_HEAD:
                return _refuse(handler, 502)
            got = up.recv(65536)
            if not got:
                break
            buf += got
        top, sep, rest = buf.partition(b"\r\n\r\n")
        if not sep or not top.startswith(b"HTTP/1."):
            return _refuse(handler, 502)
        client.settimeout(SEND_TIMEOUT)
        client.sendall(_fix_head(top) + sep + rest)
        answered = True
        upgraded = want_ws and top.split(b"\r\n", 1)[0].split(b" ")[1:2] == [b"101"]
        idle = SOCKET_IDLE if upgraded else IDLE_TIMEOUT
        up.settimeout(idle)
        if upgraded:
            client.settimeout(idle)
            if still := watch and (fid := document_id(handler.path)) and watch(fid):
                threading.Thread(target=_watch, args=(still, over, up, client), daemon=True).start()
            threading.Thread(target=_pump, args=(lambda: handler.rfile.read1(65536), up), daemon=True).start()
        _pump(lambda: up.recv(65536), client)
    except OSError as exc:
        if not answered:  # coolwsd did not answer in time, or the connection broke before it did
            _refuse(handler, 504 if isinstance(exc, TimeoutError) else 502)
    finally:
        over.set()
        if up is not None:
            _close(up)
        _close(client)  # also ends the thread that reads the browser's frames
