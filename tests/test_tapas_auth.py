"""Nova as a Tapas app, sign-in from the gateway's headers (``docs/plans/nova-in-tapas.md``, Phase 3A): the headers
decoded and trusted, a first visit that makes a member in no group, the name that follows the sign-in, a name nobody here
knows leaving one access request where the organization asks first, invites that never admit, the first owner,
the same person found over MCP by Tapas's hash, Nova's own sign-in off, a signature with no passphrase
and the same-origin check on a header-authenticated browser."""

import json
import re
import urllib.parse

import pytest

import station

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
    monkeypatch.delenv("NOVA_TAPAS_OWNER", raising=False)


@pytest.fixture
def asks(hub):
    """An organization that asks before anyone joins."""
    hub.set_organization(M(hub, "rana"), {"ask_to_join": True})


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


def test_header_values_are_percent_decoded_and_the_name_is_the_key(hub, tapas_env, asks):
    app = App(hub)
    v = Viewer(app, who=ALICE, **{"x-tapas-name": "%C3%89milie%20Roy%20%28Qu%C3%A9bec%29",
                                  "x-tapas-user": "emilie.roy", "x-tapas-email": "emilie%40example.org",
                                  "x-tapas-groups": "staff,Ops%2C%20East,%C3%A9quipe"})
    code, page, _ = v.get("/")
    assert code == 403 and "Ask an admin to add you" in page and "Émilie Roy (Québec)" in page
    row = hub.db.access_requests.get(ALICE)
    assert row["display"] == "Émilie Roy (Québec)" and row["username"] == "emilie.roy"
    assert row["email"] == "emilie@example.org" and row["groups"] == ["staff", "Ops, East", "équipe"]
    assert not hub.member_by_tapas(ALICE)
    # and as they are kept on the member a first visit makes
    hub.set_organization(M(hub, "rana"), {"ask_to_join": False})
    assert v.get("/")[0] == 200
    assert (hub.member_by_tapas(ALICE)["name"], hub.member_by_tapas(ALICE)["email"]) == (
        "Émilie Roy (Québec)", "emilie@example.org")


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


# ------------------------------------------------------------------------------------------- joining by signing in
def test_a_first_visit_makes_a_member_in_no_group(hub, tapas_env):
    app, owners = App(hub), hub.policy_owner_count()
    code, said, _ = Viewer(app).get("/api/me")
    alice = hub.member_by_tapas(ALICE)
    assert code == 200 and json.loads(said)["id"] == alice["id"]
    assert (alice["name"], alice["email"], alice["kind"], alice["status"]) == (
        "Alice Example", "alice@example.org", "person", "active")
    assert alice["roles"] == [] and hub.policy_owner_count() == owners   # what everyone has, and nothing else
    assert ("group:everyone", "member", f"member:{alice['id']}") in hub.authz.read(obj="group:everyone")
    assert not hub.can(alice, "member_admin", "organization:main")
    (ev,) = hub.db.events.find({"action": "member.joined"})
    assert ev["actor"] == alice["id"] and ev["subject"] == f"member:{alice['id']}" and ev["data"]["tapas_id"] == ALICE
    assert not hub.db.access_requests.find()
    for _ in range(3):   # and once only
        assert Viewer(app).get("/")[0] == 200
    assert hub.db.members.count({"external_id": ALICE}) == 1 and hub.db.events.count({"action": "member.joined"}) == 1
    assert hub.track.verify()["ok"]


def test_two_first_visits_at_once_make_one_member(hub, tapas_env, monkeypatch):
    import threading
    app, both, find = App(hub), threading.Barrier(2, timeout=20), hub._member_signed_in
    met = threading.local()

    def meet(who, subject_hash):  # both have found nobody before either takes the transaction
        found = find(who, subject_hash)
        if not getattr(met, "done", False):
            met.done = True
            assert found is None
            both.wait()
        return found
    monkeypatch.setattr(hub, "_member_signed_in", meet)
    got = []

    def visit():
        try:
            got.append(app.tapas_authenticate({"x-tapas-id": ALICE, "x-tapas-name": "Alice Example"}))
        except Exception as exc:  # noqa: BLE001: the test says what it was
            got.append(exc)
    threads = [threading.Thread(target=visit) for _ in range(2)]
    [th.start() for th in threads]
    [th.join(30) for th in threads]
    assert len(got) == 2 and all(isinstance(g, dict) for g in got), got
    assert got[0]["id"] == got[1]["id"] and hub.db.events.count({"action": "member.joined"}) == 1
    assert hub.track.verify()["ok"]


