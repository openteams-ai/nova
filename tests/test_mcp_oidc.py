"""MCP with an access token of the organization's sign-in provider (``nova/integrations/oidc.py``): a listed client, a
model, acting for the person the token names, admitted by the same server, member and client checks as a member's token.

The provider is a stub: one RSA key made here, its keys served by a patched ``oidc.fetch_json``, its tokens signed here."""

import base64
import hashlib
import json
import random
from contextlib import contextmanager
from datetime import timedelta

import pytest

from conftest import M
from nova import acting, cli, clock, mcp
from nova.integrations import oidc, tapas
from nova.web.server import App
from test_mcp import enable, token

ISS = "https://id.example.org/realms/team"
AUD = "nova"
CLIENT = "tapas-chat"
RESOURCE = "http://nova.team.svc:8200/mcp/all"
METADATA = "http://nova.team.svc:8200/.well-known/oauth-protected-resource"
KEYS_AT = ISS + "/protocol/openid-connect/certs"
ENV = {"NOVA_OIDC_ISSUER": ISS, "NOVA_MCP_AUDIENCE": AUD, "NOVA_MODEL_CLIENTS": f"other-client, {CLIENT}",
       "NOVA_MCP_RESOURCE": RESOURCE}


# ------------------------------------------------------------------------------------------ a provider of our own
def _prime(rng: random.Random, bits: int) -> int:
    while True:
        n = rng.getrandbits(bits) | (1 << (bits - 1)) | (1 << (bits - 2)) | 1
        d, r = n - 1, 0
        while d % 2 == 0:
            d, r = d // 2, r + 1
        for a in (2, 3, 5, 7, 11, 13, 17, 19, 23, 29, 31, 37):
            x = pow(a, d, n)
            if x in (1, n - 1):
                continue
            for _ in range(r - 1):
                x = x * x % n
                if x == n - 1:
                    break
            else:
                break
        else:
            return n


class Key:
    """A small RSA key, the same on every run (a test key, never a secret)."""

    def __init__(self, seed: int, kid: str):
        rng, self.e, self.kid = random.Random(seed), 65537, kid
        while True:
            p, q = _prime(rng, 512), _prime(rng, 512)
            phi = (p - 1) * (q - 1)
            if p != q and phi % self.e:
                break
        self.n, self.d = p * q, pow(self.e, -1, phi)

    def sign(self, message: bytes) -> bytes:
        k = (self.n.bit_length() + 7) // 8
        t = bytes.fromhex("3031300d060960864801650304020105000420") + hashlib.sha256(message).digest()
        em = b"\x00\x01" + b"\xff" * (k - len(t) - 3) + b"\x00" + t
        return pow(int.from_bytes(em, "big"), self.d, self.n).to_bytes(k, "big")

    def jwk(self, **more) -> dict:
        def num(x):
            return b64(x.to_bytes((x.bit_length() + 7) // 8, "big"))
        return {"kty": "RSA", "use": "sig", "alg": "RS256", "kid": self.kid, "n": num(self.n), "e": num(self.e), **more}


KEY, OTHER, ENC = Key(1, "k1"), Key(2, "k2"), Key(3, "enc")


def b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def jwt(claims: dict, key: Key = KEY, *, header: dict | None = None, signature: bytes | None = None) -> str:
    head = {"alg": "RS256", "typ": "JWT", "kid": key.kid, **(header or {})}
    signed = f"{b64(json.dumps(head).encode())}.{b64(json.dumps(claims).encode())}"
    return f"{signed}.{b64(key.sign(signed.encode()) if signature is None else signature)}"


def claims(**more) -> dict:
    """What the provider puts in jo's token. A value of None takes the claim out."""
    now = int(clock.real().timestamp())
    out = {"iss": ISS, "aud": AUD, "azp": CLIENT, "sub": "sub-jo", "typ": "Bearer", "iat": now, "exp": now + 300,
           **more}
    return {k: v for k, v in out.items() if v is not None}


class Provider:
    def __init__(self):
        self.keys = [KEY.jwk(), ENC.jwk(use="enc", alg="RSA-OAEP")]
        self.asked: list[str] = []
        self.down = False

    def fetch(self, url: str) -> dict:
        self.asked.append(url)
        if self.down:
            raise OSError("connection refused")
        if url == ISS + "/.well-known/openid-configuration":
            return {"issuer": ISS, "jwks_uri": KEYS_AT}
        return {"keys": list(self.keys)}


def tapas_name(readable: str, sub: str) -> str:
    return f"{readable}-{tapas.subject_hash(ISS, sub)[:8]}"


@pytest.fixture
def provider(monkeypatch):
    p = Provider()
    monkeypatch.setattr(oidc, "fetch_json", p.fetch)
    for k, v in ENV.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("NOVA_OIDC_JWKS_URL", raising=False)
    return p


def open_to(hub, *clients):
    """The organization's server is on for every role, with these clients attested; jo is a Tapas person."""
    enable(hub, "organization", clients=[{"name": c, "runs_in": mcp.residency(hub)} for c in clients or (CLIENT,)])
    hub.db.members.set("jo", {"external_id": tapas_name("jo", "sub-jo")})


@pytest.fixture
def app(hub, provider, frozen_clock):
    open_to(hub)
    return App(hub)


def rpc(app, tok, method="ping", params=None, *, sid="organization", headers=None):
    h = {"content-type": "application/json", "accept": "application/json", **(headers or {})}
    if tok:
        h["authorization"] = f"Bearer {tok}"
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}).encode()
    status, out, payload = app.handle("POST", f"/mcp/{sid}", h, body)
    return status, out, json.loads(payload)


