#!/usr/bin/env python3
"""Make and move Nova's apps on the local Tapas twin, with the same API calls as on powershift
(docs/plans/nova-in-tapas.md Phase 4C and 4F), as `nova-service`. Called by scripts/tapas-local.sh.

The API token comes from a password sign-in on the twin: the gateway sends the script to Keycloak, the login form is
filled in with nova-service's password (a 0600 file), the session cookie that follows makes a read-write API token
(POST /api/tokens, one day), and the token is kept in a 0600 file. Passwords, tokens and secret values are never
printed. Only here (every value is local) does the script set secrets and sharing through the API; on powershift a
person does both in the browser.
"""
import argparse
import html.parser
import http.cookiejar
import importlib.util
import json
import os
import re
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

HOME = Path.home()
TWIN_DIR = Path(os.environ.get("NOVA_TWIN_DIR", HOME / "source/tapas-twin"))
PASSWORDS = Path(os.environ.get("NOVA_TWIN_PASSWORDS", HOME / ".config/nova/twin"))
LAPTOP_CONF = Path(os.environ.get("NOVA_LAPTOP_CONF", HOME / ".config/nova/laptop"))
SERVICE_USER = "nova-service"
TESTERS = ["alice", "bob"]
REGISTRY = "localhost:5001"

# *.localhost names are the browser's to resolve; here they are the loopback
_getaddrinfo = socket.getaddrinfo


def _resolve(host, *a, **kw):
    if isinstance(host, str) and host.endswith(".localhost"):
        host = "127.0.0.1"
    return _getaddrinfo(host, *a, **kw)


socket.getaddrinfo = _resolve


def twin_ports():
    env = dict(line.split("=", 1) for line in (TWIN_DIR / ".dev/kind.env").read_text().split())
    return int(env["JAVO_HTTP_PORT"]), int(env["JAVO_KEYCLOAK_PORT"])


class FormFinder(html.parser.HTMLParser):
    def __init__(self):
        super().__init__()
        self.action = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "form" and a.get("id") == "kc-form-login":
            self.action = a.get("action")


class LocalhostPolicy(http.cookiejar.DefaultCookiePolicy):
    """Keycloak marks its cookies Secure; browsers send those to *.localhost over http, and so does this."""

    def return_ok_secure(self, cookie, request):
        return True


