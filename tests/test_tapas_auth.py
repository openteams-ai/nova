"""Nova as a Tapas app, sign-in from the gateway's headers (``docs/plans/nova-in-tapas.md``, Phase 3A): the headers
decoded and trusted, a name nobody here knows leaving one access request, invites that never admit, the first owner,
the same person found over MCP by Tapas's hash, Nova's own sign-in off, a signature with no passphrase, the demo picker
and the same-origin check on a header-authenticated browser."""

import json
import re
import urllib.parse

import pytest

from conftest import M, workshop_overlay, item_for, quiet, visit_run
from nova.hub import Denied, Hub, Invalid, NotFound
from nova.integrations import tapas
from nova.web.server import App

ISS = "https://id.example.org/realms/team"


def tapas_id(readable: str, sub: str, n: int = 8) -> str:
    """The name Tapas gives a person: a readable part and the start of their hash."""
    return f"{readable}-{tapas.subject_hash(ISS, sub)[:n]}"


ALICE = tapas_id("alice", "sub-alice")
BOB = tapas_id("bob", "sub-bob")


@pytest.fixture
def tapas_env(monkeypatch, tapas_runtime):
    monkeypatch.setenv("NOVA_AUTH", "tapas")
    monkeypatch.setenv("NOVA_PUBLIC_URL", "https://apps.example.org/u/nova-owner/nova")
    monkeypatch.delenv("NOVA_DEMO_PICKER", raising=False)
    monkeypatch.delenv("NOVA_TAPAS_OWNER", raising=False)


class Viewer:
    """A browser behind Tapas's gateway: every request carries the headers the gateway adds, and the browser's own
    ``Host`` (the gateway keeps it) and ``X-Forwarded-Proto``."""

    def __init__(self, app, who=ALICE, **headers):
        self.app, self.who = app, who
        self.extra = {"x-tapas-user": "alice", "x-tapas-email": "alice@example.org", "x-tapas-name": "Alice Example",
                      "x-tapas-groups": "staff", **headers}

    def go(self, method, path, form=None, body=None, headers=None, signed_in=True):
        h = {"host": "apps.example.org", "x-forwarded-proto": "https", "origin": "https://apps.example.org",
             **({"x-tapas-id": self.who, **self.extra} if signed_in and self.who else {}), **(headers or {})}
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


def last_signature(hub, actor: str) -> dict:
    """The newest signature event the member made."""
    return max(hub.db.events.find({"actor": actor, "signature": {"$ne": None}}), key=lambda e: e["seq"])


def admit_as(hub, mid: str, tid: str) -> None:
    """Make ``mid`` the member Tapas name ``tid`` is (what an admin's admitting writes)."""
    hub.db.members.set(mid, {"external_id": tid})


# ------------------------------------------------------------------------------------------------ the headers
def test_a_request_with_no_tapas_name_is_a_401_for_pages_and_the_api(hub, tapas_env):
    app = App(hub)
    nobody = Viewer(app, who=None)
    for path in ("/", "/team", "/records"):
        code, page, _ = nobody.get(path)
        assert code == 401 and "Tapas" in page, (path, code)
    code, said, _ = nobody.get("/api/me")
    assert code == 401 and "error" in json.loads(said)
    # a name that is not one Tapas makes is no name
    code, _, _ = Viewer(app, who="Alice Example; drop").get("/api/me")
    assert code == 401


def test_bearer_tokens_keep_working_with_or_without_the_tapas_headers(hub, tapas_env):
    app = App(hub)
    tok = hub.issue_token(M(hub, "jo"), "jo", "test")
    code, said, _ = Viewer(app, who=None).get("/api/me", headers={"authorization": f"Bearer {tok}"})
    assert code == 200 and json.loads(said)["id"] == "jo"
    code, _, _ = Viewer(app, who=None).get("/api/me", headers={"authorization": "Bearer nova_not_a_token"})
    assert code == 401


def test_header_values_are_percent_decoded_and_the_name_is_the_key(hub, tapas_env):
    app = App(hub)
    v = Viewer(app, who=ALICE, **{"x-tapas-name": "%C3%89milie%20Roy%20%28Qu%C3%A9bec%29",
                                  "x-tapas-user": "emilie.roy", "x-tapas-email": "emilie%40example.org",
                                  "x-tapas-groups": "staff,Ops%2C%20East,%C3%A9quipe"})
    code, page, _ = v.get("/")
    assert code == 403 and "Ask an admin to add you" in page and "Émilie Roy (Québec)" in page
    row = hub.db.access_requests.get(ALICE)
    assert row["display"] == "Émilie Roy (Québec)" and row["username"] == "emilie.roy"
    assert row["email"] == "emilie@example.org" and row["groups"] == ["staff", "Ops, East", "équipe"]
    # Tapas's own groups never give a role
    assert not hub.member_by_tapas(ALICE)


def test_the_headers_are_believed_from_any_peer_address(hub, tapas_env, monkeypatch):
    """Only Tapas's gateway reaches the pod; its address may be in 100.64.0.0/10, which Python does not call private.
    Over real HTTP, with the listener saying the peer is not near, the headers and the same-origin check still work."""
    import threading
    import urllib.error
    import urllib.request
    from http.server import ThreadingHTTPServer
    from nova.web import server
    monkeypatch.setattr(server, "_near", lambda peer: False)
    admit_as(hub, "jo", ALICE)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.make_handler(App(hub)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_port}"

    def call(method, path, headers, data=None):
        req = urllib.request.Request(base + path, data=data, method=method, headers={
            "Host": "apps.example.org", "X-Tapas-Id": ALICE, "X-Forwarded-Proto": "https", **headers})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.status, r.read().decode()
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read().decode()
    try:
        code, said = call("GET", "/api/me", {})
        assert code == 200 and json.loads(said)["id"] == "jo"
        post = {"Content-Type": "application/json"}
        body = b'{"type": "nothing.happened"}'
        assert call("POST", "/api/events", {**post, "Origin": "https://apps.example.org"}, body)[0] == 200
        assert call("POST", "/api/events", {**post, "Origin": "https://evil.example.net"}, body)[0] == 403
        assert call("POST", "/api/events", post, body)[0] == 403  # nothing says where it came from
    finally:
        httpd.shutdown()
        httpd.server_close()


