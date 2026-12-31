"""MCP servers: generated from the definitions in force, filtered to the member, every call through the hub's rules
and on the track, and agents never sign or approve."""
import ast
import json
import threading
import urllib.error
import urllib.parse
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from conftest import M, a_document_space, limit_field
from nova import acting, mcp, remarks
from nova.mentions import mentions_of
from nova.hub import Denied
from nova.web.server import App, make_handler
from test_mention_tools import ask  # noqa: F401 - a fixture
from test_office_mentions import doc  # noqa: F401 - a fixture (ask uses it)


def install_dms(hub):
    hub.approve_module_code(M(hub, "amara"), "dms")
    hub.install_module(M(hub, "rana"), "dms")


def enable(hub, sid, *, roles=None, members=(), clients=()):
    """Rana asks, Dr Amara (a second policy owner) approves: the server is on for these roles (every role if none)."""
    roles = [r["id"] for r in hub.roles()] if roles is None else roles
    clients = list(clients) or [{"name": "test client", "runs_in": mcp.residency(hub)}]
    mcp.ask_access(hub, M(hub, "rana"), sid, roles=roles, members=members, clients=clients, reason="test",
                   acknowledged=True)
    if mcp.request_of(hub, sid):
        mcp.approve_access(hub, M(hub, "amara"), sid)


def token(hub, mid, servers=("core", "organization"), *, client="test client", runs_in=None, on=True):
    m = hub.member(mid)
    by = mid if m["kind"] == "person" else m["sponsor"]
    if on:
        for sid in servers:
            if not mcp.server(hub, sid):
                enable(hub, sid)
    return mcp.issue_token(hub, M(hub, by), mid, servers_=list(servers), client=client,
                           runs_in=runs_in or "", label="test")


@pytest.fixture
def server(hub):
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(App(hub, dev=False)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_port}"
    httpd.shutdown()
    httpd.server_close()


def rpc(base, sid, tok, method, params=None, *, mid=1, headers=None, raw=None):
    h = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream", **(headers or {})}
    if tok:
        h["Authorization"] = f"Bearer {tok}"
    body = raw if raw is not None else json.dumps({"jsonrpc": "2.0", "id": mid, "method": method,
                                                   "params": params or {}}).encode()
    req = urllib.request.Request(f"{base}/mcp/{sid}", data=body, method="POST", headers=h)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, dict(r.headers), r.read().decode()
    except urllib.error.HTTPError as exc:
        return exc.code, dict(exc.headers), exc.read().decode()


def names(hub, sid, mid):
    return {t["name"] for t in mcp.tools(hub, sid, M(hub, mid))}


def call(hub, sid, mid, tool, args):
    return mcp.call_tool(hub, sid, M(hub, mid), tool, args)


# ------------------------------------------------------------------ protocol
def test_initialize_negotiates_the_protocol_version(hub, server):
    tok = token(hub, "jo")
    st, h, body = rpc(server, "organization", tok, "initialize",
                      {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}})
    out = json.loads(body)["result"]
    assert st == 200 and out["protocolVersion"] == "2025-06-18"
    assert out["capabilities"]["tools"]["listChanged"] is True
    assert h.get("Mcp-Session-Id")
    _, _, body = rpc(server, "organization", tok, "initialize", {"protocolVersion": "1999-01-01"})
    assert json.loads(body)["result"]["protocolVersion"] == mcp.LATEST  # an unknown version: the server's latest
    st, _, _ = rpc(server, "organization", tok, "ping", headers={"MCP-Protocol-Version": "1999-01-01"})
    assert st == 400
    st, _, body = rpc(server, "organization", tok, "ping")
    assert st == 200 and json.loads(body)["result"] == {}
    st, _, body = rpc(server, "organization", tok, "nope/nothing")
    assert json.loads(body)["error"]["code"] == mcp.METHOD_NOT_FOUND
    st, _, body = rpc(server, "organization", tok, "", raw=b"{not json")
    assert st == 400 and json.loads(body)["error"]["code"] == mcp.PARSE_ERROR
    st, _, body = rpc(server, "organization", tok, "", raw=b'{"jsonrpc":"2.0","method":"notifications/initialized"}')
    assert st == 202 and body == ""
    _, _, body = rpc(server, "organization", tok, "prompts/list")
    assert json.loads(body)["result"] == {"prompts": []}  # its overlay has none


def test_a_bad_token_is_401_and_a_bad_origin_403(hub, server):
    st, h, _ = rpc(server, "organization", None, "ping")
    assert st == 401 and "Bearer" in h.get("WWW-Authenticate", "")
    st, _, _ = rpc(server, "organization", "nova_not-a-token", "ping")
    assert st == 401
    tok = token(hub, "jo")
    st, _, _ = rpc(server, "organization", tok, "ping", headers={"Origin": "https://evil.example"})
    assert st == 403
    st, _, _ = rpc(server, "organization", tok, "ping", headers={"Origin": server})
    assert st == 200
    # a page's cookie is not a credential here: not a signed-in session, and not a token put in one
    req = urllib.request.Request(f"{server}/mcp/organization", method="POST", data=b'{"jsonrpc":"2.0","id":1,"method":"ping"}',
                                 headers={"Content-Type": "application/json",
                                          "Cookie": f"nova_session={hub.start_session(M(hub, 'jo'))}; nova_token={tok}"})
    with pytest.raises(urllib.error.HTTPError) as exc:
        urllib.request.urlopen(req, timeout=60)
    assert exc.value.code == 401


def test_the_organizations_own_server_answers_to_its_older_name_practice_too(hub, server):
    """A client configured before the word changed still calls ``/mcp/practice``: it is the organization's server."""
    tok = token(hub, "jo")
    assert rpc(server, "organization", tok, "ping")[0] == 200
    assert rpc(server, "practice", tok, "ping")[0] == 200