class Twin:
    def __init__(self, user=SERVICE_USER):
        self.user = user
        self.http_port, self.kc_port = twin_ports()
        self.base = f"http://javo.localhost:{self.http_port}"
        self.apps_base = f"http://apps.localhost:{self.http_port}"
        self.token_file = PASSWORDS / f"{user}.token"
        self.token = self.token_file.read_text().strip() if self.token_file.exists() else ""
        if not self.token or self.api("GET", "/api/me", ok=(200, 401))[0] != 200:
            self.sign_in()

    # one request; the token (never printed) is the bearer
    def api(self, method, path, body=None, ok=(200,), raw=False, data=None, ctype=None):
        """``body`` is sent as JSON; ``data`` as raw bytes of type ``ctype`` (a picture)."""
        headers = {"Authorization": "Bearer " + self.token}
        if body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        elif data is not None:
            headers["Content-Type"] = ctype
        req = urllib.request.Request(self.base + path, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                status, text = r.status, r.read().decode()
        except urllib.error.HTTPError as e:
            status, text = e.code, e.read().decode()
        if status not in ok:
            raise SystemExit(f"{method} {path}: HTTP {status}: {text[:300]}")
        if raw:
            return status, text
        return status, (json.loads(text) if text.strip().startswith(("{", "[")) else text)

    def browser_login(self, user):
        """Sign in as a person the way a browser does; returns the opener holding the session cookie."""
        pw = (PASSWORDS / f"{user}.password").read_text().strip()
        jar = http.cookiejar.CookieJar(policy=LocalhostPolicy())
        opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
        for attempt in range(10):  # the gateway answers 503 for a moment after the twin restarts
            try:
                with opener.open(f"{self.base}/auth/oidc/start?next=/", timeout=30) as r:
                    page = r.read().decode()
                    url = r.geturl()
                break
            except urllib.error.HTTPError as e:
                if e.code not in (502, 503) or attempt == 9:
                    raise
                time.sleep(3)
        finder = FormFinder()
        finder.feed(page)
        if not finder.action:
            raise SystemExit("the Keycloak login form was not found")
        form = urllib.parse.urlencode({"username": user, "password": pw, "credentialId": ""}).encode()
        with opener.open(urllib.request.Request(urllib.parse.urljoin(url, finder.action), data=form), timeout=30) as r:
            if not r.geturl().startswith(self.base):
                raise SystemExit("sign-in did not come back to Tapas")
        return opener

    _names = {}

    def tapas_name(self, user):
        if user not in self._names:
            self._names[user] = self._tapas_name(user)
        return self._names[user]

    def _tapas_name(self, user):
        """A person's Tapas name (alice-a04b3dfd): known to Tapas after their first sign-in, and what sharing takes."""
        opener = self.browser_login(user)
        req = urllib.request.Request(self.base + "/api/me", headers={"X-Javo-Request": "1"})
        with opener.open(req, timeout=30) as r:
            return json.loads(r.read())["id"]

    def sign_in(self):
        opener = self.browser_login(self.user)
        body = json.dumps({"name": "nova-local", "scope": "read-write", "expiresInDays": 1}).encode()
        req = urllib.request.Request(self.base + "/api/tokens", data=body, method="POST", headers={
            "Content-Type": "application/json", "X-Javo-Request": "1"})
        try:
            with opener.open(req, timeout=30) as r:
                token = json.loads(r.read())["token"]
        except urllib.error.HTTPError as e:
            raise SystemExit(f"making the API token: HTTP {e.code}")
        PASSWORDS.mkdir(parents=True, exist_ok=True)
        fd = os.open(self.token_file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(token)
        self.token = token
        print(f"signed in as {self.user}; API token kept in {self.token_file} (0600, one day)")

    # secrets
    def set_secret(self, name, value, note="", replace=False):
        """Make the secret. One that exists is left as it is (a person may have set it by hand) unless ``replace``."""
        existing = {s["name"] for s in self.api("GET", "/api/secrets")[1] or []}
        if name in existing:
            if not replace:
                print(f"  secret {name} exists: left as it is")
                return
            self.api("PUT", f"/api/secrets/{name}", {"value": value, "note": note}, ok=(200, 204))
        else:
            self.api("POST", "/api/secrets", {"name": name, "value": value, "note": note}, ok=(200, 201, 204))

    def app(self, name):
        status, data = self.api("GET", f"/api/workspaces/{name}", ok=(200, 404))
        return data if status == 200 else None

    def wait_running(self, name, minutes=10):
        end = time.time() + minutes * 60
        last = None
        while time.time() < end:
            ws = self.app(name) or {}
            phase = ws.get("phase") or ""
            if phase != last:
                print(f"  {name}: {phase or 'waiting'}")
                last = phase
            if phase == "Running":
                return ws
            if phase in ("Failed", "Error"):
                self.print_diagnosis(name)
                raise SystemExit(f"{name} failed to start")
            time.sleep(3)
        self.print_diagnosis(name)
        raise SystemExit(f"{name} not Running after {minutes} minutes")

    def print_diagnosis(self, name):
        for path in (f"/api/workspaces/{name}/diagnosis", f"/api/workspaces/{name}/events"):
            status, data = self.api("GET", path, ok=(200, 404, 409))
            print(f"--- {path}: {json.dumps(data)[:1200]}")

    def logs(self, name, tail=60):
        status, text = self.api("GET", f"/api/workspaces/{name}/logs", ok=(200, 404, 409), raw=True)
        if status != 200:
            return ""
        try:
            data = json.loads(text)
            if isinstance(data, dict) and "lines" in data:
                text = "\n".join(f"{x.get('time', '')[11:19]} {x.get('text', '')}" for x in data["lines"] or [])
        except ValueError:
            pass
        return "\n".join(str(text).splitlines()[-tail:])


def read_env_file(path):
    out = {}
    for line in path.read_text().splitlines():
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            out[k] = v
    return out


def ensure_app(tw, name, display, image_ref, port, env, secret_env, size="medium"):
    """Make the app (or move it to the image by digest), with plain env and env from secrets."""
    ws = tw.app(name)
    envlist = [{"name": k, "value": v} for k, v in env.items()] + [{"name": k, "secret": s} for k, s in secret_env.items()]
    if ws is None:
        tw.api("POST", "/api/workspaces", {
            "displayName": display, "template": "container", "image": image_ref, "port": port, "size": size,
            "apiAccess": "None", "idleStopMinutes": 0, "env": envlist}, ok=(200, 201))
        print(f"made {name}")
    else:
        tw.api("PUT", f"/api/workspaces/{name}/env", {"env": envlist}, ok=(200, 204))
        tw.api("PUT", f"/api/workspaces/{name}/launch", {"image": image_ref, "port": port}, ok=(200, 204))
        print(f"moved {name} to {image_ref.split('@')[-1][:19]}")
        time.sleep(8)  # the phase of the old pod (a Failed one, say) is still shown for a moment
    # Start private first: a shared app's home is read-only, and Tapas then cannot make ~/.cache in a home that has no
    # such folder yet (the first start of a new person's first app fails with "read-only file system").
    tw.wait_running(name)
    body = {"access": "Restricted", "users": [tw.tapas_name(u) for u in TESTERS], "groups": []}
    tw.api("PUT", f"/api/workspaces/{name}/sharing", body, ok=(200, 204))
    time.sleep(4)  # moving off Private restarts the app
    return tw.wait_running(name)


# ---------------------------------------------------------------- commands

PLAIN_S3 = ["NOVA_BACKUP_S3_ENDPOINT", "NOVA_BACKUP_S3_BUCKET", "NOVA_BACKUP_S3_REGION", "NOVA_BACKUP_S3_PATH_STYLE"]
SECRET_DATA = ["NOVA_DATABASE", "NOVA_ANCHORS", "NOVA_BACKUP_DATABASE", "NOVA_BACKUP_S3_KEY_ID", "NOVA_BACKUP_S3_SECRET"]


def public_url(tw, name):
    me = tw.api("GET", "/api/me")[1]["id"]
    return f"{tw.apps_base}/u/{me}/{name}/"


def check_url(tw, name, ws, expected):
    got = ws.get("url", "")
    if got.rstrip("/") != expected.rstrip("/"):
        print(f"  {name}: status.url is {got}, NOVA_PUBLIC_URL was {expected}: setting the value Tapas gives")
        return got
    print(f"  {name}: status.url matches NOVA_PUBLIC_URL")
    return expected


REPLACE_SECRETS = False  # --replace-secrets: put the script's values over secrets that exist (else they are left alone)


CARD = Path(__file__).resolve().parent.parent / "deploy" / "tapas" / "nova-card.jpg"


def set_card(tw, name):
    """The app's card picture in Tapas (deploy/tapas/nova-card.jpg, the drawn nova); none where thumbnails are off."""
    status, text = tw.api("PUT", f"/api/workspaces/{name}/thumbnail", data=CARD.read_bytes(), ctype="image/jpeg",
                          ok=(200, 404), raw=True)
    print(f"  {name}: card picture {'set' if status == 200 else 'skipped (thumbnails are off)'}")


def deploy(tw, name, display, image_ref, port, env, secret_env, secrets, size="medium"):
    for sname, value in secrets.items():
        tw.set_secret(sname, value, "set by tapas-local.sh from a 0600 file", replace=REPLACE_SECRETS and sname != "ANTHROPIC_API_KEY")
    expected = public_url(tw, name)
    env = dict(env, NOVA_PUBLIC_URL=expected)
    ws = ensure_app(tw, name, display, image_ref, port, env, secret_env, size)
    got = check_url(tw, name, ws, expected)
    if got != expected:
        env["NOVA_PUBLIC_URL"] = got
        ws = ensure_app(tw, name, display, image_ref, port, env, secret_env, size)
    set_card(tw, name)
    print(f"  {name}: open {got} (shared with {', '.join(TESTERS)})")
    print(f"--- {name}: last log lines")
    print(tw.logs(name))


def cmd_probe(tw, a):
    """A stand-in app that logs what it reaches on the laptop's data services (the proof of docs/tapas-laptop.md)."""
    pod = read_env_file(LAPTOP_CONF / "pod.env")
    ref = a.image or digest_ref("nova-probe", "dev")
    env = {k: pod[k] for k in PLAIN_S3}
    deploy(tw, "nova-probe", "Nova probe", ref, 8200, env, {k: k for k in SECRET_DATA},
           {k: pod[k] for k in SECRET_DATA}, size="small")


def digest_ref(repo, tag):
    req = urllib.request.Request(f"http://{REGISTRY}/v2/{repo}/manifests/{tag}", method="HEAD", headers={
        "Accept": "application/vnd.oci.image.index.v1+json, application/vnd.oci.image.manifest.v1+json, "
                  "application/vnd.docker.distribution.manifest.list.v2+json, "
                  "application/vnd.docker.distribution.manifest.v2+json"})
    with urllib.request.urlopen(req, timeout=15) as r:
        return f"{REGISTRY}/{repo}@{r.headers['Docker-Content-Digest']}"


def anthropic_key():
    """The Anthropic key, from the ANTHROPIC_API_KEY= line of a 0600 file. Read here, sent only in the API request body
    that makes the Tapas secret; never printed, put on a command line or written anywhere else. None if there is none."""
    path = Path(os.environ.get("NOVA_ANTHROPIC_ENV", HOME / ".config/nova/anthropic.env"))
    if not path.exists():
        return None
    return read_env_file(path).get("ANTHROPIC_API_KEY", "").strip().strip("\"'") or None


def common_env(a):
    """Plan Phase 4C: agents may read the web (the image's SearXNG) and use hosted models the organization approved."""
    return {"NOVA_AUTH": "tapas", "NOVA_OVERLAY": "openteams", "NOVA_ALLOW_EXTERNAL_MODELS": "1",
            "NOVA_ALLOW_INTERNET": "1", "NOVA_SEARCH_URL": "http://127.0.0.1:8888",
            "NOVA_SHARED_ORIGIN_OK": "1"}   # path mode (every app of the twin shares one origin): test apps only


def with_anthropic(secret_env, secrets):
    """Add the Anthropic secret to an app's env-from-secrets and the secrets to set, when the key file has one."""
    key = anthropic_key()
    if key:
        secret_env["ANTHROPIC_API_KEY"] = "ANTHROPIC_API_KEY"
        secrets["ANTHROPIC_API_KEY"] = key
    else:
        print("  no ANTHROPIC_API_KEY in the anthropic.env file: hosted agents will not run")


# ---------------------------------------------------------------- Nova over MCP from Tapas (docs/tapas.md)

def _users():
    """scripts/tapas-twin-users.py, which makes the Keycloak client the connector signs people in with."""
    spec = importlib.util.spec_from_file_location("tapas_twin_users", Path(__file__).with_name("tapas-twin-users.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


CONNECTOR_SLUG = "nova"  # its tools are nova__<server>__<tool> on Tapas's /mcp
KEYCLOAK_INSIDE = "http://keycloak.javo-keycloak.svc.cluster.local:8080/auth/realms/javo/protocol/openid-connect"


def issuer(tw):
    """The twin's Keycloak realm, exactly as its tokens name it (iss): the address a browser reaches it at."""
    return f"http://keycloak.localhost:{tw.kc_port}/auth/realms/javo"


def mcp_address(tw, app):
    """The app's /mcp/all inside the cluster: what the connector calls and what Nova calls itself
    (NOVA_MCP_RESOURCE). tapas-twin.sh lets connectors call this host (it works the name out from the account's
    fixed id); a Tapas name that differs means the twin was set up some other way: run tapas-twin.sh again."""
    me = tw.api("GET", "/api/me")[1]["id"]
    host = f"{me}-{app}.javo-apps.svc"
    if host != _users().app_host(app, tw.kc_port):
        raise SystemExit(f"{SERVICE_USER} is {me} on this twin, not the name tapas-twin.sh worked out: run it again")
    return f"http://{host}:8200/mcp/all"


def mcp_env(tw, app):
    """The app's settings for Keycloak tokens on /mcp (nova/integrations/oidc.py): the issuer as tokens name it, its
    signing keys read on Keycloak's Service (the pod cannot reach keycloak.localhost), the audience and client the
    twin's Keycloak client gives its tokens, and the address the connector calls."""
    users = _users()
    return {"NOVA_OIDC_ISSUER": issuer(tw), "NOVA_OIDC_JWKS_URL": KEYCLOAK_INSIDE + "/certs",
            "NOVA_MCP_AUDIENCE": users.AUDIENCE, "NOVA_MODEL_CLIENTS": users.CONNECTOR,
            "NOVA_MCP_RESOURCE": mcp_address(tw, app)}


def session_call(tw, opener, method, path, body=None):
    """One call to Tapas's API with a person's browser session (the connector and plan routes take no API token)."""
    headers = {"X-Javo-Request": "1"}
    data = None
    if body is not None:
        data, headers["Content-Type"] = json.dumps(body).encode(), "application/json"
    req = urllib.request.Request(tw.base + path, data=data, method=method, headers=headers)
    try:
        with opener.open(req, timeout=120) as r:
            text = r.read().decode()
            return r.status, (json.loads(text) if text.strip()[:1] in ("{", "[") else text)
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()[:400]


class _Callback(Exception):
    pass


def connect_account(tw, opener, connector_id, redirect):
    """The OAuth sign-in a person makes when they click Connect: Tapas gives Keycloak's sign-in page, the person's
    Keycloak session (from their Tapas sign-in) sends the browser straight back to Tapas's callback page, and that
    page hands the code to Tapas, which swaps it for the person's tokens and keeps them. No code or token is printed."""

    class Stop(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, hdrs, newurl):
            if newurl.startswith(redirect):
                raise _Callback(newurl)
            return super().redirect_request(req, fp, code, msg, hdrs, newurl)

    status, started = session_call(tw, opener, "POST", f"/api/connectors/{connector_id}/connect", {})
    if status >= 300:
        raise SystemExit(f"starting the connection: HTTP {status}: {started}")
    jar = next(h for h in opener.handlers if isinstance(h, urllib.request.HTTPCookieProcessor)).cookiejar
    follow = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar), Stop())
    try:
        with follow.open(started["authorizeUrl"], timeout=30) as r:
            raise SystemExit(f"Keycloak did not send the browser back to Tapas (page {r.status}): is the person "
                             f"signed in, and is {redirect} the client's redirect?")
    except _Callback as back:
        q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(str(back)).query))
    if "error" in q:
        raise SystemExit(f"Keycloak refused the sign-in: {q['error']}")
    status, done = session_call(tw, opener, "POST", "/api/connectors/oauth/complete", {
        "slug": CONNECTOR_SLUG, "state": q.get("state", ""), "code": q.get("code", ""), "iss": q.get("iss", "")})
    if status >= 300:
        raise SystemExit(f"completing the connection: HTTP {status}: {done}")