def test_a_name_or_an_email_never_gives_someone_elses_account(hub, tapas_env):
    app = App(hub)
    hub.db.members.set("jo", {"email": "jo@example.org"})
    jo = hub.member("jo")
    code, said, _ = Viewer(app, **{"x-tapas-name": jo["name"], "x-tapas-email": "jo@example.org"}).get("/api/me")
    mine = json.loads(said)["id"]
    assert code == 200 and mine != "jo" and hub.member(mine)["roles"] == []
    # and someone else again by the same name
    other = Viewer(app, who=BOB, **{"x-tapas-name": jo["name"]}).get("/api/me")[1]
    assert json.loads(other)["id"] not in ("jo", mine) and hub.member("jo") == jo
    # an admin can tell the three apart
    admit_as(hub, "rana", tapas_id("rana", "sub-rana"))
    team = Viewer(app, who=tapas_id("rana", "sub-rana")).get("/team")[1]
    assert f"signs in as {ALICE}" in team and f"signs in as {BOB}" in team
    assert "signs in as" not in Viewer(app).get("/team")[1]


@pytest.mark.parametrize("shown", ["Hub", "installer", "", "李雷"])
def test_a_chosen_name_never_picks_the_members_id(hub, tapas_env, shown):
    """The hub's own work is done as ``hub``, and an agent of an overlay is made by its id: no one gets either by calling
    themselves that."""
    Viewer(App(hub), **{"x-tapas-name": shown, "x-tapas-user": shown}).get("/")
    got = hub.member_by_tapas(ALICE)
    assert got["id"].endswith("-" + tapas.hex_part(ALICE)) and re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", got["id"])
    assert got["name"] == (shown or ALICE)


def test_the_name_and_the_email_follow_the_sign_in(hub, tapas_env):
    app = App(hub)
    Viewer(app).get("/")
    alice = hub.member_by_tapas(ALICE)["id"]
    Viewer(app, **{"x-tapas-name": "Alice  Example-Roy", "x-tapas-email": "roy@example.org"}).get("/")
    now = hub.member(alice)
    assert (now["name"], now["email"]) == ("Alice Example-Roy", "roy@example.org")
    ev = hub.db.events.find_one({"action": "member.details_changed"})
    assert ev["actor"] == alice and ev["data"]["changed"] == {
        "name": {"from": "Alice Example", "to": "Alice Example-Roy"},
        "email": {"from": "alice@example.org", "to": "roy@example.org"}}
    # a new name with no email beside it leaves the email
    Viewer(app, **{"x-tapas-name": "Alice Roy", "x-tapas-email": ""}).get("/")
    assert (hub.member(alice)["name"], hub.member(alice)["email"]) == ("Alice Roy", "roy@example.org")
    Viewer(app, **{"x-tapas-name": "Alice Example-Roy", "x-tapas-email": "roy@example.org"}).get("/")
    # what a sign-in leaves out is no change, and a visit that says the same writes nothing
    Viewer(app, **{"x-tapas-name": "", "x-tapas-email": ""}).get("/")
    Viewer(app, **{"x-tapas-name": "Alice Example-Roy", "x-tapas-email": "roy@example.org"}).get("/")
    assert hub.member(alice)["name"] == "Alice Example-Roy" and hub.db.events.count({"action": "member.details_changed"}) == 3


