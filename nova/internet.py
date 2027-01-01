"""Reaching the internet for a web agent: search and fetch, with the hub's neighbours kept out of reach.

A web agent is driven by text nobody here wrote (a page, a search result, a reply), and the hub runs beside Mongo,
the model server and other services that trust anything on the machine. So a URL is a request that must be *checked*,
not trusted, and this module is where it is checked. It has no hub imports: it takes a plain ``cfg`` (the pack's
``[internet]`` table) and returns plain data.

What a fetch does, in order:

1. The URL must be ``http`` or ``https``, with a name or a plain address as its host, no user name or password in
   it, and port 80 or 443 (another port only when ``allow_domains`` names that very host).
2. When ``allow_domains`` is not empty the host must be one of them or end with ``.`` and one of them. This is
   checked before any name lookup, so a refused host is never even looked up.
3. A name is resolved once and *every* address it has must be a public one. Refused: loopback, private, link-local,
   CGNAT, multicast, reserved and unspecified addresses, the cloud metadata addresses, and an IPv6 address that
   wraps a private IPv4 one (mapped, compatible, NAT64, 6to4, Teredo). A host written as a number in any form but
   the plain dotted one (``2130706433``, ``0x7f.1``, ``0177.0.0.1``) is refused outright: the shells and libraries
   that read those forms disagree on what they mean, and a name's last label is never a number.
4. The connection goes to one of the addresses that were checked, and to no other: the name is not resolved a
   second time, so a name that answers differently the second time (DNS rebinding) gains nothing. TLS still
   verifies the certificate against the host's name, and the name is what is sent as SNI and ``Host``.
5. Each redirect (at most :data:`MAX_REDIRECTS`) goes through steps 1 to 4 again.

Where the deployment names a web proxy (:mod:`nova.webproxy`: ``HTTPS_PROXY``, ``HTTP_PROXY``, ``NO_PROXY``) the connection of step 4 is
made through it. Steps 1 to 3 are Nova's own as before, for the host that is asked for and not for the proxy, and the proxy is given the
checked address, never the name. An address that is not public (a search instance beside Nova) never goes by the proxy.

The request is a GET with no cookies, no credentials and a generic ``User-Agent``. The body is cut at ``max_bytes``,
the whole fetch (every redirect included) at ``timeout`` seconds, and a server that sends nothing for
:data:`IDLE` seconds (a slow drip) is dropped.

HTML becomes its readable text and its title (scripts, styles, navigation and forms dropped); plain text and JSON are
passed on, capped; a PDF is read by :mod:`nova.filetext` when it has a text layer; anything else is named by its
content type and not read.

:func:`search` asks a SearXNG instance's JSON API. The instance's URL is the organization's own configuration, so it is
the one address allowed to be private, and *only* there: the exemption is an argument of this module's private
request code that :func:`fetch` and :func:`check_url` cannot be given, and a search follows no redirect.
"""

from __future__ import annotations

import codecs
import http.client
import ipaddress
import json
import logging
import os
import re
import socket
import ssl
import threading
import time
import zlib
from html.parser import HTMLParser
from urllib.parse import quote, urlencode, urljoin, urlsplit

from . import webproxy

MAX_REDIRECTS = 5
MAX_TEXT = 200_000  # characters of text handed on; the rest is cut, and `truncated` says so
IDLE = 10.0  # seconds a server may send nothing before it is dropped
USER_AGENT = "Mozilla/5.0 (compatible; AgentFetch/1.0)"  # generic on purpose: no person, organization or company in it
PORTS = (80, 443)
METADATA = frozenset({"169.254.169.254", "fd00:ec2::254", "100.100.100.200", "168.63.129.16"})
_CGNAT = ipaddress.ip_network("100.64.0.0/10")
_NAT64 = ipaddress.ip_network("64:ff9b::/96")

# Test-only. (host, port) pairs a test's own local server is reached at: both the address rule and the port rule are
# waived for exactly these. Nothing reads it from config or the environment; tests patch this name and put it back.
_TEST_REACHABLE: frozenset = frozenset()


