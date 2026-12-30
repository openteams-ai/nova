"""Export everything: a policy owner downloads the whole state of a serving hub as an HDF5 seed, without credentials,
and another instance loads it and carries on (``seed.export``, the organization's settings page)."""

import json
import re
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from auth_mongo import auth_mongo
from conftest import TEST_URI, M, kept_by_schemes, workshop_overlay
from nova import cli, db as dbmod, pack as packmod, seed as seedmod, seed_h5
from nova.hub import Denied, Hub
from nova.store import client_for
from nova.web import prefix as pfx
from nova.web.server import App, make_handler
from oldhub import pinned

h5py = pytest.importorskip("h5py")

pytestmark = pytest.mark.own_shapes

SECRET_TWO = "seed-export-secret-two"
ROUTE = "/settings/organization/export"
PREFIX = "/u/owner/nova"
NAME = r"fairhaven-repair-workshop-\d{4}-\d{2}-\d{2}-\d{4}\.h5"


@pytest.fixture
def target():
    """Names of databases to load into, dropped afterwards."""
    names = []

    def one() -> str:
        names.append(f"nova_test_export_{secrets.token_hex(4)}")
        return names[-1]
    yield one
    for name in names:
        client_for(TEST_URI).drop_database(name)


def cookie(mid: str) -> dict:
    """A person signed in at this server's own page, as the browser sends it."""
    return {"cookie": f"nova_as={mid}", "sec-fetch-site": "same-origin"}


def post(app, headers: dict):
    return app.handle("POST", ROUTE, {"content-type": "application/x-www-form-urlencoded", **headers}, b"")


def exported(app, headers, tmp_path) -> tuple:
    """The file a POST of the button downloads, saved; returns (its path, the response's headers)."""
    status, h, body = post(app, headers)
    assert status == 200, body[:600]
    path = tmp_path / "downloaded.h5"
    path.write_bytes(body)
    return path, h


def restore(path, monkeypatch, tmp_path, name) -> Hub:
    """``path`` loaded into a new database under another secret, as another instance would."""
    monkeypatch.setenv("NOVA_SECRET", SECRET_TWO)
    monkeypatch.setattr(packmod, "OVERLAYS_DIRS", [Path(workshop_overlay()).parent])  # where its overlay is found
    state = tmp_path / f"state-{name}"
    cli.main(["--state", str(state), "seed", "load", str(path), "--database", name, *pinned(path)])
    monkeypatch.setenv("NOVA_DATABASE_NAME", name)
    return Hub(state)


def rows(path, name) -> list:
    with seed_h5.Source(path) as source:
        return [json.loads(r) for r in source.lines(name)] if name in source.f["collections"] else []


def in_flight(hub) -> tuple[str, str]:
    """A run waiting on a person's work; returns (the run, the item)."""
    customer = next(p for p in hub.records.search("Customer") if p.get("contact"))
    run = hub.engine.start(M(hub, "jo"), "workshop-customer-question", record=f"Customer/{customer['id']}",
                           inputs={"question": "heavy smoke or fire"})
    item = hub.db.items.find_one({"run_id": run["id"], "step_id": "urgent", "status": "open"})
    return run["id"], item["_id"]


def test_the_button_downloads_the_whole_state_and_another_instance_finishes_the_run(hub, tmp_path, monkeypatch,
                                                                                    target, capsys):
    run, item = in_flight(hub)
    source = client_for(TEST_URI)[hub.db.name]
    before = {c: list(source[c].find().sort("_id", 1)) for c in hub.db.collections()}
    assert hub.db.runs.get(run)["status"] == "running"
    path, headers = exported(App(hub, dev=True), cookie("rana"), tmp_path)
    assert headers["Content-Type"] == "application/x-hdf5"
    assert re.fullmatch(f'attachment; filename="{NAME}"', headers["Content-Disposition"])
    capsys.readouterr()
    cli.main(["seed", "check", str(path)])
    assert "is sound" in capsys.readouterr().out

    restored = restore(path, monkeypatch, tmp_path, target())
    verified = restored.verify()
    assert verified["ok"], verified["problems"]
    for coll, docs in before.items():  # everything as it was, but what the load writes and what is left out
        if coll not in {"events", "settings", "counters", *seedmod.CREDENTIAL_COLLECTIONS}:
            assert list(client_for(TEST_URI)[restored.db.name][coll].find().sort("_id", 1)) == docs, coll
    assert restored.db.runs.get(run)["status"] == "running"
    restored.engine.complete(M(restored, "noor"), item, {"outcome": "could-not-reach", "notes": "no answer"})
    second = restored.db.items.find_one({"run_id": run, "step_id": "not-reached", "status": "open"})
    restored.engine.complete(M(restored, "amara"), second["_id"],
                             {"outcome": "called-emergency-contact", "notes": "reached the contact"})
    assert restored.db.runs.get(run)["status"] == "completed"