def test_a_disabled_or_missing_module_server_is_404(hub, server):
    install_dms(hub)
    tok = token(hub, "rana", ["dms"])
    assert rpc(server, "dms", tok, "ping")[0] == 200
    assert rpc(server, "nosuch", tok, "ping")[0] == 404
    with pytest.raises(Exception):
        mcp.switch_off(hub, M(hub, "jo"), "dms", "no")  # not a policy owner
    mcp.switch_off(hub, M(hub, "rana"), "dms", "testing")
    assert rpc(server, "dms", tok, "ping")[0] == 404
    assert any(e["action"] == "mcp.disabled" and e["subject"] == "mcp:dms" for e in hub.track.list(limit=500))
    enable(hub, "dms")
    assert rpc(server, "dms", tok, "ping")[0] == 200


# ------------------------------------------------------------------ off by default, who may connect, residency
def test_every_server_is_off_until_two_policy_owners_switch_it_on(hub, server):
    assert not [s for s in mcp.servers(hub) if s["enabled"]]
    rana, amara, jo = M(hub, "rana"), M(hub, "amara"), M(hub, "jo")
    with pytest.raises(Exception):  # nobody may connect: no token for it either
        token(hub, "jo", ["organization"], on=False)
    plain = hub.issue_token(jo, "jo", "api")
    assert rpc(server, "organization", plain, "ping")[0] == 404  # off: as if it were not there
    with pytest.raises(Exception):
        mcp.ask_access(hub, jo, "organization", roles=["workshop-front-desk"], reason="x", acknowledged=True)  # not a policy owner
    with pytest.raises(Exception):  # the residency acknowledgement is required
        mcp.ask_access(hub, rana, "organization", roles=["workshop-front-desk"], reason="x")
    out = mcp.ask_access(hub, rana, "organization", roles=["workshop-front-desk", "workshop-technician"], reason="scheduling", acknowledged=True)
    assert out["waiting"] and not mcp.server(hub, "organization")
    with pytest.raises(Exception):
        mcp.approve_access(hub, rana, "organization")  # not the one who asked
    mcp.approve_access(hub, amara, "organization")
    s = mcp.server(hub, "organization")
    assert s["policy"]["roles"] == ["workshop-front-desk", "workshop-technician"] and s["policy"]["approved_by"] == "amara"
    ev = next(e for e in hub.track.list(limit=500) if e["action"] == "mcp.enabled")
    assert ev["actor"] == "amara" and ev["data"]["residency"] == mcp.residency(hub)
    assert hub.track.trusted(ev)
    # narrowing applies at once; widening waits again
    mcp.ask_access(hub, rana, "organization", roles=["workshop-front-desk"], reason="front desk only", acknowledged=True)
    assert mcp.server(hub, "organization")["policy"]["roles"] == ["workshop-front-desk"] and not mcp.request_of(hub, "organization")
    mcp.ask_access(hub, rana, "organization", roles=["workshop-front-desk"], members=["noor"], reason="noor too", acknowledged=True)
    assert mcp.server(hub, "organization")["policy"]["members"] == [] and mcp.request_of(hub, "organization")


def test_an_mcp_token_opens_only_its_servers_for_allowed_members(hub, server):
    enable(hub, "organization", roles=["workshop-front-desk", "workshop-technician"])
    enable(hub, "core", roles=["workshop-front-desk"])
    tok = token(hub, "jo", ["organization"], on=False)
    assert rpc(server, "organization", tok, "ping")[0] == 200
    assert rpc(server, "core", tok, "ping")[0] == 403  # on, but not this token's server
    api = hub.issue_token(M(hub, "jo"), "jo", "api")
    assert rpc(server, "organization", api, "ping")[0] == 403  # an API token is not for MCP
    assert hub.authenticate(api)["id"] == "jo" and hub.authenticate(tok) is None  # nor an MCP token for the API
    with pytest.raises(Exception):
        token(hub, "noor", ["organization"], on=False)  # an assistant is not let in
    # a member let in and later left out is refused on the next message, and the refusal is on the track
    mcp.ask_access(hub, M(hub, "rana"), "organization", roles=["workshop-technician"], reason="doctors only", acknowledged=True)
    assert rpc(server, "organization", tok, "ping")[0] == 403
    ref = [e for e in hub.track.list(limit=500) if e["action"] == "mcp.refused"]
    assert ref and ref[0]["data"]["stage"] == "connect" and ref[0]["data"]["client"]["name"] == "test client"


def test_a_client_outside_the_residency_is_refused_unless_attested(hub, server):
    home = mcp.residency(hub)
    assert home  # the pack names it; the core names no place
    enable(hub, "organization")
    with pytest.raises(Exception):
        token(hub, "jo", ["organization"], client="Cloud chat", runs_in="Elsewhere")
    with pytest.raises(Denied):  # saying it runs at home does not let an app in: every client is named
        token(hub, "jo", ["organization"], client="Cloud chat", runs_in=home)
    mcp.ask_access(hub, M(hub, "rana"), "organization", roles=[r["id"] for r in hub.roles()],
                   clients=[{"name": "Cloud chat", "runs_in": "Elsewhere"}], reason="vendor agreement",
                   acknowledged=True)
    assert mcp.request_of(hub, "organization")  # attesting a client widens: a second policy owner approves
    mcp.approve_access(hub, M(hub, "amara"), "organization")
    tok = token(hub, "jo", ["organization"], client="Cloud chat", runs_in="Elsewhere")
    assert rpc(server, "organization", tok, "ping")[0] == 200
    issued = next(e for e in hub.track.list(limit=500) if e["action"] == "credential.issued"
                  and e["data"].get("scope") == "mcp")
    assert issued["data"]["client"] == {"name": "Cloud chat", "runs_in": "Elsewhere"}
    # the attestation is taken away: the same token stops at once
    mcp.ask_access(hub, M(hub, "rana"), "organization", roles=[r["id"] for r in hub.roles()], reason="ended",
                   acknowledged=True)
    assert rpc(server, "organization", tok, "ping")[0] == 403


