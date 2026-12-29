"""Nova behind a cluster's gateway that signs people in with Keycloak (``NOVA_AUTH=gateway``, #516): the person is whoever
the gateway's own token names, checked here; every other token, header and cookie names nobody; and since the gateway puts
that token on every request a browser makes, one another site made it send too, such a request gets the checks a session
cookie gets, on the pages, the API and Collabora's address.

The realm is a stub: a key made here, its tokens signed here, its keys served by a patched ``oidc.fetch_json``."""

import json
import re
import shutil
import urllib.parse

import pytest

from conftest import M, item_for, quiet, visit_run, workshop_overlay
from nova import cli, selfcheck
from nova.hub import Denied, Hub
from nova.integrations import gateway, oidc, tapas
from nova.web.server import App
from test_coolpass import DOC, front, get as cool, status, upstream  # noqa: F401
from test_helm_search import _chart, _helm, _parts
from test_mcp_oidc import AUD, CLIENT as MODEL, ENV as MCP_ENV, ISS, KEY, OTHER, Provider, b64, jwt, open_to
from test_mcp_oidc import claims as model_claims
from test_tapas_auth import last_signature

CLIENT = "nova-nova"
HOST = "nova.example.org"
HOME = f"https://{HOST}"
EVIL = {"origin": "https://evil.example.net", "sec-fetch-site": "cross-site"}
SETTINGS = {"NOVA_AUTH": "gateway", "NOVA_OIDC_ISSUER": ISS, "NOVA_GATEWAY_CLIENT": CLIENT}


def said(**more) -> dict:
    """What Keycloak puts in the token the gateway passes on (as seen on a cluster). None takes a claim out."""
    out = model_claims(aud="account", azp=CLIENT, sub="sub-sarah", preferred_username="sarah.martin", name="Sarah Martin",
                       email="sarah.martin@example.org", email_verified=True, groups=["/nova-users", "/finance/analysts"],
                       **{k: v for k, v in more.items() if k in ("iat", "exp")})
    return {k: v for k, v in {**out, **more}.items() if v is not None}


def name_of(readable: str, sub: str) -> str:
    return f"{readable}-{tapas.subject_hash(ISS, sub)[:8]}"


SARAH = name_of("sarah-martin", "sub-sarah")


@pytest.fixture
def realm(monkeypatch):
    p = Provider()
    monkeypatch.setattr(oidc, "fetch_json", p.fetch)
    for k in (*oidc.SETTINGS, *gateway.OWN_SETTINGS, "NOVA_OIDC_JWKS_URL", "KEYCLOAK_URL", "NOVA_PUBLIC_URL"):
        monkeypatch.delenv(k, raising=False)
    for k, v in SETTINGS.items():
        monkeypatch.setenv(k, v)
    gateway._verifier.cache_clear()
    yield p
    gateway._verifier.cache_clear()


class Browser:
    """A browser the gateway signed in: every request it makes carries the token, and the ``Host`` and
    ``X-Forwarded-Proto`` the gateway sends."""

    def __init__(self, app, tok=None):
        self.app, self.tok = app, jwt(said()) if tok is None else tok

    def go(self, method, path, form=None, body=None, headers=None):
        h = {"host": HOST, "x-forwarded-proto": "https", "origin": HOME,
             **({"authorization": f"Bearer {self.tok}"} if self.tok else {}), **(headers or {})}
        data = b""
        if form is not None:
            data = urllib.parse.urlencode(form, doseq=True).encode()
            h["content-type"] = "application/x-www-form-urlencoded"
        if body is not None:
            data = json.dumps(body).encode()
            h["content-type"] = "application/json"
        code, out, payload = self.app.handle(method, path, h, data)
        return code, payload.decode(errors="replace"), out

    def get(self, path, **k):
        return self.go("GET", path, **k)

    def post(self, path, form=None, **k):
        return self.go("POST", path, form=form if form is not None else {}, **k)

    def me(self, **k):
        code, text, _ = self.get("/api/me", **k)
        return json.loads(text)["id"] if code == 200 else code


def is_(hub, mid: str, sub: str = "sub-sarah", readable: str = "sarah-martin") -> None:
    """Make ``mid`` the person this ``sub`` of the realm is."""
    hub.db.members.set(mid, {"external_id": name_of(readable, sub), "tapas_hash": tapas.subject_hash(ISS, sub)})