def test_a_member_linked_when_a_seed_was_loaded_keeps_their_name(hub, tapas_env):
    """What they did before was done by the person of that name: it is not to be read as done by whoever runs this host."""
    from nova.seed import link_owner
    link_owner(hub, "rana", ALICE)
    code, said, _ = Viewer(App(hub)).get("/api/me")
    assert code == 200 and json.loads(said)["id"] == "rana" and hub.member("rana")["name"] == "Rana Haddad"
    assert not hub.db.events.exists({"action": "member.details_changed"})


def test_a_member_who_joined_and_is_switched_off_stays_out(hub, tapas_env):
    app = App(hub)
    Viewer(app).get("/")
    alice = hub.member_by_tapas(ALICE)["id"]
    hub.set_status(M(hub, "rana"), alice, "disabled", "left the team")
    code, page, _ = Viewer(app, **{"x-tapas-name": "Alice Again"}).get("/")
    assert code == 403 and "switched off" in page and hub.member(alice)["name"] == "Alice Example"
    assert hub.db.members.count({"external_id": ALICE}) == 1


def test_a_request_left_from_before_is_closed_by_joining(hub, tapas_env, asks):
    app = App(hub)
    assert Viewer(app).get("/")[0] == 403 and hub.db.access_requests.get(ALICE)
    hub.set_organization(M(hub, "rana"), {"ask_to_join": False})
    assert Viewer(app).get("/")[0] == 200 and not hub.db.access_requests.find()
    assert hub.db.events.find_one({"action": "member.joined"})["data"]["request_closed"] is True


def test_whether_to_ask_first_is_the_organizations_setting(hub, tapas_env):
    app = App(hub)
    admin = Viewer(app, who=tapas_id("rana", "sub-rana"), **{"x-tapas-name": "Rana Haddad", "x-tapas-email": ""})
    admit_as(hub, "rana", admin.who)
    kept = {k: hub.organization.get(k) or "" for k in ("name", "timezone", "escalation_role")}
    page = admin.get("/settings/organization")[1]
    assert "Ask before joining" in page and "checked" not in page.split('name="ask_to_join"')[1].split(">")[0]
    assert "Asking to join" not in admin.get("/team")[1] and "a member from their first visit" in admin.get("/team")[1]
    code, page, _ = admin.post("/settings/organization", {**kept, "_ask_to_join": "1", "ask_to_join": "1"})
    assert code == 200 and hub.asks_to_join() and "checked" in page.split('name="ask_to_join"')[1].split(">")[0]
    assert "Asking to join" in admin.get("/team")[1] and Viewer(app).get("/")[0] == 403
    admin.post("/settings/organization", {**kept, "_ask_to_join": "1"})
    assert not hub.asks_to_join()
    changed = [e["data"]["changed"]["ask_to_join"]["to"] for e in hub.db.events.find({"action": "organization.changed"})]
    assert changed == [True, False]
    with pytest.raises(Invalid, match="yes or no"):
        hub.set_organization(M(hub, "rana"), {"ask_to_join": "false"})
    with pytest.raises(Denied):
        hub.set_organization(M(hub, "liam"), {"ask_to_join": True})


def test_a_person_is_not_added_by_hand_where_a_gateway_signs_people_in(hub, tapas_env, monkeypatch):
    app = App(hub)
    admin = Viewer(app, who=tapas_id("rana", "sub-rana"))
    admit_as(hub, "rana", admin.who)
    page = admin.get("/team/new")[1]
    assert 'value="person"' not in page and re.search(r'value="agent" checked', page)
    people = len(hub.members("person"))
    code, page, _ = admin.post("/team", {"kind": "person", "name": "Sarah Martin"})
    assert code == 422 and "members once they sign in" in page and len(hub.members("person")) == people
    code, _, out = admin.post("/team", {"kind": "service", "name": "Parts feed", "sponsor": "amara"})
    assert code == 303 and hub.member("parts-feed")["kind"] == "service"
    monkeypatch.delenv("NOVA_AUTH")   # with Nova's own sign-in an admin adds people, as before
    assert 'value="person" checked' in App(hub)._add_member_form({}, M(hub, "rana"))