def test_connections_and_calls_are_on_the_track_with_the_client(hub, server):
    tok = token(hub, "jo", ["organization"])
    _, h, _ = rpc(server, "organization", tok, "initialize",
                  {"protocolVersion": "2025-06-18", "clientInfo": {"name": "Desk app", "version": "2.1"}})
    sess = {"Mcp-Session-Id": h["Mcp-Session-Id"]}
    _, _, body = rpc(server, "organization", tok, "tools/call", {"name": "search_customer", "arguments": {}}, headers=sess)
    found = json.loads(body)["result"]["structuredContent"]["records"]
    assert found
    evs = hub.track.list(limit=5000)
    conn = next(e for e in evs if e["action"] == "mcp.connected")
    assert conn["actor"] == "jo" and conn["data"]["client_info"] == {"name": "Desk app", "version": "2.1"}
    assert conn["data"]["client"] == {"name": "test client", "runs_in": mcp.residency(hub)}
    called = next(e for e in evs if e["action"] == "mcp.called" and e["data"]["tool"] == "search_customer")
    assert called["data"]["client_info"]["name"] == "Desk app" and called["data"]["credential"]
    # the search is on each listed customer's access report, as a list page's is
    listed = next(e for e in evs if e["action"] == "records.listed" and e["actor"] == "jo")
    assert listed["data"]["how"] == "mcp" and listed["subject"] == "records:Customer"
    assert {r["ref"] for r in found} <= set(listed["data"]["refs"])
    pid = found[0]["ref"]
    rows = [r for r in hub.access_report(M(hub, "rana"), pid) if r["who"] == "jo"]
    assert any("mcp" in r["how"] for r in rows)
    # opening one is a view of its own
    rpc(server, "organization", tok, "tools/call", {"name": "read_customer", "arguments": {"id": pid.split("/")[1]}},
        headers=sess)
    assert any(e["action"] == "record.viewed" and e["subject"] == pid and e["actor"] == "jo"
               for e in hub.track.list(limit=5000))


def test_the_tool_list_is_made_once_per_message(hub, server, monkeypatch):
    tok = token(hub, "jo", ["organization"])
    _, h, _ = rpc(server, "organization", tok, "initialize", {"protocolVersion": "2025-06-18"})
    sess = {"Mcp-Session-Id": h["Mcp-Session-Id"]}
    made = []
    real = mcp.tools
    monkeypatch.setattr(mcp, "tools", lambda *a, **k: made.append(1) or real(*a, **k))
    rpc(server, "organization", tok, "tools/call", {"name": "search_customer", "arguments": {}}, headers=sess)
    assert len(made) == 1
    made.clear()
    rpc(server, "organization", tok, "tools/list", headers=sess)
    assert len(made) == 1


# ------------------------------------------------------------------ tools from definitions
def test_every_installed_module_has_a_server_with_tools_from_its_definitions(hub):
    install_dms(hub)
    hub.set_roles(M(hub, "rana"), "jo", M(hub, "jo")["roles"] + ["document-author"])
    hub.approve_roles(M(hub, "amara"), "jo")  # documents are beyond the workshop manager's own reach
    assert [s["id"] for s in mcp.servers(hub)] == ["core", "organization", "setup", "spaces", "dms", "collabora"]
    jo = {t["name"]: t for t in mcp.tools(hub, "dms", M(hub, "jo"))}
    assert {"search_document", "read_document", "create_document", "update_document", "move_document",
            "view_dms_documents"} <= set(jo)
    create = jo["create_document"]["inputSchema"]
    assert sorted(create["required"]) == ["owned_by", "title"] and create["properties"]["training_days"]["type"] == "number"
    assert "revision" not in create["properties"]  # its workflow numbers each revision: no tool writes it
    assert "status" not in create["properties"]  # the lifecycle moves with move_, not by writing it
    move = jo["move_document"]["inputSchema"]["properties"]["to"]["enum"]
    assert "review" in move and "released" not in move  # only the review workflow approves
    assert jo["search_document"]["annotations"]["readOnlyHint"] is True
    assert jo["move_document"]["annotations"]["destructiveHint"] is True
    assert [jo[n]["annotations"]["destructiveHint"] for n in ("update_document", "move_to_place")] == [False, False]
    # what the workshop's own types say, on the organization's server, and nothing of a module's
    assert "search_customer" in names(hub, "organization", "jo") and "search_document" not in names(hub, "organization", "jo")
    # references are a record's key, name or Type/id, of the kinds the field takes; choices are enums
    appt = {t["name"]: t for t in mcp.tools(hub, "organization", M(hub, "jo"))}["create_visit"]["inputSchema"]
    assert "reasonCode" not in appt["properties"]  # a visit's reason is service: not the front desk's to write
    refs = [p for p in appt["properties"].values() if "Type/id (Customer" in p.get("description", "")]
    every = [p for t in mcp.tools(hub, "organization", M(hub, "jo")) if t["name"].startswith("create_")
             for p in t["inputSchema"]["properties"].values()]
    assert refs and any("enum" in p or "enum" in p.get("items", {}) for p in every)


def test_the_tool_list_is_filtered_to_the_member(hub):
    jo, agent = names(hub, "organization", "jo"), names(hub, "organization", "intake-agent")
    assert "create_customer" in jo and "create_customer" not in agent
    assert "start_workshop_new_customer_intake" in jo
    assert "search_claim" not in names(hub, "organization", "jo")  # billing data: not the front desk's
    assert "propose_decision" not in names(hub, "core", "intake-agent") and "propose_decision" not in names(hub, "core", "jo")  # decisions are people's alone
    every = {n for sid in ("core", "organization") for m in ("rana", "jo", "intake-agent", "amara")
             for n in names(hub, sid, m)}
    assert not [n for n in every if n.startswith(("sign", "approve", "decide"))]


