"""Access tokens from the organization's OpenID Connect provider (Keycloak, say), for MCP (``nova.web.mcp_pages``) and,
where a cluster's gateway signs people in, for the pages (``nova.integrations.gateway``: its own client, its own config).

A token is checked here, against the provider's published keys (its JWKS), with no call to the provider per request and
no client of Nova's own in it: an RS256 signature, the issuer (compared exactly), the audience that names Nova, the
times, and the client the token was made for, which must be one listed. Who it is for is the hub's to find
(``Hub.member_by_tapas_hash``).

For MCP, set by the environment, all four or none (behind a cluster's gateway the issuer may stand alone: it is the
gateway's too):

* ``NOVA_OIDC_ISSUER``: the provider, exactly as its tokens name it (``iss``).
* ``NOVA_MCP_AUDIENCE``: the name a token's ``aud`` must hold.
* ``NOVA_MODEL_CLIENTS``: the client ids (``azp``) accepted, separated by commas.
* ``NOVA_MCP_RESOURCE``: Nova's MCP address, exactly as it is registered with the client: the one that ends
  ``/mcp/all``, for every server.

``NOVA_OIDC_JWKS_URL`` (optional): where the keys are read from, when Nova cannot reach the issuer's own address.
Without it, the address is the ``jwks_uri`` of the issuer's OpenID metadata. The keys are kept, and read again when a
token names one that is not among them, at most once a minute.
"""

from __future__ import annotations

import base64
import http.client
import json
import os
import sys
import threading
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import timedelta

from .. import clock
from .rsa import PublicKey, rsa_verify

SETTINGS = ("NOVA_OIDC_ISSUER", "NOVA_MCP_AUDIENCE", "NOVA_MODEL_CLIENTS", "NOVA_MCP_RESOURCE")
METADATA_PATH = "/.well-known/oauth-protected-resource"  # RFC 9728
LEEWAY = 60  # seconds the two clocks may differ
REFETCH_AFTER = timedelta(seconds=60)  # the soonest the keys are asked for again
TIMEOUT = 10


class StartupError(Exception):
    """A setting Nova will not start with, said in words."""


class Refused(Exception):
    """A token Nova does not accept, and why."""


@dataclass(frozen=True)
class Config:
    issuer: str
    audience: str
    clients: tuple[str, ...]
    resource: str
    jwks_url: str = ""
    clients_said: str = "one of NOVA_MODEL_CLIENTS"  # what ``clients`` are, for a refusal

    @property
    def metadata_url(self) -> str:
        """Where this Nova says who may sign people in to it: at the root of its MCP address's host."""
        u = urllib.parse.urlsplit(self.resource)
        return f"{u.scheme}://{u.netloc}{METADATA_PATH}"

    def metadata(self) -> dict:
        return {"resource": self.resource, "authorization_servers": [self.issuer],
                "bearer_methods_supported": ["header"]}


def config(env=None) -> Config | None:
    """The settings, or None when none of them is set. Some set and others not is refused."""
    env = os.environ if env is None else env
    got = {k: str(env.get(k, "")).strip() for k in SETTINGS}
    clients = tuple(c.strip() for c in got["NOVA_MODEL_CLIENTS"].split(",") if c.strip())
    missing = [k for k in SETTINGS if not (clients if k == "NOVA_MODEL_CLIENTS" else got[k])]
    from . import gateway
    if len(missing) == len(SETTINGS) or (gateway.enabled(env) and missing == list(SETTINGS[1:])):
        return None  # (the issuer alone, there, is for the pages)
    if missing:
        raise StartupError(f"sign-in for MCP needs {', '.join(SETTINGS)}: all of them or none. Not set: "
                           f"{', '.join(missing)}")
    resource = urllib.parse.urlsplit(got["NOVA_MCP_RESOURCE"])
    if resource.scheme not in ("http", "https") or not resource.netloc:
        raise StartupError("NOVA_MCP_RESOURCE is Nova's MCP address, starting with http:// or https://")
    return Config(got["NOVA_OIDC_ISSUER"], got["NOVA_MCP_AUDIENCE"], clients, got["NOVA_MCP_RESOURCE"],
                  str(env.get("NOVA_OIDC_JWKS_URL", "")).strip())


