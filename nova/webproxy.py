"""The way out through a web proxy, where the deployment names one.

A cluster may reach the web only through a proxy, and a site may refuse the cluster's own network. The deployment names
the proxy the standard way, and nothing in an overlay, a module or a record can:

    HTTPS_PROXY   for https addresses          HTTP_PROXY   for http addresses
    NO_PROXY      hosts reached directly: names and domains, comma separated (``.svc,keycloak.example.org``), ``*`` for all

They are read as Python's own ``urllib`` reads them (either case, the lower one first; no address ranges in ``NO_PROXY``),
because Nova's other calls are made with it and one server has one answer to "does this host go by the proxy".

It is an HTTP proxy (``http://[user:password@]host:port``) asked with ``CONNECT``: a plain tunnel, so TLS is with the real
host, its certificate is checked as ever, and the proxy sees an address and no more. A SOCKS proxy needs a bridge beside
Nova that speaks HTTP; it is refused here in words. The caller says what to connect to. :mod:`nova.internet` hands over the
*address it checked*, never the name, so the proxy looks nothing up and a name that changes its answer gains nothing.

The proxy's own address is the installer's and may be a private one. Its user name and password are in no message.
"""

from __future__ import annotations

import base64
import re
import socket
import time
from urllib.parse import unquote, urlsplit
from urllib.request import getproxies_environment, proxy_bypass_environment

MAX_HEAD = 16_384  # bytes of the proxy's answer to CONNECT


class ProxyError(OSError):
    """The proxy is set wrong, did not answer, or refused. Its words are Nova's own and hold nothing secret."""


class Proxy:
    def __init__(self, host: str, port: int, auth: str = ""):
        self.host, self.port, self._auth = host, port, auth

    def __str__(self) -> str:
        return f"{self.host}:{self.port}"

    def connect(self, timeout: float) -> socket.socket:
        """A socket to the proxy itself, with nothing asked of it yet."""
        try:
            return socket.create_connection((self.host, self.port), timeout=timeout)
        except OSError as exc:
            raise ProxyError(f"the web proxy {self} did not answer ({type(exc).__name__})") from None

    def open(self, sock: socket.socket, host: str, port: int) -> None:
        """Ask the proxy, on ``sock``, for a tunnel to ``host`` (an address or a name). The whole exchange has the socket's
        own timeout; after it the socket speaks to ``host``."""
        idle = sock.gettimeout()
        end = None if idle is None else time.monotonic() + idle
        to = f"[{host}]:{port}" if ":" in host else f"{host}:{port}"
        ask = f"CONNECT {to} HTTP/1.1\r\nHost: {to}\r\n" + (f"Proxy-Authorization: Basic {self._auth}\r\n" if self._auth else "") + "\r\n"
        head = b""
        try:
            sock.sendall(ask.encode("ascii"))
            while not head.endswith(b"\r\n\r\n"):  # a byte at a time: what follows the head is the host's, not ours to take
                if end is not None:
                    if (left := end - time.monotonic()) <= 0:
                        raise TimeoutError
                    sock.settimeout(left)
                got = sock.recv(1)
                if not got or len(head) >= MAX_HEAD:
                    raise ProxyError(f"the web proxy {self} did not answer as an HTTP proxy does")
                head += got
            sock.settimeout(idle)
        except ProxyError:
            raise
        except OSError as exc:
            raise ProxyError(f"the web proxy {self} did not answer ({type(exc).__name__})") from None
        said = re.match(rb"HTTP/1\.[01] (\d{3})(?: |\r)", head)
        if said is None:
            raise ProxyError(f"the web proxy {self} did not answer as an HTTP proxy does")
        if not 200 <= int(said[1]) < 300:
            raise ProxyError(f"the web proxy {self} refused the connection (HTTP {int(said[1])})")

    def dial(self, host: str, port: int, timeout: float) -> socket.socket:
        """A socket that speaks to ``host`` through the proxy."""
        sock = self.connect(timeout)
        try:
            self.open(sock, host, port)
        except BaseException:
            sock.close()
            raise
        return sock


def named(scheme: str, host: str, port: int) -> Proxy | None:
    """The proxy the deployment names for this host, or None: it is reached directly."""
    proxies = getproxies_environment()
    value = str(proxies.get(scheme) or "").strip()
    if not value or proxy_bypass_environment(f"{host}:{port}", proxies):
        return None
    var = f"{scheme.upper()}_PROXY"
    try:
        parts = urlsplit(value if "://" in value else f"http://{value}")
        where, at = parts.hostname, parts.port or 80
    except ValueError:
        where, at = None, 0
    if not where:
        raise ProxyError(f"{var} is not the address of a proxy (http://host:port)")
    if parts.scheme.lower() != "http":
        raise ProxyError(f"{var} names a proxy Nova cannot speak to: an HTTP proxy is needed (http://host:port), and a bridge that "
                         "speaks HTTP in front of a SOCKS one")
    auth = ""
    if parts.username is not None:
        auth = base64.b64encode(f"{unquote(parts.username)}:{unquote(parts.password or '')}".encode()).decode()
    return Proxy(where, at, auth)