def test_an_approved_definition_change_changes_the_tools(hub, server):
    tok = token(hub, "jo", ("core", "organization"))
    _, h, _ = rpc(server, "organization", tok, "initialize", {"protocolVersion": "2025-06-18"})
    sess = {"Mcp-Session-Id": h["Mcp-Session-Id"]}
    _, _, body = rpc(server, "organization", tok, "tools/list", headers=sess)
    before = {t["name"]: t for t in json.loads(body)["result"]["tools"]}
    assert "plan_code" not in before["create_coverage"]["inputSchema"]["properties"]
    data = remarks.raw(hub.record_type("Coverage").source)
    data["field"].append({"name": "plan_code", "label": "Plan code"})
    src = remarks.dumps(data)
    p = hub.propose("type", M(hub, "scribe-agent"), src, "add a plan code")
    assert "plan_code" not in mcp.tools(hub, "organization", M(hub, "jo"))[0]["inputSchema"]["properties"]  # proposed only
    st, _, body = rpc(server, "organization", tok, "ping", headers=sess)
    assert "list_changed" not in body
    hub.approve(M(hub, "rana"), "type", "Coverage", p["version"])
    st, h2, body = rpc(server, "organization", tok, "ping", headers=sess)
    assert h2["Content-Type"].startswith("text/event-stream") and "notifications/tools/list_changed" in body
    _, _, body = rpc(server, "organization", tok, "tools/list", headers=sess)
    after = {t["name"]: t for t in json.loads(body)["result"]["tools"]}
    assert "plan_code" in after["create_coverage"]["inputSchema"]["properties"]
    assert "list_changed" not in rpc(server, "organization", tok, "ping", headers=sess)[2]  # told once


# ------------------------------------------------------------------ calls go through the hub
def test_create_search_and_move_go_through_the_hub_and_are_logged(hub, server):
    install_dms(hub)
    hub.set_roles(M(hub, "rana"), "jo", M(hub, "jo")["roles"] + ["document-author"])
    hub.approve_roles(M(hub, "amara"), "jo")  # documents are beyond the workshop manager's own reach
    out = call(hub, "dms", "jo", "create_document", {"title": "Hand hygiene", "number": "SOP-001", "owned_by": a_document_space(hub)})
    assert not out["isError"], out
    ref = out["structuredContent"]["ref"]
    assert out["structuredContent"]["state"] == "draft"
    jo = M(hub, "jo")  # a document is its file: it is sent for review only once it has one
    hub.update_record(jo, ref, {"file": hub.add_file(jo, "Document", b"Wash your hands.", "hygiene.txt", "text/plain")})
    found = call(hub, "dms", "jo", "search_document", {"text": "hygiene"})["structuredContent"]["records"]
    assert [r["ref"] for r in found] == [ref]
    rid = ref.split("/")[1]
    read = call(hub, "dms", "jo", "read_document", {"id": rid})["structuredContent"]
    moved = call(hub, "dms", "jo", "move_document", {"id": rid, "version": read["version"], "to": "review"})
    assert not moved["isError"] and moved["structuredContent"]["state"] == "review"
    # a stale version is refused, as on the API
    stale = call(hub, "dms", "jo", "move_document", {"id": rid, "version": read["version"], "to": "draft"})
    assert stale["isError"]
    # required fields and arguments are the hub's / the schema's
    bad = call(hub, "dms", "jo", "create_document", {"number": "SOP-002"})
    assert bad["isError"] and "title" in bad["content"][0]["text"]
    evs = hub.track.list(limit=5000)
    called = [e for e in evs if e["action"] == "mcp.called"]
    assert {e["data"]["tool"] for e in called} >= {"create_document", "search_document", "move_document"}
    assert all(e["data"]["how"] == "mcp" and e["data"]["server"] == "dms" for e in called)
    created = next(e for e in evs if e["action"] == "record.created" and e["subject"] == ref)
    assert any(c["seq"] == created["cause"] for c in called)
    assert any(e["action"] == "record.viewed" and "mcp dms/read_document" in json.dumps(e["data"]) for e in evs)
    assert "SOP-001" not in json.dumps([e["data"] for e in called])  # arguments are not logged
    # over HTTP the same
    tok = token(hub, "jo", ["dms"])
    _, _, body = rpc(server, "dms", tok, "tools/call", {"name": "search_document", "arguments": {}})
    res = json.loads(body)["result"]
    assert res["isError"] is False and res["structuredContent"]["records"] and res["content"][0]["type"] == "text"
    _, _, body = rpc(server, "dms", tok, "tools/call", {"name": "made_up_tool", "arguments": {}})
    assert json.loads(body)["error"]["code"] == mcp.INVALID_PARAMS


def test_unreadable_records_are_refused(hub):
    pat = hub.records.search("Customer", limit=1)[0]
    assert "read_claim" not in names(hub, "organization", "scheduling-agent")  # not even listed
    out = call(hub, "organization", "scheduling-agent", "read_claim", {"id": "x"})
    assert out["isError"] and out["structuredContent"]["error"] == "denied"
    claims = hub.records.search("Claim", limit=1)
    if claims:
        out = call(hub, "organization", "jo", "read_claim", {"id": claims[0]["id"]})
        assert out["isError"]
    ok = call(hub, "organization", "jo", "read_customer", {"id": pat["id"]})
    assert not ok["isError"]
    assert any(e["action"] == "mcp.refused" for e in hub.track.list(limit=5000))