def people(hub) -> set:
    return {m["id"] for m in hub.members("person")}


# ------------------------------------------------------------------------------------------ who the token names
def test_the_gateways_token_signs_a_person_in_and_a_second_visit_is_the_same_member(hub, realm):
    before, b = people(hub), Browser(App(hub))
    code, page, _ = b.get("/")
    assert code == 200 and "Sarah Martin" in page
    (mid,) = people(hub) - before
    assert b.me() == mid == Browser(App(hub), jwt(said(exp=said()["exp"] + 60))).me()
    m = hub.member(mid)
    assert (m["name"], m["email"], m["kind"], m["roles"]) == ("Sarah Martin", "sarah.martin@example.org", "person", [])
    assert m["external_id"] == SARAH and people(hub) == before | {mid}


def test_a_new_person_is_never_a_member_who_has_the_same_name_username_or_email(hub, realm):
    hub.db.members.set("jo", {"email": "jo@example.org"})
    who = said(sub="sub-other", preferred_username="jo", name=hub.member("jo")["name"], email="jo@example.org")
    assert Browser(App(hub), jwt(who)).me() not in ("jo", 401, 403)
    assert "external_id" not in (hub.db.members.get("jo") or {})


def test_what_the_token_says_of_a_person_and_an_email_that_is_not_verified_is_left_out():
    who = gateway.viewer(said())
    assert who == tapas.Viewer(SARAH, "sarah.martin", "sarah.martin@example.org", "Sarah Martin",
                               ("/nova-users", "/finance/analysts"))
    for unsure in (False, None, "true", 1):
        assert gateway.viewer(said(email_verified=unsure)).email == "", unsure
    odd = gateway.viewer(said(preferred_username="Émilie.Roy_(Québec) of the northern office", name="100%25 \x00Émilie",
                              groups=["/a", 7, "", "/b\n", "/" + "c" * 300]))
    assert odd.id == name_of("emilie-roy-quebec-of", "sub-sarah") and tapas.is_name(odd.id)  # cut as Tapas cuts it
    assert odd.name == "100%25 Émilie" and odd.groups == ("/a",)
    bare = gateway.viewer(said(preferred_username=None, name=None, email=None, groups="/nova-users"))
    assert bare == tapas.Viewer(name_of("u", "sub-sarah"))


def test_the_member_is_asked_for_and_kept_up_to_date_by_the_shared_calls(hub, realm, monkeypatch):
    """The same two calls as in a Tapas app say who a person is; the groups go with them, and give nothing that no list says."""
    seen = []
    join, follow = Hub.join_from_sign_in, Hub.follow_sign_in
    monkeypatch.setattr(Hub, "join_from_sign_in", lambda h, who, **k: seen.append((who, k)) or join(h, who, **k))
    monkeypatch.setattr(Hub, "follow_sign_in", lambda h, m, who: seen.append((m["id"], who)) or follow(h, m, who))
    mid = Browser(App(hub)).me()
    who = gateway.viewer(said())
    assert seen == [(who, {"subject_hash": tapas.subject_hash(ISS, "sub-sarah")}), (mid, who)]
    assert who.groups and hub.roles_of(mid) == []


def test_the_groups_keycloak_puts_a_person_in_give_what_the_list_says_and_are_taken_away_again(hub, realm):
    hub.authz.write([("group:workshop-director", "member", "member:liam")])
    row = hub.propose_sign_in_groups(M(hub, "rana"), {"/finance/analysts": ["workshop-front-desk"], "/analysts": ["workshop-manager"]})
    hub.approve_policy(M(hub, "liam"), "sign_in", "sign_in_groups", row["version"])
    app = App(hub)
    mid = Browser(app).me()
    assert hub.roles_of(mid) == ["workshop-front-desk"]   # by the whole path: /analysts is another group
    assert Browser(app, jwt(said(groups=["/nova-users"]))).me() == mid and hub.roles_of(mid) == []
    assert Browser(app, jwt(said(groups=None))).me() == mid and hub.roles_of(mid) == []