# ------------------------------------------------------------------------------------------------ finding the member
def test_a_known_tapas_name_is_that_member(hub, tapas_env):
    admit_as(hub, "jo", ALICE)
    code, said, _ = Viewer(App(hub)).get("/api/me")
    assert code == 200 and json.loads(said)["id"] == "jo"
    assert Viewer(App(hub)).get("/team")[0] == 200


def test_a_switched_off_member_is_refused_not_asked_again(hub, tapas_env):
    admit_as(hub, "jo", ALICE)
    hub.db.members.set("jo", {"status": "disabled"})
    code, page, _ = Viewer(App(hub)).get("/")
    assert code == 403 and "switched off" in page and not hub.db.access_requests.get(ALICE)


def test_an_unknown_name_leaves_one_access_request_an_admin_admits(hub, tapas_env):
    app, rana = App(hub), M(hub, "rana")
    before = hub.policy_owner_count()
    for _ in range(3):
        code, page, _ = Viewer(app).get("/")
        assert code == 403 and "Ask an admin to add you" in page
    assert len(hub.db.access_requests.find()) == 1
    asked = [e for e in hub.db.events.find({"action": "access.requested"})]
    assert len(asked) == 1 and asked[0]["data"]["email"] == "alice@example.org"
    # on the Members page, for an admin
    admin = Viewer(app, who=tapas_id("rana", "sub-rana"))
    admit_as(hub, "rana", admin.who)
    code, team, _ = admin.get("/team")
    assert code == 200 and "Asking to join" in team and "Alice Example" in team and ALICE in team
    # one who cannot manage members does not see it
    admit_as(hub, "liam", BOB)
    assert "Asking to join" not in Viewer(app, who=BOB).get("/team")[1]
    # admitted, with the roles chosen
    role = "workshop-front-desk"
    code, _, out = admin.post(f"/team/access/{ALICE}/admit", {"name": "Alice Example", "roles": [role]})
    assert code == 303
    alice = hub.member_by_tapas(ALICE)
    assert alice["name"] == "Alice Example" and alice["external_id"] == ALICE
    # a role rana's say alone does not give waits for a second policy owner, as for any member added
    assert role in alice["roles"] or role in (hub.role_request(alice["id"]) or {}).get("roles", [])
    assert alice["email"] == "alice@example.org" and alice["kind"] == "person"
    assert not hub.db.access_requests.get(ALICE)
    assert hub.db.events.exists({"action": "access.admitted", "actor": "rana"})
    # and she is in
    code, said, _ = Viewer(app).get("/api/me")
    assert code == 200 and json.loads(said)["id"] == alice["id"]
    assert hub.policy_owner_count() == before and hub.track.verify()["ok"]
    # a Tapas name is one member's
    with pytest.raises(Invalid):
        hub.add_member(rana, {"id": "alice-two", "name": "Alice Two", "roles": [], "external_id": ALICE})


def test_a_request_can_be_declined_and_it_is_on_the_track(hub, tapas_env):
    app = App(hub)
    Viewer(app).get("/")
    admin = Viewer(app, who=tapas_id("rana", "sub-rana"))
    admit_as(hub, "rana", admin.who)
    code, _, _ = admin.post(f"/team/access/{ALICE}/decline", {"reason": "not our team"})
    assert code == 303 and not hub.db.access_requests.get(ALICE)
    ev = hub.db.events.find_one({"action": "access.declined"})
    assert ev["actor"] == "rana" and ev["data"]["reason"] == "not our team"
    assert not hub.member_by_tapas(ALICE)
    # someone who may not manage members cannot answer
    Viewer(app).get("/")
    admit_as(hub, "liam", BOB)
    code, _, _ = Viewer(app, who=BOB).post(f"/team/access/{ALICE}/decline", {})
    assert code == 403 and hub.db.access_requests.get(ALICE)


def test_an_invite_suggests_roles_in_words_and_admits_no_one(hub, tapas_env):
    app = App(hub)
    admin = Viewer(app, who=tapas_id("rana", "sub-rana"))
    admit_as(hub, "rana", admin.who)
    role = "workshop-front-desk"
    code, _, _ = admin.post("/team/invite", {"email": "Alice@Example.org", "roles": [role]})
    assert code == 303 and hub.db.access_invites.get("alice@example.org")["roles"] == [role]
    assert hub.db.events.exists({"action": "access.invited", "actor": "rana"})
    # the visit does not let her in, and tells her nothing of invites (an email she typed is no proof, and this
    # would tell anyone which emails are invited)
    code, page, _ = Viewer(app).get("/")
    assert code == 403 and "invite" not in page
    code, _, _ = Viewer(app).get("/api/me")
    assert code == 403 and not hub.member_by_tapas(ALICE)
    # the admin is told the email only matches, that it is not verified, and sees the roles as words, none ticked
    team = admin.get("/team")[1]
    assert "email matches an invite from" in team and "email not verified" in team and "invited by" not in team
    assert (hub.db.roles.get(role)["name"]) in team.split("suggested:")[1].split(".")[0]
    assert "checked" not in team.split('id="ask-')[1].split("</form>")[0]
    assert hub.access_requests(M(hub, "rana"))[-1]["invited"] is True
    # another email is not invited
    other = Viewer(app, who=BOB, **{"x-tapas-email": "bob@example.org"})
    other.get("/")
    assert hub.access_requests(M(hub, "rana"))[-1]["invited"] is False
    # withdrawn
    assert admin.post("/team/invite/withdraw", {"email": "alice@example.org"})[0] == 303
    assert not hub.db.access_invites.get("alice@example.org")
    with pytest.raises(Invalid):
        hub.invite_email(M(hub, "rana"), "not an email", [])
    with pytest.raises(Invalid):
        hub.invite_email(M(hub, "rana"), "x@example.org", ["no-such-role"])