def installers_own(env: str) -> bool:
    """Whether an environment variable holds what the installer set for the Frames registry alone (nova/frames.py): its
    credential goes to the registry's address and nowhere else, so nothing in Nova (an overlay's MCP server, a module's
    outside service) may name it as its own."""
    env = str(env or "").strip().upper()
    return env.startswith("NOVA_FRAMES_") or env == KEYS_ENV


# ------------------------------------------------------------------------------------------------- keys of added tool servers
KEYS_ENV = "NOVA_TOOL_KEYS"   # JSON: host (with ``:port`` when not 443) to key, set by whoever runs the server and by nobody else
_BAD_KEYS: set = set()        # the values of it already said not to parse, by hash: one line for each


def key_host(url: str) -> str:
    """The host a key is kept under: lower case, with the port when it is not 443."""
    parts = urlsplit(url)
    host, port = (parts.hostname or "").lower(), parts.port or (443 if parts.scheme == "https" else 80)
    return host if port == 443 else f"{host}:{port}"


def tool_key(url: str) -> str:
    """The key of the tool server at ``url``, or "". A variable that is not a table of text by host counts as no keys, and the
    server's log says so once, with nothing of what it holds."""
    text = os.environ.get(KEYS_ENV, "").strip()
    if not text:
        return ""
    try:
        table = json.loads(text)
        if not isinstance(table, dict) or not all(isinstance(v, str) and v and v.isascii() and v.isprintable() for v in table.values()):
            raise ValueError
    except ValueError:
        if hash(text) not in _BAD_KEYS:
            _BAD_KEYS.add(hash(text))
            logging.getLogger("nova").warning("%s is not a JSON table from host to key: no tool server is sent a key", KEYS_ENV)
        return ""
    return table.get(key_host(url), "")


class InternetError(Exception):
    """Base of what this module raises."""


class Blocked(InternetError):
    """A URL or host refused: a private address, a host not allowed, a scheme, a port, too many redirects."""


class Failed(InternetError):
    """The request was allowed but did not work: a timeout, a refused connection, a bad certificate, a bad reply."""


# ------------------------------------------------------------------------------------------------- the address check
def _embedded(ip: ipaddress.IPv6Address) -> list:
    """The IPv4 addresses an IPv6 one carries inside it (mapped, compatible, NAT64, 6to4, Teredo)."""
    out = []
    if ip.ipv4_mapped:
        out.append(ip.ipv4_mapped)
    if ip in _NAT64 or 1 < int(ip) < 1 << 32:  # NAT64, and the deprecated IPv4-compatible ::a.b.c.d
        out.append(ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF))
    if ip.sixtofour:
        out.append(ip.sixtofour)
    if ip.teredo:
        out.extend(ip.teredo)
    return out


def _why_not(ip) -> str | None:
    """Why an address may not be connected to, or None when it is an ordinary public one."""
    text = str(ip)
    if text in METADATA:
        return "a cloud metadata address"
    if ip.version == 6:
        for inner in _embedded(ip):
            reason = _why_not(inner)
            if reason:
                return f"{reason} (inside an IPv6 address)"
        if ip.is_site_local:
            return "a site-local address"
    for name, label in (("is_unspecified", "an unspecified address"), ("is_loopback", "a loopback address"),
                        ("is_link_local", "a link-local address"), ("is_multicast", "a multicast address"),
                        ("is_reserved", "a reserved address"), ("is_private", "a private address")):
        if getattr(ip, name):
            return label
    if ip.version == 4 and ip in _CGNAT:
        return "a carrier-grade NAT address"
    if not ip.is_global:
        return "not a public address"
    return None


def _resolve(host: str, timeout: float = 10.0) -> list[str]:
    """Every address a name has (one lookup; the caller keeps the answer and connects to it)."""
    box: dict = {}

    def run():
        try:
            box["r"] = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
        except OSError as e:
            box["e"] = e

    t = threading.Thread(target=run, daemon=True)
    t.start()
    t.join(timeout)
    if "r" not in box:
        raise Failed(f"could not resolve {host}: {box.get('e', 'timed out')}")
    seen: list[str] = []
    for _fam, _t, _p, _c, sa in box["r"]:
        addr = sa[0].split("%", 1)[0]
        if addr not in seen:
            seen.append(addr)
    return seen


