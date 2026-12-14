#!/usr/bin/env python3
"""Test accounts in the twin's Keycloak (realm javo), and the client Tapas connects Nova with, made through its admin
API and safe to run again.

    tapas-twin-users.py <twin checkout> <keycloak port> <passwords dir> [<tapas http port>]
    tapas-twin-users.py --app-hosts <keycloak port> <app>...    the apps' host names inside the cluster

  nova-service   owns the apps on the twin, as on powershift
  alice, bob     the testers (Tapas's own scripts make them; their passwords are copied to the dir)
  carol          someone the apps are never shared with
  nova-connector the OAuth client of Tapas's Nova connector (docs/tapas.md, "Nova over MCP from Tapas"): confidential,
                 code flow with PKCE, its tokens carry audience nova (a mapper) and sub (the basic client scope); its
                 secret is nova-connector.secret in the dir

Passwords and the client secret live in 0600 files in the passwords dir and are never printed. The dev Keycloak keeps its realm in memory,
so a restart of its pod forgets the accounts made here: run this again. Each account gets a fixed id (derived from
its name), so Tapas names the person the same way after the accounts are made again.
"""
import hashlib
import json
import os
import secrets
import sys
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

NAMESPACE = uuid.UUID("6f0b3b4e-2d0a-4a53-9a6e-5b7f1b0e0c11")
NEW = {  # name: display name
    "nova-service": ("Nova", "Service"),
    "carol": ("Carol", "Tester"),
}


CONNECTOR = "nova-connector"  # the Keycloak client of Tapas's Nova connector
AUDIENCE = "nova"  # NOVA_MCP_AUDIENCE: the aud its tokens carry


def tapas_name(name: str, kc_port: int) -> str:
    """The Tapas name of an account made here: Tapas names a person <username>-<the first 8 hex of
    sha256(issuer + newline + subject)>, and the subject is the fixed id this script gives the account."""
    issuer = f"http://keycloak.localhost:{kc_port}/auth/realms/javo"
    sub = str(uuid.uuid5(NAMESPACE, name))
    return f"{name}-{hashlib.sha256((issuer + chr(10) + sub).encode()).hexdigest()[:8]}"


def app_host(app: str, kc_port: int) -> str:
    """The host an app of nova-service's answers on inside the cluster (its Service in javo-apps)."""
    return f"{tapas_name('nova-service', kc_port)}-{app}.javo-apps.svc"