def test_the_pages_for_people_and_settings_are_as_behind_tapas_and_never_name_it(hub, realm):
    is_(hub, "rana", "sub-rana", "rana")
    app = App(hub)
    admin, sarah = Browser(app, jwt(said(sub="sub-rana", preferred_username="rana"))), Browser(app).me()
    hub.db.members.set(sarah, {"external_id": "s-martin-0a1b2c3d"})   # (a name of theirs that is not also their member id)
    team, seen_by_sarah = admin.get("/team")[1], Browser(app).get("/team")[1]
    assert "Add an agent or service" in team and "Add people" not in team
    assert "s-martin-0a1b2c3d" in team and "s-martin-0a1b2c3d" not in seen_by_sarah   # who manages members sees who signs in as whom
    assert "For a group you need, ask" in seen_by_sarah and "To add someone" not in seen_by_sarah
    add = admin.get("/team/new")[1]
    assert "Add an agent or service" in add and 'value="person"' not in add and 'value="agent"' in add
    before = people(hub)
    code, said_, _ = admin.post("/team", {"kind": "person", "name": "Mark Roy"})
    assert "people are not added here" in said_ and people(hub) == before, code
    assert "/settings/sign-in-groups" in admin.get("/settings")[1]
    groups = admin.get("/settings/sign-in-groups")[1]
    assert "Propose the change" in groups and "signs people in itself" not in groups
    assert '<option value="finance/analysts">' in groups   # a group someone was in is offered, as the list spells it
    assert "signs people in itself" not in Browser(app).get("/settings/sign-in-groups")[1]   # nor to who may only look
    code, page, _ = admin.post("/settings/sign-in-groups", {"group-0": "/finance/analysts", "gives-0": ["workshop-front-desk"]})
    assert code == 200 and hub.policy_pending("sign_in", "sign_in_groups")["payload"]["map"] == {"finance/analysts": ["workshop-front-desk"]}
    settings = admin.get("/settings/organization")[1]
    assert 'name="ask_to_join"' in settings and not hub.asks_to_join()
    kept = {k: hub.organization.get(k) or "" for k in ("name", "timezone", "escalation_role")}
    assert admin.post("/settings/organization", {**kept, "_ask_to_join": "1", "ask_to_join": "1"})[0] == 200 and hub.asks_to_join()
    theirs = admin.get(f"/team/{sarah}")[1]
    assert f'<span class="muted">Signs in as:</span> {SARAH}</li>' in theirs   # their history: who they are at Keycloak
    for page in (team, add, groups, theirs, admin.get("/settings/organization")[1], admin.get("/me/settings")[1]):
        assert "Tapas" not in page, re.findall(r".{80}Tapas.{80}", page)


def test_an_organization_that_asks_first_lets_nobody_new_in_until_an_admin_admits_them(hub, realm):
    is_(hub, "jo", "sub-jo", "jo")
    known = Browser(App(hub), jwt(said(sub="sub-jo", preferred_username="jo")))
    assert known.me() == "jo"
    with hub.db:
        hub.db.set_setting("organization_local", {"ask_to_join": True})
    before, new = people(hub), Browser(App(hub))
    code, page, _ = new.get("/team")
    assert code == 403 and "Ask an admin to add you" in page and "signed in through Keycloak" in page and new.me() == 403
    assert people(hub) == before and [r["_id"] for r in hub.db.access_requests.find()] == [SARAH]
    # who is a member already is not asked again, also by a username they changed at Keycloak
    assert known.me() == "jo" and Browser(known.app, jwt(said(sub="sub-jo", preferred_username="joanna"))).me() == "jo"
    is_(hub, "rana", "sub-rana", "rana")
    admin = Browser(known.app, jwt(said(sub="sub-rana", preferred_username="rana")))
    page = admin.get("/team")[1]   # an admin answers it on the Team page
    assert f'action="/team/access/{SARAH}/admit"' in page and "Tapas" not in page and "not verified" not in page
    assert admin.go("POST", f"/team/access/{SARAH}/admit", form={"name": "Sarah Martin"})[0] == 303
    assert hub.member(new.me())["external_id"] == SARAH


def test_someone_switched_off_stays_off_and_is_told_so(hub, realm):
    is_(hub, "jo")
    hub.db.members.set("jo", {"status": "disabled"})
    before, name, b = people(hub), hub.member("jo")["name"], Browser(App(hub))
    code, page, _ = b.get("/")
    assert code == 403 and "Your access is switched off" in page
    assert b.me() == 403 and hub.member("jo")["status"] == "disabled"
    assert people(hub) == before and hub.member("jo")["name"] == name