def test_admitting_a_request_keeps_the_invite_unless_the_admin_uses_it(hub, tapas_env):
    """Someone can put an invitee's email on their own account. Admitting that account must not use up the invite
    meant for the real person: it stays until withdrawn, or until the admin ticks that it was for this one."""
    app = App(hub)
    admin = Viewer(app, who=tapas_id("rana", "sub-rana"))
    admit_as(hub, "rana", admin.who)
    admin.post("/team/invite", {"email": "alice@example.org", "roles": ["workshop-front-desk"]})
    Viewer(app).get("/")
    assert admin.post(f"/team/access/{ALICE}/admit", {"name": "Not Alice", "roles": []})[0] == 303
    assert hub.member_by_tapas(ALICE) and hub.db.access_invites.get("alice@example.org")
    assert hub.db.events.find_one({"action": "access.admitted"})["data"]["invite_used"] is False
    # an admin who knows it was for this person uses it up
    Viewer(app, who=BOB, **{"x-tapas-email": "alice@example.org"}).get("/")
    assert hub.access_requests(M(hub, "rana"))[-1]["invited"] is True
    assert admin.post(f"/team/access/{BOB}/admit", {"name": "Alice", "roles": [], "use_invite": "1"})[0] == 303
    assert not hub.db.access_invites.get("alice@example.org")
    assert hub.db.events.find({"action": "access.admitted"})[-1]["data"]["invite_used"] is True


def test_the_team_page_warns_of_an_email_that_is_not_only_one_requests(hub, tapas_env):
    app = App(hub)
    admin = Viewer(app, who=tapas_id("rana", "sub-rana"))
    admit_as(hub, "rana", admin.who)
    mail = {"x-tapas-email": "Shared@Example.org"}
    Viewer(app, who=ALICE, **mail).get("/")
    Viewer(app, who=BOB, **mail).get("/")
    team = admin.get("/team")[1]
    assert team.count("is also on 1 other open request") == 2 and BOB in team.split("is also on")[1]
    # an email a member has already
    hub.db.members.set("jo", {"email": "jo@example.org"})
    Viewer(app, who=tapas_id("eve", "sub-eve"), **{"x-tapas-email": "JO@example.org"}).get("/")
    team = admin.get("/team")[1]
    assert f"is already the email of {hub.member('jo')['name']}" in team
    # a request with a lone email has no warning
    Viewer(app, who=tapas_id("zed", "sub-zed"), **{"x-tapas-email": "zed@example.org"}).get("/")
    zed = [r for r in hub.access_requests(M(hub, "rana")) if r["email"] == "zed@example.org"][0]
    assert zed["same_email_requests"] == [] and zed["member_with_email"] == []


# ------------------------------------------------------------------------------------------------ the first owner
@pytest.fixture
def fresh(tapas_env):
    """An organization set up for use: its overlay's people and agents, no owner among them."""
    h = Hub(None, pack=workshop_overlay())
    h.install(workshop_overlay())
    return h


def test_the_first_visit_by_the_named_owner_makes_them_the_owner(fresh, monkeypatch):
    hub = fresh
    for m in hub.members("person"):
        hub.db.members.set(m["id"], {"status": "disabled"})
    assert hub.policy_owner_count() == 0
    monkeypatch.setenv("NOVA_TAPAS_OWNER", ALICE)
    app = App(hub)
    # someone else is asked to wait; the named one is made the owner, once
    code, _, _ = Viewer(app, who=BOB).get("/")
    assert code == 403 and not hub.member_by_tapas(BOB)
    code, said, _ = Viewer(app).get("/api/me")
    me = json.loads(said)
    assert code == 200 and me["name"] == "Alice Example"
    owner = hub.member_by_tapas(ALICE)
    assert hub.is_policy_owner(owner) and hub.can(owner, "member_admin", "organization:main")
    ev = hub.db.events.find_one({"action": "member.owner_first"})
    assert ev["actor_kind"] == "installer" and ev["data"]["tapas_id"] == ALICE
    assert Viewer(app).get("/team")[0] == 200
    # a second owner by that name, or a later visit, makes no more
    Viewer(app).get("/")
    assert hub.db.members.count({"external_id": ALICE}) == 1 and hub.track.verify()["ok"]


def test_the_owner_name_does_nothing_once_there_is_an_owner(hub, tapas_env, monkeypatch):
    monkeypatch.setenv("NOVA_TAPAS_OWNER", ALICE)
    code, page, _ = Viewer(App(hub)).get("/")
    assert code == 403 and not hub.member_by_tapas(ALICE) and hub.db.access_requests.get(ALICE)