def fetch_json(url: str) -> dict:
    """A JSON document from the provider."""
    if urllib.parse.urlsplit(url).scheme not in ("http", "https"):
        raise ValueError("not an http or https address")
    req = urllib.request.Request(url, headers={"Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
        out = json.loads(resp.read())
    if not isinstance(out, dict):
        raise ValueError("not a JSON object")
    return out


def _bytes(part: str) -> bytes:
    """Base64url without padding, as a JWT writes it."""
    return base64.urlsafe_b64decode(part + "=" * (-len(part) % 4))


def _object(part: str) -> dict:
    out = json.loads(_bytes(part))
    if not isinstance(out, dict):
        raise ValueError("not a JSON object")
    return out


def _keys(jwks: dict) -> dict[str, PublicKey]:
    """The RSA signing keys of a JWKS, by their ``kid``. A key for anything else is left out."""
    out = {}
    listed = jwks.get("keys")
    for k in listed if isinstance(listed, list) else []:
        if not (isinstance(k, dict) and k.get("kty") == "RSA" and k.get("use", "sig") == "sig"
                and k.get("alg", "RS256") == "RS256" and isinstance(k.get("kid"), str)):
            continue
        try:
            out[k["kid"]] = PublicKey(int.from_bytes(_bytes(k["n"]), "big"), int.from_bytes(_bytes(k["e"]), "big"))
        except (KeyError, TypeError, ValueError):
            continue
    return out


class Verifier:
    """Checks tokens against one provider's keys, which it keeps."""

    def __init__(self, conf: Config):
        self.config = conf
        self._keys: dict[str, PublicKey] = {}
        self._asked = None  # when the keys were last asked for
        self._lock = threading.Lock()

    def _key(self, kid: str) -> PublicKey:
        with self._lock:
            now = clock.real()
            if kid not in self._keys and (self._asked is None or now - self._asked >= REFETCH_AFTER):
                self._asked = now
                try:
                    url = self.config.jwks_url or str(fetch_json(
                        self.config.issuer.rstrip("/") + "/.well-known/openid-configuration").get("jwks_uri") or "")
                    self._keys = _keys(fetch_json(url))
                except (OSError, ValueError, http.client.HTTPException) as exc:  # the kept keys stay
                    print(f"nova: the sign-in provider's keys could not be read: {exc}", file=sys.stderr, flush=True)
            if kid not in self._keys:
                raise Refused("the token is signed with a key the sign-in provider does not publish (or its keys "
                              "could not be read)")
            return self._keys[kid]

    def verify(self, token: str) -> dict:
        """The claims of a token Nova accepts, or :class:`Refused` with why."""
        try:
            head, body, sig = token.split(".")
            signed = f"{head}.{body}".encode("ascii")
            header, signature = _object(head), base64.b64encode(_bytes(sig)).decode()
        except (ValueError, RecursionError):
            raise Refused("this is not a token Nova can read") from None
        if header.get("alg") != "RS256":
            raise Refused("the token must be signed with RS256")
        if not isinstance(header.get("kid"), str):
            raise Refused("the token names no signing key (kid)")
        if not rsa_verify(self._key(header["kid"]), signed, signature):
            raise Refused("the token's signature is not the sign-in provider's")
        try:
            claims = _object(body)
        except (ValueError, RecursionError):
            raise Refused("this is not a token Nova can read") from None
        self._check(claims)
        return claims

    def _check(self, claims: dict) -> None:
        conf, now = self.config, clock.real().timestamp()
        if claims.get("iss") != conf.issuer:
            raise Refused("the token is from another issuer")
        aud = claims.get("aud")  # none is asked for the pages: Keycloak's says "account", whichever client it is for
        if conf.audience and conf.audience not in (aud if isinstance(aud, list) else [aud]):
            raise Refused(f"the token is not for this Nova: its audience does not name {conf.audience}")
        exp, nbf = claims.get("exp"), claims.get("nbf", 0)
        if not isinstance(exp, (int, float)) or not isinstance(nbf, (int, float)):
            raise Refused("the token does not say when it is good for")
        if now >= exp + LEEWAY:
            raise Refused("the token has expired")
        if now < nbf - LEEWAY:
            raise Refused("the token is not good yet")
        if claims.get("typ", "Bearer") != "Bearer":
            raise Refused("this is not an access token")
        if claims.get("azp") not in conf.clients:
            raise Refused(f"the token was made for a client that is not {conf.clients_said}")
        if not isinstance(claims.get("sub"), str) or not claims["sub"]:
            raise Refused("the token does not say whose it is (no sub): the sign-in provider's OAuth client needs the "
                          "basic client scope")