def _allowed(cfg: dict) -> list[str]:
    return [d.strip().lower().lstrip("*").strip(".") for d in (cfg.get("allow_domains") or []) if str(d).strip()]


def _label_ok(label: str) -> bool:
    return bool(re.fullmatch(r"[a-z0-9_]([a-z0-9_-]{0,61}[a-z0-9_])?", label))


def _split(url: str):
    """The URL's parts, or Blocked: scheme, host (lower case, IDNA, no trailing dot), port, request target, literal."""
    if not isinstance(url, str) or not url.strip():
        raise Blocked("no URL given")
    url = url.strip()
    if any(ord(c) < 0x21 or ord(c) == 0x7F for c in url):
        raise Blocked("a URL with spaces or control characters is refused")
    try:
        parts = urlsplit(url)
    except ValueError as e:
        raise Blocked(f"not a URL: {e}") from None
    if parts.scheme.lower() not in ("http", "https"):
        raise Blocked(f"only http and https URLs are fetched, not {parts.scheme or 'a bare name'!r}")
    netloc = parts.netloc
    if "@" in netloc:
        raise Blocked("a URL with a user name or password in it is refused")
    if "\\" in netloc or "\\" in (parts.path or "")[:1]:
        raise Blocked("a URL with a backslash in its host is refused")
    try:
        port = parts.port
    except ValueError:
        raise Blocked("the URL's port is not a number") from None
    raw = parts.hostname
    if not raw:
        raise Blocked("the URL has no host")
    if netloc.startswith("["):  # an IPv6 literal
        host = raw.lower()
        try:
            ip = ipaddress.ip_address(host)
        except ValueError:
            raise Blocked(f"{raw!r} is not a valid IPv6 address (or carries a zone, which is refused)") from None
        if ip.version != 6:
            raise Blocked("a bracketed host must be an IPv6 address")
        literal = ip
    else:
        try:
            host = raw.encode("idna").decode("ascii").lower() if not raw.isascii() else raw.lower()
        except UnicodeError:
            raise Blocked(f"{raw!r} is not a valid host name") from None
        host = host.rstrip(".")
        if not host:
            raise Blocked("the URL has no host")
        literal = None
        if re.fullmatch(r"\d{1,3}(\.\d{1,3}){3}", host):
            try:
                literal = ipaddress.ip_address(host)  # strict: no leading zeros, each part under 256
            except ValueError:
                raise Blocked(f"{host!r} is a number written in a form that is refused") from None
        else:
            labels = host.split(".")
            if not all(_label_ok(x) for x in labels):
                raise Blocked(f"{host!r} is not a valid host name")
            if not (re.fullmatch(r"[a-z][a-z0-9_-]*", labels[-1]) or labels[-1].startswith("xn--")):
                # a name's last label is never a number: this is 2130706433, 0x7f.1, 0177.0.0.1 and their kin
                raise Blocked(f"{host!r} looks like a number written in an unusual form, which is refused")
    scheme = parts.scheme.lower()
    port = port or (443 if scheme == "https" else 80)
    path = quote(parts.path or "/", safe="/%:@!$&'()*+,;=~-._")
    if parts.query:
        path += "?" + quote(parts.query, safe="/%:@!$&'()*+,;=~-._?")
    return scheme, host, port, path, literal


def _domain_ok(host: str, literal, allow: list[str]) -> bool:
    if not allow:
        return True
    if literal is not None:  # an address is only ever an exact entry: "1.2.3.4" does not end a suffix like "3.4"
        return host in allow
    return any(host == d or host.endswith("." + d) for d in allow)