def test_two_first_visits_by_the_owner_make_one_owner_and_no_request(fresh, monkeypatch):
    """Both find no member and no owner, and the loser of the check inside the transaction must be told who the winner
    made, never recorded as a request that could not be admitted."""
    import threading
    hub = fresh
    for m in hub.members("person"):
        hub.db.members.set(m["id"], {"status": "disabled"})
    monkeypatch.setenv("NOVA_TAPAS_OWNER", ALICE)
    app = App(hub)
    both = threading.Barrier(2, timeout=20)
    free = hub._free_member_id

    def meet(base):  # both are past the first checks before either takes the transaction
        both.wait()
        return free(base)
    monkeypatch.setattr(hub, "_free_member_id", meet)
    got = []

    def visit():
        try:
            got.append(app.tapas_authenticate({"x-tapas-id": ALICE, "x-tapas-name": "Alice Example",
                                               "x-tapas-user": "alice", "x-tapas-email": "alice@example.org"}))
        except Exception as exc:  # noqa: BLE001: the test says what it was
            got.append(exc)
    threads = [threading.Thread(target=visit) for _ in range(2)]
    [t.start() for t in threads]
    [t.join(30) for t in threads]
    assert len(got) == 2 and all(isinstance(g, dict) for g in got), got
    assert got[0]["id"] == got[1]["id"] == hub.member_by_tapas(ALICE)["id"]
    assert hub.db.members.count({"external_id": ALICE}) == 1
    assert not hub.db.access_requests.get(ALICE) and not hub.db.events.exists({"action": "access.requested"})
    assert hub.db.events.count({"action": "member.owner_first"}) == 1 and hub.track.verify()["ok"]


# ---------------------------------------------------------------------------------------- the same person over MCP
def _tapas_members(hub):
    admit_as(hub, "jo", ALICE)
    admit_as(hub, "rana", BOB)


def test_mcp_finds_the_member_by_the_hash_and_keeps_it(hub):
    _tapas_members(hub)
    got = hub.member_by_tapas_hash(ISS, "sub-alice")
    assert got["id"] == "jo"
    assert hub.db.members.get("jo")["tapas_hash"] == tapas.subject_hash(ISS, "sub-alice")
    assert hub.db.events.exists({"action": "member.tapas_linked", "actor": "jo"})
    # found by the full hash from then on, even if the name later were not
    hub.db.members.set("jo", {"external_id": "renamed-by-hand"})
    assert hub.member_by_tapas_hash(ISS, "sub-alice")["id"] == "jo"
    assert hub.db.events.count({"action": "member.tapas_linked"}) == 1


def test_mcp_refuses_no_match_and_more_than_one(hub):
    _tapas_members(hub)
    with pytest.raises(Denied):
        hub.member_by_tapas_hash(ISS, "sub-nobody")
    with pytest.raises(Denied):
        hub.member_by_tapas_hash("", "sub-alice")
    # two members whose names end in hex the same hash starts with
    full = tapas.subject_hash(ISS, "sub-carol")
    hub.db.members.set("liam", {"external_id": f"carol-{full[:8]}"})
    hub.db.members.set("amara", {"external_id": f"caroline-{full[:12]}"})
    with pytest.raises(Denied) as exc:
        hub.member_by_tapas_hash(ISS, "sub-carol")
    assert "more than one" in str(exc.value)
    assert not hub.db.members.get("liam").get("tapas_hash")  # none was given it


def test_mcp_never_gives_a_name_to_another_person_with_the_same_start(hub):
    """Two people can share the first 8 hex; a member who has a full hash of their own is not the other one."""
    _tapas_members(hub)
    hub.db.members.set("jo", {"tapas_hash": "ff" * 32})  # jo is another subject, whose hash starts the same
    with pytest.raises(Denied):
        hub.member_by_tapas_hash(ISS, "sub-alice")
    assert hub.member_by_tapas_hash(ISS, "sub-bob")["id"] == "rana"  # the others are as they were


def test_mcp_refuses_a_member_switched_off(hub):
    _tapas_members(hub)
    hub.db.members.set("jo", {"status": "disabled"})
    with pytest.raises(Denied):
        hub.member_by_tapas_hash(ISS, "sub-alice")


def test_tapas_names_end_in_their_hex():
    assert tapas.hex_part(ALICE) == tapas.subject_hash(ISS, "sub-alice")[:8]
    assert tapas.hex_part("alice") == "" and tapas.hex_part("alice-xyz") == "" and tapas.hex_part("a-1b") == ""


# ---------------------------------------------------------------------------------------- Nova's own sign-in is off
def test_nova_s_own_sign_in_is_off_in_tapas_mode(hub, tapas_env):
    app = App(hub, dev=True)
    v = Viewer(app)
    for method, path in (("GET", "/login"), ("POST", "/login"), ("GET", "/setup"), ("POST", "/setup"),
                         ("GET", "/logout"), ("GET", "/me/passphrase"), ("POST", "/me/passphrase")):
        code, _, _ = v.go(method, path, form={"member": "jo"} if method == "POST" else None)
        assert code in (404, 405), (method, path, code)
    # a dev cookie or a session cookie says nothing
    sess = hub.start_session(M(hub, "jo"))
    code, _, _ = v.get("/api/me", headers={"cookie": f"nova_session={sess}; nova_as=jo"})
    assert code == 403  # Tapas says who she is: nobody here
    code, _, _ = Viewer(app, who=None).get("/api/me", headers={"cookie": f"nova_session={sess}; nova_as=jo"})
    assert code == 401