def test_the_whole_hash_finds_the_person_whatever_they_are_called(hub):
    """A sign-in that carries the token itself gives the whole hash: it finds the member a name of Tapas's made, keeps the
    hash, and never takes over a member of the same name who has another."""
    alice, full = hub.join_from_sign_in(tapas.Viewer(ALICE, name="Alice Example")), tapas.subject_hash(ISS, "sub-alice")
    again = hub.join_from_sign_in(tapas.Viewer(f"a-example-{full[:8]}", name="A. Example"), subject_hash=full)
    assert again["id"] == alice["id"] and hub.db.members.get(alice["id"])["tapas_hash"] == full
    with pytest.raises(Denied, match="another person"):
        hub.join_from_sign_in(tapas.Viewer(ALICE), subject_hash=tapas.subject_hash(ISS, "sub-someone"))
    new = hub.join_from_sign_in(tapas.Viewer(BOB, name="Bob Example"), subject_hash=tapas.subject_hash(ISS, "sub-bob"))
    assert hub.db.members.get(new["id"])["tapas_hash"] == tapas.subject_hash(ISS, "sub-bob")
    assert hub.member_by_tapas_hash(ISS, "sub-bob")["id"] == new["id"]


def test_a_call_over_mcp_makes_nobody_a_member(hub):
    with pytest.raises(Denied, match="open Nova once in a browser"):
        hub.member_by_tapas_hash(ISS, "sub-alice")
    hub.set_organization(M(hub, "rana"), {"ask_to_join": True})
    with pytest.raises(Denied, match="an admin adds them"):
        hub.member_by_tapas_hash(ISS, "sub-alice")
    assert not hub.db.events.exists({"action": "member.joined"})


# --------------------------------------------------------------------------- an organization that asks before anyone joins
def test_an_unknown_name_leaves_one_access_request_an_admin_admits(hub, tapas_env, asks):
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


def test_the_owner_who_admits_a_second_director_is_told_they_may_approve_it_alone_and_does(hub, tapas_env, asks):
    """The organization's owner starts as the only policy owner under Tapas (issue 121): both group pickers say what they may do
    alone, and the approval is made on the page, signed through Tapas. An admin who is not the owner is told no such thing."""
    app, clause = App(hub), "(or you, as the organization's owner, may approve alone)"
    owner = Viewer(app, who=tapas_id("rana", "sub-rana"))
    admit_as(hub, "rana", owner.who)
    Viewer(app).get("/")   # Alice asks to join
    assert owner.get("/team")[1].count(clause) == 2   # admitting them, and an invite
    hub.authz.write([("group:workshop-manager", "member", "member:liam")])
    admit_as(hub, "liam", BOB)
    seen = Viewer(app, who=BOB).get("/team")[1]
    assert "Asking to join" in seen and "These wait for a second policy owner:" in seen and clause not in seen
    assert owner.post(f"/team/access/{ALICE}/admit", {"name": "Alice Example", "roles": ["workshop-director"]})[0] == 303
    alice = hub.member_by_tapas(ALICE)["id"]
    assert hub.role_request(alice) and not hub.is_policy_owner(M(hub, alice))
    history = owner.get(f"/team/{alice}")[1].split('class="member-history"', 1)[1].split("</section>", 1)[0]
    assert "Access admitted" in history and "Workshop director" in history and "workshop-director" not in history
    assert owner.post(f"/team/{alice}/approve-roles", {})[0] == 403   # plainly, no: they asked for it
    assert owner.post(f"/team/{alice}/approve-roles", {"alone": "There is no other director yet"})[0] == 303
    assert hub.is_policy_owner(M(hub, alice))
    signed = last_signature(hub, "rana")
    assert signed["data"]["alone"] == "owner" and signed["data"]["through"]["tapas_id"] == owner.who


def test_a_request_can_be_declined_and_it_is_on_the_track(hub, tapas_env, asks):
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


def test_an_invite_suggests_roles_in_words_and_admits_no_one(hub, tapas_env, asks):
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


def test_admitting_a_request_keeps_the_invite_unless_the_admin_uses_it(hub, tapas_env, asks):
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