def _check(url: str, cfg: dict, *, trusted: bool = False, timeout: float = 10.0):
    """check_url's work. `trusted` (the search instance, only ever set by :func:`search`) waives the port rule, the
    allow-list and the address rule, and nothing else."""
    scheme, host, port, path, literal = _split(url)
    if trusted:
        return scheme, host, port, path, [str(literal)] if literal is not None else _resolve(host, timeout)
    allow = _allowed(cfg or {})
    if not _domain_ok(host, literal, allow):
        raise Blocked(f"{host} is not one of the allowed domains")  # before any lookup
    reachable = (host, port) in _TEST_REACHABLE
    if port not in PORTS and host not in allow and not reachable:
        raise Blocked(f"port {port} is refused (only 80 and 443, unless allow_domains names {host} itself)")
    addresses = [str(literal)] if literal is not None else _resolve(host, timeout)
    if not addresses:
        raise Failed(f"{host} has no address")
    if not reachable:
        for a in addresses:
            reason = _why_not(ipaddress.ip_address(a))
            if reason:
                raise Blocked(f"{host} is refused: its address {a} is {reason}")
    return scheme, host, port, path, addresses


def check_url(url: str, cfg: dict) -> tuple[str, list[str]]:
    """The host of a URL and the addresses it may be connected to (all of them public), or :class:`Blocked`.

    The caller connects to one of these addresses and resolves nothing again."""
    _scheme, host, _port, _path, addresses = _check(url, cfg)
    return host, addresses


# ------------------------------------------------------------------------------------------------- the connection
class _Guard:
    """One fetch's clock: the sockets in use are shut when the overall time is up, so no read can outlast it."""

    def __init__(self, timeout: float):
        self.deadline = time.monotonic() + timeout
        self.timeout = timeout
        self.timed_out = False
        self._socks: list = []
        self._lock = threading.Lock()
        self._timer = threading.Timer(timeout, self._fire)
        self._timer.daemon = True
        self._timer.start()

    def left(self) -> float:
        return self.deadline - time.monotonic()

    def _fire(self):
        with self._lock:
            self.timed_out = True
            for s in self._socks:
                try:
                    s.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass

    def add(self, sock):
        with self._lock:
            if self.timed_out:
                sock.close()
                raise Failed(f"timed out after {self.timeout:g} s")
            self._socks.append(sock)

    def done(self):
        self._timer.cancel()
        with self._lock:
            for s in self._socks:
                try:
                    s.close()
                except OSError:
                    pass
            self._socks.clear()


def way_out(scheme: str, host: str, port: int, addresses: list[str]) -> webproxy.Proxy | None:
    """The proxy a connection to these checked addresses goes through, or None. An address that is not public is a neighbour (the search
    instance, the Frames registry): it is reached directly, whatever ``NO_PROXY`` says, as the proxy has no business with it."""
    if (host, port) not in _TEST_REACHABLE and any(_why_not(ipaddress.ip_address(a)) for a in addresses):
        return None
    return webproxy.named(scheme, host, port)


def _dial(addresses: list[str], port: int, guard: _Guard, idle: float, proxy: webproxy.Proxy | None = None):
    """A connected socket to the first of the checked addresses that answers, through ``proxy`` when there is one. The name is not
    looked up again, here or by the proxy: it is given the address."""
    last: Exception | None = None
    for addr in addresses:
        if guard.left() <= 0:
            break
        wait = max(0.1, min(idle, guard.left()))
        try:
            sock = proxy.connect(wait) if proxy else socket.create_connection((addr, port), timeout=wait)
        except OSError as e:
            last = e
            continue
        sock.settimeout(idle)
        guard.add(sock)
        if proxy:
            try:
                proxy.open(sock, addr, port)
            except OSError as e:
                sock.close()
                last = e
                continue
        return sock
    if guard.timed_out or guard.left() <= 0:
        raise Failed(f"timed out after {guard.timeout:g} s")
    raise Failed(f"could not connect: {last}")


class _Out:
    """What :class:`_Plain` and :class:`_Secure` share: the one connection, to a checked address, by the proxy when one is named."""

    via_proxy = False  # whether this connection was made through the proxy

    def _reach(self, scheme: str):
        try:
            proxy = way_out(scheme, self.host, self.port, self._addresses)
        except webproxy.ProxyError as e:
            raise Failed(str(e)) from None
        self.via_proxy = proxy is not None  # said of a connection that failed too: it was tried that way
        return _dial(self._addresses, self.port, self._guard, self._idle, proxy)