def test_a_group_made_here_and_what_it_may_do_are_exported_with_the_organization(hub, tmp_path, monkeypatch, target):
    kept_by_schemes(hub, monkeypatch)   # (access lists of the schemes, and a copy of one: Standard's are in test_standard_written)
    rana, amara = M(hub, "rana"), M(hub, "amara")
    group = hub.propose_group(rana, "Night shift", "Works after closing", ["liam"])
    hub.approve_policy(amara, "group", group["key"], group["version"])
    seen = hub.scheme_lists("workshop-service")["view"]
    lists = hub.propose_access(rana, ("scheme", "workshop-service"), {"view": [*seen, "night-shift"]})
    hub.approve_policy(amara, "access", lists["key"], lists["version"])
    own = hub.propose_own_access(rana, "Reading")          # and a type given a copy of the lists it shared, since changed
    hub.approve_policy(amara, "own_access", "Reading", own["version"])
    lists = hub.propose_access(rana, ("scheme", "reading"), {"view": ["night-shift"]})
    hub.approve_policy(amara, "access", lists["key"], lists["version"])
    path, _ = exported(App(hub, dev=True), cookie("rana"), tmp_path)
    restored = restore(path, monkeypatch, tmp_path, target())
    assert "night-shift" in M(restored, "liam")["roles"] and restored.group_name("night-shift") == "Night shift"
    assert "night-shift" not in restored.undefined_role_ids()
    assert restored.scheme_lists("workshop-service")["view"] == sorted([*seen, "night-shift"])
    assert restored.record_type("Reading").data_class == "reading" and restored.scheme_lists("reading") == hub.scheme_lists("reading")
    assert restored.scheme_lists("reading")["view"] == ["night-shift"] and restored.with_copies(["workshop-service"]) == {
        "workshop-service", "reading"}


def test_the_files_are_those_of_the_snapshot_the_records_were_read_from(hub, tmp_path, monkeypatch):
    hub.db.put_file("gone-during", b"there when the export began", {"filename": "a.txt"})
    real, done = seed_h5.Sink.collection, []

    def while_it_is_read(self, name, rows):
        n = real(self, name, rows)
        if not done:  # the snapshot is taken; the hub goes on serving
            done.append(hub.db.delete_file("gone-during"))
            hub.db.put_file("came-during", b"added since", {"filename": "b.txt"})
        return n
    monkeypatch.setattr(seed_h5.Sink, "collection", while_it_is_read)
    path, _ = exported(App(hub, dev=True), cookie("rana"), tmp_path)
    with seed_h5.Source(path) as source:
        held = {e["id"]: source.file_bytes(e) for e in source.index()}
    assert held.get("gone-during") == b"there when the export began" and "came-during" not in held


def test_the_export_is_on_the_track_and_the_file_verifies_without_that_record(hub, tmp_path, monkeypatch, target):
    head = hub.track.head()["seq"]
    path, headers = exported(App(hub, dev=True), cookie("rana"), tmp_path)
    with h5py.File(path) as f:
        manifest = json.loads(f["manifest"].asstr()[()])
    assert manifest["head"]["seq"] == head and manifest["left_out"] == "credentials"
    events = [e for e in hub.track.list(limit=5000) if e["action"] == "organization.exported"]
    assert len(events) == 1 and events[0]["seq"] == head + 1 and events[0]["actor"] == "rana" and events[0]["at"]
    assert events[0]["data"]["seed"] == manifest["digest"]
    assert events[0]["data"]["file"] in headers["Content-Disposition"]
    assert not [e for e in rows(path, "events") if e["action"] == "organization.exported"]
    assert hub.verify()["ok"]
    assert restore(path, monkeypatch, tmp_path, target()).verify()["ok"]


@pytest.mark.parametrize("who", ["a person who is no policy owner", "an agent", "a policy owner's token",
                                 "an agent's token", "a service's token"])