# ------------------------------------------------------------------------------------------ whom nothing else names
def _tampered() -> str:
    head, _, sig = jwt(said()).split(".")
    return f"{head}.{b64(json.dumps(said(sub='sub-jo')).encode())}.{sig}"


BAD = {
    "another-client": (lambda: jwt(said(azp="grafana-grafana")), "NOVA_GATEWAY_CLIENT"),
    "a-model's-client": (lambda: jwt(said(azp=MODEL, aud=AUD)), "NOVA_GATEWAY_CLIENT"),
    "exchanged-for-the-gateway's-audience": (lambda: jwt(said(azp="tapas", aud=CLIENT)), "NOVA_GATEWAY_CLIENT"),
    "an-id-token": (lambda: jwt(said(typ="ID", aud=CLIENT)), "not an access token"),
    "no-typ": (lambda: jwt(said(typ=None, aud=CLIENT)), "not an access token"),
    "a-refresh-token": (lambda: jwt(said(typ="Refresh")), "not an access token"),
    "a-program's": (lambda: jwt(said(preferred_username="service-account-nova-nova")), "only people sign in"),
    "another-issuer": (lambda: jwt(said(iss="https://id.example.org/realms/other")), "another issuer"),
    "expired": (lambda: jwt(said(exp=said()["exp"] - 361)), "expired"),
    "another-key": (lambda: jwt(said(), OTHER, header={"kid": KEY.kid}), "signature"),
    "tampered": (_tampered, "signature"),
    "alg-none": (lambda: jwt(said(), header={"alg": "none"}, signature=b""), "RS256"),
    "no-sub": (lambda: jwt(said(sub=None)), "no sub"),
    "not-a-token": (lambda: "eyJ.x", "not a token Nova can read"),
    "none": (lambda: "", "forwardAccessToken"),
}


@pytest.mark.parametrize("case", list(BAD))
def test_any_other_token_or_none_is_a_401_and_makes_nobody(hub, realm, case):
    make, why = BAD[case]
    is_(hub, "jo", "sub-jo", "jo")
    b, before, head = Browser(App(hub), make()), people(hub), hub.track.head()["seq"]
    code, page, out = b.get("/team")
    assert code == 401 and "Your sign-in did not reach Nova" in page and why in page and "Location" not in out
    code, text, _ = b.get("/api/me")
    assert code == 401 and why in json.loads(text)["error"]
    assert people(hub) == before and hub.track.head()["seq"] == head


def test_no_unsigned_header_and_no_cookie_of_novas_own_names_anyone(hub, realm):
    is_(hub, "jo")
    said_so = {"x-tapas-id": SARAH, "x-tapas-user": "jo", "x-forwarded-user": "jo", "x-forwarded-email": "jo@example.org",
               "cookie": f"nova_session={hub.start_session(M(hub, 'jo'))}; nova_as=jo"}
    nobody = Browser(App(hub, dev=True), "")
    assert nobody.me(headers=said_so) == 401
    is_(hub, "amara", "sub-amara", "amara")   # with a good token beside them, the token alone says who it is
    assert Browser(nobody.app, jwt(said(sub="sub-amara"))).me(headers=said_so) == "amara"


def test_a_member_s_own_token_works_as_it_did_and_the_older_adapter_is_never_asked(hub, realm):
    class Adapter:  # it takes a username for a member's id
        def authenticate(self, hub, token):
            raise AssertionError("the gateway's token went to KEYCLOAK_URL's adapter")
    app = App(hub, oidc=Adapter())
    assert Browser(app, hub.issue_token(M(hub, "jo"), "jo", "test")).me() == "jo"
    assert Browser(app, jwt(said(azp="nova", preferred_username="jo"))).me() == 401
    app.oidc = None
    assert Browser(app, "nova_not_a_token").me() == 401


def test_the_gateways_token_opens_no_mcp_server_and_a_models_token_no_page(hub, realm, monkeypatch):
    for k, v in MCP_ENV.items():
        monkeypatch.setenv(k, v)
    open_to(hub)
    is_(hub, "jo", "sub-jo", "jo")
    app, ping = App(hub), {"jsonrpc": "2.0", "id": 1, "method": "ping", "params": {}}
    assert Browser(app, jwt(model_claims())).go("POST", "/mcp/organization", body=ping)[0] == 200
    code, text, _ = Browser(app, jwt(said(sub="sub-jo", aud=["account", AUD]))).go("POST", "/mcp/organization", body=ping)
    assert code == 401 and "NOVA_MODEL_CLIENTS" in text
    assert Browser(app, jwt(model_claims())).me() == 401 and Browser(app, jwt(said(sub="sub-jo"))).me() == "jo"