class _Plain(_Out, http.client.HTTPConnection):
    def __init__(self, host, port, addresses, guard, idle):
        super().__init__(host, port, timeout=idle)
        self._addresses, self._guard, self._idle = addresses, guard, idle

    def connect(self):
        self.sock = self._reach("http")


class _Secure(_Out, http.client.HTTPSConnection):
    def __init__(self, host, port, addresses, guard, idle):
        super().__init__(host, port, timeout=idle, context=ssl.create_default_context())  # verifies chain and name
        self._addresses, self._guard, self._idle = addresses, guard, idle

    def connect(self):
        raw = self._reach("https")
        self.sock = self._context.wrap_socket(raw, server_hostname=self.host)  # SNI and the name check: the host's


def _read(resp, limit: int, guard: _Guard) -> tuple[bytes, bool]:
    """The body up to `limit` bytes (after any gzip/deflate is undone) and whether there was more."""
    enc = (resp.getheader("Content-Encoding") or "").strip().lower()
    inflater = zlib.decompressobj(16 + zlib.MAX_WBITS) if enc in ("gzip", "x-gzip") else \
        zlib.decompressobj() if enc == "deflate" else None
    out = bytearray()
    raw = 0
    truncated = False
    while True:
        if guard.left() <= 0:
            raise Failed(f"timed out after {guard.timeout:g} s")
        chunk = resp.read(16384)
        if not chunk:
            break
        raw += len(chunk)
        if inflater is not None:
            try:
                chunk = inflater.decompress(chunk, limit - len(out) + 1)
            except zlib.error:
                raise Failed("the reply's compression is damaged") from None
        out += chunk
        if len(out) > limit or raw > limit:
            truncated = True
            break
    if guard.timed_out:
        raise Failed(f"timed out after {guard.timeout:g} s")
    return bytes(out[:limit]), truncated


def _get(url: str, cfg: dict, *, trusted: bool, max_bytes: int, timeout: float, accept: str, read_body=None,
         https_only: bool = False, went: dict | None = None, same_host: bool = False):
    """GET `url`, following checked redirects. Returns (final url, status, headers, body, truncated).

    `https_only` refuses any hop (the first or a redirect's) that is not https, before it is sent; an address the test
    hook ``_TEST_REACHABLE`` names is exempt.

    `went`, a dict of the caller's, gets ``via_proxy`` when any hop was asked for through the web proxy, also when the request then fails.

    `read_body(headers)` may say no (returns False) to skip the body of a type that is not read."""
    guard = _Guard(timeout)
    idle = min(IDLE, timeout)
    first = None   # the host first asked, which ``same_host`` keeps to
    try:
        for hop in range(MAX_REDIRECTS + 1):
            scheme, host, port, path, addresses = _check(url, cfg, trusted=trusted, timeout=max(0.5, guard.left()))
            first = first or (host, port)
            if https_only and scheme != "https" and (host, port) not in _TEST_REACHABLE:
                raise Blocked(f"{scheme}://{host} is refused: only https addresses are read")
            cls = _Secure if scheme == "https" else _Plain
            conn = cls(host, port, addresses, guard, idle)
            try:
                conn.putrequest("GET", path, skip_host=True, skip_accept_encoding=True)
                conn.putheader("Host", host if port == (443 if scheme == "https" else 80) else f"{host}:{port}")
                conn.putheader("User-Agent", USER_AGENT)
                conn.putheader("Accept", accept)
                conn.putheader("Accept-Encoding", "identity")
                conn.putheader("Connection", "close")
                conn.endheaders()
                resp = conn.getresponse()
                headers = {k.lower(): v for k, v in resp.getheaders()}
                loc = headers.get("location")
                if resp.status in (301, 302, 303, 307, 308) and loc:
                    if trusted:
                        raise Blocked("the search instance answered with a redirect, which is not followed")
                    if hop == MAX_REDIRECTS:
                        raise Blocked(f"more than {MAX_REDIRECTS} redirects")
                    url = urljoin(f"{scheme}://{host}:{port}{path}", loc)
                    if same_host and _split(url)[1:3] != first:
                        raise Blocked("a redirect to another host is not followed")
                    continue
                if read_body is not None and not read_body(headers):
                    return f"{scheme}://{host}:{port}{path}", resp.status, headers, b"", False
                body, truncated = _read(resp, max_bytes, guard)
                final = f"{scheme}://{host}" + ("" if port == (443 if scheme == "https" else 80) else f":{port}") + path
                return final, resp.status, headers, body, truncated
            except (OSError, http.client.HTTPException, ValueError) as e:
                if guard.timed_out:
                    raise Failed(f"timed out after {timeout:g} s") from None
                if isinstance(e, socket.timeout):
                    raise Failed(f"the server sent nothing for {idle:g} s") from None
                if isinstance(e, ssl.SSLCertVerificationError):
                    raise Failed(f"the certificate of {host} is not valid: {e.verify_message}") from None
                raise Failed(f"{type(e).__name__}: {e}") from None
            finally:
                if went is not None and conn.via_proxy:
                    went["via_proxy"] = True
                conn.close()
        raise Blocked(f"more than {MAX_REDIRECTS} redirects")  # not reached
    finally:
        guard.done()