def test_outside_tapas_mode_nothing_changes(hub, monkeypatch):
    monkeypatch.delenv("NOVA_AUTH", raising=False)
    app = App(hub)
    assert app.handle("GET", "/login", {}, b"")[0] == 200
    code, hdr, _ = app.handle("GET", "/", {}, b"")
    assert code == 303 and hdr["Location"] == "/login"
    assert app.handle("GET", "/api/me", {"x-tapas-id": ALICE}, b"")[0] == 401  # the headers mean nothing


def test_tapas_mode_will_not_serve_without_its_public_address(hub, monkeypatch):
    monkeypatch.setenv("NOVA_AUTH", "tapas")
    monkeypatch.setenv("NOVA_SHARED_ORIGIN_OK", "1")  # the address below has a path
    monkeypatch.delenv("NOVA_PUBLIC_URL", raising=False)
    with pytest.raises(tapas.StartupError) as exc:
        tapas.check_start(hub)
    assert "NOVA_PUBLIC_URL" in str(exc.value)
    tapas.check_start(hub, serving=False)  # building the app alone does not ask for it
    monkeypatch.setenv("NOVA_PUBLIC_URL", "https://o-nova.apps.example.org/")  # subdomain mode: no path in it
    tapas.check_start(hub)


def test_nova_serve_says_why_it_will_not_start(monkeypatch, tmp_path, capsys, tapas_runtime):
    from nova import cli
    monkeypatch.setenv("NOVA_AUTH", "tapas")
    monkeypatch.delenv("NOVA_PUBLIC_URL", raising=False)
    h = Hub(tmp_path / "state", pack=workshop_overlay())
    h.install(workshop_overlay())
    with pytest.raises(SystemExit) as exc:
        cli.main(["--state", str(tmp_path / "state"), "serve", "--port", "0"])
    assert "NOVA_PUBLIC_URL" in str(exc.value)


def test_a_hub_that_is_not_a_demo_is_not_served_in_path_mode(fresh, hub, demo_flagged, monkeypatch, capsys):
    """In path mode every app on the host shares one origin: no organization is accepted there unasked (a demo's no longer)."""
    assert fresh.is_demo() is False and hub.is_demo() is True
    monkeypatch.delenv("NOVA_SHARED_ORIGIN_OK", raising=False)
    monkeypatch.setenv("NOVA_PUBLIC_URL", "https://apps.example.org/u/o/nova")
    with pytest.raises(tapas.StartupError) as exc:
        tapas.check_start(fresh)
    assert "NOVA_SHARED_ORIGIN_OK" in str(exc.value) and "/u/o/nova" in str(exc.value)
    tapas.check_start(fresh, serving=False)  # building the app alone does not ask for it
    with pytest.raises(tapas.StartupError):  # a demo is no exception any more
        tapas.check_start(hub)
    monkeypatch.setenv("NOVA_PUBLIC_URL", "https://o-nova.apps.example.org/")  # subdomain mode: no path
    tapas.check_start(fresh)
    monkeypatch.setenv("NOVA_PUBLIC_URL", "https://apps.example.org/u/o/nova")
    monkeypatch.setenv("NOVA_SHARED_ORIGIN_OK", "1")  # a test app's way round it, said in the log
    capsys.readouterr()
    tapas.check_start(fresh)
    assert "NOVA_SHARED_ORIGIN_OK" in capsys.readouterr().err


def test_nova_serve_refuses_a_hub_that_is_not_a_demo_in_path_mode(monkeypatch, tmp_path, tapas_runtime):
    from nova import cli
    monkeypatch.setenv("NOVA_AUTH", "tapas")
    monkeypatch.setenv("NOVA_PUBLIC_URL", "https://apps.example.org/u/o/nova")
    monkeypatch.delenv("NOVA_SHARED_ORIGIN_OK", raising=False)
    h = Hub(tmp_path / "state", pack=workshop_overlay())
    h.install(workshop_overlay())
    with pytest.raises(SystemExit) as exc:
        cli.main(["--state", str(tmp_path / "state"), "serve", "--port", "0"])
    assert "NOVA_SHARED_ORIGIN_OK" in str(exc.value)


# ------------------------------------------------------------------------------------------------ signing
def test_signing_asks_for_no_passphrase_and_records_the_tapas_name(hub, tapas_env):
    from nova.agents.runner import run_all_local
    run_all_local(hub, log=quiet)
    run = visit_run(hub)
    admit_as(hub, "amara", ALICE)
    app = App(hub)
    v = Viewer(app)
    edit = item_for(hub, run, "edit")
    note = {"subjective": "Noisy fan 4 days", "objective": "", "assessment": "Worn fan bearing", "plan": "Fluids",
            "fault_codes": "462", "assign:workshop-appointment-request/sign": "amara"}
    assert v.post(f"/items/{edit}/complete", note)[0] == 303
    sign = item_for(hub, run, "sign")
    code, page, _ = v.get(f"/items/{sign}/decide?outcome=sign")
    assert code == 200 and 'name="passphrase"' not in page and "signed in through Tapas" in page
    seen = re.search(r'name="seen" value="([0-9a-f]{64})"', page).group(1)
    code, _, _ = v.post(f"/items/{sign}/decide", {"outcome": "sign", "comment": "Reviewed", "seen": seen})
    assert code == 303 and hub.records.search("Composition")
    # the signature event itself says how the signer signed in, and what it says is covered by the signature
    ev = last_signature(hub, "amara")
    assert ev["data"]["through"] == {"how": "tapas", "tapas_id": ALICE, "picked": False}
    assert not hub.db.events.exists({"action": "signer.confirmed"})  # no event of its own
    assert hub.track.verify_signature(ev) and hub.track.verify()["ok"]
    # and the chain notices a different name written in its place (the hash it signs covers the data)
    hub.db.events.set(ev["seq"], {"data": {**ev["data"], "through": {**ev["data"]["through"], "tapas_id": BOB}}})
    assert not hub.track.verify()["ok"]