def test_resources_are_types_and_documents_in_force(hub):
    install_dms(hub)
    rs = mcp.resources(hub, "dms", M(hub, "jo"))
    assert any(r["uri"] == "nova://dms/types/Document" for r in rs)
    got = mcp.read_resource(hub, "dms", M(hub, "jo"), "nova://dms/types/Document")
    sch = json.loads(got["contents"][0]["text"])
    assert sch["properties"]["title"]["type"] == "string" and "title" in sch["required"]
    with pytest.raises(mcp.RpcError):
        mcp.read_resource(hub, "organization", M(hub, "scheduling-agent"), "nova://organization/types/Claim")


# ------------------------------------------------------------------ never signs, never approves
def test_an_agent_cannot_sign_or_approve(hub):
    install_dms(hub)
    hub.set_roles(M(hub, "rana"), "jo", M(hub, "jo")["roles"] + ["document-author"])
    hub.approve_roles(M(hub, "amara"), "jo")  # documents are beyond the workshop manager's own reach
    for m in ("intake-agent", "scheduling-agent", "service-admin-agent"):
        for sid in ("core", "organization", "dms"):
            assert not [n for n in names(hub, sid, m) if n.startswith(("sign", "approve", "decide"))]
    rt = hub.record_type("Document")
    # a move into force is never offered to an agent, even a hand move a person may make
    assert all(not mcp.puts_in_force(rt, t) for t in mcp.moves_for(rt, {"kind": "agent"}))
    out = call(hub, "core", "jo", "propose_decision", {"item": "x", "outcome": "y", "seen": "z"})
    assert out["isError"]  # there is no such tool: people decide on the item's page
    out = call(hub, "dms", "intake-agent", "move_document", {"id": "x", "version": "1", "to": "released"})
    assert out["isError"]


# ------------------------------------------------------------------ the core names no module or organization
def test_the_mcp_core_names_no_module_or_organization(hub):
    import nova
    from nova import pack as packmod
    words = set(packmod.MODULES_DIR.glob("*/module.json"))
    banned = {d.parent.name for d in words} | {"Document", "Customer", "workshop"}
    root = Path(nova.__file__).parent
    for f in (*root.glob("mcp*.py"), root / "naming.py", root / "web" / "mcp_pages.py"):
        for node in ast.walk(ast.parse(f.read_text())):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                for w in banned:
                    assert w not in node.value.split("/") and node.value != w, (f.name, node.value)


def test_a_call_the_hub_cannot_finish_is_an_error_to_the_agent_and_a_failure_on_the_track(hub, monkeypatch):
    from nova.store import TOO_MUCH, TooLong, Transient
    pat = hub.records.search("Customer", limit=1)[0]

    def broken(*a, **k):
        raise KeyError("a bug")
    monkeypatch.setattr(mcp, "_run", broken)
    out = call(hub, "organization", "jo", "read_customer", {"id": pat["id"]})
    assert out["isError"] and out["structuredContent"]["error"] == "failed"
    assert "a bug" not in json.dumps(out)  # the detail goes to the log, not to the agent
    (failed,) = [e for e in hub.track.list(limit=5000) if e["action"] == "mcp.failed"]
    called = next(e for e in hub.track.list(limit=5000) if e["action"] == "mcp.called" and e["seq"] == failed["cause"])
    assert failed["data"]["tool"] == "read_customer" and failed["data"]["error"] == "KeyError"
    assert called["data"]["tool"] == "read_customer"

    def busy(*a, **k):
        raise Transient("the database stayed busy")
    monkeypatch.setattr(mcp, "_run", busy)
    out = call(hub, "organization", "jo", "read_customer", {"id": pat["id"]})
    assert out["isError"] and out["structuredContent"]["error"] == "busy"

    def long(*a, **k):
        raise TooLong()
    monkeypatch.setattr(mcp, "_run", long)
    out = call(hub, "organization", "jo", "read_customer", {"id": pat["id"]})
    assert out["structuredContent"]["error"] == "failed" and out["content"][0]["text"] == "T" + TOO_MUCH[1:] + "."   # not busy: waiting mends nothing
    assert hub.track.verify()["ok"]


def test_find_by_key_names_a_record_or_work_and_nothing_to_who_may_not_read_it(hub):
    """``find_by_key``: a record's key gives its ref, title and state, as a search lists it (and the listing is on
    the subject's access report); work on no record gives the item to read; a member who may not read the record, or
    a key nothing has, gets nothing."""
    assert "find_by_key" in names(hub, "core", "jo")
    p = hub.db.records.find_one({"type": "Customer"}, sort="kn")
    before = hub.db.events.count({"action": "records.listed", "actor": "amara"})
    out = call(hub, "core", "amara", "find_by_key", {"key": f" {p['key'].lower()} "})
    assert not out["isError"]
    got = out["structuredContent"]
    assert (got["key"], got["ref"]) == (p["key"], p["_id"]) and got["title"] and "href" not in got
    assert hub.db.events.count({"action": "records.listed", "actor": "amara"}) == before + 1
    hub.add_member(M(hub, "rana"), {"id": "kim", "kind": "person", "name": "Kim Lee", "roles": []})
    assert not hub.may_read(M(hub, "kim"), "Customer")
    for mid, key in (("kim", p["key"]), ("amara", "CUS-99999"), ("amara", "not a key")):
        out = call(hub, "core", mid, "find_by_key", {"key": key})
        assert out["isError"] and "nothing you may read has the key" in out["content"][0]["text"], (mid, key)
    code = hub.organization_code()
    hub.db.runs.insert({"_id": "run-loose", "id": "run-loose", "record": None, "status": "running"})
    hub.db.items.insert({"_id": "item-loose", "id": "item-loose", "n": 999, "run_id": "run-loose", "kind": "notice",
                         "role": "workshop-technician", "status": "open", "title": "On no record"})
    got = call(hub, "core", "amara", "find_by_key", {"key": f"{code}-999"})["structuredContent"]
    assert got == {"key": f"{code}-999", "item": "item-loose"}


