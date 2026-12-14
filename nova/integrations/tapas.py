"""Nova as a Tapas app: whether it is on, and where the app is.

``NOVA_AUTH=tapas`` turns it on (``docs/plans/nova-in-tapas.md``, Phase 3). Tapas's gateway signs people in and names
them in ``X-Tapas-*`` headers, and Nova's own sign-in is off. ``NOVA_PUBLIC_URL`` is the app's address as Tapas gives it
(the app's ``status.url``). Its path is the prefix the gateway serves the app under in path mode, and it is empty in
subdomain mode."""

from __future__ import annotations

import hashlib
import os
import re
import secrets
import sys
import urllib.parse
from dataclasses import dataclass
from pathlib import Path


def enabled(env=None) -> bool:
    """Whether Nova runs as a Tapas app (``NOVA_AUTH=tapas``)."""
    env = os.environ if env is None else env
    return str(env.get("NOVA_AUTH", "")).strip().lower() == "tapas"


def public_url(env=None) -> str:
    """The app's address (``NOVA_PUBLIC_URL``), or "" when it is not set."""
    env = os.environ if env is None else env
    return str(env.get("NOVA_PUBLIC_URL", "")).strip()


def expected_prefix(env=None) -> str:
    """The path of ``NOVA_PUBLIC_URL`` with no slash at the end: what the gateway sends as ``X-Forwarded-Prefix`` in
    path mode (``/u/<owner>/<app>``). "" when the app is at the root of its host (subdomain mode) or no address is set."""
    return urllib.parse.urlsplit(public_url(env)).path.rstrip("/")


# ------------------------------------------------------------------------------------------ the self-check's token
SELFCHECK_HEADER = "x-nova-selfcheck"
SELFCHECK_TOKEN_FILE = "selfcheck.token"


def selfcheck_token_path(state_dir) -> Path:
    return Path(state_dir) / SELFCHECK_TOKEN_FILE


def make_selfcheck_token(state_dir) -> str:
    """A new random token for this start of ``nova serve``, written to a file in the state folder that only this user
    can read (0600, replaced whole). Nova's own processes (the self-check) read it and send it with their request to
    ``/api/selfcheck``; nothing else knows it. Returns it, for the server to compare against."""
    token = secrets.token_urlsafe(32)
    path = selfcheck_token_path(state_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".{os.getpid()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.fchmod(fd, 0o600)
        os.write(fd, token.encode())
    finally:
        os.close(fd)
    os.replace(tmp, path)
    return token


def read_selfcheck_token(state_dir) -> str:
    """The token this start wrote, or "" when there is none (or it cannot be read)."""
    try:
        return selfcheck_token_path(state_dir).read_text().strip()
    except OSError:
        return ""


# ------------------------------------------------------------------------------------------ the viewer
_NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,126}")  # a Tapas name: lower-case letters, digits and dashes
_HEX = re.compile(r"[0-9a-f]{8,64}")
SHOWN = 200  # the longest a display value is kept


def is_name(text: str) -> bool:
    """Whether ``text`` has the shape of a Tapas name: one that has not can never sign anyone in."""
    return bool(_NAME.fullmatch(text))


@dataclass(frozen=True)
class Viewer:
    """The person Tapas's gateway says is looking: ``id`` is their Tapas name (the key); the rest is for display."""
    id: str
    user: str = ""
    email: str = ""
    name: str = ""
    groups: tuple = ()


def decode(value) -> str:
    """A header value as Tapas wrote it (percent-encoded UTF-8), with no control characters, cut to ``SHOWN``."""
    text = urllib.parse.unquote(str(value or ""), errors="replace")
    return "".join(ch for ch in text if ch.isprintable() or ch == " ").strip()[:SHOWN]


def viewer(headers: dict) -> Viewer | None:
    """Who the headers name (``headers`` has lower-case keys), or None when nobody is signed in, or ``X-Tapas-Id`` is
    not a name Tapas makes. Only Tapas's gateway reaches the app, and it drops the browser's own ``X-Tapas-*``."""
    tid = decode(headers.get("x-tapas-id"))
    if not _NAME.fullmatch(tid):
        return None
    groups = tuple(g for g in (decode(x) for x in str(headers.get("x-tapas-groups", "")).split(",")) if g)
    return Viewer(tid, decode(headers.get("x-tapas-user")), decode(headers.get("x-tapas-email")),
                  decode(headers.get("x-tapas-name")), groups)