def test_an_agent_never_signs_through_tapas(hub):
    with pytest.raises(Denied):
        hub.confirm_tapas_signer(M(hub, "scribe-agent"), ALICE)


def test_what_a_request_says_of_its_signer_never_reaches_another_request_or_person(hub, tapas_env):
    from nova.track import SIGNED_IN_THROUGH
    admit_as(hub, "amara", ALICE)
    me = M(hub, "amara")
    hub.confirm_tapas_signer(me, ALICE)
    assert SIGNED_IN_THROUGH.get()["member"] == "amara"
    # a signature by someone else in the same request does not carry it
    seq = hub.track.append(M(hub, "rana"), "test.signed", "x", signed={"meaning": "I agree"})
    assert "through" not in hub.track.get(seq)["data"]
    seq = hub.track.append(me, "test.signed", "x", signed={"meaning": "I agree"})
    assert hub.track.get(seq)["data"]["through"]["tapas_id"] == ALICE
    # the next request starts with none
    App(hub).respond("GET", "/static/app.css", {}, b"")
    assert SIGNED_IN_THROUGH.get() is None


# ------------------------------------------------------------------------------------------------ the same-origin check
def test_a_header_authenticated_post_must_come_from_the_apps_own_page(hub, tapas_env):
    admit_as(hub, "jo", ALICE)
    app = App(hub)
    v = Viewer(app)
    body = {"type": "nothing.happened"}
    for extra in ({"origin": "https://evil.example.net"}, {"origin": "null"}, {"origin": "http://apps.example.org"},
                  {"origin": "", "referer": "https://evil.example.net/x"}, {"origin": ""}):
        code, said, _ = v.go("POST", "/api/events", body=body, headers=extra)
        assert code == 403 and "did not come from this site" in said, (extra, code)
    for extra in ({}, {"origin": "", "referer": "https://apps.example.org/u/nova-owner/nova/team"},
                  {"origin": "https://elsewhere.example", "sec-fetch-site": "same-origin"}):
        code, said, _ = v.go("POST", "/api/events", body=body, headers=extra)
        assert code == 200, (extra, code, said)
    code, _, _ = v.post("/me/settings", {"theme": "dark"}, headers={"origin": "https://evil.example.net"})
    assert code == 403  # a form too
    # a bearer token is not asked
    tok = hub.issue_token(M(hub, "jo"), "jo", "test")
    code, _, _ = Viewer(app, who=None).go("POST", "/api/events", body=body,
                                           headers={"authorization": f"Bearer {tok}",
                                                    "origin": "https://evil.example.net"})
    assert code == 200


# ------------------------------------------------------------------------------------------------ the demo picker
@pytest.fixture
def picker(tapas_env, monkeypatch, demo_flagged):
    monkeypatch.setenv("NOVA_DEMO_PICKER", "1")


def test_the_picker_is_refused_on_a_hub_not_made_with_demo(fresh, monkeypatch):
    monkeypatch.setenv("NOVA_DEMO_PICKER", "1")
    assert fresh.is_demo() is False
    with pytest.raises(SystemExit) as exc:
        App(fresh)
    assert "--demo" in str(exc.value)
    with pytest.raises(tapas.StartupError):
        tapas.check_start(fresh)
    with pytest.raises(Denied):  # and the hub itself will not keep a pick
        fresh.set_demo_pick(ALICE, "ola" if fresh.db.members.get("ola") else fresh.members("person")[0]["id"])
    monkeypatch.delenv("NOVA_AUTH")
    with pytest.raises(SystemExit):  # nor without Tapas mode
        App(fresh)


def test_the_picker_lists_people_and_no_agents(hub, picker):
    app = App(hub)
    v = Viewer(app)
    code, _, out = v.get("/")
    assert code == 303 and out["Location"] == "/pick"
    assert v.get("/api/me")[0] == 401  # an API call is not sent to a page
    code, page, _ = v.get("/pick")
    assert code == 200
    people = [m for m in hub.members("person") if m["status"] == "active"]
    assert people and all(f'value="{m["id"]}"' in page for m in people)
    for m in hub.members():
        if m["kind"] != "person":
            assert f'value="{m["id"]}"' not in page, m["id"]
    assert hub.members("agent")


def test_the_picker_is_a_card_of_person_cards_each_its_own_post_form(hub, picker):
    page = Viewer(App(hub)).get("/pick")[1]
    assert 'class="auth"' in page and 'class="auth-card wide"' in page and 'src="/static/nova.svg"' in page
    assert "<h1>Who are you acting as?</h1>" in page and "Pick who to act as in this demo" in page
    people = [m for m in hub.members("person") if m["status"] == "active"]
    forms = re.findall(r'<form method="post" action="/pick"><input type="hidden" name="member" value="([^"]+)">'
                       r'<button class="pick-card">', page)
    assert people and set(forms) == {m["id"] for m in people} and len(forms) == len(set(forms))  # one card, one form, each
    assert 'class="tile"' not in page and "width:100%" not in page  # no default button stretched with inline styling