def test_query_records_finds_what_the_search_page_finds_for_the_same_member(hub):
    """``query_records``: the page's rows in the page's order, the total and the columns asked for, held to what the member
    may read; what is wrong with a query is a tool error that says at which character."""
    from test_listing import CHORE, DOSSIER, _in_force
    from test_search_advanced_page import names as listed, total
    from test_web import token as web_token
    _in_force(hub, CHORE, "Chore")
    limit_field(hub, "Chore", "cost", "workshop-service")
    _in_force(hub, DOSSIER, "Dossier")
    amara = M(hub, "amara")
    for title, due, cost in (("A", "2026-01-10", "10.00"), ("B", "2026-02-01", "250.50"), ("C", "2026-03-15", "99.99")):
        hub.create_record(amara, "Chore", {"title": title, "due": due, "cost": cost, "status": "open", "assignee": "amara"})
    hub.create_record(amara, "Dossier", {"title": "Sealed dossier"})
    app = App(hub, dev=False)

    def page(mid, q):
        return app.respond("GET", "/search/advanced?" + urllib.parse.urlencode({"q": q}),
                           {"authorization": f"Bearer {web_token(hub, mid)}"}, b"")[2].decode()
    tool = next(t for t in mcp.tools(hub, "core", M(hub, "jo")) if t["name"] == "query_records")
    assert tool["annotations"]["readOnlyHint"] is True and "state_changed" not in json.dumps(tool["inputSchema"]) + tool["description"]
    asked = "type = Chore AND status = open AND due >= 2026-01-31 ORDER BY due DESC"
    got = call(hub, "core", "amara", "query_records", {"query": asked, "columns": ["cost", "due", "colour"]})["structuredContent"]
    assert [r["title"] for r in got["records"]] == ["C", "B"] == listed(page("amara", asked)) and got["total"] == 2
    assert got["records"][0]["fields"] == {"cost": "99.99", "due": "2026-03-15"} and got["records"][0]["key"].startswith("CHO-")
    assert got["notes"] == ["no field `colour` on Chore: that column is left out"]
    second = call(hub, "core", "amara", "query_records", {"query": asked, "limit": 1, "offset": 1})["structuredContent"]
    assert [r["title"] for r in second["records"]] == ["B"] and (second["total"], second["offset"]) == (2, 1)
    # jo reads chores and not their cost, nor any dossier
    everything = "updated >= 2020-01-01 AND (type = Chore OR type != Chore)"
    for mid in ("amara", "jo"):
        out = call(hub, "core", mid, "query_records", {"query": everything, "limit": 200})["structuredContent"]
        assert total(page(mid, everything)).startswith(f"{out['total']} record")
        assert ("Dossier" in {r["type"] for r in out["records"]}) == (mid == "amara") and ("DOS-1" in json.dumps(out)) == (mid == "amara")
    less = call(hub, "core", "jo", "query_records", {"query": asked, "columns": ["cost", "due"]})
    assert less["structuredContent"]["records"][0]["fields"] == {"due": "2026-03-15"} and "99.99" not in json.dumps(less)
    for hidden, invented in (("type = Dossier", "type = Dossiex"), ("type = Chore AND cost > 5", "type = Chore AND cosx > 5")):
        one, two = (call(hub, "core", "jo", "query_records", {"query": q}) for q in (hidden, invented))
        assert one["isError"] and json.dumps(one).replace("Dossier", "Dossiex").replace("cost", "cosx") == json.dumps(two)
    bad = call(hub, "core", "amara", "query_records", {"query": "type = Chore AND due <= soon"})
    assert bad["isError"] and bad["structuredContent"]["error"] == "invalid"
    assert bad["structuredContent"]["problems"] == ["at character 25: Due: 'soon' is not a date (write it 2026-01-31)"]
    assert "at character 25" in bad["content"][0]["text"]


def test_query_records_says_when_a_search_was_stopped(hub, monkeypatch):
    from nova import query
    from nova.records import TooCostly

    def slow(*a, **k):
        raise TooCostly(2000)
    monkeypatch.setattr(query, "run", slow)
    out = call(hub, "core", "amara", "query_records", {"query": "type = Customer"})
    assert out["isError"] and "the search took longer than 2 seconds, so it was stopped: name a type" in out["content"][0]["text"]


POLICY = '''id = "Policy"
key = "PLC"
scheme = "workshop-visits"
[[field]]
name = "title"
required = true
[[field]]
name = "body"
type = "markdown"
[[field]]
name = "customer"
type = "reference"
target = ["Customer"]
rel = "subject"
[[field]]
name = "status"
type = "choice"
choices = ["draft", "approved"]
[lifecycle]
terminal = ["approved"]
field = "status"
initial = "draft"
in_use = "approved"
[[lifecycle.transition]]
from = ["draft"]
to = "approved"
label = "Approve it"
'''


def test_resources_do_not_list_a_document_withheld_from_the_member(hub):
    """A document in force that the customer it is about has withheld from the member is not listed to them (the list
    reads records as the member may see them, never raw), and is to someone the directive allows."""
    rana, amara, jo = M(hub, "rana"), M(hub, "amara"), M(hub, "jo")
    hub.approve(amara, "type", "Policy", hub.propose("type", rana, POLICY)["version"])
    pat = hub.records.search("Customer", limit=1)[0]
    rec = hub.create_record(amara, "Policy", {"title": "Hand washing", "body": "Wash them.",
                                              "customer": {"reference": f"Customer/{pat['id']}"}})
    hub.update_record(amara, f"Policy/{rec['id']}", {"status": "approved"})
    uri = f"nova://organization/records/Policy/{rec['id']}"
    listed = lambda m: [r["uri"] for r in mcp.resources(hub, "organization", m)]  # noqa: E731
    assert uri in listed(amara) and uri in listed(jo)
    hub.create_record(rana, "Consent", {
        "customer": {"reference": f"Customer/{pat['id']}"}, "status": "active", "received": "2026-11-01",
        "request": "Please keep these from the desk.", "withhold_types": ["Policy"],
        "allow_members": [{"reference": "Practitioner/amara"}]})
    assert uri in listed(amara)
    assert uri not in listed(jo)