# ------------------------------------------------------------------------------------------------- text
_SKIP = {"script", "style", "noscript", "nav", "form", "svg", "template", "iframe", "object", "select", "button"}
_BLOCK = {"p", "div", "br", "ul", "ol", "table", "tr", "section", "article", "header", "footer", "main", "aside",
          "pre", "blockquote", "hr", "dl", "dt", "dd", "h1", "h2", "h3", "h4", "h5", "h6", "figure", "figcaption",
          "details", "summary", "address", "fieldset", "body"}
_VOID = {"br", "hr", "img", "input", "meta", "link", "area", "base", "col", "embed", "source", "track", "wbr"}


class _Readable(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.title = ""
        self.parts: list[str] = []
        self._skip: list[str] = []
        self._in_title = False

    def handle_starttag(self, tag, attrs):
        if tag in _VOID:
            if tag in _BLOCK and not self._skip:
                self.parts.append("\n")
            return
        if tag in _SKIP:
            self._skip.append(tag)
        elif tag == "title" and not self.title:
            self._in_title = True
        elif not self._skip:
            if tag == "li":
                self.parts.append("\n- ")
            elif tag in _BLOCK:
                self.parts.append("\n\n" if tag.startswith("h") or tag == "p" else "\n")

    def handle_startendtag(self, tag, attrs):
        if tag in _VOID and tag in _BLOCK and not self._skip:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in _SKIP:
            if tag in self._skip:
                while self._skip and self._skip.pop() != tag:
                    pass
        elif tag == "title":
            self._in_title = False
        elif not self._skip and (tag in _BLOCK or tag == "li"):
            self.parts.append("\n\n" if tag.startswith("h") or tag == "p" else "\n")

    def handle_data(self, data):
        if self._in_title:
            self.title += data
        elif not self._skip:
            self.parts.append(data)


def _tidy(text: str) -> str:
    lines = [re.sub(r"[ \t\r\f\v ]+", " ", ln).strip() for ln in text.split("\n")]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def _html_text(markup: str) -> tuple[str, str]:
    p = _Readable()
    try:
        p.feed(markup)
        p.close()
    except Exception:  # the parser can be fooled by hostile markup; whatever it read before that is still the page
        pass
    return _tidy(p.title), _tidy("".join(p.parts))


def _decode(body: bytes, ctype_header: str) -> str:
    charset = None
    m = re.search(r"charset\s*=\s*[\"']?([\w.:-]+)", ctype_header, re.I)
    if m:
        charset = m.group(1)
    elif body[:3] == codecs.BOM_UTF8:
        charset = "utf-8-sig"
    elif body[:2] in (codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE):
        charset = "utf-16"
    else:
        m = re.search(rb"<meta[^>]+charset\s*=\s*[\"']?([\w.:-]+)", body[:4096], re.I)
        charset = m.group(1).decode("ascii", "replace") if m else "utf-8"
    try:
        return body.decode(charset, errors="replace")
    except (LookupError, ValueError):  # a name nobody knows, or one that is no text encoding ("hex", "idna")
        return body.decode("utf-8", errors="replace")


def _reads(headers: dict) -> bool:
    """Whether a reply's body is worth reading at all (a picture or an archive is not)."""
    return _kind(headers.get("content-type", "")) != "other"


def _kind(content_type: str) -> str:
    ct = content_type.split(";", 1)[0].strip().lower()
    if ct in ("text/html", "application/xhtml+xml", ""):
        return "html"
    if ct == "application/pdf":
        return "pdf"
    if ct.startswith("text/") or ct in ("application/json", "application/xml", "application/ld+json") \
            or ct.endswith("+json") or ct.endswith("+xml"):
        return "text"
    return "other"


def fetch(url: str, cfg: dict, *, max_bytes: int = 2_000_000, timeout: float = 20, https_only: bool = False,
          went: dict | None = None, same_host: bool = False, raw: bool = False) -> dict:
    """GET a page and give it as readable text.

    Returns ``{"url": final url, "status", "content_type", "title", "text", "truncated"}``, and ``"unread": True`` where ``text`` only
    says why the page was not read (a scanned PDF, a picture). Raises :class:`Blocked` for
    a URL or host that is refused (at any redirect; with ``https_only``, any hop that is not https) and :class:`Failed` for a request that did not work.
    ``went`` is :func:`_get`'s. ``same_host``: a redirect to another host is refused. ``raw``: a text of any kind is given as it was sent (an
    HTML page with its markup, nothing tidied), up to ``max_bytes``."""
    cfg = cfg or {}
    final, status, headers, body, truncated = _get(
        url, cfg, trusted=False, max_bytes=max_bytes, timeout=timeout,
        accept="text/html,application/xhtml+xml,text/plain,application/json,application/pdf;q=0.8,*/*;q=0.1",
        read_body=_reads, https_only=https_only, went=went, same_host=same_host)
    ctype = headers.get("content-type", "")
    kind = _kind(ctype)
    if not body and kind != "other":
        kind = "html"  # an empty page
    if (kind == "html" and not ctype.strip() and b"\x00" in body[:1024]
            and body[:2] not in (codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        kind = "other"  # no type given and binary: not text (a UTF-16 page with a byte-order mark is text)
    unread = False
    if kind == "pdf" or body[:5] == b"%PDF-":
        from nova import filetext  # the hub's own reader of a PDF's text layer (pypdf)
        text = filetext.text_of(body, "page.pdf", "application/pdf") if not truncated else None
        if text is None:
            unread = True
            text = "[a PDF, not read: " + ("it is longer than the size limit]" if truncated
                                           else "it has no text layer, or could not be opened]")
        elif (filetext.pdf_page_count(body) or 0) > filetext.MAX_PAGES:
            truncated = True  # its later pages were not read
        title = ""
    elif raw and kind in ("html", "text"):
        title, text = "", _decode(body, ctype)
    elif kind == "html":
        title, text = _html_text(_decode(body, ctype))
    elif kind == "text":
        title, text = "", _tidy(_decode(body, ctype)) if "json" not in ctype else _decode(body, ctype).strip()
    else:
        unread, title, text = True, "", f"[{ctype.split(';', 1)[0].strip() or 'unknown type'}: not text, not read]"
    if len(text) > (limit := max_bytes if raw else MAX_TEXT):
        text, truncated = text[:limit], True
    return {"url": final, "status": status, "content_type": ctype.split(";", 1)[0].strip().lower(),
            "title": title, "text": text, "truncated": truncated, **({"unread": True} if unread else {}),
            **({"size": len(body)} if raw else {}), **({"wait_until": until.strftime("%Y-%m-%dT%H:%M:%SZ")} if raw and (until := _wait_until(status, headers)) else {})}


def _wait_until(status: int, headers: dict):
    from .outside import _wait_until as said   # (one reading of what a service says about waiting)
    return said(status, headers)


# ------------------------------------------------------------------------------------------------- search
def _clean(text, limit: int) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()[:limit]


MAX_SILENT = 6         # search engines named among those that did not answer (the rest are counted)
SILENT_ROOM = 120      # characters their names and reasons may take in all


class Hits(list):
    """What a search found, and in ``silent`` the engines that did not answer it, in words ("" when every one did)."""
    silent = ""


def _silent(rows) -> str:
    """SearXNG's ``unresponsive_engines`` (a list of ``[name, reason]``) in words: "alpha (timeout), beta (CAPTCHA) and 2 more"; ""
    for none. The names and reasons are words from outside: letters, digits and a few marks, short, and few of them."""
    found = []
    for r in rows if isinstance(rows, (list, tuple)) else []:
        r = r if isinstance(r, (list, tuple)) else [r]
        name, why = ([re.sub(r"[^\w .:-]+", " ", _clean(x, 200)).strip()[:30].strip() for x in r[:2]] + ["", ""])[:2]
        found.append((name or "an engine without a name") + (f" ({why})" if why else ""))
    named: list[str] = []
    for one in found[:MAX_SILENT]:
        if named and len(", ".join([*named, one])) > SILENT_ROOM:
            break
        named.append(one)
    more = len(found) - len(named)
    return ", ".join(named) + (f" and {more} more" if more else "")


def search(query: str, cfg: dict, *, limit: int = 8) -> Hits:
    """Ask the organization's SearXNG instance. Returns ``[{"title", "url", "snippet"}]``, at most `limit`, with the engines that did
    not answer in ``silent`` (:class:`Hits`). Nothing found while an engine did not answer is a failure, not an answer: it says so."""
    cfg = cfg or {}
    s = cfg.get("search") or {}
    provider = str(s.get("provider") or "none").strip().lower()
    if provider == "none":
        raise Blocked("web search is not set up: the pack's [internet.search] provider is \"none\"")
    if provider != "searxng":
        raise Blocked(f"web search provider {provider!r} is not supported (use \"searxng\" or \"none\")")
    base = str(s.get("url") or "").strip()
    if not base:
        raise Blocked("web search has no address: the organization names none ([internet.search] url) and the server names none that "
                      "can be asked (NOVA_SEARCH_URL)")
    query = (query or "").strip()
    if not query:
        raise Failed("a search needs words to search for")
    parts = urlsplit(base)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise Blocked(f"the search url {base!r} is not an http(s) URL")
    url = base.rstrip("/").split("?", 1)[0] + "/search?" + urlencode({"q": query[:500], "format": "json"})
    # ``public``: an address typed on a page (Settings), so it is held to the address rule, https and its own host, as no file of the
    # organization's or the server's is; ``allow_domains`` names that one host, which waives only the port rule
    public = bool(s.get("public"))
    _final, status, _headers, body, _trunc = _get(
        url, {"allow_domains": [(parts.hostname or "").lower()]} if public else cfg, trusted=not public, https_only=public,
        same_host=public, max_bytes=2_000_000, timeout=20, accept="application/json")
    if status == 403:
        raise Failed("the search instance refused the JSON format: enable \"json\" under search.formats in its "
                     "settings.yml")
    if status != 200:
        raise Failed(f"the search instance answered {status}")
    try:
        data = json.loads(body.decode("utf-8", errors="replace"))
    except ValueError:
        raise Failed("the search instance did not answer with JSON") from None
    out = Hits()
    out.silent = _silent(data.get("unresponsive_engines")) if isinstance(data, dict) else ""
    cap = max(0, int(limit))
    for r in (data.get("results") or []) if isinstance(data, dict) else []:
        if not isinstance(r, dict):
            continue
        link = str(r.get("url") or "").strip()
        if len(out) >= cap:
            break
        if urlsplit(link).scheme not in ("http", "https"):
            continue
        out.append({"title": _clean(r.get("title"), 300), "url": link,
                    "snippet": _clean(r.get("content") or r.get("snippet"), 600)})
    if not out and cap and out.silent:
        raise Failed(f"this is not \"nothing found\": search engines did not answer: {out.silent}")
    return out