def test_with_no_mcp_settings_the_issuer_alone_is_the_pages_and_mcp_takes_novas_tokens_only(hub, realm, monkeypatch):
    assert oidc.config() is None
    ping = {"jsonrpc": "2.0", "id": 1, "method": "ping", "params": {}}
    assert Browser(App(hub)).go("POST", "/mcp/organization", body=ping)[0] == 401
    monkeypatch.setenv("NOVA_MCP_AUDIENCE", AUD)   # begun and not finished: refused, as without a gateway
    with pytest.raises(oidc.StartupError, match="NOVA_MODEL_CLIENTS"):
        oidc.config()
    monkeypatch.delenv("NOVA_MCP_AUDIENCE")
    monkeypatch.delenv("NOVA_AUTH")
    with pytest.raises(oidc.StartupError, match="NOVA_MCP_AUDIENCE"):  # with no gateway the issuer alone is half of MCP's
        oidc.config()


# ------------------------------------------------------------------------------------------ requests another site made
def test_a_change_another_site_made_the_browser_send_is_refused_with_the_gateways_token_on_it(hub, realm):
    is_(hub, "jo")
    b, body = Browser(App(hub)), {"type": "nothing.happened"}
    for extra in (EVIL, {"origin": "null"}, {"origin": f"http://{HOST}"}, {"origin": ""},
                  {"origin": "", "referer": "https://evil.example.net/x"}):
        code, text, _ = b.go("POST", "/api/events", body=body, headers=extra)
        assert code == 403 and "did not come from this site" in text, (extra, code)
        assert b.post("/me/settings", {"theme": "dark"}, headers=extra)[0] == 403, extra   # a form too
    for extra in ({}, {"origin": "", "referer": f"{HOME}/team"}, {"origin": "", "sec-fetch-site": "same-origin"}):
        assert b.go("POST", "/api/events", body=body, headers=extra)[0] == 200, extra
        assert b.post("/me/settings", {"theme": "dark"}, headers=extra)[0] == 200, extra
    assert b.get("/api/me", headers=EVIL)[0] == 200   # a read changes nothing, and the browser keeps it from that site


def test_a_change_with_a_member_s_own_token_is_not_asked_where_it_came_from(hub, realm):
    api = Browser(App(hub), hub.issue_token(M(hub, "jo"), "jo", "test"))
    assert api.go("POST", "/api/events", body={"type": "nothing.happened"}, headers=EVIL)[0] == 200


def test_a_page_s_api_call_must_say_it_is_json_and_what_only_a_page_may_do_is_done_with_the_gateways_sign_in(hub, realm):
    is_(hub, "rana")
    app = App(hub)
    h = {"host": HOST, "x-forwarded-proto": "https", "origin": HOME, "authorization": f"Bearer {jwt(said())}",
         "content-type": "text/plain"}
    code, _, text = app.handle("POST", "/api/events", h, b'{"type": "nothing.happened"}')
    assert code == 422 and b"application/json" in text
    code, page, _ = Browser(app).post("/settings/organization/export")
    assert code != 403 and "never with a token" not in page
    code, page, _ = Browser(app, hub.issue_token(M(hub, "rana"), "rana", "t")).post("/settings/organization/export")
    assert code == 403 and "never with a token" in page


def test_a_page_says_that_no_other_site_may_frame_it(hub, realm, monkeypatch):
    is_(hub, "jo")
    app = App(hub)
    assert Browser(app).get("/")[2]["X-Frame-Options"] == "SAMEORIGIN"
    assert Browser(app, "").get("/")[2]["X-Frame-Options"] == "SAMEORIGIN"
    assert "X-Frame-Options" not in Browser(app).get("/api/me")[2]
    kept = {"Content-Type": "text/html", "Content-Security-Policy": "sandbox"}
    assert App.not_framed(200, kept, b"") == (200, kept, b"")   # a file has a policy of its own
    for k in SETTINGS:
        monkeypatch.delenv(k)
    assert "X-Frame-Options" not in App(hub).handle("GET", "/login", {}, b"")[1]