# ------------------------------------------------------------------ an agent's mention tools

def _mcp_call(hub, who, name, args):
    return mcp.call_tool(hub, "core", M(hub, who), name, args)


def test_an_agent_is_given_the_three_mention_tools_and_a_person_none(ask):
    hub, ref, row = ask
    from test_office_mentions import AGENT
    names = {"answer_mention", "mention_search", "mention_read"}
    agent = {t["name"]: t for t in mcp.tools(hub, "core", M(hub, AGENT))}
    assert names <= set(agent)
    assert not names & {t["name"] for t in mcp.tools(hub, "core", M(hub, "jo"))}
    assert agent["mention_search"]["inputSchema"]["required"] == ["mention", "query"]
    assert agent["mention_read"]["inputSchema"]["required"] == ["mention", "ref", "part"]
    assert agent["answer_mention"]["inputSchema"]["required"] == ["mention", "body"]
    assert agent["mention_read"]["annotations"]["readOnlyHint"] and not agent["answer_mention"]["annotations"]["readOnlyHint"]
    refused = _mcp_call(hub, "jo", "mention_search", {"mention": row["id"], "query": "gate"})
    assert refused["isError"] and "not one of the tools" in refused["content"][0]["text"]


def test_an_agent_reads_its_mention_notice_searches_the_file_and_answers_over_mcp(ask):
    hub, ref, row = ask
    from test_office_mentions import AGENT
    item = hub.db.items.get(row["item"])
    ctx = _mcp_call(hub, AGENT, "read_item", {"item": item["id"]})["structuredContent"]
    mid = ctx["context"]["mention"]["mention"]["id"]
    assert mid == row["id"]
    found = _mcp_call(hub, AGENT, "mention_search", {"mention": mid, "query": "gate code red binder"})
    assert not found["isError"] and "red binder" in found["structuredContent"]["body"]
    line = next(x for x in found["structuredContent"]["body"].splitlines() if "ref " in x)
    key, part = line.split("ref ")[1].split(",")[0], int(line.split("passage ")[1].split(" of")[0])
    read = _mcp_call(hub, AGENT, "mention_read", {"mention": mid, "ref": key, "part": part})
    assert not read["isError"] and "red binder" in read["structuredContent"]["body"]
    done = _mcp_call(hub, AGENT, "answer_mention", {"mention": mid, "body": "It is kept in the red binder."})
    assert not done["isError"] and hub.db.mentions.get(mid)["answered"]
    assert done["structuredContent"] == {"mention": mid, "answered": True}  # not the thread: it may hold what is hidden
    thread = hub.db.mentions.get(mid)
    assert any("red binder" in (r.get("body") or "")
               for r in mentions_of(hub).thread(ref, thread["anchor"])["replies"])  # it is written, only not handed back
    calls = [e["data"]["tool"] for e in hub.db.events.find({"action": "mcp.called", "actor": AGENT}, sort="seq")]
    assert calls[-3:] == ["mention_search", "mention_read", "answer_mention"]
    late = _mcp_call(hub, AGENT, "mention_search", {"mention": mid, "query": "gate"})  # answered: closed
    assert late["isError"] and "closed" in late["content"][0]["text"]


def test_another_agents_mention_is_refused_over_mcp_with_the_hubs_reason_and_a_spent_budget_is_an_error_with_spent(ask):
    hub, ref, row = ask
    from test_office_mentions import AGENT
    from nova import sources
    other = next(m["id"] for m in hub.db.members.find({"kind": "agent"}) if m["id"] != AGENT)
    for name, args in (("mention_search", {"query": "gate"}), ("answer_mention", {"body": "mine now"})):
        out = _mcp_call(hub, other, name, {"mention": row["id"], **args})
        assert out["isError"] and out["structuredContent"]["error"] == "denied"
        assert out["structuredContent"]["reason"] == "this mention is for someone else"
    assert not hub.db.mentions.get(row["id"])["answered"]
    hub.db.mentions.set(row["id"], {"tool_calls": sources.MENTION_CALLS})
    out = _mcp_call(hub, AGENT, "mention_search", {"mention": row["id"], "query": "gate"})
    assert out["isError"] and out["structuredContent"]["spent"] is True and out["structuredContent"]["refused"] is True
    bad = _mcp_call(hub, AGENT, "mention_search", {"mention": row["id"]})  # no query: the schema says so
    assert bad["isError"] and bad["structuredContent"]["error"] == "invalid"


def _asked_rana(hub, ref):
    c = hub._live.comment(M(hub, "jo"), ref, "@rana where is the gate code kept?")
    return hub.db.mentions.find_one({"anchor": c["id"], "member": "rana"})


def test_a_person_acted_for_by_a_model_is_given_none_of_the_mention_tools_and_is_refused_them(ask):
    hub, ref, row = ask
    mine = _asked_rana(hub, ref)  # a mention of the person herself: only the kind of member bars her model
    assert mine
    names = {"answer_mention", "mention_search", "mention_read"}
    with acting.acting_for(hub, M(hub, "rana"), "desk-model") as me:
        assert acting.is_model(me)
        assert not names & {t["name"] for t in mcp.tools(hub, "core", me)}
        for name, args in (("mention_search", {"query": "gate"}), ("answer_mention", {"body": "mine now"})):
            out = mcp.call_tool(hub, "core", me, name, {"mention": mine["id"], **args})
            assert out["isError"] and "not one of the tools" in out["content"][0]["text"]
    assert not hub.db.mentions.get(mine["id"])["answered"]