def test_the_pick_is_kept_per_tapas_name_and_signing_out_clears_it(hub, picker):
    app = App(hub)
    v, other = Viewer(app), Viewer(app, who=BOB)
    code, _, _ = v.post("/pick", {"member": "amara"})
    assert code == 303
    assert json.loads(v.get("/api/me")[1])["id"] == "amara"
    assert hub.db.demo_picks.get(ALICE)["member"] == "amara"
    # another viewer is not her, and picks for themselves
    assert other.get("/api/me")[0] == 401
    other.post("/pick", {"member": "rana"})
    assert json.loads(other.get("/api/me")[1])["id"] == "rana" and json.loads(v.get("/api/me")[1])["id"] == "amara"
    # a new App (a restart) still has it: it is in the database
    assert json.loads(Viewer(App(hub)).get("/api/me")[1])["id"] == "amara"
    # an agent, a service or no one is refused
    assert v.post("/pick", {"member": "scribe-agent"})[0] == 422
    assert v.post("/pick", {"member": "nobody"})[0] == 422
    assert json.loads(v.get("/api/me")[1])["id"] == "amara"
    # signing out clears it, for her alone
    code, page, _ = v.get("/logout")  # opening the address changes nothing: it shows the button
    assert code == 200 and 'method="post" action="/logout"' in page and hub.db.demo_picks.get(ALICE)
    assert v.post("/logout", headers={"origin": "https://evil.example.net"})[0] == 403 and hub.db.demo_picks.get(ALICE)
    assert Viewer(app, who=None).get("/logout")[0] == 401
    code, _, out = v.post("/logout")
    assert code == 303 and out["Location"] == "/pick" and not hub.db.demo_picks.get(ALICE)
    assert v.get("/")[0] == 303 and json.loads(other.get("/api/me")[1])["id"] == "rana"
    # a pick must come from the app's own page
    assert v.post("/pick", {"member": "rana"}, headers={"origin": "https://evil.example.net"})[0] == 403


def test_a_picked_person_signs_with_a_passphrase_only_if_they_set_one(hub, picker):
    from nova.agents.runner import run_all_local
    run_all_local(hub, log=quiet)
    run = visit_run(hub)
    app = App(hub)
    v = Viewer(app)
    v.post("/pick", {"member": "amara"})
    edit = item_for(hub, run, "edit")
    note = {"subjective": "Noisy fan", "objective": "", "assessment": "Worn fan bearing", "plan": "Fluids",
            "fault_codes": "462", "assign:workshop-appointment-request/sign": "amara"}
    assert v.post(f"/items/{edit}/complete", note)[0] == 303
    sign = item_for(hub, run, "sign")
    words = "harbour light picker burning"
    hub.set_passphrase(M(hub, "amara"), "amara", words)
    code, page, _ = v.get(f"/items/{sign}/decide?outcome=sign")
    assert 'name="passphrase"' in page  # she set one: it is asked, as in dev mode
    seen = re.search(r'name="seen" value="([0-9a-f]{64})"', page).group(1)
    form = {"outcome": "sign", "comment": "Reviewed", "seen": seen}
    assert v.post(f"/items/{sign}/decide", form)[0] == 403
    assert v.post(f"/items/{sign}/decide", {**form, "passphrase": "wrong words entirely"})[0] == 403
    assert v.post(f"/items/{sign}/decide", {**form, "passphrase": words})[0] == 303
    assert last_signature(hub, "amara")["data"]["through"] == {"how": "tapas", "tapas_id": ALICE, "picked": True}


def test_a_picked_person_with_no_passphrase_signs_with_none(hub, picker):
    from nova.agents.runner import run_all_local
    run_all_local(hub, log=quiet)
    run = visit_run(hub)
    v = Viewer(App(hub))
    v.post("/pick", {"member": "amara"})
    edit = item_for(hub, run, "edit")
    note = {"subjective": "Noisy fan", "objective": "", "assessment": "Worn fan bearing", "plan": "Fluids",
            "fault_codes": "462", "assign:workshop-appointment-request/sign": "amara"}
    assert v.post(f"/items/{edit}/complete", note)[0] == 303
    sign = item_for(hub, run, "sign")
    page = v.get(f"/items/{sign}/decide?outcome=sign")[1]
    assert 'name="passphrase"' not in page
    seen = re.search(r'name="seen" value="([0-9a-f]{64})"', page).group(1)
    assert v.post(f"/items/{sign}/decide", {"outcome": "sign", "comment": "ok", "seen": seen})[0] == 303


def test_the_picker_is_off_without_the_setting(hub, tapas_env):
    v = Viewer(App(hub))
    assert v.get("/pick")[0] == 404 and v.post("/pick", {"member": "rana"})[0] == 404


def test_the_picker_offers_only_the_demos_own_people(hub, picker, monkeypatch):
    """A member admitted through Tapas, or the first owner, is a real person: not on the list, not pickable."""
    app = App(hub)
    admit_as(hub, "liam", BOB)  # as an admin's admitting does
    v = Viewer(app)
    page = v.get("/pick")[1]
    assert 'value="amara"' in page and 'value="liam"' not in page
    assert "liam" not in [m["id"] for m in hub.demo_people()]
    code, said, _ = v.post("/pick", {"member": "liam"})
    assert code == 422 and not hub.db.demo_picks.get(ALICE)
    with pytest.raises(Invalid):
        hub.set_demo_pick(ALICE, "liam")
    # a pick made before they were admitted is no pick
    hub.db.members.set("amara", {"status": "active"})
    v.post("/pick", {"member": "amara"})
    admit_as(hub, "amara", tapas_id("amara", "sub-amara"))
    assert hub.demo_pick(ALICE) is None