# ------------------------------------------------------------------------------------------ Collabora's address
def test_collabora_is_passed_only_with_the_gateways_token_which_is_not_sent_on(front, upstream, realm, monkeypatch):  # noqa: F811
    monkeypatch.setenv("NOVA_AUTH", "gateway")   # ``upstream`` takes it out
    page, tok = "/cool/browser/x/cool.html", f"Authorization: Bearer {jwt(said())}"
    for h in ((), ("X-Tapas-Id: jo-1",), ("Authorization: Bearer nova_x",), ("Cookie: nova_session=x",),
              (f"Authorization: Bearer {jwt(said(azp='grafana-grafana'))}",)):
        assert status(cool(front, page, *h)) == 401, h
    assert upstream.seen() == 0
    assert status(cool(front, page, tok)) == 200
    assert "authorization" not in upstream.heads[0].lower()


def test_a_websocket_or_a_post_to_collabora_that_another_site_made_is_refused(front, upstream, realm, monkeypatch):  # noqa: F811
    monkeypatch.setenv("NOVA_AUTH", "gateway")
    ours = ("Host: " + HOST, "X-Forwarded-Proto: https", f"Authorization: Bearer {jwt(said())}")
    ws = ("Upgrade: websocket", "Connection: Upgrade", "Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==",
          "Sec-WebSocket-Version: 13")

    def ask(method, path, *headers, body=b""):
        lines = [f"{method} {path} HTTP/1.1", *ours, *headers]
        from test_coolpass import raw
        return status(raw(front, ("\r\n".join(lines) + "\r\n\r\n").encode() + body))
    doc, clip = f"/cool/cool/{DOC}/ws", "/cool/cool/clipboard"
    for origin in ("Origin: https://evil.example.net", "Origin: null", f"Origin: http://{HOST}", "X-None: 1"):
        assert ask("GET", doc, *ws, origin) == 403, origin
        assert ask("POST", clip, "Content-Length: 1", origin, body=b"x") == 403, origin
    assert upstream.seen() == 0
    assert ask("GET", doc, *ws, f"Origin: {HOME}") == 101
    assert ask("POST", clip, "Content-Length: 1", f"Origin: {HOME}", body=b"x") == 200


# ------------------------------------------------------------------------------------------ Nova's own sign-in is off
def test_novas_own_sign_in_is_off_and_sign_out_is_the_gateways(hub, realm, monkeypatch):
    is_(hub, "rana")
    app = App(hub, dev=True)
    b = Browser(app)
    for method, path in (("GET", "/login"), ("POST", "/login"), ("GET", "/setup"), ("POST", "/setup"),
                         ("GET", "/logout"), ("GET", "/me/passphrase"), ("POST", "/me/passphrase"),
                         ("GET", "/api/selfcheck")):   # the last is Tapas's
        assert b.go(method, path, form={"member": "jo"} if method == "POST" else None)[0] in (404, 405), (method, path)
    page = b.get("/me/settings")[1]
    assert '<a role="menuitem" href="/logout">Sign out</a>' in page
    assert "Keycloak signs you in." in page and "your passphrase" not in page.lower()
    assert "assphrase" not in b.get("/team/rana")[1] and "setup code" not in b.get("/team/jo")[1]
    monkeypatch.setenv("NOVA_GATEWAY_SIGN_OUT", "https://id.example.org/out?a=1&b=2")
    assert 'href="https://id.example.org/out?a=1&amp;b=2">Sign out</a>' in b.get("/")[1]


def test_the_first_owner_is_the_username_named_and_only_while_there_is_none(realm, monkeypatch):
    fresh = Hub(None, pack=workshop_overlay())   # set up for use, and no owner among its people
    fresh.install(workshop_overlay())
    for m in fresh.members("person"):
        fresh.db.members.set(m["id"], {"status": "disabled"})
    monkeypatch.setenv("NOVA_GATEWAY_OWNER", "sarah.martin")
    app = App(fresh)
    before = people(fresh)   # the name someone is shown by, and chose, is not their username
    early = Browser(app, jwt(said(sub="sub-lee", preferred_username="lee.chen", name="sarah.martin")))
    code, page, _ = early.get("/")
    assert code == 403 and "Nova is not set up yet" in page and early.me() == 403
    assert people(fresh) == before and not fresh.policy_owner_count()
    owner = Browser(app).me()
    assert fresh.is_organization_owner(fresh.member(owner)) and fresh.is_policy_owner(fresh.member(owner))
    assert fresh.member(owner)["external_id"] == SARAH and Browser(app).me() == owner
    assert fresh.member(early.me())["roles"] == []   # in, now that there is an owner
    again = Browser(app, jwt(said(sub="sub-later"))).me()   # the same username on another account, later
    assert again != owner and not fresh.is_policy_owner(fresh.member(again)) and fresh.policy_owner_count() == 1