def test_only_a_signed_in_policy_owner_exports(hub, who):
    app = App(hub, dev=True)
    token = lambda mid, by: {"authorization": "Bearer " + hub.issue_token(M(hub, by), mid, "t")}
    headers = {"a person who is no policy owner": lambda: cookie("jo"),
               "an agent": lambda: cookie("intake-agent"),
               "a policy owner's token": lambda: token("rana", "rana"),
               "an agent's token": lambda: token("intake-agent", M(hub, "intake-agent")["sponsor"]),
               "a service's token": lambda: token("meter-feed", M(hub, "meter-feed")["sponsor"])}[who]()
    status, h, body = post(app, headers)
    assert status == 403 and "Content-Disposition" not in h and not body.startswith(seed_h5.SIGNATURE)
    assert not [e for e in hub.track.list(limit=5000) if e["action"] == "organization.exported"]
    assert hub.track.list(limit=1)[0]["action"] == "access.denied"


def test_the_function_itself_refuses_an_agent_that_holds_the_policy_owner_s_power(hub, monkeypatch):
    agent = M(hub, "intake-agent")
    monkeypatch.setattr(hub, "can", lambda *a, **k: True)
    with pytest.raises(Denied, match="only a person"):
        seedmod.export(hub, agent)


def test_a_form_another_site_posts_is_refused(hub):
    status, h, _ = post(App(hub, dev=True), {"cookie": "nova_as=rana", "origin": "https://elsewhere.example"})
    assert status == 403 and "Content-Disposition" not in h


def credentials(hub) -> list[str]:
    """One of each kind of credential, made as people make them; returns every secret and hash of them."""
    rana, noor = M(hub, "rana"), M(hub, "noor")
    token = hub.issue_token(rana, "rana", "a token")
    words = "harbour light 4b1d9c burning"
    hub.set_passphrase(noor, "noor", words)
    code = hub.issue_setup_code({"id": "holder", "kind": "installer", "name": "The server holder"}, "jo")["code"]
    session = hub.start_session(noor)
    with pytest.raises(Denied):
        hub.sign_in("noor", "not the passphrase", client="203.0.113.9")
    hub.db.members.set("noor", {"external_id": "noor-0a1b2c3d", "tapas_hash": "ab" * 32})
    stamp = dbmod.utcnow()
    hub.db.portal_codes.insert({"_id": "c1" * 32, "code_hash": "c2" * 32, "record": None, "identifier": "c3" * 16,
                                "outbox": None, "attempts": 0, "created_at": stamp, "expires_at": stamp,
                                "used_at": None})
    hub.db.portal_sessions.insert({"_id": "d1" * 32, "record": "Customer/x", "created_at": stamp, "expires_at": stamp,
                                   "revoked": 0, "form": "form-token-d2d2d2"})
    hub.db.portal_counts.insert({"_id": "portal id e1e1e1|60|1", "key": "portal id e1e1e1", "n": 1,
                                 "expires_at": stamp})
    hub.db.portal_submits.insert({"_id": "f1" * 32, "done": "done-token-f2f2", "record": "Customer/x", "what": "x",
                                  "state": "done", "result": None, "created_at": stamp, "expires_at": stamp})
    hub.db.outbox.insert({"_id": 999999, "id": 999999, "at": stamp, "channel": "email", "recipient": "Customer/x",
                          "subject": "Your sign-in code", "body": "Your code is 73519824.", "status": "queued",
                          "sent_by": "portal", "purpose": "sign-in"})
    hub.db.outbox.insert({"_id": 999998, "id": 999998, "at": stamp, "channel": "email", "recipient": "Customer/x",
                          "subject": "Your sign-in code", "body": "Your code is 60291748.", "status": "sent",
                          "sent_by": "portal", "purpose": "sign-in"})
    held = [token, words, code, session, "ab" * 32, "c1" * 32, "c2" * 32, "c3" * 16, "d1" * 32, "form-token-d2d2d2",
            "portal id e1e1e1", "f1" * 32, "done-token-f2f2", "code is 73519824", "code is 60291748"]
    # Every needle is long or carries words: a bare "e1e1e1" or eight digits turns up by chance in a random id or hash.
    held += [r["token_hash"] for r in hub.db.tokens.find()]
    held += [r["hash"] for r in hub.db.passphrases.find()]
    held += [r["code_hash"] for r in hub.db.setup_codes.find()]
    held += [r["session_hash"] for r in hub.db.sessions.find()]
    assert all(hub.db[c].find_one() for c in seedmod.CREDENTIAL_COLLECTIONS)  # each has something to leave out
    return held