def cmd_connect(tw, a):
    """Register Nova as a connector in Tapas (as a platform admin), connect a person's account, and set each tool's
    mode from what Nova says of it (readOnlyHint: read runs at once; every other tool is a write the person approves
    in Tapas). Safe to run again: what is as it should be is left alone."""
    users = _users()
    secret_path = PASSWORDS / f"{users.CONNECTOR}.secret"
    if not secret_path.exists():
        raise SystemExit(f"no {secret_path}: run scripts/tapas-twin.sh first (it makes the Keycloak client)")
    admin = tw.browser_login(a.admin)
    want = {"name": "Nova", "url": mcp_address(tw, a.app), "enabled": True, "scopes": ["openid"],
            "allowedGroups": ["*"],
            "oauth": {"clientId": users.CONNECTOR, "authorizeUrl": issuer(tw) + "/protocol/openid-connect/auth",
                      "tokenUrl": KEYCLOAK_INSIDE + "/token", "revokeUrl": KEYCLOAK_INSIDE + "/revoke"}}
    status, listed = session_call(tw, admin, "GET", "/api/admin/connectors")
    if status != 200:
        raise SystemExit(f"listing connectors as {a.admin}: HTTP {status} (a platform admin? connectors on? "
                         f"run tapas-twin.sh): {listed}")
    items = listed.get("items", []) if isinstance(listed, dict) else listed
    con = next((c for c in items if c["slug"] == CONNECTOR_SLUG), None)
    if con is None:
        body = dict(want, slug=CONNECTOR_SLUG, oauth=dict(want["oauth"], clientSecret=secret_path.read_text().strip()))
        status, con = session_call(tw, admin, "POST", "/api/admin/connectors", body)
        if status >= 300:
            raise SystemExit(f"registering the connector: HTTP {status}: {con}")
        print(f"connector {CONNECTOR_SLUG} registered in Tapas: {want['url']}")
    else:
        have = {"name": con["name"], "url": con["url"], "enabled": con["enabled"], "scopes": con["scopes"],
                "allowedGroups": con["allowedGroups"],
                "oauth": {k: con["oauth"].get(k, "") for k in ("clientId", "authorizeUrl", "tokenUrl", "revokeUrl")}}
        moved = have["url"] != want["url"] or have["oauth"] != want["oauth"]
        resave = moved or a.resave_secret or con["oauth"].get("serverMoved") or not con["oauth"].get("secretStored")
        if have != want or resave:
            oauth = dict(want["oauth"], clientSecret=secret_path.read_text().strip()) if resave else want["oauth"]
            status, con = session_call(tw, admin, "PUT", f"/api/admin/connectors/{con['id']}",
                                       dict(want, oauth=oauth, toolModes=con["toolModes"], rev=con["rev"]))
            if status >= 300:
                raise SystemExit(f"updating the connector: HTTP {status}: {con}")
            print(f"connector {CONNECTOR_SLUG} updated" + (" (everyone who connected must connect again)" if moved else ""))
        else:
            print(f"connector {CONNECTOR_SLUG} is registered as it should be")
    redirect = con["redirectUri"]
    # the admin's own account takes the tool list (Tapas asks the server as them), then the person's
    for who in dict.fromkeys([a.admin, a.person]):
        opener = admin if who == a.admin else tw.browser_login(who)
        status, mine = session_call(tw, opener, "GET", "/api/connectors")
        row = next((c for c in mine.get("items", []) if c["slug"] == CONNECTOR_SLUG), None) if status == 200 else None
        if row is None:
            raise SystemExit(f"{who} does not see the connector (HTTP {status})")
        if row["connected"] and row.get("status") != "needs_reauth" and not (a.reconnect and who == a.person):
            print(f"  {who}: connected already")
            continue
        if row["connected"]:
            session_call(tw, opener, "DELETE", f"/api/connectors/{con['id']}/connection")
        connect_account(tw, opener, con["id"], redirect)
        print(f"  {who}: connected")
    status, con = session_call(tw, admin, "POST", f"/api/admin/connectors/{con['id']}/tools/refresh", {})
    if status >= 300:
        raise SystemExit(f"reading the tool list: HTTP {status}: {con} (is a server switched on for the client in "
                         f"Nova's Settings, Connections, and is {a.admin} a member there?)")
    modes = {t["name"]: ("read" if t.get("readOnlyHint") else "write") for t in con.get("tools", [])}
    if modes and modes != con["toolModes"]:
        status, con = session_call(tw, admin, "PUT", f"/api/admin/connectors/{con['id']}",
                                   dict(want, toolModes=modes, rev=con["rev"]))
        if status >= 300:
            raise SystemExit(f"setting the tool modes: HTTP {status}: {con}")
    reads = sum(1 for m in modes.values() if m == "read")
    print(f"  tools: {len(modes)} ({reads} read, {len(modes) - reads} write, as Nova marks them); "
          f"{con.get('connections', '?')} account(s) connected")