# ------------------------------------------------------------------------------------------ signing
@pytest.mark.parametrize("over_the_api", [False, True])
def test_a_signature_asks_for_no_passphrase_and_says_it_was_made_through_the_gateway(hub, realm, over_the_api):
    from nova.agents.runner import run_all_local
    run_all_local(hub, log=quiet)
    run = visit_run(hub)
    is_(hub, "amara")
    hub.set_passphrase(M(hub, "amara"), "amara", "copper lantern maple 42")   # they hold one from before: it is not asked
    b = Browser(App(hub))
    note = {"subjective": "Noisy fan 4 days", "objective": "", "assessment": "Worn fan bearing", "plan": "Fluids",
            "fault_codes": "462", "assign:workshop-appointment-request/sign": "amara"}
    assert b.post(f"/items/{item_for(hub, run, 'edit')}/complete", note)[0] == 303
    sign = item_for(hub, run, "sign")
    page = b.get(f"/items/{sign}/decide?outcome=sign")[1]
    assert 'name="passphrase"' not in page and "You are signed in through Keycloak" in page
    move = {"outcome": "sign", "comment": "Reviewed", "seen": re.search(r'name="seen" value="([0-9a-f]{64})"', page).group(1)}
    if over_the_api:   # a page's own call: the token on it is the gateway's, not a credential given for this signature
        assert b.go("POST", f"/api/items/{sign}/decide", body=move)[0] == 200
    else:
        assert b.post(f"/items/{sign}/decide", move)[0] == 303
    ev = last_signature(hub, "amara")
    assert ev["data"]["through"] == {"how": "gateway", "name": SARAH, "issuer": ISS, "client": CLIENT}
    assert hub.track.verify_signature(ev) and hub.track.verify()["ok"]


def test_an_agent_never_signs_through_the_gateway(hub):
    with pytest.raises(Denied):
        hub.confirm_gateway_signer(M(hub, "scribe-agent"), SARAH, ISS, CLIENT)


# ------------------------------------------------------------------------------------------ the settings
def test_one_answer_to_who_signs_people_in():
    assert gateway.signs_people_in({}) == "" and gateway.signs_people_in({"NOVA_AUTH": " Gateway "}) == "Keycloak"
    assert gateway.signs_people_in({"NOVA_AUTH": "tapas"}) == "Tapas"
    assert not gateway.enabled({"NOVA_AUTH": "tapas"}) and not tapas.enabled({"NOVA_AUTH": "gateway"})


@pytest.mark.parametrize("env, says", [
    ({"NOVA_AUTH": "gatway"}, "NOVA_AUTH is 'gatway'"),
    ({"NOVA_GATEWAY_CLIENT": CLIENT}, "NOVA_GATEWAY_CLIENT: only for NOVA_AUTH=gateway"),
    ({"NOVA_AUTH": "tapas", "NOVA_GATEWAY_OWNER": "jo"}, "NOVA_GATEWAY_OWNER: only for"),
    ({"NOVA_AUTH": "gateway"}, "Not set: NOVA_OIDC_ISSUER, NOVA_GATEWAY_CLIENT"),
    ({**SETTINGS, "NOVA_GATEWAY_CLIENT": " "}, "Not set: NOVA_GATEWAY_CLIENT"),
    ({**SETTINGS, "NOVA_OIDC_ISSUER": ""}, "Not set: NOVA_OIDC_ISSUER"),
    ({**SETTINGS, "KEYCLOAK_URL": "http://keycloak:8080"}, "take KEYCLOAK_URL out"),
    ({**SETTINGS, **{**MCP_ENV, "NOVA_MODEL_CLIENTS": f"tapas-chat, {CLIENT}"}}, "NOVA_MODEL_CLIENTS lists nova-nova"),
    ({**SETTINGS, "NOVA_GATEWAY_SIGN_OUT": "javascript:alert(1)"}, "NOVA_GATEWAY_SIGN_OUT"),
    ({**SETTINGS, "NOVA_GATEWAY_SIGN_OUT": "//evil.example.net"}, "NOVA_GATEWAY_SIGN_OUT"),
])
def test_settings_nova_cannot_run_with_are_refused_in_words(env, says):
    with pytest.raises(gateway.StartupError) as exc:
        gateway.check_start(env)
    assert says in str(exc.value)