def test_no_credential_leaves_with_a_download_and_new_ones_work_where_it_is_loaded(hub, tmp_path, monkeypatch, target):
    held = credentials(hub)
    path, _ = exported(App(hub, dev=True), cookie("rana"), tmp_path)
    with seed_h5.Source(path) as source:
        everything = "\n".join(line for name in source.f["collections"] for line in source.lines(name))
    raw = path.read_bytes()
    for secret in held:
        assert secret not in everything and secret.encode() not in raw, secret
    for name in seedmod.CREDENTIAL_COLLECTIONS:
        assert rows(path, name) == [], name
    assert not [m for m in rows(path, "members") if "tapas_hash" in m]
    codes = [o for o in rows(path, "outbox") if o.get("purpose") == "sign-in"]
    assert sorted(o["status"] for o in codes) == ["sent", "withdrawn"]  # one never sent is withdrawn
    restored = restore(path, monkeypatch, tmp_path, target())
    assert restored.verify()["ok"]
    assert M(restored, "noor")["external_id"] == "noor-0a1b2c3d"
    # there: a person is given a passphrase anew, and signs in
    holder = {"id": "holder", "kind": "installer", "name": "The server holder"}
    given = restored.issue_setup_code(holder, "noor")["code"]
    restored.redeem_setup_code("noor", given, "kettle orchard 7e2a marmalade")
    assert restored.sign_in("noor", "kettle orchard 7e2a marmalade")["id"] == "noor"


def test_every_stored_field_that_looks_like_a_credential_is_accounted_for():
    """A new collection or field holding a secret must be left out of a download, or be said here not to be one."""
    not_secrets = {("members", "tapas_hash"),           # taken out of each member (without_credentials)
                   ("events", "hash"),                  # the track's chain
                   ("source_docs", "hash"),             # a document's content hash
                   ("live_ops", "session"),             # which live editing session an edit belongs to
                   ("locks", "token"),                  # `locks` is never in a dump or a seed
                   ("cache_gens", "token"),             # nor is `cache_gens`: whose upgrade everyone is locked out for (nova/lockout.py)
                   }
    looks = re.compile(r"hash|secret|token|passphrase|password|session|code|api_key")
    held = {(c, f) for c, (_, fields) in dbmod.SHAPES.items() for f in fields.split()
            if looks.search(f) and c not in seedmod.CREDENTIAL_COLLECTIONS}
    assert held == not_secrets


def test_the_download_leaves_no_file_behind_and_needs_h5py(hub, tmp_path, monkeypatch):
    monkeypatch.setattr(hub, "state_dir", tmp_path / "state")
    app = App(hub, dev=True)
    exported(app, cookie("rana"), tmp_path)
    assert not list(hub.state_dir.glob("export-*"))

    def fails(*a, **k):
        raise RuntimeError("stopped half way")
    with monkeypatch.context() as broken:
        broken.setattr(seedmod, "_put_in_force", fails)
        assert post(app, cookie("rana"))[0] == 500
    assert not list(hub.state_dir.glob("export-*"))
    import sys
    monkeypatch.setitem(sys.modules, "h5py", None)
    status, _, body = post(app, cookie("rana"))
    assert status == 422 and b"nova[hdf5]" in body


def test_the_file_is_named_for_the_organization_in_plain_letters_and_its_own_time(hub, monkeypatch, frozen_clock):
    hub.db.set_setting("organization_local", {"name": "Atelier Réparation & Fils (Québec)"})
    # 17:00 UTC is 13:00 in the organization's zone
    assert seedmod.export_name(hub) == "atelier-reparation-fils-quebec-2026-12-08-1300.h5"


def test_the_settings_page_has_the_button(hub):
    page = App(hub, dev=True).handle("GET", "/settings/organization", cookie("rana"), b"")[2].decode()
    assert f'<form method="post" action="{ROUTE}" class="filters" data-download>' in page
    assert "Export everything" in page and "data-download-status" in page


# ------------------------------------------------------------------------------------------ as a Tapas app
@pytest.fixture
def tapas_mode(monkeypatch, tapas_runtime):
    monkeypatch.setenv("NOVA_AUTH", "tapas")
    monkeypatch.setenv("NOVA_PUBLIC_URL", "https://apps.example.org" + PREFIX)
    pfx.forget()
    yield
    pfx.forget()


def tapas_person(hub, mid: str) -> dict:
    name = f"{mid}-0a1b2c3d"
    hub.db.members.set(mid, {"external_id": name})
    return {"x-tapas-id": name, "sec-fetch-site": "same-origin"}