def test_the_team_page_warns_of_an_email_that_is_not_only_one_requests(hub, tapas_env, asks):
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
    # someone else is told to come back; the named one is made the owner, once
    code, _, _ = Viewer(app, who=BOB).get("/")
    assert code == 403 and not hub.member_by_tapas(BOB)
    code, said, _ = Viewer(app).get("/api/me")
    me = json.loads(said)
    assert code == 200 and me["name"] == "Alice Example"
    owner = hub.member_by_tapas(ALICE)
    assert hub.is_policy_owner(owner) and hub.can(owner, "member_admin", "organization:main")
    assert hub.is_organization_owner(owner) and hub.organization_owners() == [owner]   # the owner relation, not only groups
    ev = hub.db.events.find_one({"action": "member.owner_first"})
    assert ev["actor_kind"] == "installer" and ev["data"]["tapas_id"] == ALICE
    assert Viewer(app).get("/team")[0] == 200
    # a second owner by that name, or a later visit, makes no more
    Viewer(app).get("/")
    assert hub.db.members.count({"external_id": ALICE}) == 1 and hub.track.verify()["ok"]


def test_the_owner_name_does_nothing_once_there_is_an_owner(hub, tapas_env, monkeypatch):
    monkeypatch.setenv("NOVA_TAPAS_OWNER", ALICE)
    before = hub.policy_owner_count()
    assert Viewer(App(hub)).get("/")[0] == 200
    alice = hub.member_by_tapas(ALICE)   # one who joined, like anyone
    assert alice["roles"] == [] and not hub.is_organization_owner(alice) and hub.policy_owner_count() == before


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
    code, said, _ = v.get("/api/me", headers={"cookie": f"nova_session={sess}; nova_as=jo"})
    assert code == 200 and json.loads(said)["id"] == hub.member_by_tapas(ALICE)["id"] != "jo"  # Tapas says who they are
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


def test_a_hub_is_not_served_in_path_mode_unasked(fresh, hub, monkeypatch, capsys):
    """In path mode every app on the host shares one origin: no organization is accepted there unasked."""
    monkeypatch.delenv("NOVA_SHARED_ORIGIN_OK", raising=False)
    monkeypatch.setenv("NOVA_PUBLIC_URL", "https://apps.example.org/u/o/nova")
    with pytest.raises(tapas.StartupError) as exc:
        tapas.check_start(fresh)
    assert "NOVA_SHARED_ORIGIN_OK" in str(exc.value) and "/u/o/nova" in str(exc.value)
    tapas.check_start(fresh, serving=False)  # building the app alone does not ask for it
    with pytest.raises(tapas.StartupError):  # no organization is an exception
        tapas.check_start(hub)
    monkeypatch.setenv("NOVA_PUBLIC_URL", "https://o-nova.apps.example.org/")  # subdomain mode: no path
    tapas.check_start(fresh)
    monkeypatch.setenv("NOVA_PUBLIC_URL", "https://apps.example.org/u/o/nova")
    monkeypatch.setenv("NOVA_SHARED_ORIGIN_OK", "1")  # a test app's way round it, said in the log
    capsys.readouterr()
    tapas.check_start(fresh)
    assert "NOVA_SHARED_ORIGIN_OK" in capsys.readouterr().err


def test_nova_serve_refuses_path_mode_unless_the_shared_origin_is_accepted(monkeypatch, tmp_path, tapas_runtime):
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
    assert ev["data"]["through"] == {"how": "tapas", "tapas_id": ALICE}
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