def test_a_member_signs_as_themselves_on_a_demo_and_the_signature_says_nobody_was_picked(hub, picker):
    from nova.agents.runner import run_all_local
    run_all_local(hub, log=quiet)
    run = visit_run(hub)
    admit_as(hub, "amara", ALICE)  # Alice is a member here, with no pick
    app = App(hub)
    v = Viewer(app)
    assert json.loads(v.get("/api/me")[1])["id"] == "amara"
    edit = item_for(hub, run, "edit")
    note = {"subjective": "Noisy fan", "objective": "", "assessment": "Worn fan bearing", "plan": "Fluids",
            "fault_codes": "462", "assign:workshop-appointment-request/sign": "amara"}
    assert v.post(f"/items/{edit}/complete", note)[0] == 303
    sign = item_for(hub, run, "sign")
    hub.set_passphrase(M(hub, "amara"), "amara", "harbour light picker burning")
    page = v.get(f"/items/{sign}/decide?outcome=sign")[1]
    assert 'name="passphrase"' not in page  # a picked person's passphrase is asked; their own member's is not
    seen = re.search(r'name="seen" value="([0-9a-f]{64})"', page).group(1)
    assert v.post(f"/items/{sign}/decide", {"outcome": "sign", "comment": "ok", "seen": seen})[0] == 303
    assert last_signature(hub, "amara")["data"]["through"] == {"how": "tapas", "tapas_id": ALICE, "picked": False}


def test_the_sign_out_control_is_a_post_form(hub, picker):
    app = App(hub)
    v = Viewer(app)
    v.post("/pick", {"member": "amara"})
    page = v.get("/board")[1]
    assert re.search(r'<form method="post" action="[^"]*/logout"[^>]*><button[^>]*role="menuitem"[^>]*>Act as someone else',
                     page)
    assert 'href="/logout"' not in page and "href=\"/u/nova-owner/nova/logout\"" not in page



# ------------------------------------------------------------------------- an organization that starts with no people
@pytest.fixture
def empty_team(tapas_env, monkeypatch):
    """The OpenTeams overlay as ``nova init --overlay openteams`` leaves it: its groups and definitions, no people. The first owner
    is ``NOVA_TAPAS_OWNER``."""
    monkeypatch.setenv("NOVA_TAPAS_OWNER", ALICE)
    h = Hub(None, pack="openteams")
    h.install("openteams")
    assert h.members() == []
    return h


def test_the_first_visit_by_the_named_owner_makes_the_owner_with_the_owner_relation_and_the_analyst_agent_they_sponsor(empty_team):
    hub, app = empty_team, App(empty_team)
    code, said, _ = Viewer(app).get("/api/me")
    assert code == 200 and json.loads(said)["name"] == "Alice Example"
    owner = hub.member_by_tapas(ALICE)
    assert hub.is_policy_owner(owner) and hub.can(owner, "member_admin", "organization:main")
    assert ("organization:main", "owner", f"member:{owner['id']}") in hub.authz.read(obj="organization:main", relation="owner")
    agent = hub.member("sbir-analyst")   # made with the first owner, who is accountable for it
    assert agent["kind"] == "agent" and agent["sponsor"] == owner["id"] and "sbir-analyst" in agent["roles"]
    assert agent["profile"]["model"].startswith("anthropic/")
    made = hub.db.events.find_one({"action": "member.owner_first"})
    assert made["data"]["agents"] == ["sbir-analyst"] and made["actor_kind"] == "installer"
    assert {m["id"] for m in hub.members()} == {owner["id"], "sbir-analyst"} and hub.track.verify()["ok"]
    Viewer(app).get("/")   # a later visit makes no second owner and no second agent
    assert len(hub.members()) == 2 and hub.db.events.count({"action": "member.owner_first"}) == 1


def test_anyone_else_leaves_a_request_that_the_owner_admits_into_groups(empty_team):
    hub, app = empty_team, App(empty_team)
    code, page, _ = Viewer(app, who=BOB, **{"x-tapas-name": "Bob Example", "x-tapas-user": "bob"}).get("/")
    assert code == 403 and "Ask an admin to add you" in page and not hub.members()   # no owner yet: nobody is made by asking
    assert hub.db.access_requests.get(BOB)
    Viewer(app).get("/")   # the owner's first visit
    owner = hub.member_by_tapas(ALICE)
    hub.admit_access_request(owner, BOB, ["sbir-lead", "document-author"])
    bob = hub.member_by_tapas(BOB)   # (the groups the owner does not reach alone wait for a second approval, as ever)
    assert bob["name"] == "Bob Example" and bob["external_id"] == BOB and bob["status"] == "active" and bob["kind"] == "person"
    code, said, _ = Viewer(app, who=BOB, **{"x-tapas-name": "Bob Example", "x-tapas-user": "bob"}).get("/api/me")
    assert code == 200 and json.loads(said)["id"] == bob["id"] and not hub.db.access_requests.get(BOB)


def test_a_name_that_is_not_the_owner_is_never_made_one(empty_team):
    hub, app = empty_team, App(empty_team)
    Viewer(app, who=BOB).get("/")
    assert hub.members() == [] and hub.policy_owner_count() == 0


def test_make_first_owner_makes_one_owner_once_and_needs_a_name(empty_team):
    """``make_first_owner`` is what ``nova init --owner`` calls: it makes one owner once, and nothing a second time."""
    hub = empty_team
    owner = hub.make_first_owner("Olivia Owner", how="test")
    assert owner["id"] == "olivia-owner" and hub.member("sbir-analyst")["sponsor"] == "olivia-owner"
    assert hub.make_first_owner("Another Person") is None and len(hub.members("person")) == 1
    with pytest.raises(Invalid):
        Hub(None, pack="openteams").make_first_owner("   ")