def events(hub, action):
    return [e for e in hub.track.list(limit=500) if e["action"] == action]


def later(monkeypatch, seconds):
    then = clock.real() + timedelta(seconds=seconds)
    monkeypatch.setattr(clock, "real", lambda: then)


# ------------------------------------------------------------------------------------------ let in
def test_a_good_token_gets_in_as_the_person_it_names_and_the_track_says_which_client(hub, app):
    tok = jwt(claims())
    status, out, got = rpc(app, tok, "initialize", {"protocolVersion": mcp.LATEST})
    assert status == 200 and got["result"]["serverInfo"]["name"] == "nova-organization"
    session = {"mcp-session-id": out["Mcp-Session-Id"]}
    status, _, got = rpc(app, tok, "tools/list", headers=session)
    assert status == 200 and got["result"]["tools"]
    connected = events(hub, "mcp.connected")[0]
    assert connected["actor"] == "jo"
    assert connected["data"]["client"] == {"name": CLIENT, "runs_in": mcp.residency(hub)}
    who = "\n".join(("oidc", ISS, "sub-jo", CLIENT))
    assert connected["data"]["credential"] == hashlib.sha256(who.encode()).hexdigest()[:12]


def test_the_request_runs_as_a_model_acting_for_the_person(hub, app, monkeypatch):
    seen, handled, real = [], [], mcp.handle

    @contextmanager
    def acting_for(h, member, client):
        seen.append((member["id"], client))
        yield {**member, "acting_model": client}

    def handle(h, sid, member, msg, **kw):
        handled.append(member.get("acting_model"))
        return real(h, sid, member, msg, **kw)
    monkeypatch.setattr(acting, "acting_for", acting_for)
    monkeypatch.setattr(mcp, "handle", handle)
    assert rpc(app, jwt(claims()))[0] == 200
    assert seen == [("jo", CLIENT)] and handled == [CLIENT]
    assert rpc(app, token(hub, "jo", ["organization"], client=CLIENT))[0] == 200
    assert len(seen) == 1 and handled == [CLIENT, None]  # a member's own token is no model acting for them


def test_server_discover_is_answered_as_a_method_nova_does_not_have(app):
    status, _, got = rpc(app, jwt(claims()), "server/discover")
    assert status == 200 and got["error"]["code"] == mcp.METHOD_NOT_FOUND


ACCEPTED = {
    "audience-in-a-list": lambda now: claims(aud=["account", AUD]),
    "no-typ": lambda now: claims(typ=None),
    "expired-within-leeway": lambda now: claims(exp=now - 59),
    "early-within-leeway": lambda now: claims(nbf=now + 59),
}


@pytest.mark.parametrize("case", list(ACCEPTED))
def test_what_is_accepted(app, case):
    assert rpc(app, jwt(ACCEPTED[case](int(clock.real().timestamp()))))[0] == 200


# ------------------------------------------------------------------------------------------ refused: the token
def _tampered() -> str:
    head, _, sig = jwt(claims()).split(".")
    return f"{head}.{b64(json.dumps(claims(sub='sub-amara')).encode())}.{sig}"


def _at(**offsets) -> str:
    now = int(clock.real().timestamp())
    return jwt(claims(**{k: now + v for k, v in offsets.items()}))