# ------------------------------------------------------------------------------------------------ no one acts as another
def test_there_is_no_pick_page_and_no_one_acts_as_another_person(hub, tapas_env, monkeypatch):
    """The demo picker is gone: whatever the old setting says, a viewer is only the member their Tapas name is."""
    monkeypatch.setenv("NOVA_DEMO_PICKER", "1")   # no longer read
    tapas.check_start(hub, serving=False)
    app = App(hub)
    v = Viewer(app)
    assert v.get("/pick")[0] == 404 and v.post("/pick", {"member": "rana"})[0] == 404
    assert v.get("/logout")[0] == 404 and v.post("/logout")[0] == 404   # Tapas signs people out, not Nova
    code, page, _ = v.get("/")   # nobody here yet: a member of their own, never a list of people to pick from
    assert code == 200 and "Who are you acting as" not in page and 'action="/pick"' not in page
    admit_as(hub, "amara", BOB)
    assert json.loads(Viewer(app).get("/api/me")[1])["id"] == hub.member_by_tapas(ALICE)["id"] != "amara"   # one name is never another's member
    assert json.loads(Viewer(app, who=BOB).get("/api/me")[1])["id"] == "amara"
    assert not hasattr(tapas, "picker_enabled")
    assert not any(hasattr(hub, n) for n in ("demo_pick", "set_demo_pick", "clear_demo_pick", "demo_picks", "demo_people",
                                             "set_demo_passphrases"))


def test_an_upgrade_drops_the_demo_picks_and_leaves_the_track_alone(hub):
    """An older database holds a ``demo_picks`` collection: opening the hub drops it, and its ``demo.picked`` events,
    signed on the track, stay as history."""
    hub.db.db["demo_picks"].insert_one({"_id": ALICE, "id": ALICE, "member": "amara", "at": "2026-01-01T00:00:00Z"})
    hub.track.append({"id": f"tapas:{ALICE}", "kind": "visitor"}, "demo.picked", "member:amara", data={"tapas_id": ALICE})
    assert "demo_picks" in hub.db.collections()
    before = hub.db.events.count({"action": "demo.picked"})
    hub._stored_names_upgraded()   # what every start of the hub runs
    assert "demo_picks" not in hub.db.collections()
    assert hub.db.events.count({"action": "demo.picked"}) == before == 1 and hub.track.verify()["ok"]
    hub._stored_names_upgraded()   # and a second start has nothing to drop


def test_a_member_signs_with_no_passphrase_even_when_they_hold_one(hub, tapas_env):
    """Tapas signed the person in: the signing form asks for no passphrase whether or not they set one for a non-Tapas
    install, and the track says what it can: the Tapas name, and that they signed in through Tapas."""
    from nova.agents.runner import run_all_local
    run_all_local(hub, log=quiet)
    run = visit_run(hub)
    admit_as(hub, "amara", ALICE)
    v = Viewer(App(hub))
    assert json.loads(v.get("/api/me")[1])["id"] == "amara"
    edit = item_for(hub, run, "edit")
    note = {"subjective": "Noisy fan", "objective": "", "assessment": "Worn fan bearing", "plan": "Fluids",
            "fault_codes": "462", "assign:workshop-appointment-request/sign": "amara"}
    assert v.post(f"/items/{edit}/complete", note)[0] == 303
    sign = item_for(hub, run, "sign")
    hub.set_passphrase(M(hub, "amara"), "amara", "harbour light kettle burning")
    page = v.get(f"/items/{sign}/decide?outcome=sign")[1]
    assert 'name="passphrase"' not in page and "signed in through Tapas" in page
    seen = re.search(r'name="seen" value="([0-9a-f]{64})"', page).group(1)
    assert v.post(f"/items/{sign}/decide", {"outcome": "sign", "comment": "ok", "seen": seen})[0] == 303
    assert last_signature(hub, "amara")["data"]["through"] == {"how": "tapas", "tapas_id": ALICE}
    assert v.get("/me/passphrase")[0] == 404   # Nova's own passphrase page is off in Tapas mode
    assert 'action="/logout"' not in v.get("/board")[1] and "Act as someone else" not in v.get("/board")[1]


def test_the_team_page_offers_no_passphrase_under_tapas(hub, tapas_env):
    """Tapas signs people in: a member admin's page for a person has no Passphrase card (no set-up code, no issued
    passphrase), and a person's own profile no place to set one."""
    admit_as(hub, "rana", ALICE)   # a policy owner who manages members
    assert hub.can(M(hub, "rana"), "member_admin", "organization:main") or hub.is_policy_owner(M(hub, "rana"))
    v = Viewer(App(hub))
    for mid in ("amara", "rana"):
        code, page, _ = v.get(f"/team/{mid}")
        assert code == 200 and "<h2>Passphrase</h2>" not in page, mid
        assert "setup-code" not in page and "issue-passphrase" not in page and 'id="passphrase"' not in page, mid