def test_under_tapas_a_policy_owner_downloads_and_another_member_does_not(hub, tapas_mode, tmp_path):
    app = App(hub)
    path, _ = exported(app, {**tapas_person(hub, "rana"), pfx.HEADER: PREFIX}, tmp_path)
    assert path.read_bytes().startswith(seed_h5.SIGNATURE)
    # a member who is not a policy owner is refused, signed in through Tapas as themselves
    other = next(m["id"] for m in hub.members("person") if m["status"] == "active" and not hub.is_policy_owner(m))
    status, h, body = post(app, tapas_person(hub, other))
    assert status == 403 and "Content-Disposition" not in h
    # and so is a viewer Tapas signed in who is nobody here
    status, h, _ = post(app, {"x-tapas-id": "visitor-99999999", "sec-fetch-site": "same-origin"})
    assert status == 403 and "Content-Disposition" not in h


# ------------------------------------------------------------------------------------------ in a browser
def serving(handler):
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def gateway(app, who: str):
    """Tapas's gateway in front of Nova, as far as Nova can tell: it takes the app's prefix off each request, names it
    in ``X-Forwarded-Prefix`` and says who is signed in. A request without the prefix is not the app's."""
    class Gateway(BaseHTTPRequestHandler):
        def _do(self):
            if not self.path.startswith(PREFIX + "/"):
                self.send_response(404)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            headers = {k.lower(): v for k, v in self.headers.items()}
            headers.update({"x-tapas-id": who, pfx.HEADER: PREFIX, pfx.PEER_HEADER: "10.1.2.3"})
            status, h, payload = app.handle(self.command, self.path[len(PREFIX):], headers, body)
            self.send_response(status)
            for k, v in h.items():
                for one in (v if isinstance(v, list) else [v]):
                    self.send_header(k, one)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
        do_GET = do_POST = _do

        def log_message(self, *a):
            pass
    return Gateway


def pressed(url: str, tmp_path, **kw) -> dict:
    from chrome_helper import chrome_download
    saved = tmp_path / "downloads"
    saved.mkdir()
    return chrome_download(url, click=".organization-export button", status="[data-download-status]",
                           done="Downloaded", into=str(saved), **kw)


def check_saved(got, hub, capsys):
    assert got["during"].startswith("Generating the file")
    assert re.fullmatch(NAME, got["name"]) and got["after"] == f"Downloaded {got['name']}."
    capsys.readouterr()
    cli.main(["seed", "check", got["path"]])
    assert "is sound" in capsys.readouterr().out
    assert len([e for e in hub.track.list(limit=5000) if e["action"] == "organization.exported"]) == 1


@pytest.mark.integration   # a browser
def test_in_a_browser_the_button_downloads_the_file(hub, tmp_path, capsys):
    server = serving(make_handler(App(hub, dev=True)))
    try:
        got = pressed(f"http://127.0.0.1:{server.server_port}/settings/organization", tmp_path,
                      cookie=("nova_as", "rana"))
    finally:
        server.shutdown()
        server.server_close()
    check_saved(got, hub, capsys)


@pytest.mark.integration   # a browser
def test_in_a_browser_under_the_tapas_prefix_the_button_downloads_the_file(hub, tapas_mode, tmp_path, capsys):
    who = tapas_person(hub, "rana")["x-tapas-id"]
    server = serving(gateway(App(hub), who))
    try:
        got = pressed(f"http://127.0.0.1:{server.server_port}{PREFIX}/settings/organization", tmp_path)
    finally:
        server.shutdown()
        server.server_close()
    check_saved(got, hub, capsys)


# ------------------------------------------------------------------------------------------ as the app's own user
@pytest.mark.integration   # docker
def test_the_app_s_own_database_user_exports_as_a_tapas_app(tmp_path, monkeypatch, tapas_runtime, capsys):
    """MongoDB's ``readWrite`` on its own database and nothing more, on a server with auth on."""
    with auth_mongo() as server:
        server.shell('db.getSiblingDB("admin").createUser({user:"app",pwd:"apppw",'
                     'roles:[{role:"readWrite",db:"novaexport"}]})', root=True)
        url = server.url("app", "apppw", "novaexport", "authSource=admin&replicaSet=rs0&directConnection=true")
        monkeypatch.setenv("NOVA_DATABASE", url)
        monkeypatch.setenv("NOVA_DATABASE_NAME", "novaexport")
        state = tmp_path / "state"
        hub = Hub(state, pack=workshop_overlay())
        hub.install(workshop_overlay())
        monkeypatch.setenv("NOVA_AUTH", "tapas")
        monkeypatch.setenv("NOVA_PUBLIC_URL", "https://apps.example.org" + PREFIX)
        path, _ = exported(App(hub), {**tapas_person(hub, "rana"), pfx.HEADER: PREFIX}, tmp_path)
        pfx.forget()
        capsys.readouterr()
        cli.main(["seed", "check", str(path)])
        assert "is sound" in capsys.readouterr().out
        hub.db.close()