BAD = {
    "another-key": (lambda: jwt(claims(), OTHER, header={"kid": KEY.kid}), "signature"),
    "tampered-claims": (_tampered, "signature"),
    "encryption-key": (lambda: jwt(claims(), ENC), "does not publish"),
    "wrong-issuer": (lambda: jwt(claims(iss="https://id.example.org/realms/other")), "another issuer"),
    "issuer-with-a-slash": (lambda: jwt(claims(iss=ISS + "/")), "another issuer"),
    "wrong-audience": (lambda: jwt(claims(aud=["account"])), "audience"),
    "audience-only-part": (lambda: jwt(claims(aud="nova-other")), "audience"),
    "expired": (lambda: _at(exp=-60), "expired"),
    "not-yet": (lambda: _at(nbf=61), "not good yet"),
    "no-expiry": (lambda: jwt(claims(exp=None)), "when it is good for"),
    "alg-none": (lambda: jwt(claims(), header={"alg": "none"}, signature=b""), "RS256"),
    "alg-hs256": (lambda: jwt(claims(), header={"alg": "HS256"}), "RS256"),
    "no-kid": (lambda: jwt(claims(), header={"kid": None}), "no signing key"),
    "id-token": (lambda: jwt(claims(typ="ID")), "not an access token"),
    "client-not-listed": (lambda: jwt(claims(azp="browser-app")), "NOVA_MODEL_CLIENTS"),
    "no-sub": (lambda: jwt(claims(sub=None)), "basic client scope"),
    "not-a-token": (lambda: "abc.def", "can read"),
    "not-json": (lambda: f"{b64(b'[1]')}.{b64(b'[1]')}.{b64(b'x')}", "can read"),
}


@pytest.mark.parametrize("bad", list(BAD))
def test_a_bad_token_is_401_saying_why_and_where_to_sign_in(hub, app, bad):
    make, words = BAD[bad]
    status, out, got = rpc(app, make(), "initialize")
    assert status == 401 and words in got["error"]["message"], got
    assert out["WWW-Authenticate"] == f'Bearer resource_metadata="{METADATA}"'
    assert not events(hub, "mcp.connected")


def test_no_token_is_401_saying_where_to_sign_in(app):
    status, out, _ = rpc(app, None)
    assert status == 401 and out["WWW-Authenticate"] == f'Bearer resource_metadata="{METADATA}"'


# ------------------------------------------------------------------------------------------ the keys
def test_an_unknown_key_is_looked_for_once_and_then_not_for_a_minute(app, provider, monkeypatch):
    assert rpc(app, jwt(claims()))[0] == 200
    assert provider.asked == [ISS + "/.well-known/openid-configuration", KEYS_AT]
    later(monkeypatch, 60)
    provider.asked.clear()
    assert rpc(app, jwt(claims(), OTHER))[0] == 401
    assert provider.asked.count(KEYS_AT) == 1  # one refetch, then refused
    provider.keys.append(OTHER.jwk())  # the provider's new key
    later(monkeypatch, 59)
    assert rpc(app, jwt(claims(), OTHER))[0] == 401
    assert provider.asked.count(KEYS_AT) == 1
    later(monkeypatch, 1)
    assert rpc(app, jwt(claims(), OTHER))[0] == 200
    assert provider.asked.count(KEYS_AT) == 2
    assert rpc(app, jwt(claims()))[0] == 200 and provider.asked.count(KEYS_AT) == 2  # kept


def test_a_provider_that_cannot_be_reached_refuses_new_keys_and_keeps_the_known_ones(app, provider, monkeypatch):
    assert rpc(app, jwt(claims()))[0] == 200
    provider.down = True
    later(monkeypatch, 61)
    status, _, got = rpc(app, jwt(claims(), OTHER))
    assert status == 401 and "could not be read" in got["error"]["message"]
    assert rpc(app, jwt(claims()))[0] == 200


def test_the_keys_address_can_be_set_apart_from_the_issuer(hub, provider, frozen_clock, monkeypatch):
    monkeypatch.setenv("NOVA_OIDC_JWKS_URL", "http://keycloak.team.svc/certs")
    open_to(hub)
    assert rpc(App(hub), jwt(claims()))[0] == 200
    assert provider.asked == ["http://keycloak.team.svc/certs"]


# ------------------------------------------------------------------------------------------ refused: who and what
def test_a_client_no_owner_attested_for_the_server_is_403_and_on_the_track(hub, app):
    status, _, got = rpc(app, jwt(claims(azp="other-client")))
    assert status == 403 and "other-client" in got["error"]["message"]
    refused = events(hub, "mcp.refused")[0]
    assert refused["actor"] == "jo" and refused["data"]["client"] == {"name": "other-client"}


def test_a_person_nobody_here_is_is_403(app):
    status, _, got = rpc(app, jwt(claims(sub="sub-stranger")))
    assert status == 403 and "no one here is that Tapas account" in got["error"]["message"]