def cmd_up(tw, a):
    ref = a.image or digest_ref("nova", "dev")
    import secrets as _secrets
    names = ["staging", "nova"] if a.app == "all" else [a.app]
    if "staging" in names:
        sec = PASSWORDS / "nova-staging.secret"
        if not sec.exists():
            fd = os.open(sec, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w") as f:
                f.write(_secrets.token_hex(32))
        env = dict(common_env(a), **mcp_env(tw, "nova-staging"))
        owner = a.owner or "alice"   # the twin's test person alice is the first owner unless another is named
        env["NOVA_TAPAS_OWNER"] = owner if re.search(r"-[0-9a-f]{8}$", owner) else tw.tapas_name(owner)
        secret_env, secrets_ = {"NOVA_SECRET": "NOVA_STAGING_SECRET"}, {"NOVA_STAGING_SECRET": sec.read_text().strip()}
        with_anthropic(secret_env, secrets_)
        deploy(tw, "nova-staging", "Nova staging", ref, 8200, env, secret_env, secrets_)
    if "nova" in names:
        sec = PASSWORDS / "nova.secret"
        if not sec.exists():
            fd = os.open(sec, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w") as f:
                f.write(_secrets.token_hex(32))
        pod = read_env_file(LAPTOP_CONF / "pod.env")
        # the laptop's organization: made once, empty, by `nova init --if-new`, kept on the laptop's Mongo between restarts
        env = dict(common_env(a), **{k: pod[k] for k in PLAIN_S3}, **mcp_env(tw, "nova"))
        owner = a.owner or "alice"   # a Tapas name, or a test person's username to look the name up; alice by default
        env["NOVA_TAPAS_OWNER"] = owner if re.search(r"-[0-9a-f]{8}$", owner) else tw.tapas_name(owner)
        secret_env = {"NOVA_SECRET": "NOVA_SECRET"}
        secret_env.update({k: k for k in SECRET_DATA})
        secrets_ = {"NOVA_SECRET": sec.read_text().strip()}
        secrets_.update({k: pod[k] for k in SECRET_DATA})
        with_anthropic(secret_env, secrets_)
        deploy(tw, "nova", "Nova", ref, 8200, env, secret_env, secrets_)
    prune_images(tw)


REGISTRY_CONTAINER = "javo-registry"
K3S_CONTAINER = "javo-tapas-twin-k3s-1"
PRUNED_REPOS = ("nova", "nova-probe")
MANIFEST_TYPES = ("application/vnd.oci.image.index.v1+json, application/vnd.oci.image.manifest.v1+json, "
                  "application/vnd.docker.distribution.manifest.list.v2+json, "
                  "application/vnd.docker.distribution.manifest.v2+json")


def _sh(*cmd):
    return subprocess.run(cmd, capture_output=True, text=True)


def _kept_digests(tw):
    """Every digest an app on the twin names, with the platform manifests of any index among them."""
    kept = set()
    for item in tw.api("GET", "/api/workspaces")[1].get("items") or []:
        image = item.get("image") or ""
        if "@" in image:
            repo, digest = image.split("@", 1)
            kept.add(digest)
            req = urllib.request.Request(f"http://{REGISTRY}/v2/{repo.split('/', 1)[1]}/manifests/{digest}",
                                         headers={"Accept": MANIFEST_TYPES})
            try:
                with urllib.request.urlopen(req, timeout=15) as r:
                    kept.update(m["digest"] for m in json.load(r).get("manifests") or [])
            except (OSError, ValueError):
                pass
    return kept


def prune_images(tw):
    """Delete the Nova images no app on the twin names (owner, 2026-12-10: old images go when a new one is built):
    their manifests in the local registry (then its garbage collection), and their copies in the cluster's node.
    Images of other repositories, and any image a container uses, are left alone."""
    kept = _kept_digests(tw)
    if not kept:
        print("prune: no app names an image by digest; nothing deleted")
        return
    gone = 0
    for repo in PRUNED_REPOS:
        out = _sh("docker", "exec", REGISTRY_CONTAINER, "ls",
                  f"/var/lib/registry/docker/registry/v2/repositories/{repo}/_manifests/revisions/sha256")
        for h in out.stdout.split():
            digest = f"sha256:{h}"
            if digest in kept:
                continue
            req = urllib.request.Request(f"http://{REGISTRY}/v2/{repo}/manifests/{digest}", method="DELETE")
            try:
                urllib.request.urlopen(req, timeout=15).close()
                gone += 1
            except OSError:
                pass
    if gone:
        _sh("docker", "exec", REGISTRY_CONTAINER, "registry", "garbage-collect", "/etc/distribution/config.yml")
    # the node's copies: Nova's images that no container (running or stopped) uses
    ps = _sh("docker", "exec", K3S_CONTAINER, "crictl", "ps", "-a", "-o", "json")
    used = {c.get("imageRef") for c in json.loads(ps.stdout or "{}").get("containers") or []}
    imgs = _sh("docker", "exec", K3S_CONTAINER, "crictl", "images", "-o", "json")
    node = 0
    for img in json.loads(imgs.stdout or "{}").get("images") or []:
        names = (img.get("repoDigests") or []) + (img.get("repoTags") or [])
        if img.get("id") in used or not any(n.split("@")[0].split(":5001/")[-1].split(":")[0] in PRUNED_REPOS
                                            for n in names if n.startswith(REGISTRY)):
            continue
        if any(n.split("@")[-1] in kept for n in names if "@" in n):
            continue
        if _sh("docker", "exec", K3S_CONTAINER, "crictl", "rmi", img["id"]).returncode == 0:
            node += 1
    print(f"prune: {gone} old manifests deleted from the local registry, {node} old images from the cluster's node")


def cmd_prune(tw, a):
    prune_images(tw)


def cmd_status(tw, a):
    for item in tw.api("GET", "/api/workspaces")[1].get("items") or []:
        print(f"{item.get('name')}: {item.get('phase')} {item.get('url', '')}")


def cmd_logs(tw, a):
    print(tw.logs(a.name, a.tail))


def cmd_delete(tw, a):
    tw.api("DELETE", f"/api/workspaces/{a.name}", ok=(200, 202, 204))
    print(f"deleted {a.name}")


def cmd_card(tw, a):
    set_card(tw, a.name)


def cmd_stop(tw, a):
    tw.api("POST", f"/api/workspaces/{a.name}/stop", ok=(200, 202, 204))
    print(f"stopped {a.name}: its definition, secrets and sharing stay; start it again with start {a.name}")


def cmd_start(tw, a):
    tw.api("POST", f"/api/workspaces/{a.name}/start", ok=(200, 202, 204))
    tw.wait_running(a.name)
    print(tw.logs(a.name, a.tail))


def cmd_restart(tw, a):
    tw.api("POST", f"/api/workspaces/{a.name}/restart", ok=(200, 202, 204))
    tw.wait_running(a.name)
    print(tw.logs(a.name, a.tail))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("up")
    s.add_argument("app", nargs="?", default="all", choices=["all", "staging", "nova"])
    s.add_argument("--image", help="image by digest (default: localhost:5001/nova:dev as built by tapas-local.sh)")
    s.add_argument("--replace-secrets", action="store_true", help="replace secrets that already exist with the script's "
                   "values (the Mongo and S3 ones, after the laptop's data was made again); never the Anthropic key")
    s.add_argument("--owner", help="NOVA_TAPAS_OWNER for the apps: the first owner's Tapas name, or a test person's username "
                                   "such as alice (default: alice)")
    s.set_defaults(fn=cmd_up)
    s = sub.add_parser("connect", help="register Nova as a connector in Tapas and connect a person's account")
    s.add_argument("app", nargs="?", default="nova", choices=["nova", "nova-staging"])
    s.add_argument("--admin", default="alice", help="a Tapas platform admin, who registers it (default alice)")
    s.add_argument("--person", default="alice", help="whose account to connect (default alice)")
    s.add_argument("--reconnect", action="store_true", help="connect the person again")
    s.add_argument("--resave-secret", action="store_true", help="send the client secret again (after the Keycloak "
                   "client was made anew with another secret)")
    s.set_defaults(fn=cmd_connect)
    s = sub.add_parser("probe")
    s.add_argument("--image")
    s.set_defaults(fn=cmd_probe)
    sub.add_parser("prune").set_defaults(fn=cmd_prune)
    sub.add_parser("status").set_defaults(fn=cmd_status)
    s = sub.add_parser("logs")
    s.add_argument("name")
    s.add_argument("--tail", type=int, default=60)
    s.set_defaults(fn=cmd_logs)
    s = sub.add_parser("restart")
    s.add_argument("name")
    s.add_argument("--tail", type=int, default=40)
    s.set_defaults(fn=cmd_restart)
    s = sub.add_parser("card")
    s.add_argument("name")
    s.set_defaults(fn=cmd_card)
    s = sub.add_parser("stop")
    s.add_argument("name")
    s.set_defaults(fn=cmd_stop)
    s = sub.add_parser("start")
    s.add_argument("name")
    s.add_argument("--tail", type=int, default=40)
    s.set_defaults(fn=cmd_start)
    s = sub.add_parser("delete")
    s.add_argument("name")
    s.set_defaults(fn=cmd_delete)
    a = p.parse_args()
    global REPLACE_SECRETS
    REPLACE_SECRETS = bool(getattr(a, "replace_secrets", False))
    a.fn(Twin(), a)


if __name__ == "__main__":
    main()