def test_settings_that_go_together_are_taken():
    for env in ({}, {"NOVA_AUTH": "tapas"}, {"KEYCLOAK_URL": "http://k"}, SETTINGS, {**SETTINGS, **MCP_ENV},
                {**SETTINGS, "NOVA_GATEWAY_SIGN_OUT": "/oauth2/sign_out"}):
        gateway.check_start(env)


def test_nova_serve_says_why_it_will_not_start(monkeypatch, tmp_path, realm):
    h = Hub(tmp_path / "state", pack=workshop_overlay())
    h.install(workshop_overlay())
    def served(*a, **k):   # a start that is not refused ends here, and never waits for a request
        raise AssertionError("Nova started")
    monkeypatch.setattr(cli, "start_job_loop", served)
    monkeypatch.setattr("nova.web.server.serve", served)
    serve = ["--state", str(tmp_path / "state"), "serve", "--port", "0", "--job-workers", "1"]
    with pytest.raises(SystemExit, match="in gateway mode Keycloak signs people in"):
        cli.main([*serve, "--dev"])
    monkeypatch.delenv("NOVA_GATEWAY_CLIENT")
    with pytest.raises(SystemExit, match="Not set: NOVA_GATEWAY_CLIENT"):
        cli.main(serve)


def test_the_realms_keys_are_read_once_and_from_the_address_given(hub, realm, monkeypatch):
    monkeypatch.setenv("NOVA_OIDC_JWKS_URL", "http://keycloak.svc/certs")
    b = Browser(App(hub))
    assert b.me() == b.me() == Browser(App(hub)).me() and realm.asked == ["http://keycloak.svc/certs"]


def test_the_self_check_asks_that_a_request_naming_nobody_is_refused(monkeypatch):
    answers = {"/": 200, "/api/me": 401}
    monkeypatch.setattr(selfcheck, "fetch", lambda ctx, path, **k: (answers[path], {}, b""))
    with pytest.raises(selfcheck.CheckFailed, match="200, not 401"):
        selfcheck.no_viewer_is_refused(selfcheck.Context(dict(SETTINGS)))
    assert selfcheck.no_viewer_is_refused(selfcheck.Context({})) is None


# ------------------------------------------------------------------------------------------ the chart
helm = pytest.mark.skipif(not shutil.which("helm"), reason="helm is not installed")
ON = ("gatewaySignIn.enabled=true", f"gatewaySignIn.issuer={ISS}", f"gatewaySignIn.client={CLIENT}")


@pytest.mark.integration   # helm
@helm
def test_the_chart_leaves_it_off_and_one_switch_gives_nova_settings_it_starts_with():
    off, on = _parts(_chart()), _parts(_chart(*ON, "gatewaySignIn.owner=sarah.martin",
                                              "gatewaySignIn.jwksUrl=http://keycloak.svc/certs"))
    assert "NOVA_AUTH" not in "".join(off) and on[0] == off[0]
    env = dict(re.findall(r'- \{ name: (NOVA_\w+), value: "([^"]*)" \}', on[1]))
    assert env == {**SETTINGS, "NOVA_GATEWAY_OWNER": "sarah.martin", "NOVA_OIDC_JWKS_URL": "http://keycloak.svc/certs"}
    gateway.check_start(env)


@pytest.mark.integration   # helm
@helm
@pytest.mark.parametrize("values, says", [
    (ON[:2], "gatewaySignIn.client"),
    ((ON[0], ON[2]), "gatewaySignIn.issuer"),
    ((*ON, "hub.env.NOVA_AUTH=tapas"), "take NOVA_AUTH out of hub.env"),
    ((*ON, f"hub.env.NOVA_OIDC_ISSUER={ISS}"), "take NOVA_OIDC_ISSUER out of hub.env")])
def test_the_chart_refuses_what_does_not_go_together(values, says):
    done = _helm(*values)
    assert done.returncode != 0 and says in done.stderr