def test_a_token_that_could_be_two_members_is_403(hub, app):
    hub.db.members.set("amara", {"external_id": tapas_name("amara", "sub-jo")})
    status, _, got = rpc(app, jwt(claims()))
    assert status == 403 and "more than one member" in got["error"]["message"]


# ------------------------------------------------------------------------------------------ a member's own token
def test_a_members_own_token_works_as_before_beside_the_providers(hub, app, provider):
    tok = token(hub, "jo", ["organization"], client=CLIENT)
    assert rpc(app, tok)[0] == 200
    status, _, got = rpc(app, "nova_not-a-token")
    assert status == 401 and "member's MCP token" in got["error"]["message"]
    assert provider.asked == []  # neither was taken to the provider


def test_without_the_settings_a_providers_token_is_refused_as_before(hub, monkeypatch):
    for k in ENV:
        monkeypatch.delenv(k, raising=False)
    open_to(hub)
    app = App(hub)
    status, out, got = rpc(app, jwt(claims()))
    assert status == 401 and out["WWW-Authenticate"] == 'Bearer realm="nova"'
    assert "nova_..." in got["error"]["message"]
    assert app.handle("GET", "/.well-known/oauth-protected-resource", {}, b"")[0] == 404


# ------------------------------------------------------------------------------------------ the metadata
def test_the_metadata_says_who_signs_people_in_to_this_address(app):
    status, out, payload = app.handle("GET", "/.well-known/oauth-protected-resource", {}, b"")
    assert status == 200 and out["Content-Type"] == "application/json"
    assert json.loads(payload) == {"resource": RESOURCE, "authorization_servers": [ISS],
                                   "bearer_methods_supported": ["header"]}
    assert app.handle("POST", "/.well-known/oauth-protected-resource", {}, b"")[0] == 405


# ------------------------------------------------------------------------------------------ as a Tapas app
def test_under_tapas_mcp_needs_only_the_token_and_reads_no_tapas_headers(hub, provider, frozen_clock, monkeypatch,
                                                                        tapas_runtime):
    monkeypatch.setenv("NOVA_AUTH", "tapas")
    monkeypatch.setenv("NOVA_PUBLIC_URL", "https://apps.example.org/u/nova-owner/nova")
    monkeypatch.delenv("NOVA_DEMO_PICKER", raising=False)
    open_to(hub)
    hub.db.members.set("amara", {"external_id": tapas_name("amara", "sub-amara")})
    app = App(hub)
    assert app.handle("GET", "/.well-known/oauth-protected-resource", {}, b"")[0] == 200
    assert rpc(app, jwt(claims()), "initialize")[0] == 200
    someone_else = {"x-tapas-id": tapas_name("amara", "sub-amara"), "x-tapas-user": "amara"}
    assert rpc(app, jwt(claims()), "initialize", headers=someone_else)[0] == 200
    assert [e["actor"] for e in events(hub, "mcp.connected")] == ["jo", "jo"]
    assert rpc(app, None, headers=someone_else)[0] == 401


# ------------------------------------------------------------------------------------------ the settings
@pytest.mark.parametrize("missing", list(ENV))
def test_some_of_the_settings_without_the_rest_stops_nova_at_start(hub, provider, monkeypatch, missing):
    monkeypatch.delenv(missing)
    with pytest.raises(SystemExit) as exc:
        App(hub)
    assert f"Not set: {missing}" in str(exc.value)


def test_a_list_of_clients_with_no_client_in_it_is_not_set():
    with pytest.raises(oidc.StartupError, match="Not set: NOVA_MODEL_CLIENTS"):
        oidc.config({**ENV, "NOVA_MODEL_CLIENTS": " , "})


def test_an_mcp_address_that_is_no_address_stops_nova_at_start():
    with pytest.raises(oidc.StartupError, match="http"):
        oidc.config({**ENV, "NOVA_MCP_RESOURCE": "nova.team.svc/mcp/all"})
    assert oidc.config({}) is None


def test_serve_says_the_settings_are_incomplete_before_it_starts_anything(hub, monkeypatch):
    def started(*a, **k):
        raise AssertionError("serve went on")
    monkeypatch.setattr(cli, "build_hub", lambda args, pack=None: hub)
    monkeypatch.setattr(hub, "reach_sweep", started)
    monkeypatch.setenv("NOVA_OIDC_ISSUER", ISS)
    with pytest.raises(SystemExit, match="NOVA_MCP_RESOURCE"):
        cli.main(["serve"])