# ------------------------------------------------------------------------------------------ the same person over MCP
def subject_hash(issuer: str, subject: str) -> str:
    """The hex SHA-256 of ``issuer``, a newline and ``subject``: what Tapas puts the start of on a person's name
    (``<readable part>-<hex>``, Tapas ``internal/naming/naming.go``)."""
    return hashlib.sha256(f"{issuer}\n{subject}".encode()).hexdigest()


def hex_part(tapas_name: str) -> str:
    """The hex at the end of a Tapas name (``alice-1a2b3c4d`` gives ``1a2b3c4d``), or "" when it has none."""
    tail = str(tapas_name or "").rpartition("-")[2]
    return tail if _HEX.fullmatch(tail) and len(tail) % 2 == 0 else ""


# ------------------------------------------------------------------------------------------ settings
def owner_name(env=None) -> str:
    """``NOVA_TAPAS_OWNER``: the Tapas name of the first owner."""
    env = os.environ if env is None else env
    return str(env.get("NOVA_TAPAS_OWNER", "")).strip()


def picker_enabled(env=None) -> bool:
    """``NOVA_DEMO_PICKER=1``: a viewer picks which of a demo's people they act as."""
    env = os.environ if env is None else env
    return str(env.get("NOVA_DEMO_PICKER", "")).strip().lower() in ("1", "true", "yes", "on")


def shared_origin_ok(env=None) -> bool:
    """``NOVA_SHARED_ORIGIN_OK=1``: a hub that is not a demo may be served in path mode, where every app on the host
    shares one origin. For test apps (the twin's ``nova-signin``) only."""
    env = os.environ if env is None else env
    return str(env.get("NOVA_SHARED_ORIGIN_OK", "")).strip() == "1"


class StartupError(Exception):
    """A setting Nova will not start with, said in words."""


def check_start(hub, env=None, *, serving: bool = True) -> None:
    """Refuse a Tapas setting Nova cannot run with. The demo picker is for a hub made with ``--demo`` only, and works
    only in Tapas mode. ``serving``: also that ``NOVA_PUBLIC_URL`` is set, as ``nova serve`` needs (the app's prefix and
    the links that leave a page come from it), and that a hub that is not a demo is not served in path mode: there every
    app on the host shares one origin, so another app's page can act in Nova as whoever opens it. That is accepted for
    demo data only (``docs/plans/nova-in-tapas.md``); ``NOVA_SHARED_ORIGIN_OK=1`` waives it for a test app. The hub is
    asked whether it is a demo here, at serve start, and an unknown hub (None) is not served in path mode either."""
    if picker_enabled(env):
        if not enabled(env):
            raise StartupError("NOVA_DEMO_PICKER needs NOVA_AUTH=tapas: the picker lists a demo's people to the viewer "
                               "Tapas signed in")
        if hub is not None and not hub.is_demo():
            raise StartupError("NOVA_DEMO_PICKER is set, but this organization was not made with `nova init --demo`: "
                               "the picker lets anyone act as anyone, so only a demo takes it")
    if not enabled(env):
        return
    if serving and not public_url(env):
        raise StartupError("NOVA_AUTH=tapas needs NOVA_PUBLIC_URL, the app's address as Tapas gives it (the app's "
                           "status.url): its path is the prefix Nova puts on its links, and notices link to it")
    if serving and expected_prefix(env) and not (hub is not None and hub.is_demo()):
        if not shared_origin_ok(env):
            raise StartupError(
                f"NOVA_PUBLIC_URL has a path ({expected_prefix(env)}), so every app on that host shares Nova's origin "
                "and another app's page could act in Nova as whoever opens it. Only a demo (`nova init --demo`) accepts "
                "that. Serve this organization from its own subdomain (no path in NOVA_PUBLIC_URL), or, for a test "
                "app that holds no real data, set NOVA_SHARED_ORIGIN_OK=1")
        print("nova: NOVA_SHARED_ORIGIN_OK=1: serving an organization that is not a demo in path mode, where other "
              "apps on the host share its origin. Only for test apps with no real data.", file=sys.stderr, flush=True)