def test_a_mention_tool_run_for_a_non_agent_is_refused_even_if_listed(ask):
    hub, ref, row = ask
    mine = _asked_rana(hub, ref)
    with acting.acting_for(hub, M(hub, "rana"), "desk-model") as me:
        with pytest.raises(Denied):
            mcp._run(hub, "core", me, "answer_mention", None, {"mention": mine["id"], "body": "x"}, 1, "test")
    assert not hub.db.mentions.get(mine["id"])["answered"]


def test_the_error_flag_is_not_in_what_an_agent_is_handed(ask):
    hub, ref, row = ask
    from test_office_mentions import AGENT
    for query in ("gate", "nothing at all zzqx"):
        out = _mcp_call(hub, AGENT, "mention_search", {"mention": row["id"], "query": query})
        assert "_error" not in out["structuredContent"] and "_error" not in out["content"][0]["text"]
    hub.db.mentions.set(row["id"], {"tool_calls": mcp.sources.MENTION_CALLS})
    out = _mcp_call(hub, AGENT, "mention_search", {"mention": row["id"], "query": "gate"})
    assert out["isError"] and "_error" not in out["structuredContent"] and "_error" not in out["content"][0]["text"]


def test_answer_mention_hands_back_only_that_it_is_answered_not_the_thread(ask):
    hub, ref, row = ask
    from test_office_mentions import AGENT
    out = _mcp_call(hub, AGENT, "answer_mention", {"mention": row["id"], "body": "Red binder."})
    assert out["structuredContent"] == {"mention": row["id"], "answered": True}
    assert "thread" not in json.dumps(out)


# ------------------------------------------------------------------ moving to a place (#194)
def test_update_does_not_take_a_place_and_move_to_place_moves_with_no_new_version(hub):
    install_dms(hub)
    hub.set_roles(M(hub, "rana"), "jo", M(hub, "jo")["roles"] + ["document-author"])
    hub.approve_roles(M(hub, "amara"), "jo")
    jo = {t["name"]: t for t in mcp.tools(hub, "dms", M(hub, "jo"))}
    assert "owned_by" not in jo["update_document"]["inputSchema"]["properties"]            # not edited
    assert "parent" not in jo["update_document"]["inputSchema"]["properties"]
    assert "owned_by" in jo["create_document"]["inputSchema"]["properties"]                # but chosen when it is made
    assert set(jo["move_to_place"]["inputSchema"]["required"]) == {"ref", "to"}
    one = a_document_space(hub)
    two = hub.create_record({"id": "hub", "kind": "automation", "name": "Nova", "status": "active"}, "Space",
                            {**hub.space_defaults("Space"), "name": "Second"})
    made = call(hub, "dms", "jo", "create_document", {"title": "Hand hygiene", "owned_by": one})["structuredContent"]
    version = made["version"]
    asked = call(hub, "dms", "jo", "update_document", {"id": made["ref"].split("/")[1], "version": version, "owned_by": f"Space/{two['id']}"})
    assert asked["isError"]                                                                 # the schema refuses an argument it does not have
    move = {"ref": made["ref"], "to": f"Space/{two['id']}"}
    out = call(hub, "dms", "jo", "move_to_place", move)                                     # another space: asked first
    said, text = out["structuredContent"], out["content"][0]["text"]
    assert not out["isError"] and said["moved"] is False and said["question"] in text and "Nothing has moved yet" in text and said["confirm"] in text
    assert hub.db.events.count({"action": "record.moved"}) == 0
    out = call(hub, "dms", "jo", "move_to_place", {**move, "confirm": said["confirm"]})
    assert not out["isError"], out
    assert out["structuredContent"]["version"] == version                                   # no new version
    now = hub.records.read(*made["ref"].split("/"))
    assert (now["owned_by"].get("reference") if isinstance(now["owned_by"], dict) else now["owned_by"]) == f"Space/{two['id']}"
    assert hub.db.events.count({"action": "record.moved", "subject": made["ref"]}) == 1
    bad = call(hub, "dms", "jo", "move_to_place", {"ref": made["ref"], "to": made["ref"]})
    assert bad["isError"]                                                                   # not into itself, or a place that is none


def test_a_type_that_sits_under_its_own_kind_is_moved_not_updated_and_one_whose_parent_is_not_its_owner_is_updated(hub):
    from dmstree import ERRAND, in_force, link
    install_dms(hub)
    in_force(hub, ERRAND, {**ERRAND, "id": "Stage", "owner": "Space", "key": "STG", "label": "Stage", "plural": "Stages",
                           "field": [{**ERRAND["field"][0], "target": ["Stage"]}, ERRAND["field"][1]]})
    hub.set_roles(M(hub, "rana"), "jo", M(hub, "jo")["roles"] + ["document-author"])
    hub.approve_roles(M(hub, "amara"), "jo")
    jo = {t["name"]: t for t in mcp.tools(hub, "organization", M(hub, "jo"))}
    takes = lambda name: set(jo[name]["inputSchema"]["properties"]) & {"owned_by", "parent"}  # noqa: E731
    assert not takes("update_errand") and takes("create_errand") == {"owned_by", "parent"} and "move_to_place" in jo
    assert takes("update_stage") == {"owned_by", "parent"}                                   # no other way to move one
    where = a_document_space(hub)
    one, two = (hub.create_record(M(hub, "jo"), "Errand", {"title": t, "owned_by": link(where)}) for t in ("Paint", "Brushes"))
    out = call(hub, "organization", "jo", "move_to_place", {"ref": f"Errand/{two['id']}", "to": f"Errand/{one['id']}"})
    assert not out["isError"] and out["structuredContent"]["version"] == two["meta"]["versionId"], out
    now = hub.records.read("Errand", two["id"])
    assert now["owned_by"] == now["parent"] == f"Errand/{one['id']}"
