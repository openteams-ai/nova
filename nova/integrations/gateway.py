"""Nova behind a cluster's gateway that signs people in with Keycloak: whether it is on, and who a request's token names.

``NOVA_AUTH=gateway`` turns it on (``deploy/helm/nova/README.md``, "One sign-in on a cluster"). The gateway sends a browser
to Keycloak, keeps the session, renews it, and passes the person's own **access token** on with every request, as
``Authorization: Bearer`` (Nebari: a ``NebariApp`` with ``enforceAtGateway`` and ``forwardAccessToken``). Nova's own
sign-in is then off, as in a Tapas app.

What a request says of a person is believed only from that token, checked here (``oidc.Verifier``): the realm's signature,
the issuer, the times, that it is an access token, and that it was made for the gateway's own client (``azp``). Its
audience is not asked: Keycloak writes ``account`` there, whichever client the token is for. So it does not matter
whether something else in the cluster can reach Nova past the gateway: it has no such token.

The gateway puts the token on every request a browser makes, one another site made it send too (its cookies say no
``SameSite``). So such a request is a page's, never an API caller's: it gets the checks a session cookie gets
(``App._bearer``). A ``nova_`` token is still an API caller's own. The gateway replaces an ``Authorization`` a client sends,
so those callers reach Nova inside the cluster, or on an address the gateway leaves open.

Settings:

* ``NOVA_OIDC_ISSUER``: the realm, exactly as its tokens name it (``iss``). MCP's too (``oidc.py``).
* ``NOVA_GATEWAY_CLIENT``: the gateway's client id at Keycloak (``azp``).
* ``NOVA_OIDC_JWKS_URL`` (optional): where the realm's keys are read, when Nova cannot reach the issuer's own address.
* ``NOVA_GATEWAY_OWNER`` (optional): the Keycloak username of the first owner of a fresh install.
* ``NOVA_GATEWAY_SIGN_OUT`` (optional): where signing out goes, ``/logout`` unless set (the gateway takes that address for
  itself: Nova never sees it)."""

from __future__ import annotations

import functools
import os
import re
import unicodedata

from . import oidc, tapas
from .oidc import Refused, StartupError

OWN_SETTINGS = ("NOVA_GATEWAY_CLIENT", "NOVA_GATEWAY_OWNER", "NOVA_GATEWAY_SIGN_OUT")
SIGN_OUT = "/logout"
READABLE = 20      # the longest readable part of a person's name, as Tapas makes it
GROUPS_MAX = 1000  # the most groups read from one token


def _set(name: str, env=None) -> str:
    env = os.environ if env is None else env
    return str(env.get(name, "")).strip()


def enabled(env=None) -> bool:
    """Whether a cluster's gateway signs people in with Keycloak (``NOVA_AUTH=gateway``)."""
    return _set("NOVA_AUTH", env).lower() == "gateway"


def signs_people_in(env=None) -> str:
    """Whether a gateway in front of Nova signs people in, and not Nova itself: the name people know it by (``Tapas``,
    or ``Keycloak`` behind a cluster's gateway), or "" when Nova's own sign-in is on. The one answer to that question:
    what is only Tapas's (the prefix, the disk, the anchors) asks ``tapas.enabled``."""
    return "Tapas" if tapas.enabled(env) else "Keycloak" if enabled(env) else ""


def owner_name(env=None) -> str:
    """``NOVA_GATEWAY_OWNER``: the Keycloak username of the first owner."""
    return _set("NOVA_GATEWAY_OWNER", env)


def sign_out(env=None) -> str:
    """Where signing out goes: the gateway's address for it."""
    return _set("NOVA_GATEWAY_SIGN_OUT", env) or SIGN_OUT


def config(env=None) -> oidc.Config:
    """What a page's token is checked against (``StartupError``: a setting is missing)."""
    issuer, client = _set("NOVA_OIDC_ISSUER", env), _set("NOVA_GATEWAY_CLIENT", env)
    missing = [k for k, v in (("NOVA_OIDC_ISSUER", issuer), ("NOVA_GATEWAY_CLIENT", client)) if not v]
    if missing:
        raise StartupError("NOVA_AUTH=gateway needs NOVA_OIDC_ISSUER (the Keycloak realm, as its tokens name it) and "
                           f"NOVA_GATEWAY_CLIENT (the gateway's client there). Not set: {', '.join(missing)}")
    return oidc.Config(issuer, "", (client,), "", _set("NOVA_OIDC_JWKS_URL", env),
                       clients_said="the gateway's (NOVA_GATEWAY_CLIENT)")