class Keycloak:
    def __init__(self, port: int, admin_pw: str):
        self.base = f"http://127.0.0.1:{port}/auth"
        self.host = f"keycloak.localhost:{port}"
        data = urllib.parse.urlencode({"grant_type": "password", "client_id": "admin-cli", "username": "admin",
                                       "password": admin_pw}).encode()
        self.token = self.call("POST", "/realms/master/protocol/openid-connect/token", form=data)["access_token"]

    def call(self, method, path, body=None, form=None):
        headers = {"Host": self.host}
        data = form
        if body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        if form is None and hasattr(self, "token"):
            headers["Authorization"] = "Bearer " + self.token
        req = urllib.request.Request(self.base + path, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                raw = r.read()
                return json.loads(raw) if raw else {}
        except urllib.error.HTTPError as e:
            if e.code == 409:
                return {"conflict": True}
            raise SystemExit(f"keycloak {method} {path}: HTTP {e.code}")


def secret_file(path: Path) -> str:
    """The secret in ``path``, made once (0600) if there is none; never printed."""
    if not path.exists():
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(secrets.token_urlsafe(32))
    path.chmod(0o600)
    return path.read_text().strip()


def ensure_connector_client(kc: Keycloak, pwdir: Path, http_port: int) -> None:
    """The client Tapas's Nova connector signs people in with: confidential (its secret in nova-connector.secret),
    the code flow with PKCE (S256) and no passwords, Tapas's callback for the connector its only redirect; an audience
    mapper puts ``nova`` in the access token's aud, and the realm's ``basic`` client scope among its defaults puts
    ``sub`` in it (Keycloak 25 and later leave sub out without it, and Nova refuses a token that names no one)."""
    secret = secret_file(pwdir / f"{CONNECTOR}.secret")
    rep = {"clientId": CONNECTOR, "name": "Nova connector (Tapas)", "protocol": "openid-connect",
           "publicClient": False, "clientAuthenticatorType": "client-secret", "secret": secret,
           "standardFlowEnabled": True, "directAccessGrantsEnabled": False, "implicitFlowEnabled": False,
           "serviceAccountsEnabled": False,
           "redirectUris": [f"http://javo.localhost:{http_port}/settings/connections/callback/nova"],
           "attributes": {"pkce.code.challenge.method": "S256"}}
    found = kc.call("GET", f"/admin/realms/javo/clients?clientId={CONNECTOR}")
    if found:
        cid = found[0]["id"]
        kc.call("PUT", f"/admin/realms/javo/clients/{cid}", {**found[0], **rep,
                                                              "attributes": {**found[0].get("attributes", {}),
                                                                             **rep["attributes"]}})
    else:
        kc.call("POST", "/admin/realms/javo/clients", rep)
        cid = kc.call("GET", f"/admin/realms/javo/clients?clientId={CONNECTOR}")[0]["id"]
    mapper = {"name": "nova-audience", "protocol": "openid-connect", "protocolMapper": "oidc-audience-mapper",
              "config": {"included.custom.audience": AUDIENCE, "access.token.claim": "true",
                         "id.token.claim": "false", "introspection.token.claim": "true"}}
    have = {m["name"]: m for m in kc.call("GET", f"/admin/realms/javo/clients/{cid}/protocol-mappers/models")}
    if "nova-audience" in have:
        kc.call("PUT", f"/admin/realms/javo/clients/{cid}/protocol-mappers/models/{have['nova-audience']['id']}",
                {**have["nova-audience"], **mapper})
    else:
        kc.call("POST", f"/admin/realms/javo/clients/{cid}/protocol-mappers/models", mapper)
    scopes = {sc["name"]: sc["id"] for sc in kc.call("GET", "/admin/realms/javo/client-scopes")}
    if "basic" in scopes:  # Keycloak before 25 has no basic scope and puts sub in every token
        kc.call("PUT", f"/admin/realms/javo/clients/{cid}/default-client-scopes/{scopes['basic']}")


def main() -> None:
    if sys.argv[1] == "--app-hosts":
        port = int(sys.argv[2])
        print(" ".join(app_host(a, port) for a in sys.argv[3:]))
        return
    checkout, port, pwdir = Path(sys.argv[1]), int(sys.argv[2]), Path(sys.argv[3])
    pwdir.mkdir(parents=True, exist_ok=True)
    pwdir.chmod(0o700)
    # alice and bob: Tapas's scripts made them with passwords in .dev; copy those (never printed)
    for name in ("alice", "bob"):
        src, dst = checkout / ".dev" / f"{name}.keycloak.password", pwdir / f"{name}.password"
        if src.is_file() and (not dst.exists() or dst.read_text() != src.read_text()):
            dst.write_text(src.read_text())
        if dst.exists():
            dst.chmod(0o600)
    kc = Keycloak(port, (checkout / ".dev" / "keycloak-admin.password").read_text().strip())
    for name, (first, last) in NEW.items():
        pwfile = pwdir / f"{name}.password"
        if not pwfile.exists():
            fd = os.open(pwfile, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w") as f:
                f.write(secrets.token_urlsafe(24))
        pwfile.chmod(0o600)
        uid = str(uuid.uuid5(NAMESPACE, name))
        found = kc.call("GET", f"/admin/realms/javo/users?username={name}&exact=true")
        if found and found[0]["id"] != uid:  # made before with an id of Keycloak's own: make it again
            kc.call("DELETE", f"/admin/realms/javo/users/{found[0]['id']}")
            found = []
        if not found:
            # a partial import keeps the id we give (a plain create does not)
            kc.call("POST", "/admin/realms/javo/partialImport", {
                "ifResourceExists": "SKIP",
                "users": [{"id": uid, "username": name, "email": f"{name}@example.com", "emailVerified": True,
                           "enabled": True, "firstName": first, "lastName": last,
                           "credentials": [{"type": "password", "value": pwfile.read_text().strip(),
                                            "temporary": False}]}]})
        else:
            kc.call("PUT", f"/admin/realms/javo/users/{uid}/reset-password",
                    {"type": "password", "value": pwfile.read_text().strip(), "temporary": False})
    print("keycloak accounts: nova-service, alice, bob, carol (passwords in " + str(pwdir) + ")")
    if len(sys.argv) > 4:
        ensure_connector_client(kc, pwdir, int(sys.argv[4]))
        print(f"keycloak client {CONNECTOR}: audience {AUDIENCE}, basic scope (secret in {pwdir / (CONNECTOR + '.secret')})")


if __name__ == "__main__":
    main()