# ------------------------------------------------------------------------- an organization that starts with no people
@pytest.fixture
def empty_team(tapas_env, monkeypatch):
    """The field station as ``nova init --overlay`` leaves it: its groups and definitions, no people. The first owner
    is ``NOVA_TAPAS_OWNER``."""
    monkeypatch.setenv("NOVA_TAPAS_OWNER", ALICE)
    h = Hub(None, pack=station.NAME)
    h.install(station.NAME)
    assert h.members() == []
    return h


def test_the_first_visit_by_the_named_owner_makes_the_owner_with_the_owner_relation_and_the_analyst_agent_they_sponsor(empty_team):
    hub, app = empty_team, App(empty_team)
    code, said, _ = Viewer(app).get("/api/me")
    assert code == 200 and json.loads(said)["name"] == "Alice Example"
    owner = hub.member_by_tapas(ALICE)
    assert hub.is_policy_owner(owner) and hub.can(owner, "member_admin", "organization:main")
    assert ("organization:main", "owner", f"member:{owner['id']}") in hub.authz.read(obj="organization:main", relation="owner")
    agent = hub.member(station.AGENT)   # made with the first owner, who is accountable for it
    assert agent["kind"] == "agent" and agent["sponsor"] == owner["id"] and station.AGENT in agent["roles"]
    assert agent["profile"]["model"].startswith("anthropic/")
    made = hub.db.events.find_one({"action": "member.owner_first"})
    assert made["data"]["agents"] == [station.AGENT] and made["actor_kind"] == "installer"
    assert {m["id"] for m in hub.members()} == {owner["id"], station.AGENT} and hub.track.verify()["ok"]
    Viewer(app).get("/")   # a later visit makes no second owner and no second agent
    assert len(hub.members()) == 2 and hub.db.events.count({"action": "member.owner_first"}) == 1


def test_nobody_joins_before_the_owner_and_anyone_after(empty_team):
    """Someone who came before the owner would be a plain member, the owner to be among them, and never made the owner."""
    hub, app = empty_team, App(empty_team)
    bob = Viewer(app, who=BOB, **{"x-tapas-name": "Bob Example", "x-tapas-user": "bob"})
    code, page, _ = bob.get("/")
    assert code == 403 and "has no owner yet" in page and not hub.members() and not hub.db.access_requests.find()
    assert "no owner yet" in json.loads(bob.get("/api/me")[1])["error"]
    Viewer(app).get("/")   # the owner's first visit
    assert bob.get("/")[0] == 200
    assert hub.member_by_tapas(BOB)["name"] == "Bob Example" and not hub.is_policy_owner(hub.member_by_tapas(BOB))
    assert hub.is_organization_owner(hub.member_by_tapas(ALICE)) and hub.track.verify()["ok"]


def test_anyone_else_leaves_a_request_that_the_owner_admits_into_groups(empty_team):
    hub, app = empty_team, App(empty_team)
    Viewer(app).get("/")   # the owner's first visit
    owner = hub.member_by_tapas(ALICE)
    hub.set_organization(owner, {"ask_to_join": True})
    code, page, _ = Viewer(app, who=BOB, **{"x-tapas-name": "Bob Example", "x-tapas-user": "bob"}).get("/")
    assert code == 403 and "Ask an admin to add you" in page and hub.db.access_requests.get(BOB)
    hub.admit_access_request(owner, BOB, [station.LEAD, "document-author"])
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
    assert owner["id"] == "olivia-owner" and hub.member(station.AGENT)["sponsor"] == "olivia-owner"
    assert hub.make_first_owner("Another Person") is None and len(hub.members("person")) == 1
    with pytest.raises(Invalid):
        Hub(None, pack=station.NAME).make_first_owner("   ")