def check_start(env=None) -> None:
    """Refuse, in words, settings of who signs people in that Nova cannot run with."""
    said = _set("NOVA_AUTH", env)
    if said.lower() not in ("", "tapas", "gateway"):
        raise StartupError(f"NOVA_AUTH is {said!r}: it is tapas (Nova as a Tapas app), gateway (a cluster's gateway signs "
                           "people in with Keycloak), or not set (Nova's own sign-in)")
    if not enabled(env):
        given = [k for k in OWN_SETTINGS if _set(k, env)]
        if given:
            raise StartupError(f"{', '.join(given)}: only for NOVA_AUTH=gateway, which is not set. Set it, or take "
                               f"{'them' if len(given) > 1 else 'it'} out")
        return
    client = config(env).clients[0]
    if _set("KEYCLOAK_URL", env):
        raise StartupError("NOVA_AUTH=gateway and KEYCLOAK_URL are two ways to read a Keycloak token, and the second "
                           "takes a username for a member's id: take KEYCLOAK_URL out")
    if client in [c.strip() for c in _set("NOVA_MODEL_CLIENTS", env).split(",")]:
        raise StartupError(f"NOVA_MODEL_CLIENTS lists {client}, the gateway's client (NOVA_GATEWAY_CLIENT): a person's "
                           "page sign-in would then also be a model's token. Give the models a client of their own")
    if not re.match(r"/(?![/\\])|https?://", sign_out(env)):
        raise StartupError("NOVA_GATEWAY_SIGN_OUT is an address of the gateway's: a path such as /logout, or one that "
                           "starts with https://")


# ------------------------------------------------------------------------------------------ the token
@functools.lru_cache(maxsize=8)
def _verifier(conf: oidc.Config) -> oidc.Verifier:
    return oidc.Verifier(conf)


def verifier(env=None) -> oidc.Verifier:
    """The checker for the settings, one for the whole process, so the realm's keys are read once."""
    return _verifier(config(env))


def token(authorization) -> str:
    """The gateway's token in an ``Authorization`` header's value, or "": a bearer that is not one of Nova's own
    (``nova_...``), which is an API caller's."""
    auth = str(authorization or "")
    tok = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
    return "" if tok.startswith("nova_") else tok


def verified(authorization, env=None) -> dict:
    """The claims of the gateway's token in an ``Authorization`` header's value, or :class:`Refused` with why."""
    tok = token(authorization)
    if not tok:
        raise Refused("the gateway passed no sign-in on (on Nebari: forwardAccessToken in the NebariApp)")
    claims = verifier(env).verify(tok)
    if claims.get("typ") != "Bearer":  # an ID token names the same client, and travels in addresses at sign-out
        raise Refused("this is not an access token")
    if str(claims.get("preferred_username") or "").startswith("service-account-"):
        raise Refused("the token is a program's own, and only people sign in on the pages")
    return claims


# ------------------------------------------------------------------------------------------ the person
def _said(claims: dict, name: str) -> str:
    value = claims.get(name)
    return tapas.shown(value) if isinstance(value, str) else ""


def _readable(username: str) -> str:
    """The readable part of a person's name, as Tapas makes it (its ``internal/naming/naming.go``)."""
    text = "".join(ch for ch in unicodedata.normalize("NFKD", username.lower()) if ord(ch) < 128)
    return re.sub(r"[^a-z0-9]+", "-", text).strip("-")[:READABLE].rstrip("-") or "u"


def viewer(claims: dict) -> tapas.Viewer:
    """The person checked claims name. Their name here (``id``) has the form Tapas gives one, from the same hash of
    ``iss`` and ``sub``, so whoever comes in both ways is one person. An email Keycloak has not verified is left out.
    ``groups`` are as the token writes them (Keycloak's full paths, ``/finance/analysts``)."""
    user = _said(claims, "preferred_username")
    listed = claims.get("groups")
    groups = tuple(g for g in (listed if isinstance(listed, list) else [])[:GROUPS_MAX]
                   if isinstance(g, str) and g and tapas.shown(g) == g)  # one it cannot show whole is no group, not another
    return tapas.Viewer(f"{_readable(user)}-{subject_hash(claims)[:8]}", user,
                        _said(claims, "email") if claims.get("email_verified") is True else "",
                        _said(claims, "name"), groups)


def subject_hash(claims: dict) -> str:
    """The whole hash of who checked claims name."""
    return tapas.subject_hash(claims["iss"], claims["sub"])
