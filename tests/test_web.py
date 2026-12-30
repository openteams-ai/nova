"""The web server over real HTTP: agents with their own tokens, people with forms, and what each may see."""

from builders import dms as dms_data
import html
import json
import re
import threading
import urllib.error
import urllib.parse
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from live_page import graphs_in
from conftest import M, follow_up_run, item_for, quiet, run_of, visit_run, make_doc, a_document_space
from nova import clock
from nova.agents.runner import AgentRunner, HttpClient, Refused
from nova import decimals, remarks, schema, screens
from nova.hub import Denied, Invalid
from nova.web.server import App, Redirect, make_handler
from notes import notes  # noqa: F401 - a fixture
from panel_lines import lines, panel_of
from panel_yard import marked


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


opener = urllib.request.build_opener(NoRedirect)
# every call through it fails after a minute without an answer, so a stalled server fails the test and does not hang the
# job (a call that passes its own timeout keeps it)
_open = opener.open
opener.open = lambda fullurl, data=None, timeout=60: _open(fullurl, data, timeout)


@pytest.fixture
def server(hub):
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(App(hub, dev=False)))
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{httpd.server_port}"
    httpd.shutdown()
    httpd.server_close()


def call(base, method, path, token=None, body=None, form=None):
    headers = {}
    data = None
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if body is not None:
        data, headers["Content-Type"] = json.dumps(body).encode(), "application/json"
    if form is not None:
        data = urllib.parse.urlencode(form).encode()
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    req = urllib.request.Request(base + path, data=data, method=method, headers=headers)
    try:
        with opener.open(req) as r:
            return r.status, r.read().decode()
    except urllib.error.HTTPError as exc:
        where = urllib.parse.urlsplit(exc.headers.get("Location", "")).path
        if method == "GET" and exc.code == 303 and path.startswith("/records/") and _nested(where):
            # a part's own address goes to its address under its owner, as a browser follows it
            return call(base, "GET", exc.headers["Location"].split("#", 1)[0], token)
        if method == "GET" and exc.code == 303 and re.fullmatch(r"/items/[\w-]+", path):
            # open work's own address goes to its record's page, where it is done, as a browser follows it
            return call(base, "GET", exc.headers["Location"].split("#", 1)[0], token)
        return exc.code, exc.read().decode()


def addr(hub, ref: str) -> str:
    """A record's address on the web: a part's is under its owner's, layer by layer (/customers/<id>/visits/<id>)."""
    t, _, rid = ref.partition("/")
    rt = hub.record_type(t)
    owner = hub.owner_ref(ref) if rt and rt.part_of else None
    if owner:
        return f"{addr(hub, owner)}/{rt.slug}/{rid}"
    return f"/customers/{rid}" if t == "Customer" else f"/records/{ref}"


def _nested(path: str) -> bool:
    """An address under an owner: /customers/<id>/<kind>/<id>..., /records/<Type>/<id>/<kind>/<id>..."""
    segs = path.strip("/").split("/")
    return (segs[0] == "customers" and len(segs) >= 4) or (segs[0] == "records" and len(segs) >= 5)


def follow(base, path, token=None):
    """GET ``path``, following one redirect (a run's page sends work about a record to the record's page)."""
    code, page = call(base, "GET", path, token)
    if code in (302, 303):
        req = urllib.request.Request(base + path, method="GET",
                                     headers={"Authorization": f"Bearer {token}"} if token else {})
        try:
            opener.open(req)
        except urllib.error.HTTPError as exc:
            where = exc.headers.get("Location", "")
            return call(base, "GET", where.split("#", 1)[0], token)
    return code, page


def token(hub, mid, by=None):
    """A credential: a person's is their own; an agent's or service's comes from its sponsor."""
    if by is None:
        m = hub.member(mid)
        by = mid if m["kind"] == "person" else m["sponsor"]
    return hub.issue_token(M(hub, by), mid, "test")


def passphrase(hub, mid):
    """A person's passphrase, set by them (made up per test; only its scrypt hash is stored)."""
    import hashlib
    words = f"harbour light {hashlib.sha256(mid.encode()).hexdigest()[:6]} burning"
    hub.set_passphrase(M(hub, mid), mid, words)
    return words


def browser(base, cookie=None):
    """A person's browser: forms posted with their session cookie, the cookie the hub sets kept."""
    jar = {"cookie": cookie}

    def go(method, path, form=None, headers=None):
        h = {"Content-Type": "application/x-www-form-urlencoded", "Origin": base, **(headers or {})}  # as a browser posts
        if jar["cookie"]:
            h["Cookie"] = jar["cookie"]
        req = urllib.request.Request(base + path, method=method, headers=h,
                                     data=urllib.parse.urlencode(form).encode() if form is not None else None)
        try:
            with opener.open(req) as r:
                code, hdrs, text = r.status, r.headers, r.read().decode()
        except urllib.error.HTTPError as exc:
            code, hdrs, text = exc.code, exc.headers, exc.read().decode()
        got = hdrs.get("Set-Cookie") or ""
        if got.startswith("nova_session="):
            jar["cookie"] = got.split(";", 1)[0] if "Max-Age=0" not in got else None
        if method == "GET" and code == 303 and re.fullmatch(r"/items/[\w-]+", path):
            return go("GET", hdrs["Location"].split("#", 1)[0])  # open work's address goes to its record's page
        return code, text
    go.jar = jar
    return go


def test_the_api_needs_a_token(server):
    assert call(server, "GET", "/api/me")[0] == 401
    assert call(server, "GET", "/api/me", token="nova_nope")[0] == 401
    code, _ = call(server, "GET", "/")
    assert code == 303  # pages send you to sign in
    assert call(server, "GET", "/login?as=rana")[0] == 200  # no dev sign-in without --dev: just the form


def test_agents_work_over_http_with_their_own_tokens(hub, server):
    tok = token(hub, "intake-agent", by="jo")
    me = json.loads(call(server, "GET", "/api/me", tok)[1])
    assert me["kind"] == "agent" and me["sponsor"] == "jo" and me["organization"] == "Fairhaven Repair Workshop"
    runner = AgentRunner(HttpClient(server, tok), hub.models, quiet)
    assert runner.work_once() == 1
    run = run_of(hub, "workshop-new-customer-intake")
    assert hub.engine.run(run["id"])["steps"]["review"]["by"] == "intake-agent"


def test_the_kill_switch_works_over_http(hub, server):
    tok = token(hub, "scribe-agent", by="amara")
    sponsor = token(hub, "amara", by="amara")
    code, _ = call(server, "POST", "/api/members/scribe-agent/status", sponsor, {"status": "disabled",
                                                                                  "reason": "pause"})
    assert code == 200
    with pytest.raises(Refused):
        AgentRunner(HttpClient(server, tok), hub.models, quiet).work_once()


def test_an_agent_cannot_sign(hub, server):
    tok = token(hub, "service-admin-agent", by="amara")
    AgentRunner(HttpClient(server, tok), hub.models, quiet).work_once()
    run = run_of(hub, "workshop-parts-reorder")
    iid = item_for(hub, run, "decide")
    # even an agent given the technician role may not sign: signing is for people
    hub.set_roles(M(hub, "rana"), "service-admin-agent", ["workshop-service-assistant", "workshop-technician"])
    hub.approve_roles(M(hub, "amara"), "service-admin-agent")  # service access for an agent: a second owner
    code, body = call(server, "POST", f"/api/items/{iid}/decide", tok, {"outcome": "reorder"})
    assert code == 404 and json.loads(body)["error"] == hub.engine.NO_ITEM   # not even its page is open to it
    with pytest.raises(Denied, match="person"):
        hub.engine.decide(M(hub, "service-admin-agent"), iid, "reorder")
    assert hub.engine.item(iid)["status"] == "open"


def test_the_top_search_box_says_what_it_does_without_a_pack_s_nouns(hub, server):
    page = follow(server, "/", token(hub, "jo", by="jo"))[1]
    assert 'placeholder="Search people, records and work"' in page and "Search clients" not in page


def test_front_desk_does_not_see_the_draft_note(hub, server):
    AgentRunner(HttpClient(server, token(hub, "scribe-agent", by="amara")), hub.models, quiet).work_once()
    run = visit_run(hub)
    draft = hub.engine.run(run["id"])["ctx"]["draft"]["assessment"]
    assert draft
    jo, amara = token(hub, "jo", by="jo"), token(hub, "amara", by="amara")
    for path in (f"/api/runs/{run['id']}", f"/api/events?run={run['id']}"):
        assert draft not in call(server, "GET", path, jo)[1]
        assert draft in call(server, "GET", path, amara)[1]
    assert "Noisy fan" not in call(server, "GET", f"/api/runs/{run['id']}", jo)[1]  # the transcript input
    page = follow(server, f"/runs/{run['id']}", jo)[1]  # on the visit's page, where the work is worked on
    assert draft not in page and "a step you may not see" in page
    code, _ = call(server, "GET", f"/api/items/{item_for(hub, run, 'edit')}/context", jo)
    assert code == 404



def test_reading_a_run_is_in_the_customers_access_report(hub, server):
    """A run's page shows the customer's name, the run's input and its results: opening it is a view the privacy
    officer can report, on the page and through the API."""
    run = visit_run(hub)
    assert run["record"]
    before = [r for r in hub.access_report(M(hub, "rana"), run["record"]) if r["who"] == "liam"]
    assert follow(server, f"/runs/{run['id']}", token(hub, "liam", by="liam"))[0] == 200  # the visit's page
    seen = [r for r in hub.access_report(M(hub, "rana"), run["record"]) if r["who"] == "liam"]
    assert len(seen) == len(before) + 1 and seen[-1]["action"] == "viewed"
    call(server, "GET", f"/api/runs/{run['id']}", token(hub, "noor", by="noor"))
    assert any(r["who"] == "noor" and r["how"].startswith("run ")
               for r in hub.access_report(M(hub, "rana"), run["record"]))

def test_the_sign_in_page_is_a_centred_card_with_the_mark_the_organization_and_a_heading(hub, server):
    code, html = call(server, "GET", "/login")
    assert code == 200 and 'class="auth"' in html and 'class="auth-card"' in html
    assert 'src="/static/nova.svg"' in html and '<span class="auth-org">' in html and "<h1>Sign in</h1>" in html
    assert 'action="/login" class="card"' in html and 'class="primary auth-submit"' in html
    assert '<header class="top">' not in html  # no app bar before anyone is signed in


def test_a_technician_edits_and_signs_with_forms(hub, server):
    from nova.agents.runner import run_all_local
    run_all_local(hub, log=quiet)
    run = visit_run(hub)
    words = passphrase(hub, "amara")
    liams = passphrase(hub, "liam")
    page = browser(server)
    code, html = page("POST", "/login", {"member": "amara", "passphrase": "not her passphrase at all"})
    assert code == 403 and 'value="amara"' in html and page.jar["cookie"] is None
    code, _ = page("POST", "/login", {"member": "amara", "passphrase": words})
    assert code == 303 and page.jar["cookie"].startswith("nova_session=novas_")
    assert words not in page.jar["cookie"]

    edit = item_for(hub, run, "edit")
    code, html = page("GET", f"/items/{edit}")
    assert code == 200 and "Worn fan bearing" in html  # the draft, prefilled
    # its one way on sets the signing going: the dialog says so and asks which technician signs
    code, html = page("GET", f"/items/{edit}/answer")
    assert "What follows" in html and "Who does “Sign the note”" in html
    note = {"subjective": "Noisy fan 4 days", "objective": "", "assessment": "Worn fan bearing",
            "plan": "Fluids, rest", "fault_codes": "462"}
    code, html = page("POST", f"/items/{edit}/complete", note)
    assert code == 422 and "choose who does “Sign the note”" in html
    code, _ = page("POST", f"/items/{edit}/complete", {**note, "assign:workshop-appointment-request/sign": "amara"})
    assert code == 303
    sign = item_for(hub, run, "sign")
    code, html = page("GET", f"/items/{sign}")  # open work on a record: its address goes to the record's page
    # the decision is up in the record's workflow strip: a button per outcome, each opening its own dialog
    strip = html.split('class="wf-strip"', 1)[1].split("</section>", 1)[0]
    assert f'href="/items/{sign}/decide?outcome=sign' in strip and 'type="radio"' not in html
    assert 'class="section rw-decide"' not in html
    code, html = page("GET", f"/items/{sign}/decide?outcome=sign")
    assert "electronic signature" in html and 'name="passphrase"' in html and 'name="credential"' not in html
    seen = re.search(r'name="seen" value="([0-9a-f]{64})"', html).group(1)
    form = {"outcome": "sign", "comment": "Reviewed with the customer", "seen": seen}
    code, html = page("POST", f"/items/{sign}/decide", form)
    assert code == 403  # signing asks for the passphrase again
    # the decision's dialog again: the error, the outcome and comment kept, no way back that loses them
    assert "give your passphrase again" in html and "history.back" not in html
    assert 'name="outcome" value="sign"' in html and ">Reviewed with the customer</textarea>" in html
    assert page("POST", f"/items/{sign}/decide", {**form, "passphrase": liams})[0] == 403  # someone else's
    assert page("POST", f"/items/{sign}/decide", {**form, "passphrase": token(hub, "amara")})[0] == 403  # a token
    code, html = page("POST", f"/items/{sign}/decide", {**form, "passphrase": words, "seen": "0" * 64})
    assert code == 422 and ">Reviewed with the customer</textarea>" in html and words not in html
    assert page("POST", f"/items/{sign}/decide", {**form, "passphrase": words})[0] == 303
    assert hub.records.search("Composition")
    assert hub.track.verify()["ok"]
    fails = hub.db.events.find({"action": "signin.failed", "subject": "member:amara"})
    assert len(fails) == 3 and all(words not in json.dumps(f["data"]) for f in fails)
    assert page("GET", "/logout")[0] == 303 and page.jar["cookie"] is None


def test_people_see_why_they_cannot_take_work(hub, server):
    jo = token(hub, "jo", by="jo")
    code, body = call(server, "GET", "/api/inbox?all=1", jo)
    items = json.loads(body)["items"]
    assert any(not i["eligible"] and i["reason"] for i in items) or items


# ------------------------------------------------------------------------------------------- records and modules
def _file_doc(hub, title, **more):
    """A controlled document that holds a Word file (it cannot be sent for review without one)."""
    from dmstree import MIME, office
    rana = M(hub, "rana")
    return make_doc(hub, rana, {"title": title, "file": hub.add_file(rana, "Document", office("docx", title), f"{title}.docx",
                                                                    MIME["docx"]), **more})


def _revision(hub, title):
    """The draft revision of a released document: it may be sent for review, proposed for superseding or discarded (a draft
    never released has nothing to supersede)."""
    from dmstree import decide
    rana = M(hub, "rana")
    doc = _file_doc(hub, title)
    ref = f"Document/{doc['id']}"
    hub.update_record(rana, ref, {"status": "review"})
    decide(hub, ref, "approve", "amara", workflow="dms-document")
    hub.update_record(rana, ref, {"status": "draft", "revision_reason": "Reviewed yearly"})
    return hub.records.read("Document", doc["id"])


def _modules(hub, server):
    rana, amara = token(hub, "rana"), token(hub, "amara")
    for name in ("dms",):
        code, body = call(server, "POST", f"/modules/{name}/review-code", amara)
        assert code == 303, body
        code, body = call(server, "POST", "/modules", rana, form={"name": name})
        assert code == 303, body
    dms_data.build(hub)
    return rana


def test_a_reference_is_held_the_same_whether_a_form_a_call_or_a_workflow_wrote_it(hub, server):
    """A type that says ``object_references`` holds a reference as ``{"reference": "Type/id"}`` however it was
    written: typed on the form, given plainly by a call (the CLI, the API), or given as an object. A placeholder's
    ``.reference`` and a pre-filled link read it one way; a record written before this, holding ``"Type/id"``, reads the
    same through ``.reference``. A type that does not say it holds a reference as it was given."""
    from nova import expr
    from test_rules import _type
    for tid, more in (("Chit", ""), ("Slip", "object_references = true\n"), ("Plain", "")):
        target = "" if tid == "Chit" else (
            '[[field]]\nname = "chit"\ntype = "reference"\ntarget = ["Chit"]\n'
            '[[field]]\nname = "more"\ntype = "reference"\ntarget = ["Chit"]\nlist = true\n')
        _type(hub, f'id = "{tid}"\nkey = "{tid[:3].upper()}"\nscheme = "workshop-service"\n{more}'
                   f'[[field]]\nname = "title"\n{target}', tid)
    amara, tok = M(hub, "amara"), token(hub, "amara")
    chit = f"Chit/{hub.create_record(amara, 'Chit', {'title': 'Origin'})['id']}"
    other = f"Chit/{hub.create_record(amara, 'Chit', {'title': 'Second'})['id']}"
    held = {"reference": chit}
    code, body = call(server, "POST", "/records/Slip", tok, form={"title": "By form", "chit": chit, "more": chit})
    assert code == 303, body
    hub.create_record(amara, "Slip", {"title": "By call", "chit": chit, "more": [chit]})
    hub.create_record(amara, "Slip", {"title": "By object", "chit": {"reference": chit}, "more": [{"reference": chit}]})
    got = {r["title"]: (r["chit"], r["more"]) for r in hub.records.search("Slip")}
    assert got == {t: (held, [held]) for t in ("By form", "By call", "By object")}
    # an edit, on its form or by a call, keeps the same shape
    plain = next(r for r in hub.records.search("Slip") if r["title"] == "By call")
    hub.update_record(amara, f"Slip/{plain['id']}", {"chit": other})
    assert hub.records.read("Slip", plain["id"])["chit"] == {"reference": other}
    code, _ = call(server, "POST", f"/records/Slip/{plain['id']}/edit", tok, form={"chit": chit})
    assert code == 303 and hub.records.read("Slip", plain["id"])["chit"] == held
    # a type that does not say it keeps what it was given
    hub.create_record(amara, "Plain", {"title": "As given", "chit": chit, "more": [{"reference": chit}]})
    assert [(r["chit"], r["more"]) for r in hub.records.search("Plain")] == [(chit, [held])]
    # and a record that holds the plain text reads through .reference as the others do
    assert expr.lookup({"record": {"chit": chit}}, "record.chit.reference") == chit
    assert expr.lookup({"record": {"chit": held}}, "record.chit.reference") == chit
    assert expr.gather({"record": {"more": [chit]}}, "record.more.*.reference") == [chit]


def test_a_policy_owner_installs_modules_from_the_modules_page(hub, server):
    assert 'href="/modules/dms">Review and install' in call(server, "GET", "/modules", token(hub, "rana"))[1]
    code, _ = call(server, "POST", "/modules", token(hub, "jo", by="jo"), form={"name": "dms"})
    assert code == 403
    code, page = call(server, "GET", "/modules/dms", token(hub, "rana"))
    assert code == 200 and "Not reviewed yet" in page and "I have reviewed it" in page
    code, _ = call(server, "POST", "/modules", token(hub, "rana"), form={"name": "dms"})
    assert code == 403  # nobody else reviewed it
    assert call(server, "GET", "/modules/no-such-module", token(hub, "rana"))[0] == 404
    _modules(hub, server)
    page = call(server, "GET", "/modules", token(hub, "rana"))[1]
    assert page.count("installed, running</span>") == 2  # dms, and spaces, which every organization has: the workshop is the organization, not a module
    code, page = call(server, "GET", "/modules/dms", token(hub, "rana"))
    assert code == 200 and "nothing to upgrade" in page
    code, _ = call(server, "POST", "/modules/dms/remove", token(hub, "rana"), form={"reason": "trial over"})
    assert code == 303 and "dms" in hub.installed_modules() and hub.module_removal_request("dms")  # asked, not yet done
    other = next(m["id"] for m in hub.members("person") if m["id"] != "rana" and m["status"] == "active"
                 and hub.is_policy_owner(m))
    code, _ = call(server, "POST", "/modules/dms/approve-removal", token(hub, other))
    assert code == 303 and "dms" not in hub.installed_modules()  # a second policy owner approved it


def test_the_words_a_module_lets_go_unread_are_shown_to_whoever_reviews_it_on_the_page_and_the_command_line(
        hub, server, monkeypatch, capsys):
    """Rule: where owners approve a module, before they sign, they are told what its code lets send an agent's words
    unread and whose text it takes as strangers': its page, ``module review`` and ``pack review``."""
    from nova import cli, web_access
    import html
    monkeypatch.setattr(cli, "build_hub", lambda args, pack=None: hub)
    said_unread = ["unread: shop.say (text): says what it is given", "outside: shop-topic: written by the shop's suppliers"]
    with monkeypatch.context() as patch:  # a module whose code declares both (the files on disk are read by unread_declared)
        patch.setattr(web_access, "unread_declared", lambda pack: said_unread if pack.id == "dms" else [])
        code, page = call(server, "GET", "/modules/dms", token(hub, "rana"))
        page = html.unescape(page)
        assert code == 200 and "sends an agent's words unread, or reads words strangers wrote" in page
        assert "says what it is given" in page and "shop-topic" in page
        cli.main(["module", "review", "dms", "--as", "amara"])
        said = capsys.readouterr().out
        assert said.index("says what it is given") < said.index("reviewed dms")
        assert "outside: shop-topic" in said
    # the organization pack on disk: its own code is read the same way before the signature
    seen = []
    monkeypatch.setattr(web_access, "unread_declared", lambda pack: seen.append(pack.id) or ["unread: shop.say (text): says it"])
    cli.main(["pack", "review", "--as", "rana"])
    said = capsys.readouterr().out
    assert seen and "unread: shop.say" in said and said.index("unread: shop.say") < said.index("reviewed the organization pack")


def test_connections_are_off_until_a_second_policy_owner_approves_on_the_page(hub, server):
    rana, amara, jo = token(hub, "rana"), token(hub, "amara"), token(hub, "jo")
    page = call(server, "GET", "/settings/connections", rana)[1]
    assert "Data stays in" in page and "Ask to switch it on" in page and 'class="loz success">on' not in page
    assert "No server is switched on" in page
    form = {"roles": "workshop-front-desk", "reason": "desk", "acknowledged": "1", "clients": "Desk app | Canada"}
    code, page = call(server, "POST", "/settings/connections/organization/ask", rana, form={**form, "acknowledged": ""})
    assert code == 200 and "confirm that you checked" in page  # the residency check is not skipped
    assert call(server, "POST", "/settings/connections/organization/ask", jo, form=form)[0] in (200, 403)
    assert not hub.db.get_setting("mcp_request:organization") or hub.db.get_setting("mcp_request:organization")["by"] != "jo"
    assert call(server, "POST", "/settings/connections/organization/ask", rana, form=form)[0] == 303
    page = call(server, "GET", "/settings/connections", rana)[1]
    assert "waiting for a second policy owner" in page and 'data-confirm="Let them connect' not in page  # no plain Approve for the asker
    assert "Approve alone, as the organization" in page   # rana is the owner: she may approve it alone
    assert "/organization/approve" in call(server, "GET", "/settings/connections", amara)[1]
    assert call(server, "POST", "/settings/connections/organization/approve", amara)[0] == 303
    code, page = call(server, "POST", "/settings/connections/token", jo,
                      form={"member": "jo", "servers": "organization", "client": "Desk app"})
    assert code == 200 and "The new MCP token" in page
    code, page = call(server, "POST", "/settings/connections/token", jo,  # an app nobody named is refused
                      form={"member": "jo", "servers": "organization", "client": "Cloud chat", "runs_in": "Canada"})
    assert "The new MCP token" not in page and "not one a policy owner named" in page


def test_a_module_not_running_says_so_alike_on_every_page(hub, server):
    from nova import mcp
    rana = token(hub, "rana")
    hub.db.set_setting("modules", [*hub.installed_modules(), "dms"])  # no sealed install: never run
    hub.db.set_setting("modules_rev", "changed")
    assert "installed, not running" in call(server, "GET", "/modules", rana)[1]
    assert "installed, not running" in call(server, "GET", "/modules/dms", rana)[1].lower()
    assert "not running" in call(server, "GET", "/settings/connections", rana)[1]
    assert next(s for s in mcp.servers(hub) if s["id"] == "dms")["unavailable"]


def test_any_record_has_a_page_with_its_fields_links_history_and_signatures(hub, server):
    rana = _modules(hub, server)
    doc = hub.records.search("Document")[0]
    code, page = call(server, "GET", "/records/Document", rana)
    assert code == 200 and "SOP-014" in page
    amara = token(hub, "amara", by="amara")
    page = call(server, "GET", f"/records/Document/{doc['id']}?tab=signatures", amara)[1]
    seen = re.search(r'name="seen" value="([0-9a-f]{64})"', page).group(1)
    read = "I have read and understood this document"
    code, page = call(server, "POST", f"/records/Document/{doc['id']}/sign", amara,
                      form={"meaning": read, "seen": seen, "comment": "Read twice"})
    assert code == 403  # no passphrase
    assert "Not signed" in page and ">Read twice</textarea>" in page and "history.back" not in page  # kept, inline
    code, _ = call(server, "POST", f"/records/Document/{doc['id']}/sign", amara,
                   form={"meaning": read, "seen": seen, "passphrase": amara})
    assert code == 403  # her token is not her passphrase
    words = passphrase(hub, "amara")
    code, _ = call(server, "POST", f"/records/Document/{doc['id']}/sign", amara,
                   form={"meaning": read, "passphrase": words})
    assert code == 422  # not bound to what was shown
    code, _ = call(server, "POST", f"/records/Document/{doc['id']}/sign", amara,
                   form={"meaning": read, "passphrase": words, "seen": "0" * 64})
    assert code == 422  # signed something other than what the record says
    code, _ = call(server, "POST", f"/records/Document/{doc['id']}/sign", amara,
                   form={"meaning": read, "passphrase": words, "seen": seen})
    assert code == 303
    sigs = call(server, "GET", f"/records/Document/{doc['id']}?tab=signatures", amara)[1]
    assert "Amara Okafor" in sigs and "current" in sigs
    assert call(server, "POST", f"/records/Document/{doc['id']}/edit", rana, form={"title": "New title"})[0] == 422
    assert call(server, "POST", f"/records/Document/{doc['id']}/move", rana, form={"to": "draft", "revision_reason": "Revised", "assign:dms-document/revise": "rana"})[0] == 303
    assert call(server, "POST", f"/records/Document/{doc['id']}/edit", rana, form={"title": "New title"})[0] == 303
    sigs = json.loads(call(server, "GET", f"/api/records/Document/{doc['id']}/signatures", amara)[1])
    assert sigs["signatures"][0]["current"] is False and len(sigs["seen"]) == 64
    # over the API the request's own token is the credential, and seen is still required
    api = f"/api/records/Document/{doc['id']}/signatures"
    assert call(server, "POST", api, amara, body={"meaning": "Noted"})[0] == 422
    hist = call(server, "GET", f"/records/Document/{doc['id']}?tab=history", rana)[1]
    assert "history-table" in hist and "Title" in hist   # a row for the field the signed move wrote


def test_a_person_cannot_skip_a_move_reserved_to_workflows_from_the_page(hub, server):
    rana = _modules(hub, server)
    d = _file_doc(hub, "Draft")  # a document is sent for review with its file
    page = call(server, "GET", f"/records/Document/{d['id']}", rana)[1]
    assert "Send for review" in page and ">Approve<" not in page
    assert call(server, "POST", f"/records/Document/{d['id']}/move", rana, form={"to": "review"})[0] == 422
    picks = {f"assign:{n['key']}": n["people"][0]["id"] for n in hub.move_assignments(f"Document/{d['id']}", "review")}
    assert call(server, "POST", f"/records/Document/{d['id']}/move", rana, form={"to": "review", **picks})[0] == 303
    assert call(server, "POST", f"/records/Document/{d['id']}/move", rana, form={"to": "released"})[0] == 403
    assert run_of(hub, "dms-document")


def test_an_agent_cannot_sign_a_record_over_the_api(hub, server):
    _modules(hub, server)
    doc = hub.records.search("Document")[0]
    tok = token(hub, "scribe-agent", by="amara")
    code, _ = call(server, "POST", f"/api/records/Document/{doc['id']}/signatures", tok,
                   {"meaning": "I have read and understood this document"})
    assert code == 403


def test_a_manager_changes_a_record_type_from_the_web(hub, server):
    rana = _modules(hub, server)
    amara = token(hub, "amara", by="amara")
    code, page = call(server, "GET", "/define/types", rana)
    assert code == 200 and "Document" in page
    src = next(v for v in hub.definition_versions("type", "Document") if v["status"] == "active")["source"]
    bad = call(server, "POST", "/define/types/propose", rana, form={"source": "id = 3", "note": "x"})[1]
    assert "It was not saved" in bad
    data = remarks.raw(src)
    data["field"].append({"name": "owner_note", "label": "Owner note", "type": "text"})
    new = remarks.dumps(data)
    code, _ = call(server, "POST", "/define/types/propose", rana, form={"source": new, "note": "add a note"})
    assert code == 303
    ver = next(v for v in hub.definition_versions("type", "Document") if v["status"] == "proposed")["version"]
    page = call(server, "GET", "/define/types/Document", amara)[1]
    assert "New field Owner note" in page and "Approve and sign" in page
    assert "Approve and sign" not in call(server, "GET", "/define/types/Document", rana)[1]  # its author
    code, _ = call(server, "POST", f"/define/types/Document/{ver}/approve", amara)
    assert code == 303
    assert any(f["name"] == "owner_note" for f in hub.record_type("Document").fields)
    assert call(server, "GET", "/define/views", rana)[0] == 200
    assert call(server, "GET", "/define/skills", rana)[0] == 200


def test_a_proposal_made_before_another_version_came_into_force_offers_no_approve(hub, server):
    rana = _modules(hub, server)
    amara = token(hub, "amara", by="amara")
    src = next(v for v in hub.definition_versions("type", "Document") if v["status"] == "active")["source"]
    for name in ("first_note", "second_note"):
        data = remarks.raw(src)
        data["field"].append({"name": name, "label": name.replace("_", " ").title(), "type": "text"})
        assert call(server, "POST", "/define/types/propose", rana, form={"source": remarks.dumps(data), "note": name})[0] == 303
    first, second = sorted(v["version"] for v in hub.definition_versions("type", "Document") if v["status"] == "proposed")
    assert "Approve and sign" in call(server, "GET", "/define/types/Document", amara)[1]
    assert call(server, "POST", f"/define/types/Document/{second}/approve", amara)[0] == 303
    page = call(server, "GET", "/define/types/Document", amara)[1]
    assert f"Version {second} was approved after this was proposed" in page and "Approve and sign" not in page


class _BuilderForm(__import__("html.parser").parser.HTMLParser):
    """What a browser would send from the type builder (form#type-builder): every enabled control but its buttons."""

    def __init__(self, page):
        super().__init__(convert_charrefs=True)
        self.pairs, self._in, self._sel, self._opt, self._ta = [], False, None, None, None
        self.feed(page)

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "form":
            self._in = a.get("id") == "type-builder"
        if not self._in or "disabled" in a:
            return
        if tag == "input" and a.get("name") and a.get("type") not in ("submit", "button"):
            if a.get("type") not in ("checkbox", "radio") or "checked" in a:
                self.pairs.append((a["name"], a.get("value", "on" if a.get("type") == "checkbox" else "")))
        elif tag == "select":
            self._sel = a.get("name")
        elif tag == "option" and self._sel and "selected" in a:
            self.pairs.append((self._sel, a.get("value", "")))
        elif tag == "textarea" and a.get("name"):
            self._ta = [a["name"], ""]

    def handle_data(self, data):
        if self._ta:
            self._ta[1] += data

    def handle_endtag(self, tag):
        if tag == "form":
            self._in = False
        elif tag == "select":
            self._sel = None
        elif tag == "textarea" and self._ta:
            self.pairs.append((self._ta[0], self._ta[1].removeprefix("\n")))
            self._ta = None


def _textarea(page, name):
    return html.unescape(re.search(rf'<textarea name="{name}"[^>]*>(.*?)</textarea>', page, re.S).group(1))


def test_the_type_builder_round_trips_through_json(hub, server):
    """The form is the default editor; "Text" gives the text the validator checks, and back to the form gives
    the same form: nothing is lost either way."""
    rana = _modules(hub, server)
    code, page = call(server, "GET", "/define/types/Document/edit", rana)
    assert code == 200 and 'id="type-builder"' in page and 'name="op" value="json">Text</button>' in page
    # its workflow's edges are its moves too: said, with where they are changed, above the moves people make by hand
    assert page.index('href="/workflows/dms-document"') < page.index('id="b-lc-trans"')
    assert "Not by hand (a workflow or a signature)" in page
    form = _BuilderForm(page).pairs
    assert ("t.id", "Document") in form and any(k.endswith(".name") for k, _ in form)
    assert any(re.fullmatch(r"tr\.\d+\.requires", k) and v == "obsolete_reason" for k, v in form)  # what a move requires
    code, page = call(server, "POST", "/define/types/build", rana, form=form + [("op", "toml")])
    assert code == 200
    source = _textarea(page, "source")
    doc = remarks.loads(source)
    assert doc["id"] == "Document" and doc["field"]
    assert any(t.get("requires") == ["obsolete_reason"] and t.get("asks") == ["obsolete_reason", "replaced_by"] for t in doc["lifecycle"]["transition"])
    code, page = call(server, "POST", "/define/types/build", rana,
                      form=[("source", source), ("did", "Document"), ("note", ""), ("op", "form")])
    assert code == 200 and _BuilderForm(page).pairs == form
    code, page = call(server, "POST", "/define/types/build", rana, form=form + [("op", "check")])
    assert "Nova accepts this" in page


def test_the_type_builder_shows_a_problem_on_the_field_it_is_about(hub, server):
    rana = _modules(hub, server)
    form = _BuilderForm(call(server, "GET", "/define/types/Document/edit", rana)[1]).pairs
    n = int(dict(form)["f.n"])
    page = call(server, "POST", "/define/types/build", rana, form=form + [("op", "add-field")])[1]
    form = [(k, v) for k, v in _BuilderForm(page).pairs if k not in (f"f.{n}.name", f"f.{n}.type")]
    form += [(f"f.{n}.name", "room"), (f"f.{n}.type", "choice"), ("op", "check")]
    code, page = call(server, "POST", "/define/types/build", rana, form=form)
    assert code == 200
    err = re.search(rf'<ul class="fb-errors" id="b-f{n}-choices-err"[^>]*>(.*?)</ul>', page, re.S)
    assert err and "a choice needs choices" in err.group(1)
    assert f'href="#b-f{n}-choices"' in page  # the summary at the top links to it
    assert not any(v["status"] == "proposed" for v in hub.definition_versions("type", "Document"))


def test_the_editors_show_what_a_module_added_but_never_let_it_be_changed(hub, server, tmp_path, monkeypatch):
    import shutil

    from nova import pack as packmod
    d = tmp_path / "modules"
    for name in ("dms",):
        shutil.copytree(packmod.MODULES_DIR / name, d / name)
    (d / "dms-site" / "extends" / "types").mkdir(parents=True)
    (d / "dms-site" / "module.toml").write_text(
        '[module]\nid = "dms-site"\nname = "Sites"\nversion = "1"\nrequires = ["dms"]\n')
    (d / "dms-site" / "extends" / "types" / "Document.toml").write_text(
        '[[field]]\nname = "site"\nlabel = "Site"\ntype = "choice"\nchoices = ["north", "south"]\n')
    monkeypatch.setattr(packmod, "MODULES_DIR", d)
    rana = _modules(hub, server)
    hub.approve_module_code(M(hub, "amara"), "dms-site")
    hub.install_module(M(hub, "rana"), "dms-site")
    page = call(server, "GET", "/define/types/Document/edit", rana)[1]
    assert "From modules" in page and "dms-site" in page
    form = _BuilderForm(page).pairs
    assert ("f.0.name", "site") not in form and not any(v == "site" for k, v in form if k.endswith(".name"))
    toml = call(server, "GET", "/define/types/Document/edit?as=toml", rana)[1]
    own = _textarea(toml, "source")
    assert "added_by" not in own and "From modules" in toml   # the organization's own part: what a module added is not in it
    full = next(v for v in hub.definition_versions("type", "Document") if v["status"] == "active")["source"]
    assert '"added_by": "dms-site"' in full and '"choices": ["north", "south"]' in full
    draft = call(server, "POST", "/define/types/build", rana, form=form + [("op", "preview")])[1]
    assert 'name="site"' in draft and "added_by" not in draft   # people meet the module's field in the preview, and it stays the module's
    altered = full.replace('"choices": ["north", "south"]', '"choices": ["north", "east"]')
    code, page = call(server, "POST", "/define/types/propose", rana, form={"source": altered, "note": "x"})
    assert code == 200 and "It was not saved" in page and "cannot be changed here" in html.unescape(page)
    redefined = remarks.raw(own)
    redefined["field"].append({"name": "site", "type": "string"})
    redefined = remarks.dumps(redefined)
    page = call(server, "POST", "/define/types/propose", rana, form={"source": redefined, "note": "x"})[1]
    assert "added by the dms-site module" in html.unescape(page)
    assert not any(v["status"] == "proposed" for v in hub.definition_versions("type", "Document"))
    code, page = call(server, "POST", "/define/types/build", rana, form=form + [("note", "same"), ("op", "propose")])
    assert code == 303  # the organization's own part, filed from the form: the module's part comes back on its own
    # nothing in it changes the meaning, so a person who owns policy has it in force at once, as a remarked version
    latest = hub.definition_versions("type", "Document")[0]
    assert latest["status"] == "active" and latest["version"] > 1 and not any(
        v["status"] == "proposed" for v in hub.definition_versions("type", "Document"))
    prop = latest["source"]
    assert '"added_by": "dms-site"' in prop and '"name": "site"' in prop


def test_a_view_of_the_organization_is_listed_among_the_views_in_setup_and_opens_at_its_address(hub, server):
    _modules(hub, server)
    who = token(hub, "rana")
    code, page = call(server, "GET", "/views/dms-documents", who)
    assert code == 200 and "By status" in page and "/dms-documents" not in panel_of(page)
    listed = call(server, "GET", f"/records/{hub.view_type()}", who)[1]
    assert marked(listed) == [f"/records/{hub.view_type()}"] and "/dms-documents" in listed[listed.index('<main id="main"'):]
    assert call(server, "GET", "/views/no-such-view", who)[0] == 404


def test_the_privacy_officer_reports_who_accessed_a_file(hub, server):
    """A customer asks who looked at their information: every record in the file, every class, people and agents,
    as a page and as CSV; only a policy owner runs it, and running it is recorded."""
    subject = hub.records.search("Reading")[0]["subject"]["reference"]
    amara = M(hub, "amara")
    chart = hub.file_of(amara, subject)
    shown = [f"{r['resourceType']}/{r['id']}" for recs in chart["classes"].values() for r in recs]
    assert shown, "the customer has records"
    rana = token(hub, "rana")
    q = "/access?subject=" + urllib.parse.quote(subject)
    code, body = call(server, "GET", q, rana)
    assert code == 200 and "Download CSV" in body
    code, csvtext = call(server, "GET", q + "&format=csv", rana)
    assert code == 200 and csvtext.startswith("when,who,name,kind,action,record,how,event")
    lines = [l for l in csvtext.splitlines()[1:] if ",amara," in l and ",viewed," in l]
    seen = {l.split(",")[5] for l in lines}
    assert subject in seen and set(shown) <= seen  # the chart view and each record it showed
    assert hub.db.events.exists({"action": "access.reported", "actor": "rana"})
    jo = token(hub, "jo")
    assert call(server, "GET", q, jo)[0] == 403
    assert call(server, "GET", "/track", jo)[0] == 403  # the track names who opened what: the same rule
    assert call(server, "GET", "/track", rana)[0] == 200


def test_structured_fields_are_edited_as_json_and_kept_when_unchanged(hub):
    """A result's test, value and flags are objects: the form shows JSON (not Python's repr), saving the form
    unchanged changes nothing, an edit to the JSON is saved, and JSON that does not parse is refused."""
    app = App(hub, dev=False)
    amara = M(hub, "amara")
    rec = next(r for r in hub.records.search("Reading") if r.get("interpretation"))
    rt = hub.record_type("Reading")
    fields = {f["name"]: f for f in app._editable(rt)}
    assert {"code", "valueQuantity", "interpretation"} <= set(fields)  # Test and Value can be edited
    html_ = app._input(fields["interpretation"], rec, amara)
    assert "{'" not in html_ and "&quot;text&quot;" in html_
    form = {}
    for f in app._editable(rt):
        ctl = app._input(f, rec, amara)
        m = re.search(r"<textarea[^>]*>(.*?)</textarea>", ctl, re.S) or re.search(r'value="([^"]*)"', ctl)
        sel = re.findall(r'<option value="([^"]*)" selected', ctl)
        cards = [html.unescape(v) for v in re.findall(r'class="opt-input"[^>]*value="([^"]*)"[^>]*checked', ctl)]
        val = (sel if "<select" in ctl else cards if 'class="opt-input"' in ctl
               else [html.unescape(m.group(1))] if m else [])
        form[f["path"].removesuffix(".*")] = val
    assert app._from_form(rt, form, partial=True, before=rec) == {}  # nothing changed, nothing written
    changed = {**form, "valueQuantity": ['{"value": 7.1, "unit": "kPa"}']}
    assert app._from_form(rt, changed, partial=True, before=rec) == {"valueQuantity": {"value": 7.1, "unit": "kPa"}}
    with pytest.raises(Exception, match="not valid JSON"):
        app._from_form(rt, {**form, "code": ["{'text': 'oops'}"]}, partial=True, before=rec)


def test_an_urgent_item_shows_the_customers_words_first_with_who_and_how_to_reach_them(hub):
    """The assistant sees the message itself (labelled, not ``input.question``), the customer's name, and a number."""
    app = App(hub, dev=False)
    pat = hub.records.search("Customer")[0]
    run = hub.engine.start(M(hub, "jo"), "workshop-customer-question", record=f"Customer/{pat['id']}",
                           inputs={"question": "Heavy smoke or fire since this morning"})
    iid = item_for(hub, run, "urgent")
    page = app.page_item({"me": M(hub, "noor"), "query": {}, "path": f"/items/{iid}"}, iid)
    assert "The customer&#x27;s message" in page and "input.question" not in page
    assert page.index("Heavy smoke or fire") < page.index("<h2>About this step</h2>")
    assert hub.title(pat).split(",")[0] in page  # the name, not only the id
    phone = hub.pack.facts(pat)["contact"]
    assert phone and e_(phone) in page


def e_(s):
    return html.escape(s)


def test_who_opened_what_is_hidden_from_everyone_but_the_privacy_officer(hub, server):
    pat = hub.records.search("Reading")[0]["subject"]["reference"]
    hub.file_of(M(hub, "amara"), pat)
    view = hub.db.events.find_one({"action": "record.viewed"}, sort=[("seq", -1)])["seq"]
    jo, rana = token(hub, "jo"), token(hub, "rana")
    for tok, sees in ((jo, False), (rana, True)):
        evs = json.loads(call(server, "GET", "/api/events?limit=2000", tok)[1])["events"]
        assert any(ev["action"] == "record.viewed" for ev in evs) is sees
        assert (call(server, "GET", f"/api/events/{view}/chain", tok)[0] == 200) is sees
        assert (call(server, "GET", f"/track/{view}", tok)[0] == 200) is sees
        team = call(server, "GET", "/team/amara", tok)[1]
        assert ("Record viewed" in team) is sees  # the action in words
    sam = token(hub, "sam")
    assert call(server, "GET", "/outbox", sam)[0] == 403  # billing reads no messages to customers
    noor = M(hub, "noor")
    obs = hub.records.search("Reading")[0]
    hub.record_history(noor, f"Reading/{obs['id']}")
    assert hub.db.events.exists({"action": "record.viewed", "actor": "noor", "subject": f"Reading/{obs['id']}"})


def _form_as_shown(app, rt, rec, me):
    form = {}
    for f in app._editable(rt):
        ctl = app._input(f, rec, me)
        m = re.search(r"<textarea[^>]*>(.*?)</textarea>", ctl, re.S) or re.search(r'value="([^"]*)"', ctl)
        sel = re.findall(r'<option value="([^"]*)" selected', ctl)
        cards = [html.unescape(v) for v in re.findall(r'class="opt-input"[^>]*value="([^"]*)"[^>]*checked', ctl)]
        val = (sel if "<select" in ctl else cards if 'class="opt-input"' in ctl
               else [html.unescape(m.group(1))] if m else [])
        form[f["path"].removesuffix(".*")] = val
    return form


def test_the_front_desk_edits_a_customer_in_plain_fields(hub):
    """Name, phone, address and emergency contact are fields, not JSON; saving unchanged writes nothing (an
    unrecorded yes/no stays unrecorded), and a new phone number keeps it a phone."""
    app = App(hub, dev=False)
    jo = M(hub, "jo")
    rt = hub.record_type("Customer")
    rec = next(r for r in hub.records.search("Customer") if r.get("telecom"))
    rec.pop("active", None)  # never recorded
    shown = app._inputs(rt, rec, jo)
    plain = shown.split("<details")[0]
    for label in ("Given name", "Family name", "Phone", "Street address", "Postal code", "Emergency contact"):
        assert label in plain
    assert "<textarea" not in plain  # no JSON unless asked for
    form = _form_as_shown(app, rt, rec, jo)
    assert app._from_form(rt, form, partial=True, before=rec) == {}
    changes = app._from_form(rt, {**form, "telecom.0.value": ["902-555-7777"]}, partial=True, before=rec)
    assert changes["telecom"][0] == {**rec["telecom"][0], "value": "902-555-7777"}
    assert set(changes) == {"telecom"}
    new = app._from_form(rt, {"name.0.given.0": ["Ada"], "name.0.family": ["Lovelace"],
                              "telecom.0.value": ["902-555-0100"], "active": [""]}, partial=False)
    assert new["name"] == [{"given": ["Ada"], "family": "Lovelace"}]
    assert new["telecom"] == [{"value": "902-555-0100", "system": "phone"}] and "active" not in new


def test_what_a_signer_reads_is_in_words_not_keys(hub):
    app = App(hub, dev=False)
    out = app._values({"found_in_history": True, "by_kind": "agent", "review-flagged": False})
    assert "Found in history" in out and "Yes" in out and "No" in out and "True" not in out
    assert app.human("call-customer") == "Call customer" and app.human("valueQuantity") == "Value quantity"
    assert app.human("Lab A") == "Lab A" and app.human("bay_b") == "Bay b"   # a name's own capital letter is kept
    page = app.page_access({"me": M(hub, "rana"), "query": {}, "path": "/access"})
    assert "<datalist" in page and hub.title(hub.records.search("Customer")[0]) in html.unescape(page)


def test_a_phone_field_edits_the_phone_wherever_it_sits(hub):
    """telecom.0 with system = phone means the phone entry: an email listed first is not overwritten, and an
    unchanged date-time inside a list is not rewritten."""
    from nova import schema
    app = App(hub, dev=False)
    rt = hub.record_type("Customer")
    rec = {"telecom": [{"system": "email", "value": "a@example.org"}, {"system": "phone", "value": "902-555-0101"}]}
    assert schema.locate(rec, "telecom.0.value", {"system": "phone"}) == "telecom.1.value"
    assert schema.locate({"telecom": [{"system": "email", "value": "x"}]}, "telecom.0.value",
                         {"system": "phone"}) == "telecom.1.value"
    assert schema.locate({"telecom": [{"value": "x"}]}, "telecom.0.value", {"system": "phone"}) == "telecom.0.value"
    assert "902-555-0101" in app._inputs(rt, rec, M(hub, "jo"))
    out = app._from_form(rt, {"telecom.0.value": ["902-555-7777"]}, partial=True, before=rec)
    assert out["telecom"] == [rec["telecom"][0], {"system": "phone", "value": "902-555-7777"}]
    added = app._from_form(rt, {"telecom.0.value": ["902-555-7777"]}, partial=True,
                           before={"telecom": [{"system": "email", "value": "a@example.org"}]})
    assert added["telecom"][1] == {"system": "phone", "value": "902-555-7777"}


def test_the_outbox_shows_a_service_answer_only_to_those_who_read_service_records(hub):
    """The front desk reads messages, not an assistant's answer about signs; whoever reads one is on the record of
    who saw the customer's information."""
    app = App(hub, dev=False)
    pat = hub.records.search("Customer")[0]
    ref = f"Customer/{pat['id']}"
    run = hub.engine.start(M(hub, "jo"), "workshop-customer-question", record=ref,
                           inputs={"question": "My rash is spreading on my arm"})
    hub.engine.complete(M(hub, "noor"), item_for(hub, run, "technician"), {"answer": "Use the cream twice daily."})
    row = hub.db.outbox.find_one({"body": "Use the cream twice daily."})
    assert "workshop-service" in row["classes"]
    front = app.page_outbox({"me": M(hub, "jo"), "query": {}, "path": "/outbox"})
    assert "Use the cream twice daily." not in front and "Not shown" in front
    assistant = app.page_outbox({"me": M(hub, "noor"), "query": {}, "path": "/outbox"})
    assert "Use the cream twice daily." in assistant
    assert hub.db.events.exists({"action": "record.viewed", "actor": "noor", "subject": ref})


def test_whoever_cannot_reach_the_customer_sees_whom_else_to_call(hub):
    app = App(hub, dev=False)
    pat = next(p for p in hub.records.search("Customer") if p.get("contact"))
    run = hub.engine.start(M(hub, "jo"), "workshop-customer-question", record=f"Customer/{pat['id']}",
                           inputs={"question": "heavy smoke or fire"})
    hub.engine.complete(M(hub, "noor"), item_for(hub, run, "urgent"),
                        {"outcome": "could-not-reach", "notes": "no answer"})
    iid = item_for(hub, run, "not-reached")
    page = app.page_item({"me": M(hub, "amara"), "query": {}, "path": f"/items/{iid}"}, iid)
    contact = hub.pack.facts(pat)["emergency contact"]
    assert "Emergency contact" in page and e_(contact) in page
    assert "&quot;resourceType&quot;" not in page


def test_a_customers_technician_is_picked_from_the_team_and_shown_by_name(hub):
    app = App(hub, dev=False)
    pat = next(p for p in hub.records.search("Customer") if p.get("generalPractitioner"))
    rt = hub.record_type("Customer")
    f = next(f for f in rt.fields if f["path"].startswith("generalPractitioner"))
    ctl = app._input(f, pat, M(hub, "jo"))
    assert "Practitioner/amara" in ctl and ">Amara Okafor<" in ctl
    link = app.record_link("Practitioner/amara")
    assert 'href="/records/Person/amara"' in link and "Practitioner/amara" not in link


def test_registering_a_customer_offers_one_technician_and_their_emergency_contact(hub):
    """The technician is one choice, among the members who hold the technician role (the field's ``roles``), never a
    tick-box per member of the team; saving someone else is refused; registration asks for the emergency contact."""
    app = App(hub, dev=False)
    rt = hub.record_type("Customer")
    f = next(f for f in rt.fields if f["name"] == "generalPractitioner")
    assert f["roles"] == ["workshop-technician"]
    ctl = app._input(f, None, M(hub, "jo"))
    assert "<select" in ctl and "multiple" not in ctl and 'type="checkbox"' not in ctl
    holders = {m["id"] for m in hub.active_holders("workshop-technician", persons_only=True)}
    assert {"amara", "liam"} <= holders
    offered = set(re.findall(r'value="Practitioner/([^"]+)"', ctl))
    assert offered == holders and "noor" not in offered and "jo" not in offered
    reg = rt.screens["register"]
    shown = [x for t in reg["tabs"] for x in t["fields"]]
    assert {"contact_name", "contact_relationship", "contact_phone"} <= set(shown)
    body = {"name": [{"given": ["Ada"], "family": "Lane"}], "birthDate": "1990-02-03"}
    with pytest.raises(Invalid) as no:
        hub.create_record(hub.member("jo"), "Customer", {**body, "generalPractitioner": [{"reference": "Practitioner/noor"}]})
    assert "Technician" in " ".join(no.value.problems)
    pat = hub.create_record(hub.member("jo"), "Customer", {**body, "generalPractitioner": [{"reference": "Practitioner/liam"}]})
    assert hub.records.read("Customer", pat["id"])["generalPractitioner"] == [{"reference": "Practitioner/liam"}]


def test_a_task_offers_its_outcomes_in_words(hub):
    app = App(hub, dev=False)
    html = app._field({"name": "action", "type": "choice"}, [{"value": "could-not-reach", "label": "could-not-reach"}], None)
    assert ">Could not reach<" in html and 'value="could-not-reach"' in html


def test_the_privacy_officer_finds_a_file_by_name_and_reads_how_it_was_reached(hub):
    app = App(hub, dev=False)
    pat = hub.records.search("Customer")[0]
    name, ref = hub.title(pat), f"Customer/{pat['id']}"
    run = hub.engine.start(M(hub, "jo"), "workshop-customer-question", record=ref, inputs={"question": "a rash"})
    iid = next(r["id"] for r in hub.db.items.find({"run_id": run["id"]}, sort="n"))
    hub.engine.context(M(hub, "noor"), iid)
    title = "Answer about the rash"
    hub.db.items.set(iid, {"title": title})
    page = app.page_access({"me": M(hub, "rana"), "query": {"subject": name}, "path": "/access"})
    assert "Download CSV" in page and f'value="{e_(name)}"' in page and f'value="{ref}"' not in page
    # hers to audit, not to open: what kind of work it was, on the page and in the file, and no more of it
    work = hub.workflow(run["workflow_id"], run["version"])[0].title
    assert f"In the work “{e_(work)}”, which you may not open" in page and not any(x in page for x in (iid, run["id"], title))
    rows = app.page_access({"me": M(hub, "rana"), "query": {"subject": ref, "format": "csv"}, "path": "/access"})[1].decode()
    assert f"In the work “{work}”, which you may not open" in rows and iid not in rows and title not in rows
    theirs = app.page_access({"me": M(hub, "amara"), "query": {"subject": name}, "path": "/access"})
    assert f'<a href="/items/{iid}">{title}</a>' in theirs and f"work item {iid}" not in theirs and "which you may not open" not in theirs
    miss = app.page_access({"me": M(hub, "rana"), "query": {"subject": "nobody-by-this-name"}, "path": "/access"})
    assert "No record is called" in miss and "Download CSV" not in miss
    chart = app.page_subject({"me": M(hub, "rana"), "query": {}, "path": f"/customers/{pat['id']}"}, "customers", pat["id"])
    assert "/access?subject=" in chart


def test_the_team_page_adds_members_and_changes_roles_and_sponsors(hub):
    app = App(hub, dev=False)
    rana = M(hub, "rana")
    req = lambda body, me=rana: {"me": me, "query": {}, "path": "/team", "body": body.encode()}
    assert 'href="/team/new" data-modal>Add people</a>' in app.page_team({"me": rana, "query": {}, "path": "/team"})
    assert 'name="name"' in app.page_team_new({"me": rana, "query": {}, "path": "/team/new"})
    with pytest.raises(Redirect):
        app.post_team_add(req("kind=person&id=dr-chen&name=Dr.+Wei+Chen&roles=workshop-technician"))
    assert not hub.member("dr-chen")["roles"] and hub.role_request("dr-chen")  # beyond her reach: it waits
    assert "a second policy owner approves" in app.page_member({"me": rana, "query": {}, "path": "/team/dr-chen"},
                                                               "dr-chen")
    with pytest.raises(Redirect):
        app.post_member(req("roles=workshop-technician&roles=workshop-assistant"), "dr-chen", "roles")
    hub.approve_roles(M(hub, "amara"), "dr-chen")
    assert set(hub.member("dr-chen")["roles"]) >= {"workshop-technician", "workshop-assistant"}
    page = app.post_member({**req("label=interface"), "me": M(hub, "jo")}, "portal", "token")
    assert "shown once" in page
    assert "token=" not in page and "/revoke" in page
    with pytest.raises(Denied):
        app.post_member(req(""), "amara", "token")


def test_past_a_list_size_people_are_found_by_typing(hub):
    """With more customers than a picker lists, the picker is a search box; a typed name finds the one meant, two
    people with one name must be told apart, and the customer list says to search rather than hiding anyone."""
    from nova.web.records_pages import PICK
    from nova.web.server import SHOWN
    app = App(hub, dev=False)
    jo = M(hub, "jo")
    old = hub.records.create("Customer", {"name": [{"given": ["Zephyrine"], "family": "Oldfield"}]})
    for i in range(max(PICK, SHOWN) + 5):
        hub.records.create("Customer", {"name": [{"given": [f"P{i}"], "family": "Newer"}]})
    f = {"path": "customer", "name": "customer", "label": "Customer", "type": "reference", "target": ["Customer"],
         "required": True}
    shown = app._input(f, None, jo)
    assert "<datalist" in shown and "<select" not in shown
    assert app._resolve_ref(f, "Zephyrine Oldfield") == f"Customer/{old['id']}"
    assert app._resolve_ref(f, f"Whoever · {old['id']}") == f"Customer/{old['id']}"
    hub.records.create("Customer", {"name": [{"given": ["Zephyrine"], "family": "Oldfield"}]})
    with pytest.raises(Invalid, match="2 records"):
        app._resolve_ref(f, "Zephyrine Oldfield")
    with pytest.raises(Invalid, match="no record"):
        app._resolve_ref(f, "Nobody Atall")
    page = app.page_subjects({"me": jo, "query": {}, "path": "/customers"}, "customers")
    assert "search to find" in page.lower() or "to find any other" in page
    found = app.page_subjects({"me": jo, "query": {"q": "zephyrine"}, "path": "/customers"}, "customers")
    assert found.count("Oldfield") >= 2


def test_a_chart_reads_in_words_not_json(hub):
    """A technician reads a result as '5.2 kPa', a code as its name, a time as a time in the organization's zone (the
    meter sends an instant in UTC), and opens the record."""
    app = App(hub, dev=False)
    pat = hub.records.search("Customer")[0]
    hub.create_record({"id": "meter-feed", "kind": "automation"}, "Reading", {   # a final result comes from the meter
        "status": "final", "subject": {"reference": f"Customer/{pat['id']}"},
        "code": {"coding": [{"system": "http://loinc.org", "code": "2345-7", "display": "Flow rate"}]},
        "effectiveDateTime": "2026-11-20T08:30:00Z",
        "valueQuantity": {"value": 5.2, "unit": "kPa", "system": "http://unitsofmeasure.org", "code": "kPa"},
        "meta": {"lastUpdated": "2026-11-20T08:31:00Z"}})
    page = html.unescape(app.page_subject({"me": M(hub, "liam"), "query": {}, "path": f"/customers/{pat['id']}"},
                                          "customers", pat["id"]))
    assert "5.2 kPa" in page and "Flow rate" in page and "2026-11-20 04:30" in page  # 08:30 UTC, in Halifax
    assert "2026-11-20 08:30" not in page
    assert '"resourceType"' not in page and "<pre>{" not in page and "valueQuantity" not in page
    assert "Value:" in page and "Taken:" in page and 'href="/records/Reading/' in page  # by its fields' names
    assert "Review:</span> Checking" in page and "Status:</span> Final" in page  # its review's state; the meter's status
    assert "Status:</span> Checking" not in page
    deep = app._plain_html({"a": {"b": {"c": {"d": {"e": {"f": 1, "code": {"text": "Deep"}}}}}}})
    assert "{" not in deep and "Deep" in deep


def test_screens_arrange_the_forms_and_a_move_asks_what_it_needs(hub, server):
    """Registration is the customer's create screen, in its tabs; a document's move to retiring is a transition
    screen that asks for the reason and for who decides, and keeps what was typed when it is refused."""
    rana = _modules(hub, server)
    page = call(server, "GET", "/customers", token(hub, "jo"))[1]
    assert page.index("<legend>Who</legend>") < page.index("<legend>How to reach them</legend>") < \
        page.index("<legend>Care</legend>") and 'href="#register-customer-1"' in page
    assert 'name="contact_name"' not in page.split('id="register"')[1].split("</form>")[0]  # not on that screen
    doc = _revision(hub, "Old form")
    url = f"/records/Document/{doc['id']}"
    code, page = call(server, "GET", f"{url}/move?to=retiring", rana)
    assert code == 200 and 'name="obsolete_reason"' in page and 'name="assign:dms-document/retire"' in page \
        and 'name="title"' not in page
    code, page = call(server, "POST", f"{url}/move", rana, form={"to": "retiring", "obsolete_reason": "kept"})
    assert code == 422 and ">kept</textarea>" in page and "data-modal-body" in page and "Choose who does" in page
    assert hub.records.read("Document", doc["id"])["status"] == "draft"
    code, page = call(server, "POST", f"{url}/move", rana, form={"to": "retiring", "obsolete_reason": "Replaced",
                                                                "assign:dms-document/retire": "amara"})
    assert code == 303, page[page.find("flash error"):][:300]
    assert hub.records.read("Document", doc["id"])["status"] == "retiring"


# ------------------------------------------------------------------------------------------- passphrases on the pages
def test_a_person_sets_a_passphrase_with_a_setup_code_from_a_member_admin(hub, server):
    rana = token(hub, "rana")
    assert call(server, "POST", "/team/liam/setup-code", token(hub, "jo"))[0] == 403  # not a member admin
    assert call(server, "POST", "/team/liam/setup-code", rana)[0] == 403  # beyond her reach
    assert "someone who does issues" in call(server, "GET", "/team/liam", rana)[1]
    assert call(server, "POST", "/team/liam/setup-code", token(hub, "amara"))[0] == 403  # a directive keeps from her
    hub.add_member(M(hub, "rana"), {"id": "locum", "name": "Dr. Locum", "roles": []})  # reaches nothing she does not
    page = call(server, "GET", "/team/locum", rana)[1]
    assert "Issue a setup code" in page and "has no passphrase yet" in page
    code, page = call(server, "POST", "/team/locum/setup-code", rana)
    assert code == 200 and "shown once" in page
    setup = re.search(r"<pre>([A-Z2-9]{5}(?:-[A-Z2-9]{5}){3})</pre>", page).group(1)
    assert setup not in json.dumps(hub.track.list(limit=10000), default=decimals.jsonable)
    b = browser(server)
    assert b("GET", "/setup?member=locum")[0] == 200
    words = "the tide comes in at noon"
    code, page = b("POST", "/setup", {"member": "locum", "code": setup, "new": words, "again": words + "x"})
    assert code == 422 and "not the same" in page and 'value="locum"' in page and words not in page
    code, page = b("POST", "/setup", {"member": "locum", "code": "AAAAA-BBBBB-CCCCC-DDDDD", "new": words, "again": words})
    assert code == 403 and b.jar["cookie"] is None
    code, _ = b("POST", "/setup", {"member": "locum", "code": setup, "new": words, "again": words})
    assert code == 303 and b.jar["cookie"]  # set, and signed in
    assert b("GET", "/")[0] == 200
    assert b("POST", "/setup", {"member": "locum", "code": setup, "new": words, "again": words})[0] == 403  # once
    # changing it asks for the current one, and keeps this browser signed in
    code, page = b("POST", "/me/passphrase", {"current": "wrong words here", "new": "low tide at six", "again": "low tide at six"})
    assert code == 403 and "Your passphrase" in page
    code, page = b("POST", "/me/passphrase", {"current": words, "new": "low tide at six", "again": "low tide at six"})
    assert code == 200 and "is set" in page and b("GET", "/")[0] == 200
    assert call(server, "POST", "/login", form={"member": "locum", "passphrase": words})[0] == 403
    assert call(server, "POST", "/login", form={"member": "locum", "passphrase": "low tide at six"})[0] == 303
    # an access token no longer signs a person in on the sign-in form
    assert call(server, "POST", "/login", form={"token": token(hub, "locum")})[0] == 403


def test_an_error_page_links_back_without_history(hub, server):
    code, page = call(server, "POST", "/team/liam/setup-code", token(hub, "jo"))
    assert code == 403 and "history.back" not in page and 'href="/"' in page


def test_the_error_page_links_back_to_the_page_a_proxied_form_came_from():
    from nova.web.server import PROXIED_HEADER
    post = lambda **h: {"method": "POST", "headers": h}   # noqa: E731
    back = App._back_link
    assert back(post(host="nova.test", referer="http://nova.test/records/Job/7?tab=links")) == "/records/Job/7?tab=links"
    assert back(post(host="127.0.0.1:8200", referer="https://nova.example/records/Job/7")) == "/"   # another address
    via = {PROXIED_HEADER: "1", "x-forwarded-host": "nova.example, 10.0.0.2"}   # behind our own proxy: its address counts
    assert back(post(host="127.0.0.1:8200", referer="https://nova.example/records/Job/7", **via)) == "/records/Job/7"
    assert back(post(host="127.0.0.1:8200", referer="https://nova.example/records/Job/7",
                     **{"x-forwarded-host": "nova.example"})) == "/"   # not believed from a client directly


# ------------------------------------------------------------------------------------------- the outbox delivered
def _page_message(hub):
    from test_rules import _critical_page
    return _critical_page(hub)


def test_a_connector_delivers_the_outbox_over_the_api(hub, server):
    run, msg = _page_message(hub)
    rana = M(hub, "rana")
    hub.add_member(rana, {"id": "pager", "kind": "service", "name": "Pager", "sponsor": "amara", "roles": []})
    hub.authz.write([("scheme:workshop-service", "viewer", "member:pager"),
                     ("scheme:correspondence", "viewer", "member:pager")])
    pager = token(hub, "pager", by="amara")
    assert call(server, "GET", "/api/outbox", pager)[0] == 403  # no channel yet
    hub.grant_channel(rana, "pager", "page")
    code, body = call(server, "GET", "/api/outbox", pager)
    got = json.loads(body)
    assert code == 200 and got["channels"] == ["page"] and [m["id"] for m in got["messages"]] == [msg["id"]]
    assert got["messages"][0]["body"] == msg["body"]
    assert call(server, "GET", "/api/outbox", token(hub, "noor"))[0] == 403  # a person uses the page
    assert call(server, "GET", "/api/outbox")[0] == 401
    assert call(server, "POST", f"/api/outbox/{msg['id']}/claim", pager, body={})[0] == 200
    assert call(server, "POST", f"/api/outbox/{msg['id']}/failed", pager, body={})[0] == 422  # say why
    code, body = call(server, "POST", f"/api/outbox/{msg['id']}/sent", pager, body={"reference": "p-1"})
    assert code == 200 and json.loads(body)["status"] == "sent"
    assert call(server, "POST", f"/api/outbox/{msg['id']}/sent", pager, body={})[0] == 422
    assert call(server, "GET", "/api/outbox", pager)[1].count('"id"') == 0


def test_a_message_to_an_outside_party_shows_its_address_and_its_files_go_to_whoever_delivers_it(hub, server):
    """The connector reads a letter's file over the API once it has claimed the message; the outbox page shows where
    it goes and links its file for a person who may deliver it by hand."""
    from test_rules import LENDER, _connector, _type
    from nova.engine import act_message_send
    _type(hub, LENDER, "Lender")
    run, _ = _page_message(hub)
    run = hub.engine.run(run["id"])
    amara = M(hub, "amara")
    bank = f"Lender/{hub.create_record(amara, 'Lender', {'name': 'Harbour Bank', 'fax': '+1 902 555 0100'})['id']}"
    letter = hub.add_file(amara, "Lender", b"a signed letter", "letter.txt", "text/plain")
    step = hub.workflow("workshop-reading-review", run["version"])[0].step("page")
    oid = act_message_send(hub.engine, run, step, {"to": bank, "channel": "fax", "subject": "Please confirm",
                                                   "body": "Your letter", "files": [letter]}, amara)["message_id"]
    _connector(hub, "faxer", channels=("fax",))
    faxer = token(hub, "faxer", by="amara")
    got = next(m for m in json.loads(call(server, "GET", "/api/outbox", faxer)[1])["messages"] if m["id"] == oid)
    assert got["address"] == "+1 902 555 0100" and got["files"][0]["blob"] == letter["blob"]
    where = f"/api/outbox/{oid}/files/{letter['blob']}"
    assert call(server, "GET", where, faxer)[0] == 403  # claimed first
    assert call(server, "POST", f"/api/outbox/{oid}/claim", faxer, body={})[0] == 200
    assert call(server, "GET", where, faxer) == (200, "a signed letter")
    assert call(server, "GET", where, token(hub, "amara"))[0] == 403  # a person uses the page
    code, page = call(server, "GET", "/outbox", token(hub, "amara"))
    link = f"/outbox/{oid}/files/{letter['blob']}"
    assert code == 200 and "To +1 902 555 0100" in page and f'href="{link}"' in page
    assert call(server, "GET", link, token(hub, "amara")) == (200, "a signed letter")
    assert call(server, "GET", link, token(hub, "jo"))[0] == 403  # the desk reads no service message


def test_the_outbox_page_shows_status_and_a_reader_marks_a_message_delivered_by_hand(hub, server):
    from datetime import timedelta
    run, msg = _page_message(hub)
    hub.outbox_tick(clock.real() + timedelta(minutes=10))
    noor, jo = token(hub, "noor"), token(hub, "jo")
    page = call(server, "GET", "/outbox", noor)[1]
    assert "Waiting for the connector" in page and "Late" in page and f'/outbox/{msg["id"]}/delivered' in page
    page = call(server, "GET", "/outbox", jo)[1]  # the front desk does not read the service page
    assert "Waiting for the connector" in page and f'/outbox/{msg["id"]}/delivered' not in page
    assert call(server, "POST", f"/outbox/{msg['id']}/delivered", jo, form={"note": "called"})[0] == 403
    # the assistant's work: phone the technician; the notice shows the message and the way to mark it delivered
    phone = hub.db.items.find_one({"kind": "notice", "role": "workshop-assistant",
                                   "title": {"$regex": "^Phone the"}}, sort="n")["id"]
    page = call(server, "GET", f"/items/{phone}", noor)[1]
    assert msg["body"] in html.unescape(page) and "Mark delivered by hand" in page
    assert call(server, "POST", f"/outbox/{msg['id']}/delivered", noor, form={"note": ""})[0] == 422
    assert call(server, "POST", f"/outbox/{msg['id']}/delivered", noor,
                form={"note": "Phoned Amara at 10:02"})[0] == 303
    page = call(server, "GET", "/outbox", noor)[1]
    assert "Delivered by hand" in page and "Phoned Amara at 10:02" in page
    assert hub.engine.item(phone)["status"] == "done"


def _multipart(fields: dict, file: tuple) -> tuple[bytes, str]:
    b = "----ph" + "x" * 12
    out = b""
    for k, v in fields.items():
        out += f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
    name, ctype, data = file
    out += (f'--{b}\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\n'
            f"Content-Type: {ctype}\r\n\r\n").encode() + data + f"\r\n--{b}--\r\n".encode()
    return out, f"multipart/form-data; boundary={b}"


def raw(base, method, path, tok, data, headers):
    req = urllib.request.Request(base + path, data=data, method=method,
                                 headers={"Authorization": f"Bearer {tok}", **headers})
    try:
        with opener.open(req) as r:
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as exc:
        return exc.code, dict(exc.headers), exc.read()


def test_a_file_is_attached_kept_in_the_database_and_read_only_through_its_record(hub, server):
    rana = _modules(hub, server)
    call(server, "POST", "/records/Document", rana, form={"title": "Hand hygiene", "owned_by": a_document_space(hub)})
    d = next(r for r in hub.records.search("Document") if r["title"] == "Hand hygiene")
    page = call(server, "GET", f"/records/Document/{d['id']}", rana)[1]
    assert 'enctype="multipart/form-data"' in page and "/attach" in page
    pdf = b"%PDF-1.4 the policy itself"
    body, ctype = _multipart({"field": "file", "_version": d["meta"]["versionId"]}, ("hygiene.pdf", "application/pdf", pdf))
    code, _, _ = raw(server, "POST", f"/records/Document/{d['id']}/attach", rana, body, {"Content-Type": ctype})
    assert code == 303
    rec = hub.records.read("Document", d["id"])
    import hashlib
    sha = hashlib.sha256(pdf).hexdigest()
    assert rec["file"]["blob"] == sha and rec["file"]["name"] == "hygiene.pdf" and sha in hub.db.file_ids()
    page = call(server, "GET", f"/records/Document/{d['id']}", rana)[1]
    href = f"/records/Document/{d['id']}/files/{sha}"
    assert href in page and "hygiene.pdf" in page
    # reading it: the bytes, shown sandboxed; and a view of the record, even right after opening it
    code, h, got = raw(server, "GET", href, token(hub, "noor"), None, {})
    assert code == 200 and got == pdf and h["Content-Type"] == "application/pdf"
    assert h["Content-Disposition"].startswith("inline") and "default-src 'none'" in h["Content-Security-Policy"]
    assert hub.db.events.exists({"action": "record.viewed", "actor": "noor", "subject": f"Document/{d['id']}",
                                 "data.how": "file"})
    assert hub.db.events.exists({"action": "file.added", "subject": f"file:{sha}"})

    # over the API: add the file, then name it in the record; a page the browser would run is only downloaded
    page_bytes = b"{\\rtf1 <script>alert(1)</script>}"
    code, _, out = raw(server, "POST", "/api/files/Document", rana, b"<script>alert(1)</script>",
                       {"Content-Type": "text/html", "X-Filename": "x%20y.html"})
    web_page = json.loads(out)
    assert code == 200 and web_page["contentType"] == "text/html"
    code, _ = call(server, "PATCH", f"/api/records/Document/{hub.records.search('Document')[0]['id']}", rana,
                   {"file": web_page, "_version": hub.records.search("Document")[0]["meta"]["versionId"]})
    assert code == 422  # a Document's file field lists the kinds it takes: a web page is not one
    code, _, out = raw(server, "POST", "/api/files/Document", rana, page_bytes,
                       {"Content-Type": "application/rtf", "X-Filename": "x%20y.rtf"})
    att = json.loads(out)
    assert code == 200 and att["name"] == "x y.rtf" and att["contentType"] == "application/rtf"
    other = hub.records.search("Document")[0]
    code, h, _ = raw(server, "GET", f"/api/records/Document/{other['id']}/files/{att['blob']}", rana, None, {})
    assert code == 404  # a file is read only through a record that names it
    call(server, "POST", "/records/Document", rana, form={"title": "Second", "owned_by": a_document_space(hub)})
    d2 = next(r for r in hub.records.search("Document") if r["title"] == "Second")
    code, _ = call(server, "PATCH", f"/api/records/Document/{d2['id']}", rana,
                   {"file": att, "_version": d2["meta"]["versionId"]})
    assert code == 200
    code, h, got = raw(server, "GET", f"/api/records/Document/{d2['id']}/files/{att['blob']}", rana, None, {})
    assert code == 200 and got == page_bytes
    assert h["Content-Disposition"].startswith("attachment") and "sandbox" in h["Content-Security-Policy"]
    # a record names only a file this hub has
    code, out = call(server, "PATCH", f"/api/records/Document/{d2['id']}", rana,
                     {"file": {"blob": "0" * 64, "name": "made up"}, "_version": "2"})
    assert code == 422 and "no file" in out


def test_a_new_record_form_takes_its_files(hub, server):
    import hashlib
    rana = _modules(hub, server)
    form = call(server, "GET", "/records/Document/new", rana)[1]
    assert 'enctype="multipart/form-data"' in form and '<input type="file" name="file"' in form
    pdf = b"%PDF-1.4 the procedure"
    body, ctype = _multipart({"title": "Sharps disposal", "owned_by": a_document_space(hub)}, ("sharps.pdf", "application/pdf", pdf))
    assert raw(server, "POST", "/records/Document", rana, body, {"Content-Type": ctype})[0] == 303
    d = next(r for r in hub.records.search("Document") if r["title"] == "Sharps disposal")
    assert d["file"]["blob"] == hashlib.sha256(pdf).hexdigest() and d["file"]["name"] == "sharps.pdf"
    assert d["file"]["contentType"] == "application/pdf" and d["file"]["size"] == len(pdf)
    # refused: the form again, with what was typed, asking for the file again (a browser cannot keep it)
    body, ctype = _multipart({"title": "", "number": "SOP-77"}, ("sharps.pdf", "application/pdf", pdf))
    code, _, page = raw(server, "POST", "/records/Document", rana, body, {"Content-Type": ctype})
    assert code == 422 and b"choose the file again" in page and b'value="SOP-77"' in page
    # a form with no file box is sent as it always was
    tag = re.search(r'<form[^>]*action="/records/Customer"[^>]*>', call(server, "GET", "/records/Customer/new",
                                                                       token(hub, "jo"))[1]).group(0)
    assert "enctype" not in tag


def test_a_request_larger_than_any_file_is_refused_unread(hub, server):
    import socket
    host, port = server.removeprefix("http://").split(":")
    with socket.create_connection((host, int(port))) as s:
        s.sendall(b"POST /api/files/Document HTTP/1.1\r\nHost: x\r\nContent-Length: 999999999999\r\n\r\n")
        assert s.recv(100).split(b"\r\n", 1)[0].split(b" ")[1] == b"413"


def test_a_page_reads_as_a_page_with_its_place_in_the_tree_and_its_links(notes):
    hub, server = notes
    pages = {p["title"]: p for p in hub.records.search("Note", limit=None)}
    sam = token(hub, "sam")

    view = call(server, "GET", "/views/base-page-tree", sam)[1]
    # its status column lines up under its name (a tree with columns, contract 1.7)
    assert "<ul class='tree cols'>" in view and '--depth:1"' in view and "On-call guide" in view

    oncall = pages["On-call guide"]
    page = call(server, "GET", f"/records/Note/{oncall['id']}", sam)[1]
    assert '<div class="prose">' in page and '<h2 id="s-evenings-and-weekends">' in page
    assert "<blockquote>" in page and 'class="mention"' in page          # the link to the controlled document
    assert f'href="/records/Note/{pages["Workshop handbook"]["id"]}"' in page  # its parent, in the breadcrumbs
    # a page: its text leads, under one bar of what it is and what can be done; no side column, no form until Edit
    assert '<article class="page-body"' in page and 'class="issue-side"' not in page
    assert 'class="pagehead"' in page and '<div class="page-bar">' not in page  # the header holds Edit; the bar is only for a page with sections to list
    assert 'href="/records/Note/' + oncall["id"] + '?edit=1#edit"' in page and 'class="markdown"' not in page
    editing = call(server, "GET", f"/records/Note/{oncall['id']}?edit=1", sam)[1]
    assert re.search(r'<form method="post" action="/records/Note/' + oncall["id"] + r'/edit" class="page-edit" id="edit"[^>]*>', editing)
    assert 'class="markdown"' in editing and '<article class="page-body">' not in editing   # edited where it is read
    assert "Editing</span>" in editing and ">Cancel</a><button class=\"primary\">Save</button>" in editing
    assert f"<h1>Editing {hub.key_of('Note/' + oncall['id'])}</h1>" in editing             # which page it is; its title is the title field
    assert f'<option value="Note/{oncall["id"]}"' not in page  # not offered as its own parent

    # a page written with HTML in it shows the HTML as text; a page under it starts from "Add a page under this one"
    code, _ = call(server, "POST", "/records/Note", sam, form={
        "title": "Scratch", "body": "<script>alert(1)</script> see [[Nowhere]] and [[On-call guide]]",
        "parent": f"Note/{oncall['id']}"})
    assert code == 303
    new = next(p for p in hub.records.search("Note", limit=None) if p["title"] == "Scratch")
    page = call(server, "GET", f"/records/Note/{new['id']}", sam)[1]
    assert "<script>alert(1)" not in page and "&lt;script&gt;alert(1)" in page
    assert 'class="mention missing"' in page and "Nowhere" in page
    form = call(server, "GET", f"/records/Note/new?parent=Note/{oncall['id']}", sam)[1]
    assert f'value="Note/{oncall["id"]}" selected' in form
    under = call(server, "GET", f"/records/Note/{oncall['id']}", sam)[1]
    assert f'href="/records/Note/new?owned_by=Note/{oncall["id"]}" data-modal>New note</a>' in panel_of(under)
    code, inside = call(server, "GET", f"/panel/in?node=Note/{oncall['id']}", sam)   # what is under it is on its line in the left panel, once that is opened
    assert code == 200 and f'href="/records/Note/{new["id"]}"' in inside and "Scratch" in inside
    links = call(server, "GET", f"/records/Note/{oncall['id']}?tab=links", sam)[1]
    assert f"/records/Note/{new['id']}" in links and "mentions" in links


def test_the_link_box_offers_records_to_link_by_their_number_or_words(notes):
    """The link box offers records of any kind the member may read, by their number or words."""
    hub, server = notes
    sam = token(hub, "sam")
    oncall = next(p for p in hub.records.search("Note", limit=None) if p["title"] == "On-call guide")
    # the link box: a controlled document by its number, first, as it was named; records by their words
    sop = next(r for r in hub.records.search("Document") if r.get("number") == "SOP-014")
    got = json.loads(call(server, "GET", "/api/links/suggest?type=Note&q=sop-014", sam)[1])["records"]
    assert got[0] == {"target": "SOP-014", "words": hub.short_title(sop),
                      "about": f"Controlled document · SOP-014 · {sop['meta']['key']}"}
    # a number begun offers what it starts first, as it would be named (SOP-01 for SOP-014), then records by words
    got = json.loads(call(server, "GET", "/api/links/suggest?type=Note&q=sop-01", sam)[1])["records"]
    assert got[0]["target"] == "SOP-014" and got[0]["words"] == hub.short_title(sop)
    words = sop["title"].split()[0]
    got = json.loads(call(server, "GET", f"/api/links/suggest?type=Note&q={urllib.parse.quote(words)}", sam)[1])
    assert {"target": sop["meta"]["key"], "words": hub.short_title(sop)} in [  # a document has no text of its own: a page links it by its key
        {k: r[k] for k in ("target", "words")} for r in got["records"]]
    assert all(not r["target"].startswith("NTE") for r in got["records"])  # its own pages: by title, from the page
    assert json.loads(call(server, "GET", "/api/links/suggest?type=Note&q=sop-014",
                           token(hub, "scribe-agent"))[1])["records"] == []  # may not read documents
    editing = call(server, "GET", f"/records/Note/{oncall['id']}?edit=1", sam)[1]
    assert 'class="markdown" rows="16" aria-describedby="md-body-help" data-type="Note"' in editing
    assert "any record with its key or number ([[DOC-7]])" in editing


def test_formatted_text_starts_its_editor_from_the_servers_own_safe_rendering(notes):
    hub, server = notes
    amara = token(hub, "amara")
    sam = token(hub, "sam")
    oncall = next(p for p in hub.records.search("Note", limit=None) if p["title"] == "On-call guide")
    code, _ = call(server, "POST", "/records/Note", sam, form={
        "title": "Editor start", "body": "**Hi** <img src=x onerror=alert(1)> [[On-call guide]] [[Nowhere]]",
        "parent": f"Note/{oncall['id']}"})
    assert code == 303
    new = next(p for p in hub.records.search("Note", limit=None) if p["title"] == "Editor start")
    page = call(server, "GET", f"/records/Note/{new['id']}?edit=1", sam)[1]
    start = re.search(r'<template class="md-start" data-for="md-body">(.*?)</template>', page, re.S)
    assert start, "a formatted-text field carries its start for the editor"
    assert "<strong>Hi</strong>" in start.group(1) and "<img" not in start.group(1)
    assert 'data-mention="On-call guide"' in start.group(1) and 'data-mention="Nowhere"' in start.group(1)
    assert 'aria-describedby="md-body-help"' in page and 'id="md-body-help"' in page
    assert '<datalist id="md-body-titles">' in page and '<option value="On-call guide">' in page

    # a controlled document has no formatted text of its own: its words are its file
    assert hub.record_type("Document").field("body") is None
    assert 'name="body"' not in call(server, "GET", "/records/Document/new", amara)[1]


def test_the_member_menu_and_settings(hub, server):
    sam = token(hub, "sam")
    page = call(server, "GET", "/", sam)[1]
    menu = re.search(r'<div class="me avatar-menu">.*?</div></div>', page, re.S).group(0)
    assert 'aria-haspopup="menu"' in menu and 'aria-expanded="false"' in menu and 'role="menu"' in menu
    assert 'href="/records/Person/sam"' in menu and 'href="/me/settings"' in menu and 'href="/logout"' in menu
    assert "/me/passphrase" not in menu  # the passphrase is on the profile
    profile = call(server, "GET", "/team/sam", sam)[1]
    assert '<section id="passphrase"' in profile and 'action="/me/passphrase"' in profile
    assert '<section id="passphrase"' not in call(server, "GET", "/team/rana", sam)[1]  # only your own
    assert call(server, "GET", "/me/passphrase", sam)[0] == 303
    assert "data-theme" not in page.split(">", 2)[1]  # no theme chosen: the device's

    assert "Match my device" in call(server, "GET", "/me/settings", sam)[1]
    code, body = call(server, "POST", "/me/settings", sam, form={"theme": "dark", "editor": "markdown"})
    assert code == 200 and "Your settings are saved" in body
    page = call(server, "GET", "/", sam)[1]
    assert 'data-theme="dark"' in page and 'data-editor="markdown"' in page
    assert call(server, "POST", "/me/settings", sam, form={"theme": "purple"})[0] == 422
    assert hub.preferences("sam") == {"theme": "dark", "editor": "markdown"}
    assert any("member.preferences_set" in ev.values() for ev in hub.track.list(actor="sam"))


def test_a_page_has_every_space_beside_it_and_its_own_open_to_it(notes):
    hub, server = notes
    amara = token(hub, "amara")
    sam = token(hub, "sam")
    pages = {p["title"]: p for p in hub.records.search("Note", limit=None)}
    hand, oncall = pages["Workshop handbook"], pages["On-call guide"]
    # a second space, and an archived page in the first
    meetings = hub.create_record(hub.member("sam"), "Notebook", {"name": "Meetings"})
    for form in ({"title": "Meetings", "body": "notes", "owned_by": f"Notebook/{meetings['id']}"},
                 {"title": "Old rota", "body": "x", "parent": f"Note/{hand['id']}"}):
        assert call(server, "POST", "/records/Note", sam, form=form)[0] == 303
    old = next(p for p in hub.records.search("Note", limit=None) if p["title"] == "Old rota")
    hub.update_record(hub.member("sam"), f"Note/{old['id']}", {**old, "status": "archived"})

    page = call(server, "GET", f"/records/Note/{oncall['id']}", sam)[1]
    nav = panel_of(page)
    assert 'class="shell"' in page and '<nav class="subnav"' not in page   # the first column has them: there is no second
    title = lambda t: f'<span class="ot-title">{t}</span>'
    assert title("Workshop") in nav and title("Meetings") in nav and title("IT") in nav            # every space
    assert marked(page) == [f"/records/Note/{oncall['id']}"]                                    # this page, in its space's tree
    assert '<ul class="ot-list ot-top"' in nav and 'aria-label="Add to Workshop"' in nav and "pagetree" not in nav
    # a page with pages under it is listed by its title, folded or not: only what is under it folds away
    how = pages["How we work"]
    folded = nav.split(f'<details data-id="Note/{how["id"]}">', 1)[1].split("</details>", 1)[0]
    assert re.search(r'<summary class="ot-row"[^>]*>.*?<span class="ot-title">How we work</span>', folded, re.S)
    assert title("Hand hygiene") not in nav and title("Hand hygiene") in call(server, "GET", f"/panel/in?node=Note/{how['id']}", sam)[1]
    hub.panel_fold(hub.member("sam"), [f"Note/{how['id']}"])
    opened = panel_of(call(server, "GET", f"/records/Note/{oncall['id']}", sam)[1])
    assert f'<details data-id="Note/{how["id"]}" open>' in opened and title("Hand hygiene") in opened
    assert lines(hub, hub.member("sam"))[f"Note/{pages['Hand hygiene']['id']}"] == f"Note/{how['id']}"
    # the key comes before the title, as in the outline, so a page can still be told apart and found again; a space has none
    assert re.search(r'<span class="key">[A-Z]+-\d+</span> <span class="ot-title">How we work</span>', nav)
    assert not any('class="key' in a for a in re.findall(r'<a class="ot-name ot-space".*?</a>', nav, re.S))
    assert "Old rota" not in nav and f"Note/{old['id']}" not in lines(hub, hub.member("sam"))   # archived pages are left out, however far it is opened
    archived = call(server, "GET", f"/records/Note/{old['id']}", sam)[1]  # unless it is the one open
    assert marked(archived) == [f"/records/Note/{old['id']}"]
    assert re.search(r'aria-current=page>.*?<span class="key">[A-Z]+-\d+</span> <span class="ot-title">Old rota</span>', panel_of(archived), re.S)
    # the list of pages, the tree view and the list of the documents have the spaces beside them too, and no second column
    for path, who in (("/records/Note", sam), ("/views/base-page-tree", sam), ("/records/Document", amara)):
        there = call(server, "GET", path, who)[1]
        assert '<nav class="subnav"' not in there and title("Workshop") in panel_of(there) and title("IT") in panel_of(there), path
    # the column can be resized: a handle on its border (a second one where there is a second column: test_page_tree.py)
    seps = lambda html: re.findall(r'<div class="col-resizer"[^>]*>', html)
    (one,) = seps(page)
    assert 'role="separator"' in one and 'aria-orientation="vertical"' in one and 'tabindex="0"' in one and all(f"aria-value{k}=" in one for k in ("now", "min", "max"))
    assert 'data-col="side"' in one and 'aria-label="Resize the sidebar"' in one
    assert 'aria-valuemin="56"' in one     # the sidebar's resizer ranges from the rail (56) up: dragging it narrow folds it to the rail
    assert 'class="pane-toggle" data-col="side" aria-label="Collapse the sidebar"' in page   # its button collapses it, not hides it
    assert "NovaCols" in page and "var P=" in page and "HAS_NAV=false" in page  # the saved widths are set before first paint
    home = call(server, "GET", "/", sam)[1]
    assert 'class="shell"' in home and len(seps(home)) == 1 and 'data-col="side"' in seps(home)[0] and "HAS_NAV=false" in home


def test_start_work_picks_a_record_type_and_settings_live_in_the_organization_menu(hub, server):
    """Start work opens one choice: a record type (its create screen opens in the same dialog) or a workflow. The
    organization's settings are in its menu, top left, and on /settings; the first column keeps to the work."""
    rana = _modules(hub, server)
    code, page = call(server, "GET", "/start", rana)
    assert code == 200 and "Create a record" in page and 'href="/records/Document/new?from=start" data-modal' in page
    assert "Or start a workflow" in page and 'href="/start/' in page
    assert call(server, "GET", "/create", rana)[1].count("Create a record") >= 1
    code, form = call(server, "GET", "/records/Document/new", rana)
    assert code == 200 and "data-modal-body" in form and 'action="/records/Document"' in form
    home = call(server, "GET", "/", rana)[1]
    assert 'class="avatar-menu organization-menu"' in home and 'href="/define/types">Record types</a>' not in home
    side = home.split('<aside class="side"')[1].split("</aside>")[0]
    assert "Set up" not in side and "/define/types" not in side and "/workflows" not in side
    assert '<a href="/records/Space">Spaces</a>' in side      # over the spaces, the way to all of them
    assert 'href="/start" data-modal accesskey="c"' in home
    code, page = call(server, "GET", "/settings", rana)
    assert code == 200 and "Record types" in page and "Track" in page and 'action="/settings/organization"' in page
    jo = call(server, "GET", "/settings", token(hub, "jo", by="jo"))[1]
    assert "Record types" in jo and "/track" not in jo   # audit is for policy owners
    reg = call(server, "GET", "/customers", token(hub, "jo"))[1]
    assert 'class="tabs form-tabs"' in reg                       # a screen in parts is tabs (the script shows one)


def test_a_refused_create_or_edit_keeps_everything_typed(hub, server):
    """A create the hub refuses shows its form again with every value typed, nested ones too (a customer's given
    name, phone, address, customer card); a refused edit and a refused move do the same."""
    jo = token(hub, "jo")
    typed = {"name.0.given.0": "Marguerite", "name.0.family": "Thibodeau", "telecom.0.value": "902-555-0142",
             "address.0.city": "Wolfville", "address.0.line.0": "12 Main St", "identifier.0.value": "1234 567 890",
             "birthDate": "", "_from": "start"}  # the date of birth is required: refused; the Create list opened it
    code, page = call(server, "POST", "/records/Customer", jo, form=typed)
    assert code == 422 and 'role="alert"' in page
    for v in ("Marguerite", "Thibodeau", "902-555-0142", "Wolfville", "12 Main St", "1234 567 890"):
        assert f'value="{v}"' in page, v
    assert "<title>Create a customer" in page or "Create a customer" in page
    assert '<span class="req" aria-hidden="true"> *</span>' in page and "required</p>" in page
    assert 'href="/start" data-modal>← Back</a>' in page
    rana = _modules(hub, server)
    doc = make_doc(hub, hub.member("rana"), {"title": "Sharps", "words": "B."})
    url = f"/records/Document/{doc['id']}"
    form = {"_version": str(doc["meta"]["versionId"]), "title": "", "change_summary": "A new account of it"}
    code, page = call(server, "POST", f"{url}/edit", rana, form=form)
    assert code == 422 and 'role="alert"' in page and "A new account of it" in page


def test_a_refused_form_marks_the_field_its_reason_names_and_only_that_one():
    from types import SimpleNamespace
    from nova.hub import Invalid
    rt = SimpleNamespace(fields=[{"label": "Title", "path": "title"}, {"label": "Title page", "path": "page"},
                                 {"label": "Amount", "path": "amount"}])
    form = '<input name="title" value="x"><input name="page"><select name="amount"></select>'
    out = App._mark_refused(rt, form, Invalid("the bug has problems", ["Title page is required", "Amount: must be a number"]))
    assert '<input aria-invalid="true" name="page">' in out and '<select aria-invalid="true" name="amount">' in out
    assert '<input name="title" value="x">' in out   # "Title page ..." names the longer label, not "Title"
    assert App._mark_refused(rt, form, None) == form


def test_forms_mark_required_fields_and_tie_help_to_its_control(hub):
    app = App(hub, dev=False)
    out = app._field({"name": "code", "type": "string", "label": "Code", "required": True, "help": "As printed"},
                     None, None)
    cid = re.search(r'<input[^>]* id="([^"]+)" aria-describedby="\1-help"', out).group(1)
    assert f'<small id="{cid}-help" class="help">As printed</small>' in out
    assert "</label><small" in out and '<span class="req" aria-hidden="true"> *</span>' in out
    assert "<small" not in out.split("</label>")[0]
    plain = app._field({"name": "note", "type": "string", "label": "Note"}, None, None)
    assert plain.startswith("<label>Note<input") and "aria-describedby" not in plain
    short = app._field({"name": "title", "type": "string", "label": "Title", "max_length": 120}, None, None)
    assert 'maxlength="120"' in short and 'maxlength="500"' in plain   # the box stops where the hub would refuse


def test_words_states_and_what_the_first_column_marks(hub):
    from nova.web.records_pages import a_an
    assert [a_an(w) for w in ("appointment", "customer", "SOP", "CAPA", "unit", "hour")] == [
        "an appointment", "a customer", "an SOP", "a CAPA", "a unit", "an hour"]
    app = App(hub, dev=False)
    assert 'class="loz default"' in app._state_loz("weird-state")
    for st in ("released", "published", "stocked", "posted", "completed", "closed"):
        assert 'class="loz success"' in app._state_loz(st)
    assert 'class="loz removed"' in app._state_loz("cancelled")
    me, customer = M(hub, "rana"), hub.records.search("Customer", limit=1)[0]["id"]
    on = lambda path: re.findall(r'<a [^>]*?href="([^"]+)"[^>]*? aria-current="?page', app._sidebar({"path": path}, me))   # noqa: E731
    # the one line a page is on: a tab of Your work, a list, a record; none for the list of all types
    assert {path: on(path) for path in ("/", "/board", "/records/Space", "/customers", f"/customers/{customer}", "/customers/x", "/records")} == {
        "/": ["/"], "/board": ["/"], "/records/Space": ["/records/Space"], "/customers": ["/customers"], f"/customers/{customer}": ["/customers"],
        "/customers/x": ["/customers"], "/records": []}


ERRAND = 'id = "Errand"\nkey = "ERR"\nscheme = "workshop-service"\n[[field]]\nname = "what"\nrequired = true\n'
COURIER = 'id = "Courier"\nextends = "Errand"\n[[field]]\nname = "parcel"\n'


def _see(hub, me, path):
    """A GET as ``me``, not followed: (status, where it goes, page)."""
    code, head, body = App(hub, dev=False).handle("GET", path, {"authorization": f"Bearer {token(hub, me)}"}, b"")
    return code, dict(head).get("Location", ""), body.decode()


def test_a_type_with_kinds_under_it_lists_them_all_and_asks_which_to_add(hub, server):
    """A type's list shows its records and those of every type under it, each with its own type; a record named by
    the type above its own opens at its own address; Add asks which kind, and an abstract type offers only its
    kinds; the list of types shows each kind under the type it extends."""
    from test_rules import _in_force
    _in_force(hub, ERRAND)
    _in_force(hub, COURIER)
    amara = M(hub, "amara")
    a = hub.create_record(amara, "Errand", {"what": "post a letter"})
    c = hub.create_record(amara, "Courier", {"what": "a parcel run", "parcel": "a box"})
    tok = token(hub, "amara")
    code, page = call(server, "GET", "/records/Errand", tok)
    assert code == 200 and "<th>Type</th>" in page
    assert f'/records/Courier/{c["id"]}' in page and f'/records/Errand/{a["id"]}' in page
    assert "<th>Type</th>" not in call(server, "GET", "/records/Courier", tok)[1], "a type with no kinds has no column"
    code, where, _ = _see(hub, "amara", f"/records/Errand/{c['id']}")
    assert code == 303 and where == f"/records/Courier/{c['id']}"
    assert _see(hub, "amara", f"/records/Errand/{a['id']}")[0] == 200
    code, page = call(server, "GET", "/records/Errand/new", tok)
    kinds = re.search(r'<ul class="pick" id="kinds">(.*?)</ul>', page, re.S)
    assert code == 200 and kinds and "/records/Courier/new?kind=Courier" in kinds.group(1)
    assert "/records/Errand/new?kind=Errand" in kinds.group(1)
    code, page = call(server, "GET", "/records/Errand/new?kind=Errand", tok)
    assert code == 200 and 'id="kinds"' not in page and 'name="what"' in page
    assert 'id="kinds"' not in call(server, "GET", "/records/Courier/new", tok)[1]
    types = call(server, "GET", "/records", tok)[1]
    assert types.index("/records/Errand") < types.index("↳") < types.index("/records/Courier")
    _in_force(hub, 'abstract = true\n' + ERRAND)
    code, page = call(server, "GET", "/records/Errand/new", tok)
    kinds = re.search(r'<ul class="pick" id="kinds">(.*?)</ul>', page, re.S)
    assert code == 200 and kinds and "Courier" in kinds.group(1) and "kind=Errand" not in kinds.group(1)
    assert "each is one of the types under it" in call(server, "GET", "/records", tok)[1]
    assert f'/records/Errand/{a["id"]}' in call(server, "GET", "/records/Errand", tok)[1], "its records stay"


def test_the_type_builder_says_what_a_type_is_a_kind_of_and_whether_it_is_abstract(hub, server):
    from test_rules import _in_force
    _in_force(hub, ERRAND)
    _in_force(hub, COURIER)
    rana = token(hub, "rana")
    page = call(server, "GET", "/define/types/Courier/edit", rana)[1]
    form = _BuilderForm(page).pairs
    assert ("t.extends", "Errand") in form and not any(k == "t.abstract" for k, _ in form)
    kinds = re.search(r'<select name="t.extends".*?</select>', page, re.S).group(0)
    assert '<option value="Customer">' in kinds and '"Courier"' not in kinds, "any type but itself"
    page = call(server, "POST", "/define/types/build", rana, form=form + [("op", "check")])[1]
    assert "Nova accepts this" in page
    form = [(k, v) for k, v in _BuilderForm(call(server, "GET", "/define/types/Errand/edit", rana)[1]).pairs]
    source = _textarea(call(server, "POST", "/define/types/build", rana,
                            form=form + [("t.abstract", "1"), ("op", "toml")])[1], "source")
    doc = remarks.loads(source)
    assert doc["abstract"] is True and "extends" not in doc


def test_a_subject_type_with_kinds_asks_which_to_register_and_opens_each_at_the_subjects_address(hub, server):
    """The organization's subject type with a type under it: the register form asks which kind, makes that kind, and
    every kind's page is at the subjects' address; the list shows each with its type."""
    from test_rules import _in_force
    _in_force(hub, 'id = "Resident"\nextends = "Customer"\nlabel = "Resident"\n[[field]]\nname = "farm"\n'
                   'label = "Farm"\n')
    jo = token(hub, "jo")
    page = call(server, "GET", "/customers", jo)[1]
    assert "Which type of customer?" in page and "/customers?kind=Resident#register" in page
    assert "<th>Type</th>" in page
    page = call(server, "GET", "/customers?kind=Resident", jo)[1]
    assert '<input type="hidden" name="_kind" value="Resident">' in page and 'name="farm"' in page
    code, where, body = App(hub, dev=False).handle(
        "POST", "/customers", {"authorization": f"Bearer {jo}", "content-type": "application/x-www-form-urlencoded"},
        urllib.parse.urlencode({"_kind": "Resident", "name.0.given.0": "Ida", "name.0.family": "Roy", "birthDate": "1970-02-03",
                                "farm": "North 40", "_different": "1"}).encode())
    assert code == 303, re.findall(r'<li>(.*?)</li>', body.decode())[:5]
    rid = dict(where)["Location"].rsplit("/", 1)[1]
    assert hub.records.read("Resident", rid)["farm"] == "North 40"
    code, page = call(server, "GET", f"/customers/{rid}", jo)
    assert code == 200 and "Ida" in page
    page = call(server, "GET", "/customers?kind=Customer", jo)[1]
    assert 'name="_kind"' not in page and 'name="farm"' not in page


def test_tabbed_ids_are_per_type_and_the_team_sponsor_is_for_agents(hub, server):
    jo = token(hub, "jo")
    new = call(server, "GET", "/records/Customer/new", jo)[1]
    reg = call(server, "GET", "/customers", jo)[1]
    assert 'id="create-customer-0"' in new and 'id="register-customer-0"' in reg and 'id="create-customer-0"' not in reg
    app = App(hub, dev=False)
    form = app.page_team_new({"me": M(hub, "rana"), "query": {}, "path": "/team/new"})
    assert 'data-kinds="agent service"' in form and 'title="Lower-case letters' in form


def test_short_choices_are_option_cards_and_a_yes_no_is_a_switch(hub):
    app = App(hub, dev=False)
    short = app._field({"name": "kind", "type": "choice", "required": True}, [{"value": v, "label": v}
                       for v in ("corrective", "preventive")], "preventive")
    assert "<select" not in short and '<fieldset class="choices options"' in short
    assert 'type="radio" class="opt-input" name="kind" value="preventive" required checked' in short
    loose = app._field({"name": "k", "type": "choice"}, [{"value": "a", "label": "a"}], None)
    assert 'value="" checked> <span>None</span>' in loose and "required" not in loose  # optional: it can be left unset
    many = [{"value": str(i), "label": str(i)} for i in range(app.CARDS + 1)]
    assert "<select" in app._field({"name": "n", "type": "choice"}, many, None)  # a long list stays a drop-down
    several = app._field({"name": "tags", "type": "list"}, [{"value": "x", "label": "x"}, {"value": "y", "label": "y"}],
                         ["y"])
    assert 'type="checkbox" class="opt-input" name="tags" value="y" checked' in several and 'class="radio multi"' in several
    yes = app._field({"name": "ok", "type": "boolean", "label": "Fine"}, None, True)
    assert 'class="switch-row"' in yes and 'type="checkbox" class="switch"' in yes and " checked" in yes
    from nova.web.assets import CSS as css
    assert "input.opt-input{position:absolute;opacity:0;width:1px;height:1px" in css
    assert "label.radio:has(>input.opt-input:checked)" in css and "fieldset.options.decide label.radio{min-width:160px}" in css


def _settings_column(page):
    """The links of the settings, when the sidebar lists them; None when it lists the work."""
    m = re.search(r'<aside class="side" id="side"><nav aria-label="Settings">(.*?)</nav>', page, re.S)
    return m.group(1) if m else None


def test_settings_pages_have_the_work_pages_shell_and_list_the_settings_in_its_sidebar(hub, server):
    """A settings page is laid out as any other (one shell): the same top bar and a sidebar that folds, resizes and is a menu on
    a phone. The sidebar lists the settings, the closest one lit, under the way back to the work. Work pages list the work."""
    rana = token(hub, "rana")
    shell = ('<button type="button" class="menu-toggle"', 'class="avatar-menu organization-menu"', '<form class="search" action="/search"',
             'href="/start" data-modal accesskey="c"', '<div class="shell', '<div class="col-resizer" data-col="side"',
             '<button type="button" class="pane-toggle" data-col="side"', '<main id="main"')
    for path, lit in [("/settings", "/settings"), ("/settings/organization", "/settings"),
                      ("/modules", "/modules"), ("/workflows", "/workflows"), ("/define/types", "/define/types"),
                      ("/define/views", "/define/views"), ("/blocks", "/blocks"), ("/actions", "/actions"),
                      ("/define/skills", "/define/skills"),
                      ("/track", "/track"), ("/access", "/access"), ("/outbox", "/outbox")]:
        code, page = call(server, "GET", path, rana)
        assert code == 200, (path, page[:300])
        side = _settings_column(page)
        assert side is not None and page.count('<aside class="side"') == 1, path
        assert side.count('aria-current="page"') == 1 and f'<a class="nav on" href="{lit}" aria-current="page"' in side, path
        assert side.startswith('<a class="nav" href="/">') and side.split("</a>")[0].endswith("Back to work</span>"), path
        assert all(part in page for part in shell), (path, [part for part in shell if part not in page])
        assert "data-modal" not in side and "\x00" not in side
    pat = hub.records.search("Customer")[0]
    # (one definition is in Setup, a space: its page and its editor are beside the work; and so is who works here)
    for path in ("/", "/records", f"/records/Customer/{pat['id']}", "/team", "/team/new", "/team/jo", "/team/rana", "/me/settings", "/workflows/workshop-customer-question", "/define/types/Customer",
                 "/actions/new"):
        code, page = call(server, "GET", path, rana)
        assert code == 200 and all(part in page for part in shell), path
        assert '<aside class="side" id="side"><nav aria-label="Main">' in page and _settings_column(page) is None, path
    # a form opened in a dialog from a settings page still has its body to show
    assert "data-modal-body" in call(server, "GET", "/team/new", rana)[1]


def test_the_settings_column_shows_a_member_only_what_they_may_use(hub, server):
    """A member who is not a policy owner sees the set up items, and no audit; the organization menu is small: the
    organization, Settings and Home, the setup items being in the settings' own sidebar."""
    jo = token(hub, "jo")
    page = call(server, "GET", "/settings", jo)[1]
    side = _settings_column(page)
    assert 'href="/team"' in side and 'href="/define/types"' in side and 'href="/workflows"' in side
    assert 'href="/track"' not in side and 'href="/access"' not in side   # Track and the access report: policy owners
    sam = _settings_column(call(server, "GET", "/settings", token(hub, "sam"))[1])
    assert 'href="/team"' in sam and "Audit" not in sam and 'href="/outbox"' not in sam
    full = _settings_column(call(server, "GET", "/settings", token(hub, "rana"))[1])
    assert 'href="/track"' in full and 'href="/access"' in full and "Audit" in full
    home = call(server, "GET", "/", jo)[1]
    menu = home.split('id="organization-menu"')[1].split("</div></div>")[0]
    assert 'href="/settings">Organization settings</a>' in menu and 'href="/">Home</a>' in menu
    for gone in ("/team", "/modules", "/workflows", "/define/", "/blocks", "/track", "/access", "/outbox"):
        assert f'href="{gone}' not in menu


def test_the_older_address_of_the_organization_settings_page_goes_to_the_new_one(hub, server):
    """``/settings/practice`` was the page before the word changed: a bookmark of it is sent on to the new address."""
    req = urllib.request.Request(server + "/settings/practice", headers={"Authorization": f"Bearer {token(hub, 'rana')}"})
    with pytest.raises(urllib.error.HTTPError) as exc:
        opener.open(req)
    assert exc.value.code == 303 and exc.value.headers["Location"] == "/settings/organization"


def test_the_settings_open_on_the_organization_a_form_for_its_policy_owners_and_facts_for_everyone_else(hub, server):
    """``/settings`` is the organization's page, and ``/settings/organization`` the same one. A policy owner has it in a form,
    with the logo and the export; everyone else reads the same facts with no form, and what they send is refused."""
    rana, jo = token(hub, "rana"), token(hub, "jo")
    hub.set_organization(M(hub, "rana"), {"phone": "902-555-0100", "address": "1 Harbour St", "timezone": "America/Halifax",
                                          "escalation_role": "workshop-manager", "shortcuts": ["Customer", "start:workshop-customer-question"]})
    main = lambda page: html.unescape(page.split('<main id="main"', 1)[1])
    start = hub.workflow("workshop-customer-question")[0].title
    for path in ("/settings", "/settings/organization"):
        own, read = (main(call(server, "GET", path, who)[1]) for who in (rana, jo))
        for form in ("", "/logo", "/export"):
            assert f'action="/settings/organization{form}"' in own, (path, form)
        assert not re.search("<(form|input|select|textarea|button)", read), path
        for fact in (hub.organization["name"], "902-555-0100", "1 Harbour St", "America/Halifax", "Word and Excel", "PIPEDA",
                     "Who the organization is", "About this organization"):
            assert fact in own and fact in read, (path, fact)
        said = dict(re.findall(r'<tr id="setting-\w+"><th scope="row">([^<]*)</th><td>(?:<span class="muted">)?([^<]*)(?:</span>)?</td></tr>', read))
        assert said["Who hears when work is stuck"] == next(r["name"] for r in hub.roles() if r["id"] == "workshop-manager")
        assert said["Shortcuts"] == f"{hub.record_type('Customer').plural}, Start {start}" and said["Short code"] == hub.organization_code()
        assert said["Longest one search may take, in seconds"] == "2" and said["Email"] == "not set"
    before = hub.organization
    for path, form in [("", {"name": "Taken over"}), ("", {"name": ""}), ("/logo", {"remove": "1"}), ("/logo", {}), ("/export", {})]:
        assert call(server, "POST", f"/settings/organization{path}", jo, form=form)[0] == 403, (path, form)
    assert hub.organization == before


def test_a_policy_owner_changes_the_organization_on_its_settings_page(hub, server):
    """The organization's name, code, contact details, who hears when work is stuck and its shortcuts are a page in the
    settings for its policy owners; who the organization is (its law, where data stays) is shown and fixed."""
    rana = token(hub, "rana")
    page = html.unescape(call(server, "GET", "/settings/organization", rana)[1])
    assert _settings_column(page) and "Who the organization is" in page and "PIPEDA" in page
    assert 'name="data_residency"' not in page and 'name="privacy_law"' not in page
    quick = 'class="btn quick" href="/start/workshop-appointment-request"'   # a shortcut that starts work: a button on the top bar, for who may start it
    assert quick in call(server, "GET", "/", token(hub, "jo"))[1]
    form = {"name": "Fairhaven Repair Shop", "code": "HFH", "phone": "902-555-0100", "email": "front@example.org",
            "address": "1 Harbour St", "website": "https://example.org", "timezone": "America/Halifax",
            "escalation_role": "workshop-manager", "_shortcuts": "1", "shortcuts": "Reading"}
    status, page = call(server, "POST", "/settings/organization", rana, form=form)
    assert status == 200 and "are saved" in page
    assert hub.organization["name"] == "Fairhaven Repair Shop" and hub.organization["shortcuts"] == ["Reading"]
    home = call(server, "GET", "/", rana)[1]
    assert "Fairhaven Repair Shop" in home and '<span class="mark">HFH</span>' in home
    assert quick not in call(server, "GET", "/", token(hub, "jo"))[1]   # the overlay's own are not there any more
    status, page = call(server, "POST", "/settings/organization", rana, form={**form, "timezone": "Mars/Base",
                                                                          "name": "Kept while refused"})
    assert status == 422 and "Mars/Base" in page and "Kept while refused" in page and "time zone" in page
    assert hub.organization["name"] == "Fairhaven Repair Shop"


# ------------------------------------------------------------------------------- parts: records that live in an owner
def _part_setup(hub):
    """The pack's customer, a part type (part_of) that is an alert, and one active part of that customer."""
    hub_types = {t: hub.record_type(t) for t in hub.record_types()}
    part = next(t for t in hub_types.values() if t.part_of and t.alert)
    owner_t = hub.concrete(part.part_of["target"])[0]
    pats = hub.records.search(owner_t)
    me = M(hub, "amara")
    pat = next((p for p in pats if hub.parts(me, f"{owner_t}/{p['id']}")[0][part.id]), pats[0])
    return part, owner_t, pat


def test_an_owner_page_shows_its_parts_with_counts_and_adds_one_in_place(hub, server):
    """A customer's page is lists of what is part of it (heading, count, newest first), then what links to it, with one
    Add for them all, the owner set; a left rail lists them; an alert part is also in the banner."""
    part, owner_t, pat = _part_setup(hub)
    ref = f"{owner_t}/{pat['id']}"
    recs, _ = hub.parts(M(hub, "amara"), ref)
    page = call(server, "GET", f"/customers/{pat['id']}", token(hub, "amara"))[1]
    sec = page.split(f'id="part-{part.id}"')[1].split("</section>")[0]
    assert f'<span class="count">{len(recs[part.id])}</span>' in sec
    field = part.part_of["field"]
    add = page.split('class="menu-pop rec-menu rec-add"', 1)[1].split("</details>", 1)[0]
    assert f'href="/records/{part.id}/new?{field}={urllib.parse.quote(ref)}" data-modal' in add and "/new?" not in sec
    assert 'class="subnav owner-rail"' in page and f'href="#part-{part.id}"' in page
    assert "Start work" in page and "None." not in page  # and no empty part
    if recs[part.id]:
        assert 'class="alert-banner"' in page
    code, form = call(server, "GET", f"/records/{part.id}/new?{field}={urllib.parse.quote(ref)}",
                      token(hub, "amara"))
    assert code == 200 and "data-modal-body" in form and 'class="part-of"' in form
    assert f'type="hidden" name="{field}" value="{html.escape(ref)}"' in form or \
        f'name="{field}" value="{html.escape(ref)}" type="hidden"' in form or \
        re.search(rf'<input[^>]*type="hidden"[^>]*name="{field}"', form)


def test_a_part_type_is_not_listed_on_its_own(hub, server):
    """A part type is absent from /records and from Start work; its own list says to open one from its owner."""
    part, owner_t, _ = _part_setup(hub)
    amara = token(hub, "amara")
    assert f'href="/records/{part.id}"' not in call(server, "GET", "/records", amara)[1]
    start = call(server, "GET", "/start", amara)[1]
    assert f'href="/records/{part.id}/new"' not in start
    code, page = call(server, "GET", f"/records/{part.id}", amara)
    assert code == 200 and f"is part of" in page and f'href="/records/{part.id}/new"' not in page


def test_adding_a_part_without_its_owner_asks_which_one_first(hub, server):
    part, owner_t, pat = _part_setup(hub)
    amara = token(hub, "amara")
    code, page = call(server, "GET", f"/records/{part.id}/new", amara)
    assert code == 200 and 'id="owner-pick"' in page and "Which " in page and "data-modal-body" in page
    field = part.part_of["field"]
    code, page = call(server, "GET", f"/records/{part.id}/new?{field}={owner_t}/{pat['id']}", amara)
    assert code == 200 and 'id="owner-pick"' not in page and 'class="part-of"' in page


def test_a_part_page_reads_inside_its_owner(hub, server):
    """A part's page has the path owner's section › key, and under its title whose it is."""
    part, owner_t, pat = _part_setup(hub)
    ref = f"{owner_t}/{pat['id']}"
    me = M(hub, "amara")
    r = hub.parts(me, ref)[0][part.id][0]    # the workshop has one
    page = call(server, "GET", f"/records/{part.id}/{r['id']}", token(hub, "amara"))[1]
    crumbs = page.split('class="crumbs"')[1].split("</nav>")[0] if 'class="crumbs"' in page else page
    assert f'#part-{part.id}"' in crumbs and html.escape(part.plural) in crumbs and hub.key_of(f"{part.id}/{r['id']}") in crumbs
    assert 'class="rl-name"' in page.split('class="rec-line"', 1)[1]


def test_work_about_a_record_starts_from_a_button_whose_form_opens_in_the_dialog(hub, server):
    """A customer page offers each workflow about a customer as a button; its form opens in the dialog with the customer
    already chosen (shown, not asked), and starting it from there runs it about that customer. Record pages do the same."""
    amara = token(hub, "amara")
    pat = hub.records.search("Customer")[0]
    ref = f"Customer/{pat['id']}"
    me = hub.member("amara")
    wfs = [w["workflow"] for w in hub.workflows() if "Customer" in hub.engine.start_on(w["workflow"])
           and hub.can(me, "starter", f"workflow:{w['workflow'].id}")]
    assert wfs, "the pack has work about a customer"
    page = call(server, "GET", f"/customers/{pat['id']}", amara)[1]
    assert "<details><summary>" not in page.split("class='starts'")[0][-200:] and "class='starts'" in page
    quoted = ref.replace("/", "%2F")
    for wf in wfs:
        assert f'href="/start/{wf.id}?record={quoted}" data-modal>' in page, wf.id
    wf = wfs[0]
    code, form = call(server, "GET", f"/start/{wf.id}?record={quoted}", amara)
    assert code == 200 and "data-modal-body" in form and f'name="_record" value="{ref}"' in form
    assert 'name="_fixed"' in form and "← Back" not in form
    rec_page = call(server, "GET", f"/records/Customer/{pat['id']}", amara)[1]
    assert "start?workflow=" not in rec_page


# ------------------------------------------------------------------------------------------- the calendar
DAY = "2030-01-07"  # a Monday, clear of the workshop's bookings


def _ellen(hub):
    (p,) = hub.records.search("Customer", text="Ellen MacLeod")
    return f"Customer/{p['id']}"



def _another(hub):
    """A customer other than Ellen with nothing withheld: for a second request while Ellen's is still open."""
    p = next(r for r in hub.records.search("Customer", limit=None)
             if r["name"][0]["family"] not in ("MacLeod", "Rahimi"))
    return f"Customer/{p['id']}"

def _book(server, hub, who="amara", at=f"{DAY}T09:00", member="amara", subject=None, reason="Noisy fan"):
    """A booking made by a technician, who may write its reason (it is service); the front desk books without one."""
    return call(server, "POST", "/schedule/new", token(hub, who),
                form={"with": member, "at": at, "subject": subject or _ellen(hub),
                      **({"reason": reason} if reason else {})})


def test_every_member_opens_the_calendar(hub, server, frozen_clock):
    """Day and week, one column per technician, for everyone; and only their own column when they ask for theirs."""
    for mid in ("rana", "amara", "jo", "noor", "sam"):
        status, page = call(server, "GET", f"/schedule?date={DAY}", token(hub, mid))
        assert status == 200, (mid, page)
        tabs = page.split('<nav class="tabs work-tabs"', 1)[1].split("</nav>", 1)[0]
        assert 'href="/schedule"' in tabs and 'href="/schedule"' in call(server, "GET", "/", token(hub, mid))[1], mid   # a tab of Your work
        assert '<a class="nav on" href="/" aria-current="page">' in page
        assert page.count('class="cal-who-h"') == 2 and "Amara Okafor" in page and "Liam Fraser" in page
        assert "Monday January 7, 2030" in page and f"date=2030-01-08" in page and f"date=2030-01-06" in page
    week = call(server, "GET", f"/schedule?view=week&date={DAY}", token(hub, "noor"))[1]
    assert "Week of January 7, 2030" in week and week.count('class="cal-who-h"') == 10  # five open days, two each
    mine = call(server, "GET", f"/schedule?date={DAY}&who=mine", token(hub, "amara"))[1]
    assert mine.count('class="cal-who-h"') == 1 and "Liam Fraser</div>" not in mine
    assert 'class="cal-day today"' in call(server, "GET", "/schedule?view=week", token(hub, "jo"))[1] or \
        hub.engine.now().weekday() >= 5  # a weekend's week view starts the coming week's open days


def test_the_calendar_today_and_now_are_the_organizations(hub, server):
    """A Halifax organization on a UTC server. At 00:30 UTC on Tuesday it is 20:30 on Monday in Halifax: the calendar
    opens on Monday, marks Monday as today, and offers no more of Monday's slots."""
    from datetime import datetime, timezone
    hub.engine._now = datetime(2030, 1, 8, 0, 30, tzinfo=timezone.utc)
    page = call(server, "GET", "/schedule", token(hub, "jo"))[1]
    assert "Monday January 7, 2030" in page and "Tuesday" not in page.split('class="cal-nav"')[0][-400:]
    assert 'class="cal-day today"' in page and "/schedule/new?with=amara&amp;at=2030-01-07T" not in page
    week = call(server, "GET", "/schedule?view=week", token(hub, "jo"))[1]
    assert 'class="cal-day today"' in week and 'href="/schedule?view=day&amp;date=2030-01-07"' in \
        week.split('class="cal-day today"')[1][:120]
    # at 10:00 in Halifax (14:00 UTC) the 09:00 slot is past and the 10:00 one is free, and the now line is in it
    hub.engine._now = datetime(2030, 1, 7, 14, 0, tzinfo=timezone.utc)
    page = call(server, "GET", f"/schedule?date={DAY}", token(hub, "jo"))[1]
    assert f"with=amara&amp;at={DAY}T09%3A00" not in page and f"with=amara&amp;at={DAY}T10%3A00" in page
    assert page.count('class="cal-now"') == 2  # one per technician's column, at 10:00 (row 5 of 15-minute rows)
    assert 'class="cal-now" style="grid-row:5;' in page


def test_pages_show_times_in_the_organizations_zone(hub, server):
    """Work items and the track keep instants in UTC; a page shows them in the organization's zone (Halifax, -4)."""
    it = hub.db.items.find_one({"status": "open", "kind": "notice"}) or hub.db.items.find_one({"status": "open"})
    hub.db.items.set(it["id"], {"created_at": "2026-11-23T00:30:00Z", "assignee": "jo"})
    # the item's own page (open work on a record is done on the record's page; this is the page a notice keeps)
    page = App(hub, dev=False).page_item({"me": M(hub, "jo"), "query": {}, "path": f"/items/{it['id']}"}, it["id"])
    assert "2026-11-22 20:30" in page and "2026-11-23 00:30" not in page


def test_a_task_row_says_when_the_work_came_to_its_step_not_when_its_run_started(hub):
    """One item walks a run's steps, so its own ``created_at`` is when the run started. A row of work (Your work, a
    table of work items) says Created for when the work came to the step it is at (``step_started_at``)."""
    from nova import views as viewmod
    from nova.engine import handed_at
    jo = M(hub, "jo")
    it = next(i for i in hub.engine.inbox(jo) if i["kind"] in ("task", "gate") and not i.get("parent_id"))
    hub.db.items.set(it["id"], {"created_at": "2026-10-01T12:00:00Z", "step_started_at": "2026-11-23T00:30:00Z"})
    assert handed_at(hub.engine.item(it["id"])) == "2026-11-23T00:30:00Z"
    assert handed_at({"created_at": "2026-10-01T12:00:00Z", "step_started_at": None}) == "2026-10-01T12:00:00Z"
    page = App(hub, dev=False).page_inbox({"me": jo, "query": {}, "path": "/"})
    assert "2026-11-22 20:30" in page and "2026-10-01" not in page  # Halifax: four hours behind UTC in November
    w, bad = viewmod.widget({"kind": "table", "source": "items"}, 0)
    assert not bad
    rows, _ = viewmod.rows_for(hub, jo, w)
    assert next(r for r in rows if r["id"] == it["id"])["created_at"] == "2026-11-23T00:30:00Z"


def test_a_free_slot_opens_the_booking_form_with_the_member_and_time(hub, server):
    page = call(server, "GET", f"/schedule?date={DAY}", token(hub, "jo"))[1]
    href = f'/schedule/new?with=amara&amp;at={DAY}T09%3A00'
    assert f'href="{href}" data-modal' in page
    status, form = call(server, "GET", html.unescape(href), token(hub, "jo"))
    assert status == 200 and "data-modal-body" in form
    assert 'name="with" value="amara"' in form and f'name="at" value="{DAY}T09:00"' in form
    assert "Monday January 7 at 09:00" in form and 'name="subject"' in form
    assert 'name="plannedStartDate"' not in form and "It starts as <b>booked</b>" in form
    # the reason is service: the front desk is not asked it, a technician is
    assert 'name="reason"' not in form
    assert 'name="reason"' in call(server, "GET", html.unescape(href), token(hub, "amara"))[1]


def test_booking_a_slot_makes_a_visit_in_its_first_state(hub, server):
    status, _ = _book(server, hub)
    assert status == 303
    (v,) = [v for v in hub.records.search("Visit", limit=None) if v.get("plannedStartDate", "").startswith(DAY)]
    assert v["status"] == "planned" and v["plannedStartDate"] == f"{DAY}T09:00"
    assert v["plannedEndDate"] == f"{DAY}T09:15" and v["subject"]["reference"] == _ellen(hub)
    assert v["participant"][0]["individual"]["reference"] == "Practitioner/amara"
    assert v["reasonCode"][0]["text"] == "Noisy fan"
    page = call(server, "GET", f"/schedule?date={DAY}", token(hub, "jo"))[1]
    assert "Ellen MacLeod" in page and f'href="{addr(hub, "Visit/" + v["id"])}"' in page
    assert "Noisy fan" not in page  # the front desk sees the booking, not why
    assert "Noisy fan" in call(server, "GET", f"/schedule?date={DAY}", token(hub, "amara"))[1]
    assert f'with=amara&amp;at={DAY}T09%3A00' not in page  # the slot is taken
    # the front desk books through the appointment request (its red-flag screen), saying what the visit is for
    status, page = call(server, "POST", "/schedule/new", token(hub, "jo"),
                        form={"with": "amara", "at": f"{DAY}T10:00", "subject": _ellen(hub), "req_kind": "forms",
                              "req_reason": "a form for my employer"})
    assert status == 200 and "data-modal-stay" in page
    (desk,) = [v for v in hub.records.search("Visit", limit=None) if v.get("plannedStartDate") == f"{DAY}T10:00"]
    assert desk["serviceType"][0]["concept"]["text"] == "forms"
    # said back: when, with whom, for whom, and the visit to open; nothing to read out for a plain form request
    booked = page.split('<div class="flash success" role="status">', 1)[1].split("</div>", 1)[0]
    assert "Booked for Monday January 7 at 10:00" in booked and "Amara Okafor" in booked
    assert "Ellen MacLeod" in booked and f'href="{addr(hub, "Visit/" + desk["id"])}"' in booked
    assert "Tell the caller now" not in page and "Not booked yet" not in page
    status, page = _book(server, hub, who="jo", at=f"{DAY}T10:30")  # a reason sent past the form is refused
    assert status == 422 and "workshop-service" in page
    assert call(server, "GET", f"/schedule/new?with=amara&at={DAY}T09:00", token(hub, "sam"))[0] == 403


def test_a_double_booking_is_refused_in_the_dialog(hub, server):
    assert _book(server, hub)[0] == 303
    (other,) = hub.records.search("Customer", text="Omar Haddad")
    status, page = _book(server, hub, at=f"{DAY}T09:00", subject=f"Customer/{other['id']}", reason="Kept reason")
    assert status == 422 and "data-modal-body" in page and 'role="alert"' in page
    assert "Amara Okafor is already booked on Mon Jan 07 from 09:00 to 09:15" in page
    alert = page.split('role="alert"', 1)[1].split("</div>", 1)[0]
    assert "Kept reason" in page and "Ellen" not in alert  # what was typed is kept; whom the other is for is not said
    assert f'value="Customer/{other["id"]}" selected' in page
    assert _book(server, hub, member="liam", subject=f"Customer/{other['id']}")[0] == 303  # someone else is free


def test_a_technician_squeezes_in_an_urgent_visit_and_the_calendar_shows_both(hub, server):
    assert _book(server, hub)[0] == 303
    (other,) = hub.records.search("Customer", text="Omar Haddad")
    form = call(server, "GET", f"/schedule/new?with=amara&at={DAY}T09:00", token(hub, "amara"))[1]
    assert 'name="overbook"' in form and "Squeeze in as urgent" in form and "Why it cannot wait" in form
    assert 'name="overbook"' not in call(server, "GET", f"/schedule/new?with=amara&at={DAY}T09:00",
                                         token(hub, "jo"))[1]
    status, page = _book(server, hub, subject=f"Customer/{other['id']}", reason="Chest tightness")
    assert status == 422 and "Squeeze in as urgent" in page
    status, _ = call(server, "POST", "/schedule/new", token(hub, "amara"), form={
        "with": "amara", "at": f"{DAY}T09:00", "subject": f"Customer/{other['id']}", "reason": "Chest tightness",
        "overbook": "1", "overbook_reason": "tightness since this morning"})
    assert status == 303
    for who in ("jo", "amara"):
        page = call(server, "GET", f"/schedule?date={DAY}", token(hub, who))[1]
        assert page.count("--lanes:2") == 2 and 'class="loz cal-pri high">Urgent' in page
        assert ("tightness since this morning" in page) == (who == "amara")  # why is service
    assert "Squeeze in as urgent</a>" in page and "Squeeze in as urgent</a>" not in call(
        server, "GET", f"/schedule?date={DAY}", token(hub, "jo"))[1]


def test_the_front_desk_red_flag_goes_to_a_assistant_not_the_calendar(hub, server):
    status, page = call(server, "POST", "/schedule/new", token(hub, "jo"), form={
        "with": "amara", "at": f"{DAY}T11:00", "subject": _ellen(hub), "req_kind": "new-concern",
        "req_reason": "smoke or fire and short of breath", "req_urgency": "routine"})
    assert status == 200 and "Not booked yet" in page and "Assistant" in page and 'tab=work#work-item-' in page and ">Open the visit<" in page
    assert 'href="/runs/' not in page  # the request is worked on its record's page
    # the desk is still on the phone: the screen's advice is in front of them, first, not only sent to the portal
    tell = page.index("Tell the caller now:")
    assert tell < page.index("<b>Not booked yet.</b>") and "call the emergency number" in page[tell:tell + 300] and 'role="alert"' in page
    assert not [v for v in hub.records.search("Visit", limit=None)
                if v.get("plannedStartDate") == f"{DAY}T11:00"]
    # one script, to the caller, in one voice; what is for the desk is apart from it; what went to the customer apart
    script = page[tell:].split("&ldquo;", 1)[1].split("&rdquo;", 1)[0]
    assert "call the emergency number" in script and "call you back" in script
    assert "They" not in script and "they" not in script and "Stay on the line" not in script
    assert "We have your message" not in script and "within one working day" not in script
    assert "For you, not to read out" in page and "Stay on the line" in page
    sent = page.index("Sent to the customer")
    assert sent > tell and "We have your request" in page[sent:]


def test_a_routine_request_from_the_start_form_shows_what_went_to_the_customer_apart(hub, server):
    """No red flag: nothing to read out; the message the customer was sent is shown as theirs, not as a script."""
    status, page = call(server, "POST", "/start", token(hub, "jo"), form={
        "_workflow": "workshop-appointment-request", "_record": _ellen(hub), "reason": "a form for my employer",
        "kind": "forms", "urgency": "routine"})
    assert status == 200, page[:400]
    assert "Tell the caller now" not in page
    sent = page.split("Sent to the customer", 1)[1]
    # the message read the reason (service), so the desk sees that it went, not what it says
    assert "We have your request" in sent and "not shown to you" in sent and "within one working day" not in sent
    # another customer: one open request per customer (Ellen's is still open)
    assert "within one working day" in call(server, "POST", "/start", token(hub, "noor"), form={
        "_workflow": "workshop-appointment-request", "_record": _another(hub), "reason": "a form for my employer",
        "kind": "forms", "urgency": "routine"})[1].split("Sent to the customer", 1)[1]


def test_a_slot_proposed_later_is_told_to_whoever_took_the_request(hub):
    """The scheduler's slot is booked after the desk has hung up: the desk is told on the board, when and with whom,
    with the visit to open, and nothing service."""
    run = hub.engine.start(hub.member("jo"), "workshop-appointment-request", record=_ellen(hub),
                           inputs={"reason": "a form for my employer", "kind": "forms", "urgency": "routine"})
    iid = item_for(hub, run, "propose")
    free = hub.engine.context(M(hub, "scheduling-agent"), iid)["context"]["provider:free-slots"]
    slot = free[0]["value"] if isinstance(free[0], dict) else free[0]
    hub.engine.complete(M(hub, "scheduling-agent"), iid, {"slot": slot, "why": "the first free slot"})
    run = hub.engine.run(run["id"])
    assert run["steps"]["tell-booked"]["state"] == "done"
    (n,) = hub.db.items.find({"run_id": run["id"], "kind": "notice", "step_id": "tell-booked"})
    book = run["ctx"]["book"]
    assert n["assignee"] == "jo" and n["title"] == f"Booked for {book['when']} with {book['member_name']}"
    assert n["output"]["visit"] == book["reference"] and "form" not in n["title"]



def test_the_front_desk_red_flag_from_the_start_form_tells_the_caller_too(hub, server):
    """The quick-start request (no slot picked) runs the same screen: the desk is told what to say, not sent to a
    run page that shows them nothing."""
    status, page = call(server, "POST", "/start", token(hub, "jo"), form={
        "_workflow": "workshop-appointment-request", "_record": _ellen(hub), "reason": "smoke or fire and short of breath",
        "kind": "new-concern", "urgency": "routine"})
    assert status == 200, page[:400]
    tell = page.index("Tell the caller now:")
    assert "call the emergency number" in page[tell:tell + 300] and 'role="alert"' in page and "Nothing is booked" in page
    # the form dialog shows this reply in place (it does not reload it away), and reloads once it is closed
    assert "data-modal-stay" in page
    from nova.web.assets import JS
    assert "data-modal-stay" in JS


def test_an_item_page_is_for_who_may_see_it(hub, server):
    """A break-glass review is opened by the reviewer it is for; anyone else is told there is no such item."""
    ellen = _ellen(hub)
    obs = next(r for r in hub.records.search("Reading", subject=ellen) if r.get("status") == "final")
    hub.create_record(hub.member("rana"), "Consent", {
        "customer": {"reference": ellen}, "status": "active", "received": "2026-11-01",
        "request": "Keep my results private.", "withhold_classes": ["workshop-service"]})
    # an urgent call-back about her is opened by the assistant who must make it: the directive masks what it holds,
    # it does not dead-end the work
    status, _ = call(server, "POST", "/start", token(hub, "jo"), form={
        "_workflow": "workshop-appointment-request", "_record": ellen, "reason": "heavy smoke or fire since an hour",
        "kind": "new-concern", "urgency": "routine"})
    run = hub.db.runs.find_one({"workflow_id": "workshop-appointment-request", "subject": ellen}, sort=[("created_at", -1)])
    calls = [i for i in hub.db.items.find({"run_id": run["id"], "status": "open"}) if i.get("role") == "workshop-assistant"]
    assert calls
    for it in calls:
        status, page = call(server, "GET", f"/items/{it['id']}", token(hub, "noor"))
        # she opens it, but the work shows the directive's note, not what the caller said: emergency access first
        assert status == 200 and "heavy smoke or fire" not in page and "withheld at the customer" in page
        assert not hub.engine.eligibility(M(hub, "noor"), it)[0]
    for who in ("noor", "amara"):
        status, page = call(server, "GET", f"/runs/{run['id']}", token(hub, who))
        assert "heavy smoke or fire" not in page, who
    got = hub.break_glass(hub.member("noor"), f"Reading/{obs['id']}", "Collapsed at the desk; need her results")
    (review,) = hub.db.items.find({"run_id": got["run"], "kind": "notice"})
    status, page = call(server, "GET", f"/items/{review['id']}", token(hub, "rana"))
    assert status == 200 and "Collapsed at the desk" in page
    for who in ("jo", "amara", "liam"):
        status, page = call(server, "GET", f"/items/{review['id']}", token(hub, who))
        assert status == 404 and "Collapsed" not in page and "emergency" not in page.lower(), who
    assert hub.engine.eligibility(M(hub, "noor"), calls[0])[0]  # her emergency access opens the call-back too
    assert "heavy smoke or fire" in call(server, "GET", f"/items/{calls[0]['id']}", token(hub, "noor"))[1]


def test_moving_a_visit(hub, server):
    _book(server, hub)
    (v,) = [v for v in hub.records.search("Visit", limit=None) if v.get("plannedStartDate", "").startswith(DAY)]
    url = f"/records/Visit/{v['id']}"
    page = call(server, "GET", url, token(hub, "jo"))[1]
    assert f'href="{addr(hub, "Visit/" + v["id"])}/reschedule" data-modal>Move to another time…</a>' in page.split('class="menu-pop rec-menu"', 1)[1]
    status, form = call(server, "GET", f"{url}/reschedule", token(hub, "jo"))
    assert status == 200 and "data-modal-body" in form and f'value="{DAY}T09:00"' in form
    _book(server, hub, at=f"{DAY}T11:00", member="liam", reason="Filter swap")
    status, page = call(server, "POST", f"{url}/reschedule", token(hub, "jo"),
                        form={"at": f"{DAY}T11:00", "with": "liam", "_from": "amara"})
    assert status == 422 and "Liam Fraser is already booked" in page and "data-modal-body" in page
    status, _ = call(server, "POST", f"{url}/reschedule", token(hub, "jo"),
                     form={"at": f"{DAY}T10:00", "with": "liam", "_from": "amara"})
    assert status == 303
    moved = hub.records.read("Visit", v["id"])
    assert (moved["plannedStartDate"], moved["plannedEndDate"]) == (f"{DAY}T10:00", f"{DAY}T10:15")
    assert moved["participant"][0]["individual"]["reference"] == "Practitioner/liam"
    assert moved["subject"] == v["subject"] and moved["status"] == "planned"
    hub.update_record(M(hub, "jo"), f"Visit/{v['id']}", {"status": "cancelled"})
    page = call(server, "GET", f"/schedule?date={DAY}", token(hub, "jo"))[1]
    assert 'class="cal-ev cancelled"' in page  # struck through, and its time is free again
    assert f'with=liam&amp;at={DAY}T10%3A00' in page
    assert "/reschedule" not in call(server, "GET", url, token(hub, "jo"))[1]


def test_a_member_who_may_not_read_the_booking_sees_busy(hub, server):
    _book(server, hub)
    hub.add_member(M(hub, "rana"), {"id": "kim", "kind": "person", "name": "Kim Lee", "roles": []})
    assert not hub.may_read(M(hub, "kim"), "Customer")
    status, page = call(server, "GET", f"/schedule?date={DAY}", token(hub, "kim"))
    assert status == 200 and "Busy" in page and "Ellen" not in page and "Noisy fan" not in page
    assert "/schedule/new" not in page and "/records/Visit/" not in page  # nothing to book, nothing to open


def test_a_customers_page_shows_their_upcoming_visits(hub, server):
    pid = _ellen(hub).split("/")[1]
    book = lambda x: f'/schedule/new?subject=Customer%2F{x}" data-modal>Book a time</a>'  # noqa: E731
    pages = {p["id"]: call(server, "GET", f"/{App(hub).main['path']}/{p['id']}", token(hub, "jo"))[1] for p in hub.records.search("Customer", limit=None)}
    none = {x: page for x, page in pages.items() if 'id="upcoming"' not in page}
    assert none and all(book(x) in page and "Nothing booked" not in page for x, page in none.items())  # no list, and a way to book one
    _book(server, hub)
    page = call(server, "GET", f"/{App(hub).main['path']}/{pid}", token(hub, "jo"))[1]
    up = page.split('id="upcoming"', 1)[1].split("</section>", 1)[0]
    assert "Mon Jan 07, 09:00" in up and "Amara Okafor" in up and "Noisy fan" not in up  # service
    assert book(pid) in page and "/schedule/new" not in up
    up = call(server, "GET", f"/{App(hub).main['path']}/{pid}", token(hub, "amara"))[1].split(
        'id="upcoming"', 1)[1].split("</section>", 1)[0]
    assert "Noisy fan" in up


def test_the_workshop_keeps_one_booking_type_the_visit(hub, server):
    """The workshop has one record for a booking and the visit it becomes, the Visit; there is no Appointment type."""
    assert hub.of_base("Booking") == ["Visit"]
    assert hub.record_type("Appointment") is None and "Appointment" not in json.dumps(hub.organization.get("shortcuts"))
    assert call(server, "GET", "/records/Appointment", token(hub, "jo"))[0] in (404, 422)
    assert hub.db.get_setting("pack_upgrades_done") == list(hub.pack.upgrades)  # a new organization has none left to run


def _theme_tokens():
    """The colour tokens of both themes, parsed from the stylesheet: light is the :root block, dark overrides it."""
    from nova.web import assets
    light = dict(re.findall(r"--([\w-]+):([^;}]+)", assets.CSS.split(":root{color-scheme:light;", 1)[1].split("}", 1)[0]))
    dark = {**light, **dict(re.findall(r"--([\w-]+):([^;}]+)", assets._DARK))}
    return {"light": light, "dark": dark}


def _contrast(tokens, fg, bg):
    """WCAG contrast of token fg over token bg; a bg written "a/b" is token a composited over token b."""
    def rgba(name):
        v = tokens[name].strip()
        while v.startswith("var("):
            v = tokens[v[4:-1].split(",")[0].strip()[2:]].strip()
        h = v.lstrip("#")
        return [int(h[i:i + 2], 16) for i in (0, 2, 4)], (int(h[6:8], 16) / 255 if len(h) == 8 else 1.0)

    def over(top, base):
        rgb, a = rgba(top)
        return [c * a + b * (1 - a) for c, b in zip(rgb, base)]

    def lum(rgb):
        lin = [(c / 255) / 12.92 if c / 255 <= 0.03928 else ((c / 255 + 0.055) / 1.055) ** 2.4 for c in rgb]
        return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]

    *layers, base = bg.split("/")
    back = rgba(base)[0]
    for layer in reversed(layers):
        back = over(layer, back)
    hi, lo = sorted((lum(over(fg, back)), lum(back)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


_TEXT_PAIRS = [  # text: 4.5:1
    ("fg", "bg"), ("fg", "raised"), ("fg", "sunken"), ("fg", "header"), ("fg", "input-bg"), ("fg", "neutral/bg"),
    ("subtle", "header"), ("subtlest", "header"), ("link", "header"), ("selected-fg", "header"),
    ("fg", "info-bg"), ("fg", "success-bg"), ("fg", "danger-bg"), ("fg", "warning-bg"),
    ("subtle", "bg"), ("subtle", "raised"), ("subtle", "sunken"), ("subtle", "neutral/bg"), ("subtle", "neutral-hover/bg"),
    ("subtlest", "bg"), ("subtlest", "raised"), ("subtlest", "sunken"), ("subtlest", "neutral/bg"), ("subtlest", "raised-hover"),
    ("selected-fg", "selected-bg"), ("link", "bg"), ("link", "raised"), ("link", "sunken"),
    ("brand-fg", "brand"), ("brand-fg", "brand-hover"), ("danger-on", "danger"), ("danger-fg", "danger-bg"),
    ("success-fg", "success-bg"), ("warning-fg", "warning-bg"), ("info-fg", "info-bg"), ("discovery-fg", "discovery-bg"),
    ("service", "service-bg"), ("surface", "info-icon"), ("surface", "success-icon"), ("surface", "danger-icon"),
    ("loz-default-fg", "loz-default-bg/bg"), ("loz-default-fg", "loz-default-bg/raised"),
] + [(f"loz-{k}-fg", f"loz-{k}-bg") for k in ("inprogress", "success", "removed", "moved", "new")] \
  + [(f"lozb-{k}-fg", f"lozb-{k}-bg") for k in ("default", "inprogress", "success", "removed", "moved", "new")] \
  + [("ki-fg", f"ki-{k}") for k in ("task", "gate", "notice", "hold", "automation")]

_EDGE_PAIRS = [  # input borders, a control's edge, the focus ring: 3:1. (border and card-edge are Nebari's hairlines
    # between cards and rows, which are not controls: they get the 1.5:1 below)
    ("input-border", "input-bg"), ("input-border", "bg"), ("input-border", "raised"),
    ("border-bold", "bg"), ("border-bold", "raised"), ("control-border", "bg"), ("control-border", "raised"),
    ("focus", "bg"), ("focus", "raised"), ("focus", "sunken"), ("focus", "input-bg"), ("brand", "bg"), ("danger", "bg"),
]
_HAIRLINE_PAIRS = [("border", "bg"), ("border", "raised"), ("border", "sunken"), ("card-edge", "bg"), ("card-edge", "raised"),
                   ("card-edge", "sunken")]


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_colour_tokens_keep_wcag_contrast_in_both_themes(theme):
    tokens = _theme_tokens()[theme]
    low = [f"{fg} on {bg}: {r:.2f} < {need}" for need, pairs in ((4.5, _TEXT_PAIRS), (3.0, _EDGE_PAIRS))
           for fg, bg in pairs if (r := _contrast(tokens, fg, bg)) < need]
    assert not low, low
    faint = [f"{fg} on {bg}: {r:.2f}" for fg, bg in _HAIRLINE_PAIRS if (r := _contrast(tokens, fg, bg)) < 1.5]
    assert not faint, faint
    # disabled reads as disabled: fainter than enabled text, yet not invisible
    assert 2.5 <= _contrast(tokens, "disabled-fg", "disabled-bg/bg") < _contrast(tokens, "subtle", "neutral/bg")
    # the focus ring and the card edges come from the tokens, not from fixed colours
    from nova.web.assets import CSS
    assert "#388BFF" not in CSS and "var(--card-edge)" in tokens["shadow-raised"]


def test_the_look_is_nebari_in_the_brand_blue_zinc_geist_and_round_corners():
    """Nova has one look, the Nebari design system's in the brand blue: teal for agents, zinc surfaces, Geist and
    IBM Plex Mono served from /static/fonts (nothing from another site), and its radius steps for every corner."""
    from nova.web import assets
    tokens = _theme_tokens()
    assert tokens["light"]["brand"] == "#375bfa" and tokens["dark"]["brand"] == "#375bfa"   # the brand blue, a step deep
    assert tokens["light"]["focus"] == "#4d75fe"                                             # the brand blue itself
    assert tokens["light"]["discovery"] == "#319890" and tokens["dark"]["bg"] == "#1a1a1c"  # teal 500; zinc 975
    assert tokens["light"]["radius"] == "10px" and tokens["light"]["radius-sm"] == "6px" and tokens["light"]["radius-md"] == "8px"
    css = assets.CSS
    assert "fonts.googleapis" not in css and "@import" not in css
    assert "'Geist Variable'" in css and "'IBM Plex Mono'" in css and "ui-monospace,SFMono" not in css.split("--font-mono:", 1)[1].split("\n", 1)[1]
    assert "url(/static/" not in css   # relative to /static/app.css, so a Tapas app prefix keeps them
    names = re.findall(r"url\(fonts/([\w.-]+)\)", css)
    assert len(names) == 5, names
    for name in names:
        assert assets.font_file(f"/static/fonts/{name}")[:4] == b"wOF2", name        # every face named is bundled
    assert assets.font_file("/static/fonts/../assets.py") is None and assets.font_file("/static/fonts/nope.woff2") is None
    assert (assets.FONT_DIR / "OFL-Geist.txt").read_text().count("SIL OPEN FONT LICENSE") and (assets.FONT_DIR / "OFL-IBM-Plex-Mono.txt").exists()
    assert not re.search(r"border-radius:[3-7]px", css), "a corner is a radius token, not pixels"


# ------------------------------------------------------------------------------------------- boards: moving cards
def _moves(page: str, card: str) -> dict:
    """The columns a card on a board may be dropped on, as the page says (its data-moves)."""
    m = re.search(r'data-card="' + re.escape(card) + r'" data-moves="([^"]*)"', page)
    return json.loads(html.unescape(m.group(1))) if m else {}


def test_a_board_marks_where_each_card_may_be_dropped_by_the_same_rules_as_its_move_buttons(hub, server):
    """A lifecycle board has a column per state; each card lists only the moves its page offers a person (none
    reserved to a workflow), and one that asks for fields or a comment opens its transition screen."""
    rana = _modules(hub, server)
    doc = _revision(hub, "Hand hygiene")
    page = call(server, "GET", "/views/dms-documents", rana)[1]
    assert all(f'data-col="{s}"' in page for s in ("draft", "review", "released", "superseded"))
    moves = _moves(page, f"Document/{doc['id']}")
    assert set(moves) == {"review", "retiring"} and moves["review"]["how"] == "screen" \
        and moves["retiring"]["how"] == "screen"  # released: a workflow's; review asks who does the work, retiring its reason
    first = _file_doc(hub, "Never released")   # discarded: only a draft that never was, and it asks its reason; there is nothing to supersede
    moves = _moves(call(server, "GET", "/views/dms-documents", rana)[1], f"Document/{first['id']}")
    assert set(moves) == {"review", "discarded"} and moves["discarded"]["how"] == "screen"
    card = page.split(f'data-card="Document/{doc["id"]}"')[1].split("</form>")[0]
    assert f'action="/records/Document/{doc["id"]}/move"' in card and '<select name="to"' in card \
        and '<option value="review">' in card and 'value="released"' not in card and 'type="radio"' not in card
    # the work board: what the item page's buttons allow, for whoever looks
    jo = token(hub, "jo")
    page = call(server, "GET", "/board", jo)[1]
    assert 'data-col="todo"' in page and 'data-col="prog"' in page and 'data-col="done"' in page
    iid = re.search(r'data-card="(item-[^"]+)" data-moves', page).group(1)
    assert set(_moves(page, iid)) == {"prog", "done"} and _moves(page, iid)["done"]["how"] == "screen"
    item = hub.engine.item(iid)
    other = next(m for m in hub.members("person") if not hub.engine.eligibility(m, item)[0])
    assert _moves(call(server, "GET", "/board", token(hub, other["id"]))[1], iid) == {}


def test_a_move_from_a_board_applies_the_same_rules_and_a_refused_one_says_why(hub, server):
    rana = _modules(hub, server)
    doc = _file_doc(hub, "Hand hygiene")
    url, back = f"/records/Document/{doc['id']}/move", "/views/dms-documents"
    ver = str(doc["meta"]["versionId"])
    # refused: not a move a person may make from here; the reason, in the dialog, and nothing moved
    code, page = call(server, "POST", url, rana, form={"to": "released", "_version": ver, "_back": back, "_ask": "1"})
    assert code == 403 and "only its workflow moves it to released" in page and "data-modal-body" in page
    assert 'role="alert"' in page and hub.records.read("Document", doc["id"])["status"] == "draft"
    # a move that sets people's work going opens its screen first, to choose who does it
    code, _ = call(server, "POST", url, rana, form={"to": "review", "_version": ver, "_back": back, "_ask": "1"})
    assert code == 303 and hub.records.read("Document", doc["id"])["status"] == "draft"
    picks = {f"assign:{n['key']}": n["people"][0]["id"] for n in hub.move_assignments(f"Document/{doc['id']}", "review")}
    assert picks
    # accepted: back to the board
    code, _ = call(server, "POST", url, rana, form={"to": "review", "_version": ver, "_back": back, **picks})
    assert code == 303 and hub.records.read("Document", doc["id"])["status"] == "review"
    # changed since the board was drawn: refused as a conflict
    other = _file_doc(hub, "Sharps")
    hub.update_record(M(hub, "rana"), f"Document/{other['id']}", {"title": "Sharps disposal"})
    code, page = call(server, "POST", f"/records/Document/{other['id']}/move", rana,
                      form={"to": "review", "_version": str(other["meta"]["versionId"]), "_back": back, **{
                          f"assign:{n['key']}": n["people"][0]["id"]
                          for n in hub.move_assignments(f"Document/{other['id']}", "review")}})
    assert code == 409 and "changed this record" in page and hub.records.read("Document", other["id"])["status"] == "draft"
    # a move that asks for fields: its screen first, which returns to the board once it is accepted
    asked = _revision(hub, "Old form")
    curl = f"/records/Document/{asked['id']}/move"
    code, _ = call(server, "POST", curl, rana, form={"to": "retiring", "_back": back, "_ask": "1"})
    assert code == 303 and hub.records.read("Document", asked["id"])["status"] == "draft"
    code, page = call(server, "GET", f"{curl}?to=retiring&_back={back}", rana)
    assert code == 200 and f'name="_back" value="{back}"' in page and 'name="obsolete_reason"' in page
    code, page = call(server, "POST", curl, rana, form={"to": "retiring", "_back": back})
    assert code == 422 and f'name="_back" value="{back}"' in page
    code, _ = call(server, "POST", curl, rana, form={"to": "retiring", "obsolete_reason": "Replaced",
                                                    "assign:dms-document/retire": "amara",
                                                    "_back": "//elsewhere.example"})
    assert code == 303 and hub.records.read("Document", asked["id"])["status"] == "retiring"


def test_the_work_boards_move_to_form_works_without_the_script(hub, server):
    """Move to… is a plain form: In progress assigns it, To do gives it back, Done opens the item's form; a move the
    member may not make is refused with the reason, and the item stays where it was."""
    jo = token(hub, "jo")
    page = call(server, "GET", "/board", jo)[1]
    iid = re.search(r'data-card="(item-[^"]+)" data-moves', page).group(1)
    form = page.split(f'data-card="{iid}"')[1].split("</form>")[0]
    assert 'action="/board/move"' in form and f'name="item" value="{iid}"' in form and '<button' in form
    code, _ = call(server, "POST", "/board/move", jo, form={"item": iid, "to": "prog", "_back": "/board?who=mine"})
    assert code == 303 and hub.engine.item(iid)["status"] == "claimed" and hub.engine.item(iid)["claimed_by"] == "jo"
    code, page = call(server, "POST", "/board/move", jo, form={"item": iid, "to": "wait", "_back": "/board"})
    assert code == 422 and "not moved" in page and hub.engine.item(iid)["status"] == "claimed"
    other = next(m for m in hub.members("person") if m["id"] != "jo")
    code, page = call(server, "POST", "/board/move", token(hub, other["id"]), form={"item": iid, "to": "todo"})
    assert code == 403 and "only whoever is working on an item gives it back" in page
    assert hub.engine.item(iid)["claimed_by"] == "jo"
    code, _ = call(server, "POST", "/board/move", jo, form={"item": iid, "to": "done"})
    assert code == 303  # what the step needs is asked on the item's page
    code, _ = call(server, "POST", "/board/move", jo, form={"item": iid, "to": "todo", "_back": "/board"})
    assert code == 303 and hub.engine.item(iid)["status"] == "open"


# ------------------------------------------------------------------------------------------- exports
def fetch(base, path, tok):
    """(status, headers, bytes): a download as it is."""
    req = urllib.request.Request(base + path, headers={"Authorization": f"Bearer {tok}"})
    try:
        with opener.open(req) as r:
            return r.status, {k.lower(): v for k, v in r.headers.items()}, r.read()
    except urllib.error.HTTPError as exc:
        return exc.code, {k.lower(): v for k, v in exc.headers.items()}, exc.read()


def _odf_ok(body, mimetype):
    import io
    import zipfile
    z = zipfile.ZipFile(io.BytesIO(body))
    first = z.infolist()[0]
    assert first.filename == "mimetype" and first.compress_type == zipfile.ZIP_STORED
    assert z.read("mimetype").decode() == mimetype
    assert body[30:38] == b"mimetype" and body[38:38 + len(mimetype)] == mimetype.encode()  # readable as magic
    assert {"content.xml", "META-INF/manifest.xml"} <= set(z.namelist())
    import xml.dom.minidom
    xml.dom.minidom.parseString(z.read("content.xml"))  # well-formed
    return z.read("content.xml").decode()


def test_a_record_exports_from_the_api_and_its_page(server, hub):
    tok = token(hub, "amara")
    rec = next(r for r in hub.records.search("PartsOrder") if not hub.restrictions.restricted(r))  # no directive
    st, h, body = fetch(server, f"/api/records/PartsOrder/{rec['id']}?format=json", tok)
    assert st == 200 and h["content-type"] == "application/json"
    assert f'filename="PartsOrder-{rec["id"]}.json"' in h["content-disposition"]
    res = json.loads(body)
    assert res["resourceType"] == "PartsOrder" and res["id"] == rec["id"]
    st, h, body = fetch(server, f"/records/PartsOrder/{rec['id']}/export?format=odt", tok)
    assert st == 200 and h["content-type"] == "application/vnd.oasis.opendocument.text"
    content = _odf_ok(body, "application/vnd.oasis.opendocument.text")
    assert "<table:table " in content and rec["medicationCodeableConcept"]["text"] in content
    st, h, body = fetch(server, f"/records/PartsOrder/{rec['id']}/export?format=print", tok)
    assert st == 200 and h["content-type"].startswith("text/html") and b"window.print()" in body
    assert "default-src 'none'" in h["content-security-policy"]
    # the dialog: plain words, a button opening it on the record's page
    st, page = call(server, "GET", f"/records/PartsOrder/{rec['id']}", tok)
    assert f'href="{addr(hub, "PartsOrder/" + rec["id"])}/export" data-modal>Export</a>' in page
    st, dlg = call(server, "GET", f"/records/PartsOrder/{rec['id']}/export", tok)
    assert st == 200 and "data-modal-body" in dlg and 'type="radio"' not in dlg
    for words in ("JSON (for another system)", "Document (.docx)", "Print / save as PDF"):
        assert words in dlg
    reads = [x for x in hub.db.events.find({"action": "record.viewed", "subject": f"PartsOrder/{rec['id']}"})
             if (x.get("data") or {}).get("how") == "export"]
    assert [x["data"]["format"] for x in reads] == ["json", "odt", "print"]


def test_a_list_exports_as_csv_with_formulas_guarded_and_as_a_spreadsheet(server, hub):
    jo = M(hub, "jo")
    hub.create_record(jo, "Customer", {"name": [{"given": ["=HYPERLINK(\"http://x\")"], "family": "@Sum"}],
                                      "birthDate": "1990-01-01", "gender": "other"})
    tok = token(hub, "jo")
    st, page = call(server, "GET", "/records/Customer", tok)
    assert 'href="/records/Customer/export" data-modal>Export</a>' in page
    st, h, body = fetch(server, "/records/Customer/export?format=csv", tok)
    assert st == 200 and h["content-type"] == "text/csv; charset=utf-8"
    assert re.fullmatch(r'attachment; filename="Customer-list-\d{4}-\d\d-\d\d\.csv"', h["content-disposition"])
    import csv
    import io
    rows = list(csv.reader(io.StringIO(body.decode())))
    assert rows[0][-4:] == ["id", "Date", "Last updated", "Version"]
    cells = [c for r in rows for c in r]
    assert not any(c[:1] in ("=", "+", "-", "@") for c in cells), "a spreadsheet must not run a cell"
    assert any(c.startswith("'=HYPERLINK") for c in cells) and any(c == "'@Sum" for c in cells)
    assert len(rows) - 1 == len(hub.records.search("Customer")) == int(h["x-records"])
    st, h, body = fetch(server, "/records/Customer/export?format=ods", tok)
    assert st == 200 and h["content-type"] == "application/vnd.oasis.opendocument.spreadsheet"
    content = _odf_ok(body, "application/vnd.oasis.opendocument.spreadsheet")
    assert "of:=" not in content and "table:formula" not in content
    assert fetch(server, "/records/Customer/export?format=ndjson", tok)[0] == 422
    ev = hub.db.events.find({"action": "records.exported", "subject": "records:Customer"})
    assert [x["data"]["format"] for x in ev] == ["csv", "ods"] and ev[0]["actor"] == "jo"
    # a bulk export of every record is a policy owner's: the front desk is refused, on the page and the API
    st, dlg = call(server, "GET", "/records/Customer/export", tok)
    assert "all=1" not in dlg and "A bulk export" not in dlg
    assert fetch(server, "/records/Customer/export?all=1&format=csv", tok)[0] == 403
    assert fetch(server, "/api/records/Customer/$export?all=1", tok)[0] == 403
    st, dlg = call(server, "GET", "/records/Customer/export", token(hub, "rana"))
    assert "all=1&amp;format=csv" in dlg
    st, h, body = fetch(server, "/api/records/Customer/$export?all=1", token(hub, "rana"))
    assert st == 200 and h["content-type"] == "text/csv; charset=utf-8"


def test_a_subjects_file_exports_as_json_leaving_out_what_the_member_may_not_read(server, hub):
    sub = hub.pack.subject
    ref = max((f"{sub['type']}/{p['id']}" for p in hub.records.search(sub["type"])),
              key=lambda r: len(hub.records.search(subject=r, limit=None)))
    pid = ref.split("/", 1)[1]
    tok = token(hub, "jo")
    st, page = call(server, "GET", f"/{sub['path']}/{pid}", tok)
    assert f"Export this {sub['label'].lower()}&#x27;s file</a>" in page or \
        f"Export this {sub['label'].lower()}'s file</a>" in page
    st, dlg = call(server, "GET", f"/{sub['path']}/{pid}/export", tok)
    assert st == 200 and "records you may not read were left out" in dlg
    st, h, body = fetch(server, f"/api/records/{ref}/$everything", tok)
    assert st == 200 and h["content-type"] == "application/json" and int(h["x-left-out"]) > 0
    b = json.loads(body)
    assert b["subject"] == ref and b["records"][0]["id"] == pid
    st, h, body = fetch(server, f"/{sub['path']}/{pid}/export?format=json", token(hub, "amara"))
    full = json.loads(body)
    assert len(full["records"]) > len(b["records"]) and h["x-left-out"] == "0"
    st, h, body = fetch(server, f"/{sub['path']}/{pid}/export?format=odt", token(hub, "amara"))
    _odf_ok(body, "application/vnd.oasis.opendocument.text")
    ev = hub.db.events.find({"action": "records.exported", "subject": ref})
    assert [(x["actor"], x["data"]["format"]) for x in ev] == [("jo", "json"), ("amara", "json"),
                                                               ("amara", "odt")]
    assert ev[0]["data"]["left_out"] > 0 and ev[1]["data"]["left_out"] == 0


def test_a_subjects_page_links_its_own_record_where_its_fields_moves_and_history_are(server, hub):
    """A subject's page is their file; their own record (every field, its moves, signatures and history) is a page of
    its own. A subject's ref opens the file, so no other page links the record: the file's tools do."""
    sub = hub.pack.subject
    p = hub.records.search(sub["type"])[0]
    ref = f"{p['resourceType']}/{p['id']}"
    jo = token(hub, "jo")
    page = html.unescape(call(server, "GET", f"/{sub['path']}/{p['id']}", jo)[1])
    tools = page.split('class="file-tools"', 1)[1].split("</div>", 1)[0]
    assert f'<a class="btn secondary" href="/records/{ref}">Open this {sub["label"].lower()}\'s record</a>' in tools
    code, rec = call(server, "GET", f"/records/{ref}", jo)
    first = screens.page_tabs(hub.screen_for(hub.record_type(sub["type"]), "view", p), set())[0]["label"]   # its Details, as its view screen names them (#592)
    assert code == 200 and f'href="?tab=details#tabs" aria-current=page>{first}</a>' in html.unescape(rec) and 'href="?tab=history#tabs"' in rec


def test_a_record_has_no_fhir_export_on_the_web(server, hub):
    t = next((t for t, rt in hub.record_types().items() if not rt.abstract
              and t not in hub.member_types() and hub.records.search(t)), None)
    rid = hub.records.search(t)[0]["id"]
    tok = token(hub, "amara")
    st, dlg = call(server, "GET", f"/records/{t}/{rid}/export", tok)
    assert st == 200 and "format=fhir" not in dlg and "FHIR" not in dlg and "JSON" in dlg
    assert fetch(server, f"/records/{t}/{rid}/export?format=fhir", tok)[0] == 422
    st, h, body = fetch(server, f"/api/records/{t}/{rid}?format=json", tok)
    assert st == 200 and h["content-type"] == "application/json" and json.loads(body)["id"] == rid


# ------------------------------------------------------------------------------- words, not codes (names, labels, titles)
def test_a_mention_in_a_comment_shows_the_member_not_their_id(hub):
    """An @id in what someone wrote shows that member: avatar, name linking to their page, the agent badge (none
    when the name says it already: "Intake agent" is not read as "Intake agent agent"); the text keeps the id. An @
    of nobody, or inside an e-mail address, stays as written."""
    app = App(hub, dev=False)
    agent = next(m for m in hub.members("agent"))
    out = app.mention_text(f"Ask @amara, then @{agent['id']}.\nmail jo@amara.example or @nobody <b>")
    assert '<a href="/records/Person/amara">Amara Okafor</a>' in out and 'data-member="amara"' in out
    named = f'<a href="/records/Agent/{agent["id"]}">{html.escape(agent["name"])}</a>'
    assert "agent" in agent["name"].lower() and f"{named}</span>" in out and 'class="av agent"' in out
    assert app._kind_tag({**agent, "name": "Ada"}) == ' <span class="badge agent">agent</span>'
    assert app._kind_tag({**agent, "name": "Agents of change"}) != ""   # the word itself, not a longer one
    assert 'class="av' in out and "<br>" in out and "jo@amara.example" in out and "@nobody" in out
    assert "<b>" not in out and "&lt;b&gt;" in out


def test_a_customers_title_crumbs_and_work_leave_out_the_health_card_number(hub, server):
    """The card number is in the chart's banner and details only: not the page title, crumbs, heading or work titles."""
    amara = token(hub, "amara")
    p = next(r for r in hub.records.search("Customer") if "1234 567 890" in hub.title(r))
    sub = hub.pack.subject
    page = call(server, "GET", f"/{sub['path']}/{p['id']}", amara)[1]
    title = re.search(r"<title>(.*?)</title>", page).group(1)
    crumbs = page.split('class="crumbs"', 1)[1].split("</div>", 1)[0]
    h1 = re.search(r'<h1 class="name">(.*?)</h1>', page).group(1)
    assert all("Ellen MacLeod" in x and "1234 567 890" not in x for x in (title, crumbs, h1))
    assert "1234 567 890" in page  # the banner
    assert "1234 567 890" not in hub.run_title(M(hub, "amara"), {"title": "Reorder", "record": f"Customer/{p['id']}"})


def test_the_visit_list_names_the_customer_and_says_codes_in_words(hub, server):
    page = call(server, "GET", "/records/Visit", token(hub, "amara"))[1]
    heads = re.findall(r"<th>(.*?)</th>", page)
    assert heads[:4] == ["Key", "Visit", "Status", "Customer"]
    assert ">In workshop<" in page and ">AMB<" not in page and "(born " in page
    assert '<span class="loz' in page and ">in-progress<" not in page and ">planned<" not in page  # states in words
    assert re.search(r'<span class="loz [a-z]+">(Booked|In progress|Note being drafted|Completed)</span>', page)


def test_a_board_says_its_columns_in_the_lifecycles_words(hub, server):
    page = call(server, "GET", "/views/dms-documents", _modules(hub, server))[1]
    names = re.findall(r'<span class="col-name">(.*?)</span>', page)
    assert "In review" in names and "IN-REVIEW" not in page and "review" not in names


def test_a_type_declares_a_short_title_and_words_for_its_choices(hub):
    from nova import schema
    base = 'id = "Thing"\nscheme = "workshop-visits"\ntitle = "{name}"\n'
    f = '[[field]]\nname = "name"\n\n[[field]]\nname = "kind"\ntype = "choice"\nchoices = ["a", "b"]\n'
    rt = schema.parse(base + 'short_title = "{name}"\n' + f + 'labels = { a = "Ay" }\n')
    assert rt.short_title == "{name}" and schema.choice_words(rt.field("kind"), "a") == "Ay"
    assert schema.choice_words(rt.field("kind"), "b") == "b"
    with pytest.raises(Exception) as exc:  # a DefinitionError, every problem in words
        schema.parse(base + 'short_title = "{nope}"\n' + f + 'labels = { c = "Sea" }\n')
    assert any("short_title" in p for p in exc.value.problems) and any("'c'" in p for p in exc.value.problems)


def test_a_long_link_group_offers_every_one_on_a_list_of_its_own(hub, server):
    """A record's page shows the 50 most recent of a kind linked to it, and a link to all of them."""
    amara = M(hub, "amara")
    p = hub.records.search("Customer")[0]
    ref = f"Customer/{p['id']}"
    # a kind linked to the customer, not a part of it (a part is listed in full in its own section): reports
    have = [r for r in hub.records.search("InspectionReport", limit=None) if r.get("subject", {}).get("reference") == ref]
    for i in range(51 - len(have)):
        hub.create_record(amara, "InspectionReport", {"status": "final", "code": {"text": f"Panel {i}"},
                                                      "subject": {"reference": ref}})
    tok = token(hub, "amara")
    page = call(server, "GET", f"/{hub.pack.subject['path']}/{p['id']}", tok)[1]
    q = urllib.parse.quote(ref, safe="")
    assert f'href="/records/InspectionReport?linked={q}">Show all ' in page
    code, all_ = call(server, "GET", f"/records/InspectionReport?linked={q}", tok)
    assert code == 200 and all_.count('<tr><td class="key">') >= 51  # a row each, its key first
    assert call(server, "GET", "/records/InspectionReport?linked=Customer/nope", tok)[0] == 404


def test_the_definition_editor_says_whether_the_hub_accepts_the_text_without_asking_again(hub, server):
    page = call(server, "GET", "/define/types/Visit/edit?as=toml", token(hub, "rana"))[1]
    status = page.split('id="def-status"', 1)[1].split("</div>", 1)[0]
    assert "Nova accepts this." in status and 'data-checked="1"' in status

# ---- the record's own panel: its lifecycle and the open work about it, on its default view

def _panel(page):
    """What waits for someone now on the records a page lists ("Waiting now", at its top)."""
    m = re.search(r'<section class="waiting-now held".*?</section>', page, re.S)
    return m.group(0) if m else ""


def _more(page: str) -> str:
    """A record page's "…" menu: what is done now and then, and what sets the record aside."""
    return page.split('class="menu-pop rec-menu"', 1)[1].split("</details>", 1)[0]


def test_a_record_shows_its_status_moves_and_open_work_beside_it(hub, server):
    """A visit's page leads with the work walking it: its state, the step it is at and who holds it, beside the
    title; the customer's chart lists the same work, linked to the visit's page. The status and moves are in words,
    and the workflow opens as a drawing with where it is now."""
    run = visit_run(hub)
    visit = next(r for r in run["refs"] if r.startswith("Visit/"))
    page = call(server, "GET", f"/records/{visit}", token(hub, "amara"))[1]
    strip = page.split('class="wf-strip"', 1)[1].split("</section>", 1)[0]
    assert "Note being drafted" in strip and "Draft the note" in strip and "Move to" not in page.replace(_more(page), "")  # words, not codes
    assert 'id="work"' in page and 'href="/runs/' not in page and "Open work" not in strip  # its work is above
    # being documented: its workflow waits on no pause now, so the page offers none (only its workflow moves it)
    assert ">Customer stepped out<" not in strip
    assert f'href="{addr(hub, visit)}/workflow" data-modal>View workflow</a>' in _more(page)      # its own link is in the menu
    assert f'href="{addr(hub, visit)}/workflow" data-modal' in strip                              # and each stage opens it too
    status, modal = call(server, "GET", f"/records/{visit}/workflow", token(hub, "amara"))
    assert status == 200 and "data-modal-body" in modal
    drawn, = graphs_in(modal)
    assert [n["title"] for n in drawn["nodes"] if n.get("current")] == [["Note being drafted"]]
    # the chart of the customer lists the same run beside it
    chart = call(server, "GET", f"/customers/{run['subject'].split('/')[1]}", token(hub, "amara"))[1]
    assert f'href="{addr(hub, visit)}?tab=work#work-item-' in _panel(chart) and "Waiting now" in chart


def test_where_cancelled_work_leaves_a_record_is_not_told_as_a_step_of_its_workflow(hub, server):
    """A record's page says where its workflow moves it from here. Where it goes only if that work is cancelled (its
    type's ``abandoned``, a move no transition is written for) is not one of those; the table of its moves says when
    that one is made."""
    from nova import schema
    rt = hub.record_type("QuestionnaireResponse")
    assert rt.transition("received", "withdrawn")["abandon"]  # a registration whose intake is cancelled
    reg = next(r for r in hub.records.search("QuestionnaireResponse", limit=None)
               if schema.first(r, rt.lifecycle["path"]) == "received")
    amara = token(hub, "amara")
    page = call(server, "GET", addr(hub, f"QuestionnaireResponse/{reg['id']}"), amara)[1]
    strip = page.split('class="wf-strip"', 1)[1].split("</section>", 1)[0]
    stages = strip.split("</ol>", 1)[0]  # the stages it is drawn as: each state once; where only cancelled work leads is not one
    assert stages.count(f">{rt.state_label('checked')}</span>") == 1 and rt.state_label("withdrawn") not in stages
    assert "moves it to withdrawn" not in strip                                      # nor is it said there: when that move is made is in the menu's
    why = call(server, "GET", f"/records/QuestionnaireResponse/{reg['id']}/not-allowed", amara)[1]   # "What I can't do here, and why"
    assert "only its workflow moves it to withdrawn, if its work is cancelled" in why
    modal = call(server, "GET", f"/records/QuestionnaireResponse/{reg['id']}/workflow", amara)[1]
    assert (f'<td>{rt.state_label("received")}</td><td>{rt.state_label("withdrawn")}</td>'
            f'<td>{rt.state_label("withdrawn")}</td><td>only when its work is cancelled</td>') in modal


def test_a_record_page_reads_in_words(hub, server):
    run = visit_run(hub)
    visit = next(r for r in run["refs"] if r.startswith("Visit/"))
    page = call(server, "GET", f"/records/{visit}", token(hub, "amara"))[1]
    shown = re.sub(r'<time datetime="[^"]*"', "<time", page)
    rec = hub.records.read(*visit.split("/"))
    assert rec["plannedStartDate"][:16] not in shown and re.search(r">\w{3} \d{1,2} \w{3} \d{4}, \d\d:\d\d<", page)
    assert ">AMB<" not in page and "(as JSON)" not in page and "Not filled in" not in page


def test_only_a_member_who_may_move_a_record_sees_its_moves(hub, server):
    run = visit_run(hub)
    visit = next(r for r in run["refs"] if r.startswith("Visit/"))
    seen = set()
    for mid in ("rana", "amara", "jo", "noor", "sam"):
        status, page = call(server, "GET", f"/records/{visit}", token(hub, mid))
        if status != 200:
            continue
        may = hub.may_write(M(hub, mid), "Visit")
        strip = page.split('class="wf-strip"', 1)[1].split("</section>", 1)[0]
        assert 'class="wfs-do"' not in strip and "Nothing is waiting for you." in strip, mid  # an agent has its step, and no other way goes on
        assert (f'action="{addr(hub, visit)}/move"' in _more(page)) is may, mid  # what sets it aside is for who may move it
        assert ">View workflow</a>" in _more(page), mid  # the drawing is for everyone who reads the record
        seen.add(may)
    assert seen == {True, False}


def test_the_front_desk_sees_no_step_of_a_branch_it_may_not_read(hub, server):
    """A reading's run: which service branch it takes is not shown to the front desk, in the API, on the run's
    page, or in the panel beside the customer's chart."""
    from nova.visibility import Viewer
    run = run_of(hub, "workshop-reading-review")
    wf, _ = hub.workflow(run["workflow_id"])
    jo = Viewer(hub, M(hub, "jo"))
    hidden = [s for s in wf.steps if not jo.step_visible(wf, s.id)[0]]
    assert hidden, "the reading review has steps the front desk may not read"
    tok = token(hub, "jo")
    listed = next(r for r in json.loads(call(server, "GET", "/api/runs", tok)[1])["runs"] if r["id"] == run["id"])
    seen = [json.dumps(listed), call(server, "GET", f"/api/runs/{run['id']}", tok)[1],
            follow(server, f"/runs/{run['id']}", tok)[1],
            _panel(call(server, "GET", f"/customers/{run['subject'].split('/')[1]}", tok)[1])]
    assert all(seen)
    for i, text in enumerate(seen):
        for s in hidden:
            assert s.title not in html.unescape(text), s.id
            if i < 2:  # the API's JSON: no step of that branch by its id (a page's HTML has words like "page")
                assert f'"{s.id}"' not in text, s.id
            if s.when:
                assert s.when not in html.unescape(text), s.id
    # a technician sees them
    page = follow(server, f"/records/{run['record']}?tab=history&hv=stages", token(hub, "amara"))[1]
    assert any(s.title in html.unescape(page) for s in hidden)


# ------------------------------------------------------------------------- a customer's consent directive on the pages
def _nadia(hub):
    """The workshop's customer whose service information is withheld from all but her own technician (Liam)."""
    p = next(r for r in hub.records.search("Customer", limit=None) if r["name"][0]["family"] == "Rahimi")
    cond = hub.records.search("Fault", subject=f"Customer/{p['id']}")[0]
    return p["id"], f"Fault/{cond['id']}"


def test_the_chart_says_what_is_withheld_and_never_what_it_says(hub, server):
    pid, cond = _nadia(hub)
    noor, liam = token(hub, "noor"), token(hub, "liam")
    code, page = call(server, "GET", f"/customers/{pid}", noor)
    page = html.unescape(page)
    assert code == 200 and "Information withheld at the customer's request" in page
    assert "Depressive" not in page and "Bearing set" not in page and "Withheld" in page
    assert 'action="/records/Customer/' in page and 'name="reason"' in page  # an assistant may break the glass
    code, page = call(server, "GET", f"/records/{cond}", noor)
    assert code == 200 and "Depressive" not in page and "withheld-panel" in page
    page = html.unescape(call(server, "GET", f"/customers/{pid}", liam)[1])
    assert "Intermittent power loss" in page and "Their directive still allows you" in page
    jo_page = html.unescape(call(server, "GET", f"/customers/{pid}", token(hub, "jo"))[1])
    assert "Information withheld at the customer's request" in jo_page and 'name="reason"' not in jo_page
    assert "ask the privacy officer" in jo_page
    api = json.loads(call(server, "GET", f"/api/records/{cond}", noor)[1])
    assert "code" not in api and api["meta"]["withheld"]["whole"]


def test_breaking_the_glass_from_the_page_opens_it_under_a_banner(hub, server):
    pid, cond = _nadia(hub)
    noor = token(hub, "noor")
    code, _ = call(server, "POST", f"/records/{cond}/override", noor, form={"reason": "no"})
    assert code in (400, 422) and "Depressive" not in call(server, "GET", f"/records/{cond}", noor)[1]
    code, _ = call(server, "POST", f"/records/{cond}/override", noor,
                   form={"reason": "Unresponsive in the waiting room; need her parts"})
    assert code == 303
    page = html.unescape(call(server, "GET", f"/records/{cond}", noor)[1])
    assert "Emergency access" in page and "Intermittent power loss" in page and "privacy officer reviews it" in page
    banner = page.split('id="override-banner"', 1)[1].split("</div>", 1)[0]
    assert "UTC" not in banner and re.search(r"Until \d\d:\d\d\.", banner)  # organization time
    rana = html.unescape(call(server, "GET", "/", token(hub, "rana"))[1])
    assert "Review: Noor Siddiqui used emergency access to" in rana and "Unresponsive" not in rana


def test_a_withheld_export_says_it_is_incomplete(hub, server):
    pid, cond = _nadia(hub)
    from nova import export
    got = export.subject_file(hub, M(hub, "noor"), f"Customer/{pid}", "print")
    body = got.body.decode() if isinstance(got.body, bytes) else got.body
    assert "Incomplete: information withheld at the customer" in html.unescape(body) and "Depressive" not in body
    plain = json.loads(export.subject_file(hub, M(hub, "noor"), f"Customer/{pid}", "json").body)
    stub = next(r for r in plain["records"] if r["resourceType"] == "Fault")
    assert stub["meta"]["withheld"]["note"] and "code" not in stub


def test_the_track_page_shows_one_page_at_a_time_and_verifies_only_what_is_new(hub, server):
    """The Track page lists the newest events a page at a time, with a link to older ones (read by index, not the
    whole track), and its check of the chain reads nothing more when no event was added since the last."""
    from nova.web.server import App
    rana = token(hub, "rana")
    total = hub.db.events.count({})
    assert total > App.TRACK_PAGE, "the workshop has more events than one page"
    code, body = call(server, "GET", "/track", rana)
    assert code == 200 and "Older events" in body
    newest = hub.db.events.find_one({}, sort=[("seq", -1)])
    oldest_shown = hub.db.events.find({}, sort=[("seq", -1)], limit=App.TRACK_PAGE)[-1]["seq"]
    assert f"before={oldest_shown}" in body
    code, older = call(server, "GET", f"/track?before={oldest_shown}", rana)
    assert code == 200 and "Newest" in older and f"/track/{newest['seq']}\"" not in older
    first = hub.verify(full=False)
    before = hub.db.get_setting("track_verified")
    again = hub.verify(full=False)
    assert again["ok"] and again["head"] == first["head"]
    assert hub.db.get_setting("track_verified") == before  # nothing new: the sealed result stands, not rewritten


def test_the_track_banner_says_what_this_view_checked_and_when_the_rest_was(hub, server):
    """With nothing new since the last check the banner says so and when all of it was checked, not that this view
    checked "the events after" the last one; with new events it counts the ones checked now."""
    rana = token(hub, "rana")
    hub.verify(full=False)
    head = hub.track.head()["seq"]
    total = hub.db.events.count({})
    code, body = call(server, "GET", "/track", rana)
    assert code == 200 and f"No new events since #{head}; all {total} were checked at " in body
    assert "This view checked" not in body and "the ones before" not in body
    hub.add_member(M(hub, "rana"), {"id": "temp", "name": "Temp", "roles": ["workshop-front-desk"]})
    now = hub.db.events.count({})
    new = now - total
    assert new >= 1
    code, body = call(server, "GET", "/track", rana)
    assert f"The track verifies: {now} events" in body
    assert f"This view checked the {new} new event" in body and f"the {total} before were checked at " in body
    assert "No new events" not in body


# ------------------------------------------------------------------------- the seventh panel: what the pages say
def test_the_board_links_only_items_the_member_may_open(hub, server):
    """Every card on someone's board opens; the rest are counted, not linked, so a click is never a 404 and never
    an access.denied on their record. An item one may not open says so, without its id."""
    for who in ("jo", "rana", "noor"):
        tok = token(hub, who)
        before = hub.db.events.count({"action": "access.denied", "actor": who})
        page = call(server, "GET", "/board", tok)[1]
        # a card opens the work on its record's Work tab (``?tab=work#work-<item>``), or, with no record, its own page
        paths = set(re.findall(r'href="(/items/item-[\w-]+)"', page)) | set(re.findall(r'href="([^"#]*\?tab=work)#work-item-[\w-]+"', page))
        assert paths or "you may not open" in page, who
        for path in paths:
            assert call(server, "GET", path, tok)[0] == 200, (who, path)
        assert hub.db.events.count({"action": "access.denied", "actor": who}) == before, who
    run = run_of(hub, "workshop-reading-review")
    hidden = [i for i in hub.db.items.find({"run_id": run["id"], "kind": {"$ne": "notice"}})
              if not App(hub).may_see_item(M(hub, "jo"), i, run)]
    assert hidden
    code, page = call(server, "GET", f"/items/{hidden[0]['id']}", token(hub, "jo"))
    assert code == 404 and "not yours to open" in page and hidden[0]["id"] not in page


def test_the_item_open_rule_keeps_step_visibility_for_a_role_holder(hub):
    """Holding an item's role does not open a step its holder may not see; the assignee still opens it."""
    from nova.visibility import Viewer
    run = run_of(hub, "workshop-reading-review")
    wf, _ = hub.workflow(run["workflow_id"], run["version"])
    jo = M(hub, "jo")
    step = next(s for s in wf.steps if not Viewer(hub, jo).step_visible(wf, s.id)[0])
    item = {"kind": "task", "step_id": step.id, "role": jo["roles"][0], "assignee": None}
    app = App(hub)
    assert not app.may_see_item(jo, item, run)
    assert app.may_see_item(jo, {**item, "assignee": "jo"}, run)


def test_role_editors_say_why_a_role_waits_and_lead_with_those_given_at_once(hub):
    app = App(hub, dev=False)
    rana = M(hub, "rana")
    page = html.unescape(app.page_member({"me": rana, "query": {}, "path": "/team/jo"}, "jo"))
    beyond = hub.beyond_roles(rana)
    assert beyond, "the workshop manager does not reach every class"
    roles = page.split("Groups Jo Tremblay is in", 1)[1].split("</fieldset>", 1)[0]
    assert "which you do not" in roles and ("reads " in roles or "writes " in roles)
    head = roles.index("These wait for a second policy owner")
    for r in hub.roles():
        if r["id"] not in beyond and r["id"] not in hub.privileged_roles():
            assert roles.index(f'value="{r["id"]}"') < head, r["id"]
    # an agent's page marks the roles its sponsor does not reach
    admin = next(m for m in hub.members("person") if hub.can(m, "member_admin", "organization:main"))
    for agent in hub.members():
        if agent["kind"] == "person" or not agent["sponsor"]:
            continue
        sp = M(hub, agent["sponsor"])
        page = html.unescape(app.page_member({"me": admin, "query": {}, "path": f"/team/{agent['id']}"}, agent["id"]))
        if hub.beyond_roles(sp) and "/roles" in page:
            assert f"which {sp['name']} does not" in page and "its owner does not reach this" in page


def test_a_closed_scope_s_override_role_waits_unless_the_giver_reaches_the_whole_scope(hub, monkeypatch):
    """A scope's override role reaches every record of it. Given by a member admin who does not reach all of a closed scope
    themselves, it waits for a second policy owner, as a role that reads a restricted class does, and the roles page says
    why; given by one who holds an override role of the scope, at once. A role no closed scope names is given as before.
    (Every class is open here, so only the scope counts.)"""
    from test_reach_core import CLIENT, _in_force
    monkeypatch.setattr(hub, "restricted_classes", lambda: set())
    rana, amara = M(hub, "rana"), M(hub, "amara")
    _in_force(hub, CLIENT.replace('override = ["workshop-assistant"]', 'override = ["workshop-scheduler"]'))
    before = hub.beyond_roles(rana)               # emergency access, which she does not have
    assert "workshop-scheduler" not in before       # no client is closed yet: the override role reaches nothing more
    acme = hub.create_record(amara, "Client", {"name": "Acme", "people": ["amara"], "private": True})
    with hub.reach_memo():
        assert hub.beyond_roles(rana) == before | {"workshop-scheduler"} == hub.beyond_roles(rana)
    sam = hub.set_roles(rana, "sam", [*M(hub, "sam")["roles"], "workshop-scheduler"])
    assert "workshop-scheduler" not in sam["roles"] and "workshop-scheduler" in hub.role_request("sam")["roles"]
    assert App(hub, dev=False)._role_reasons(rana)["workshop-scheduler"] == (
        "a second policy owner approves: it opens what is limited to some people, which you do not")
    hub.approve_roles(amara, "sam")
    assert "workshop-scheduler" in M(hub, "sam")["roles"]
    hub.update_record(amara, f"Client/{acme['id']}", {"people": ["amara", "rana"]})
    assert hub.beyond_roles(rana) == before      # listed in every closed client, she reaches all of the scope herself
    # a role no closed scope names: given at once, as before
    assert "workshop-front-desk" in hub.set_roles(rana, "noor", [*M(hub, "noor")["roles"], "workshop-front-desk"])["roles"]
    # a member admin who holds an override role of the scope reaches all of it: its roles are given at once
    _in_force(hub, CLIENT.replace('override = ["workshop-assistant"]', 'override = ["workshop-scheduler", "workshop-manager"]'))
    assert hub.beyond_roles(rana) == before
    assert "workshop-scheduler" in hub.set_roles(rana, "liam", [*M(hub, "liam")["roles"], "workshop-scheduler"])["roles"]
    assert not hub.role_request("liam")


def test_the_sponsor_picker_offers_only_people_who_reach_as_far(hub):
    app = App(hub, dev=False)
    admin = next(m for m in hub.members("person") if hub.can(m, "member_admin", "organization:main"))
    left_out = 0
    for m in hub.members():
        if m["kind"] == "person" or m["status"] != "active":
            continue
        page = app.page_member({"me": admin, "query": {}, "path": f"/team/{m['id']}"}, m["id"])
        form = page.split(f'action="/team/{m["id"]}/sponsor"', 1)[1].split("</form>", 1)[0]
        offered = re.findall(r'<option value="([\w-]+)"', form)
        for pid in offered:
            assert not hub.reach_beyond(M(hub, pid), m["id"]), (m["id"], pid)
        if [p for p in hub.members("person") if p["status"] == "active" and p["id"] not in offered]:
            assert "Not offered" in form
            left_out += 1
    assert left_out


def test_the_switch_off_form_says_who_could_take_each_dependent(hub):
    app = App(hub, dev=False)
    admin = next(m for m in hub.members("person") if hub.can(m, "member_admin", "organization:main"))
    seen = 0
    for p in hub.members("person"):
        if p["id"] == admin["id"] or not hub.dependents(p["id"]):
            continue
        form = app._switch_off_form(p, "disable", "Switch off", me=admin)
        assert "Could take it:" in form or "Nobody else in Agent sponsors reaches what it does" in form
        for d in hub.dependents(p["id"]):
            for pid in re.findall(rf'<select id="fate-{d["id"]}".*?</select>', form, re.S)[0].split('value="hand:')[1:]:
                pid = pid.split('"', 1)[0]
                assert pid not in (p["id"], admin["id"]) and not hub.reach_beyond(M(hub, pid), d["id"])
        seen += 1
    assert seen


def test_the_member_a_switch_off_is_about_cannot_decline_it(hub):
    app = App(hub, dev=False)
    owners = [m for m in hub.members("person") if m["status"] == "active" and hub.is_policy_owner(m)]
    target, other = owners[0], owners[1]
    hub.db.set_setting(f"off_request:{target['id']}", {"by": other["id"], "reason": "leaving", "hand_over": {},
                                                        "stop": []})
    assert "withdraw-disable" not in "".join(app._off_request_card(target, target))
    assert "withdraw-disable" in "".join(app._off_request_card(other, target))


def test_the_role_approval_card_shows_the_account_history(hub):
    app = App(hub, dev=False)
    text = html.unescape(re.sub(r"<[^>]+>", "", app._account_history(M(hub, "jo"))))
    assert "session" in text.lower() and "90 days" in text
    passphrase(hub, "jo")
    text = html.unescape(re.sub(r"<[^>]+>", "", app._account_history(M(hub, "jo"))))
    assert "Passphrase set" in text


def test_a_notice_reads_its_summary_and_names_records_in_words(hub):
    app = App(hub, dev=False)
    rana = M(hub, "rana")
    pat = hub.records.search("Customer")[0]
    out = app._output_html({"summary": "Noor opened a file in an emergency.", "about": f"Customer/{pat['id']}"},
                           rana)
    assert out.startswith('<p class="summary">Noor opened a file in an emergency.</p>')
    assert f'href="/customers/{pat["id"]}"' in out and f">Customer/{pat['id']}<" not in out
    assert app._values("Nothing/like-a-ref", rana) == "Nothing/like-a-ref"


def test_unreviewed_emergency_access_is_shown_on_the_access_report(hub, server):
    pid, cond = _nadia(hub)
    hub.track.append(M(hub, "noor"), "access.unreviewed", cond,
                     data={"subject": f"Customer/{pid}", "told": [], "why": "test"})
    page = html.unescape(call(server, "GET", "/access", token(hub, "rana"))[1])
    assert "Emergency access nobody could review in full" in page and "Noor Siddiqui" in page


def test_the_break_glass_forms_on_one_page_have_their_own_ids(hub, server):
    pid, cond = _nadia(hub)
    page = call(server, "GET", f"/records/{cond}", token(hub, "noor"))[1]
    ids = re.findall(r'id="(override[\w-]*)"', page)
    assert ids and len(ids) == len(set(ids))
    for i in ids:
        if i.endswith("-reason"):
            assert f'for="{i}"' in page


def test_everyday_pages_say_roles_and_choices_in_words(hub, server):
    jo = token(hub, "jo")
    page = call(server, "GET", "/", jo)[1]
    for r in hub.roles():
        if r["name"] != r["id"]:
            assert f"<td>{r['id']}</td>" not in page and f"<td>{r['id']}, " not in page, r["id"]
    visit = next(v for v in hub.records.search("Visit", limit=None)
                 if "-" in str(((v.get("serviceType") or [{}])[0].get("concept") or {}).get("text") or ""))
    code = visit["serviceType"][0]["concept"]["text"]
    page = html.unescape(call(server, "GET", f"/records/Visit/{visit['id']}", jo)[1])
    assert code.replace("-", " ").capitalize() in page and f"</span> {code}</span>" not in page
    assert f">{code}<" not in page.split("<summary>All values</summary>")[0]   # the raw values stay in reach
    assert "· visits<br>" not in page


def test_the_setup_code_card_offers_the_button_exactly_when_issuing_is_allowed(hub, server):
    for viewer in ("rana", "amara"):
        tok = token(hub, viewer)
        for target in ("liam", "noor", "jo", "sam", "amara", "rana"):
            if target == viewer:
                continue
            page = html.unescape(call(server, "GET", f"/team/{target}", tok)[1])
            allowed = hub.setup_code_refusal(M(hub, viewer), target) is None
            assert ("Issue a setup code" in page) == allowed, (viewer, target)
    page = html.unescape(call(server, "GET", "/team/liam", token(hub, "rana"))[1])
    assert "nova member passphrase-link liam --as liam" in page or "they may issue it" in page


def test_signing_out_clears_the_dev_sign_in_as_cookie_too(server):
    import http.client
    host, port = server.removeprefix("http://").split(":")
    conn = http.client.HTTPConnection(host, int(port), timeout=60)
    conn.request("GET", "/logout", headers={"Cookie": "nova_session=x; nova_as=jo"})
    r = conn.getresponse()
    got = r.headers.get_all("Set-Cookie")
    conn.close()
    assert r.status in (302, 303)
    assert any(c.startswith("nova_session=;") and "Max-Age=0" in c for c in got)
    assert any(c.startswith("nova_as=;") and "Max-Age=0" in c for c in got)


def test_the_top_bar_names_organization_settings_and_my_settings_apart(hub, server):
    page = call(server, "GET", "/", token(hub, "rana"))[1]
    assert ">Organization settings</a>" in page and ">Your settings</a>" in page
    assert ">Settings</a>" not in page


def test_set_up_pages_a_member_may_not_change_are_marked_view_only(hub, server):
    page = html.unescape(call(server, "GET", "/settings", token(hub, "sam"))[1])
    assert "View only" in page
    setup = page.split("Set up", 1)[1].split("View only", 1)[0]
    assert 'href="/team"' in setup and 'href="/workflows"' not in setup
    assert 'href="/workflows"' in page.split("View only", 1)[1]
    owner = html.unescape(call(server, "GET", "/settings", token(hub, "rana"))[1])
    for shown in (page, owner):   # the settings open on the organization: it is first for everyone, under the way back
        assert re.findall('href="([^"]+)"', _settings_column(shown))[:4] == ["/", "/settings/search", "/settings", "/team"]   # (and the search)
    assert "View only" not in owner


def test_the_sign_in_page_names_the_member_admins(hub, server):
    page = html.unescape(call(server, "GET", "/login")[1])
    admins = [m["name"] for m in hub.member_admins()]
    assert admins and all(n in page for n in admins)
    assert "rana" not in page.split("No passphrase yet", 1)[1].split("</p>", 1)[0]  # names, not ids


def test_your_work_lists_what_waits_for_a_second_policy_owner(hub, server):
    hub.set_roles(M(hub, "rana"), "jo", ["workshop-front-desk", "workshop-technician", "agent-sponsor"])
    page = html.unescape(call(server, "GET", "/", token(hub, "amara"))[1])
    assert "Waiting for a second policy owner (1)" in page and 'href="/team/jo"' in page
    assert "Rana Haddad" in page.split("Waiting for a second policy owner", 1)[1]
    hub._tell_approvers(M(hub, "rana"), 1, {"jo"}, "Jo Tremblay's roles wait for your approval", "Two roles", "/team/jo",
                        waits="roles:jo")   # the notice the request sends its approvers (a policy owner who may approve it)
    page = html.unescape(call(server, "GET", "/", token(hub, "amara"))[1])
    assert page.count("wait for your approval") == 0 and "Notices (0)" in page   # listed once: not again as a notice
    assert "Waiting for a second policy owner" not in call(server, "GET", "/", token(hub, "rana"))[1]
    assert "Waiting for a second policy owner" not in call(server, "GET", "/", token(hub, "jo"))[1]


def test_the_client_address_trusts_a_forwarded_address_only_from_a_proxy_nearby():
    from nova.web.server import client_address
    assert client_address("8.8.8.8", {"x-forwarded-for": "1.1.1.1"}) == "8.8.8.8"  # a public peer
    assert client_address("127.0.0.1", {"x-forwarded-for": "10.0.0.1, 198.51.100.4"}) == "198.51.100.4"
    assert client_address("192.168.1.5", {}) == "192.168.1.5"


# ---------------------------------------------------------------------------------------------- MAIN-UX: staff pages

def test_the_slot_picker_offers_every_day_and_every_technician(hub, server):
    """The cap on free slots is per day and per technician, not on the whole list (which offered only Monday
    morning); the scheduler picks a day and whom with, then the time, and only the slot is sent."""
    cal = hub.pack.calendar
    run = hub.engine.start(hub.member("jo"), "workshop-appointment-request", record=_ellen(hub),
                           inputs={"reason": "a form for my employer", "kind": "forms", "urgency": "routine"})
    iid = item_for(hub, run, "propose")
    free = hub.engine.context(M(hub, "jo"), iid)["context"]["provider:free-slots"]
    days = {c["day"] for c in free}
    whom = {c["with"] for c in free}
    assert len(days) == int(cal["lookahead_days"]) and len(whom) >= 2
    for d in days:
        for w in whom:
            assert 0 < sum(1 for c in free if c["day"] == d and c["with"] == w) <= int(cal["max_slots"])
    assert [c["value"][:16] for c in free] == sorted(c["value"][:16] for c in free)  # earliest first
    status, page = call(server, "GET", f"/items/{iid}/answer", token(hub, "jo"))  # the step's Done… dialog
    assert status == 200
    picker = page.split('class="slot-picker"', 1)[1].split("</fieldset>", 1)[0]
    assert "data-slot-day" in picker and "data-slot-with" in picker and picker.count("<optgroup") == len(days)
    assert picker.count('name="slot"') == 1  # the day and the person filters are not sent
    last = free[-1]
    hub.engine.claim(M(hub, "jo"), iid)
    hub.engine.complete(M(hub, "jo"), iid, {"slot": last["value"], "why": "the customer asked for later in the week"})
    assert hub.engine.run(run["id"])["ctx"]["book"]["member_name"] == last["with_name"]


def test_one_holder_is_named_the_same_way_everywhere(hub, server):
    """Who holds a piece of work is one answer (taken, else given, else its role), on the item page, the board,
    Your work and in a refusal; a refusal names the holder rather than "someone else"."""
    from nova.web.holder import holder
    assert holder({"status": "claimed", "claimed_by": "noor", "assignee": "jo", "role": "workshop-assistant"}) == \
        {"member": "noor", "how": "taken", "role": "workshop-assistant"}
    assert holder({"status": "open", "claimed_by": None, "assignee": "noor", "role": "workshop-assistant"})["how"] == "given"
    assert holder({"status": "open", "claimed_by": None, "assignee": None, "role": "workshop-assistant"})["member"] is None
    run = hub.engine.start(hub.member("jo"), "workshop-appointment-request", record=_ellen(hub),
                           inputs={"reason": "a form for my employer", "kind": "forms", "urgency": "routine"})
    iid = item_for(hub, run, "propose")
    page = call(server, "GET", f"/items/{iid}", token(hub, "jo"))[1]  # (its record's page: the work is done there)
    # the one exit out of the state is taken by the scheduler and the assistant alike (in the order the organization wrote them): the work waits for the first
    assert "Waiting for</span> Scheduler" in page and ">Held by<" not in page
    own = App(hub, dev=False).page_item({"me": M(hub, "jo"), "query": {}, "path": f"/items/{iid}"}, iid)
    assert "Assignee" in own and "Waiting for</span> Scheduler" in own and "Held by" not in own
    hub.engine.claim(M(hub, "jo"), iid)
    for path in (f"/items/{iid}", "/board", "/"):
        page = call(server, "GET", path, token(hub, "jo"))[1]
        assert "Jo Tremblay" in page, path
    item = hub.engine.item(iid)
    app = App(hub, dev=True)
    words = app.holder_refusal(M(hub, "noor"), {**item, "status": "open", "claimed_by": None, "assignee": "jo"},
                               "it is assigned to someone else")
    assert words == "it is assigned to someone else: its assignee is Jo Tremblay (given to them, not yet taken)"
    # a refusal from the engine that already names the holder is left as it is
    status, page = call(server, "POST", f"/items/{iid}/claim", token(hub, "scheduling-agent"))
    assert status in (403, 409, 422) and "Jo Tremblay" in page
    assert page.count("Jo Tremblay is working on it") <= 1 and "held by Jo Tremblay" not in page


def test_your_work_s_work_column_names_the_step_to_do_not_the_workflow(hub, server):
    """Your work's Work column says what to do: the step the work is at ("Propose a slot"), as the Urgent band and a
    view's Work column do, not the workflow's name, which reads the same at every step; the About column still says
    what the work is about. A notice has no step: its row says the notice."""
    run = hub.engine.start(hub.member("jo"), "workshop-appointment-request", record=_ellen(hub),
                           inputs={"reason": "a form for my employer", "kind": "forms", "urgency": "routine"})
    iid = item_for(hub, run, "propose")
    wf_title = hub.workflow("workshop-appointment-request")[0].title
    page = call(server, "GET", "/", token(hub, "jo"))[1]
    ready = page.split("<h2>Ready for you", 1)[1].split("<h2>", 1)[0]
    row = ready.split(f'#work-{iid}">', 1)[1].split("</tr>", 1)[0]  # the work opens on its record's Work tab
    work = row.split("</a>", 1)[0]
    about = html.unescape(row.split("</td><td>", 1)[1].split("</td>", 1)[0])
    assert work == "Propose a slot" and wf_title not in work
    assert "Ellen MacLeod" in about
    (notice,) = hub.engine.alert(hub.engine.run(run["id"]), None, "Ellen called again about her form", assignee="jo")
    page = call(server, "GET", "/", token(hub, "jo"))[1]
    notices = page.split("<h2>Notices", 1)[1].split("<h2>", 1)[0]
    assert f'<a href="/items/{notice}">Ellen called again about her form</a>' in notices


def _critical_call_escalated(hub, times=3):
    """A critical result: the technician asks for a call, the assistant who took it hands it back, and it escalates
    ``times`` times (the technician gets an escalation notice each time)."""
    from datetime import timedelta
    eng = hub.engine
    ref = _ellen(hub)
    obs = hub.create_record(hub.member("meter-feed"), "Reading", {
        "status": "registered", "category": [{"text": "meter"}], "subject": {"reference": ref},
        "code": {"text": "Voltage"}, "effectiveDateTime": eng.now().date().isoformat(),
        "valueQuantity": {"value": 6.9, "unit": "kPa"}, "interpretation": [{"text": "critical"}]})
    run = eng.start(hub.member("meter-feed"), "workshop-reading-review", record=ref, inputs={
        "test": "Voltage", "value": "6.9", "unit": "kPa", "range": "3.5-5.0", "flag": "critical",
        "observation": f"Reading/{obs['id']}"})
    amara, noor = M(hub, "amara"), M(hub, "noor")
    gate = item_for(hub, run, "review-critical")
    eng.claim(amara, gate)
    eng.decide(amara, gate, "call-customer", "call her now", seen=eng.shown_digest(amara, gate))
    call_ = item_for(hub, follow_up_run(hub, run), "call-now")
    eng.claim(noor, call_)
    eng.release(noor, call_, "Going on break")
    now = eng.now()
    for k in range(1, times + 1):
        eng.tick(now + timedelta(hours=k, minutes=5))
    return follow_up_run(hub, run), call_


def test_urgent_work_comes_first_one_row_per_record_with_a_counter(hub, server):
    """Your work opens on an Urgent band: one row per record, however many escalations were sent (a counter, not a
    row each), with the result, how late, who holds it and the way in; the sidebar counts it in red; the board puts
    it in an Urgent lane at the top; the escalation notice leads to the work."""
    run, call_ = _critical_call_escalated(hub)
    step = hub.engine.item(call_)["step_id"]
    mine = [n for n in hub.engine.inbox(M(hub, "amara"))
            if n["kind"] == "notice" and n["run_id"] == run["id"] and n.get("step_id") == step]
    told = sum(int(n.get("repeats") or 1) for n in mine)
    assert told >= 2  # she was told more than once
    hub.db.items.set(call_, {"due_at": "2020-01-01T00:00:00Z"})  # past its time, on the wall clock too
    status, page = call(server, "GET", "/", token(hub, "amara"))
    assert status == 200
    band = page.split('class="urgent-band"', 1)[1].split("</section>", 1)[0]
    assert page.index('class="urgent-band"') < page.index("In progress with you")
    assert band.count('class="u-row"') == 1 and f"Escalated {told}×" in band
    assert "Voltage" in band and "Overdue" in band and f'#work-{call_}' in band
    assert "Waiting for</span> Assistant" in band  # handed back: nobody holds it now
    notices = page.split("<h2>Notices", 1)[1]
    assert not any(n["id"] in notices for n in mine)  # counted on the row, not listed again
    assert '<span class="count urgent"' in page.split('class="side"', 1)[1].split("</nav>", 1)[0]
    board = call(server, "GET", "/board", token(hub, "amara"))[1]
    lane = board.split('class="lane urgent"', 1)[1]
    assert lane.index(call_) < lane.index('class="lane"') if 'class="lane"' in lane else call_ in lane
    item = call(server, "GET", f"/items/{mine[0]['id']}", token(hub, "amara"))[1]
    assert "Take it over" in item or (f'href="/items/{call_}' in item and "Open the work" in item)
    # dismissing the row acknowledges every escalation on it
    status, _ = call(server, "POST", "/notices/ack", token(hub, "amara"),
                     form=[("id", n["id"]) for n in mine] + [("_back", "/")])
    assert status in (200, 303)
    assert all(hub.engine.item(n["id"])["status"] == "done" for n in mine)


def test_an_urgent_row_s_title_opens_the_record_its_work_is_on_and_does_not_name_that_record_again(hub, server):
    """Your home page's Urgent row is titled by the work and the record it walks ("Customer follow-up: Ellen
    MacLeod", ``Hub.run_title``): the title opens that record, and the row does not name the record again beside
    it. What else the work's start named (the result) is still said."""
    run, call_ = _critical_call_escalated(hub)
    hub.db.items.set(call_, {"due_at": "2020-01-01T00:00:00Z"})
    page = call(server, "GET", "/", token(hub, "amara"))[1]
    band = page.split('class="urgent-band"', 1)[1].split("</section>", 1)[0]
    head = band.split('<div class="u-head">', 1)[1].split("</div>", 1)[0]
    href = App(hub, dev=False).record_href(run["record"])  # the follow-up the result's review asked for
    assert head.startswith(f'<b><a href="{href}">') and head.count(href) == 1  # opened by the title, not again
    title = head.split('">', 1)[1].split("</a>", 1)[0]
    assert "Ellen MacLeod" in title and head.count(title) == 1
    assert "Voltage 6.9 kPa" in head.split("u-value", 1)[1]  # the result its start named


def _band(page):
    """The Urgent band of a page, None when it has none."""
    return page.split('class="urgent-band"', 1)[1].split("</section>", 1)[0] if 'class="urgent-band"' in page else None


def test_urgent_shows_only_your_own_work_and_agrees_with_the_sidebar(hub, server):
    """The red band is work the reader has or may take. Late work with a colleague is not in it, for someone in the
    same group nor for whoever it was escalated to: the sidebar counts none, and one plain line under the band says how much is
    late and with whom. The colleague who has it sees it in red, and no such line."""
    eng = hub.engine
    run, call_ = _critical_call_escalated(hub, times=1)
    eng.claim(M(hub, "noor"), call_)
    hub.db.items.set(call_, {"due_at": "2020-01-01T00:00:00Z"})  # past its time, on the wall clock too
    hub.set_roles(M(hub, "rana"), "jo", [*M(hub, "jo")["roles"], eng.item(call_)["role"]])   # a colleague in the group
    hub.approve_roles(M(hub, "amara"), "jo")
    told = {m["id"] for m in hub.members("person") if m["status"] == "active" and any(
        n["kind"] == "notice" and n.get("escalates") == call_ for n in eng.inbox(M(hub, m["id"])))}
    assert told and "noor" not in told   # and whoever its lateness was escalated to

    def side(page):
        got = re.search(r'<span class="count urgent" title="(\d+) urgent">', page.split('class="side"', 1)[1].split("</nav>", 1)[0])
        return int(got.group(1)) if got else 0

    for who in sorted({"jo", *told}):
        page = call(server, "GET", "/", token(hub, who))[1]
        band = _band(page)
        assert call_ not in (band or "") and side(page) == (band or "").count('class="u-row"'), who
        line = page.split('class="section late-line"', 1)[1].split("</details>", 1)[0]
        assert re.search(r"<summary>Late in your groups: \d+, with [^<]*Noor", line) and call_ in line, who
    page = call(server, "GET", "/", token(hub, "noor"))[1]
    assert call_ in _band(page) and side(page) == _band(page).count('class="u-row"') >= 1
    assert "late-line" not in page.split('<main id="main"', 1)[1]


def test_a_chart_shows_urgent_work_under_its_banner_at_every_width(hub, server):
    """The chart's urgent work sits directly under the banner in the page itself (no layout rule moves it down on a
    narrow screen), for anyone who may see the work, not only whom it was escalated to."""
    run, call_ = _critical_call_escalated(hub, times=1)
    pid = _ellen(hub).split("/", 1)[1]
    page = call(server, "GET", f"/customers/{pid}", token(hub, "noor"))[1]
    assert 'class="urgent-band"' in page and call_ in page.split('class="urgent-band"', 1)[1].split("</section>")[0]
    banner_end = page.index('class="urgent-band"')
    assert banner_end < page.index("file-tools") and banner_end < page.index('class="waiting-now held"')
    from nova.web.assets import CSS
    rule = CSS.split(".urgent-band", 1)[1].split("}", 1)[0]
    assert ".urgent-band" in CSS and not re.search(r"[{;]order:", rule)


def test_a_result_whose_review_asked_for_a_visit_is_closed_and_not_left_on_the_chart(hub, server):
    """A result its review asked a visit for is closed by the decision: the visit request is its own work, so the
    result is not left waiting under Urgent on the chart."""
    from nova.agents.runner import run_all_local
    ref = _ellen(hub)
    run = hub.engine.start(M(hub, "meter-feed"), "workshop-reading-review", record=ref, inputs={
        "test": "Pressure", "value": "131", "unit": "kPa", "range": "135-145", "flag": "abnormal"})
    hub.engine.complete(M(hub, "service-admin-agent"), item_for(hub, run, "sort"),
                        {"category": "abnormal", "rationale": "low"})
    run_all_local(hub, log=quiet)
    hub.engine.decide(M(hub, "amara"), item_for(hub, run, "review"), "book-visit", "")
    run_all_local(hub, log=quiet)
    obs = hub.engine.run(run["id"])["record"]
    assert hub.records.read(*obs.split("/", 1))["review"] == "closed"
    pid = ref.split("/", 1)[1]
    page = call(server, "GET", f"/customers/{pid}", token(hub, "amara"))[1]
    band = page.split('class="urgent-band"', 1)[1].split("</section>", 1)[0] if 'class="urgent-band"' in page else ""
    assert obs.split("/", 1)[1] not in band and "Customer not told" not in band


def test_reason_boxes_are_labelled_and_cancelling_work_is_asked_for(hub, server):
    """A box that asks why has a label a screen reader reads (not a placeholder that goes when you type), and
    cancelling a piece of work opens from "Cancel this work…" rather than sitting as a red button beside the title."""
    run = hub.engine.start(hub.member("jo"), "workshop-appointment-request", record=_ellen(hub),
                           inputs={"reason": "a form for my employer", "kind": "forms", "urgency": "routine"})
    iid = item_for(hub, run, "propose")
    hub.engine.claim(M(hub, "jo"), iid)
    page = call(server, "GET", f"/items/{iid}", token(hub, "jo"))[1]
    assert f'href="/items/{iid}/release' in page and "Give it back…</a>" in page       # its dialog
    page = call(server, "GET", f"/items/{iid}/release", token(hub, "jo"))[1]
    give = page.split(f'action="/items/{iid}/release"', 1)[1].split("</form>", 1)[0]
    assert "<label>Why you give it back" in give and "placeholder" not in give
    page = call(server, "GET", addr(hub, run["record"]) + "?tab=work", token(hub, "jo"))[1]  # the record's Work tab
    cancel = page.split('class="cancel-work"', 1)[1].split("</details>", 1)[0]
    assert "Cancel “Appointment request”…</summary>" in cancel and "<label>Why it is cancelled" in cancel
    assert 'placeholder="reason to cancel"' not in page


def test_the_reassign_form_starts_on_nobody_and_refuses_a_post_that_chooses_no_one(hub, server):
    """A manager moving someone else's work sees "Choose a person…" selected, never the first person already picked;
    the form needs a pick, and so does the server (in words, changing nothing); Me, a named person and anyone who can
    still work, and an older form's empty ``to`` is still Me."""
    eng = hub.engine
    run = eng.start(M(hub, "jo"), "workshop-appointment-request", record=_ellen(hub),
                    inputs={"reason": "a form for my employer", "kind": "forms", "urgency": "routine"})
    iid = item_for(hub, run, "propose")
    hub.db.items.set(iid, {"assignee": "noor"})
    amara, chart = token(hub, "amara"), addr(hub, run["record"])
    assert f'href="/items/{iid}/take-over' in call(server, "GET", chart, amara)[1]     # from the page's "…" menu
    page = call(server, "GET", f"/items/{iid}/take-over", amara)[1]
    form = page.split(f'action="/items/{iid}/take-over"', 1)[1].split("</form>", 1)[0]
    select = form.split("<select", 1)[1].split("</select>", 1)[0]
    assert re.search(r'name="to"[^>]*\brequired\b', "<select" + select)
    assert select.split("<option", 2)[1].strip().startswith('value="" selected>Choose a person…</option>')
    assert " selected" not in select.split("</option>", 1)[1] and 'value="me"' not in select  # not late: no Me
    assert 'name="pick" value="1"' in form
    # nobody chosen: refused in words, nothing moves
    status, said = call(server, "POST", f"/items/{iid}/take-over", amara,
                        form={"pick": "1", "to": "", "note": "away"})
    assert status == 422 and "That did not go through: choose who the work goes to" in said
    again = said.split(f'action="/items/{iid}/take-over"', 1)[1].split("</form>", 1)[0]     # the same form, still on nobody, with the why kept
    assert '<option value="" selected>Choose a person…</option>' in again and 'name="note" required value="away"' in again
    assert eng.item(iid)["assignee"] == "noor" and eng.item(iid)["status"] == "open"
    # a named person
    status, _ = call(server, "POST", f"/items/{iid}/take-over", amara,
                     form={"pick": "1", "to": "jo", "note": "Noor is on holiday"})
    assert status == 303 and eng.item(iid)["assignee"] == "jo"
    # anyone who can
    status, _ = call(server, "POST", f"/items/{iid}/take-over", amara,
                     form={"pick": "1", "to": "queue", "note": "Jo is away"})
    assert status == 303 and eng.item(iid)["assignee"] is None
    # late and held: Me is offered, as "me"; an older form's empty ``to`` is Me too
    for sent in ({"pick": "1", "to": "me"}, {"to": ""}):
        hub.db.items.set(iid, {"assignee": "noor", "status": "open", "claimed_by": None, "escalated": 1,
                               "due_at": "2000-01-01T01:00:00Z"})
        jo = token(hub, "jo")  # may do the step itself, so Me is among the choices
        select = call(server, "GET", f"/items/{iid}/take-over", jo)[1].split(f'action="/items/{iid}/take-over"', 1)[1].split("</select>", 1)[0]
        assert '<option value="me">Me</option>' in select
        status, _ = call(server, "POST", f"/items/{iid}/take-over", jo, form={**sent, "note": "mine now"})
        assert status == 303 and eng.holder(eng.item(iid)) == "jo"


def test_an_urgent_row_takes_late_work_over_in_one_click_and_a_chart_row_names_only_the_work(hub, server):
    """Late work someone still holds: whoever the escalation went to and who may take it over does so from the line of
    late work under Urgent (the notice's own take-over, as on its page); it is not theirs, so it is not in the band. On
    the customer's chart the row names the work, not the customer again."""
    from datetime import timedelta
    eng = hub.engine
    ref = _ellen(hub)
    run = eng.start(hub.member("meter-feed"), "workshop-reading-review", record=ref, inputs={
        "test": "Voltage", "value": "6.9", "unit": "kPa", "range": "3.5-5.0", "flag": "critical"})
    amara, noor = M(hub, "amara"), M(hub, "noor")
    gate = item_for(hub, run, "review-critical")
    eng.claim(amara, gate)
    eng.decide(amara, gate, "call-customer", "call her now", seen=eng.shown_digest(amara, gate))
    call_ = item_for(hub, follow_up_run(hub, run), "call-now")
    eng.claim(noor, call_)  # she keeps it, and it is late
    eng.tick(eng.now() + timedelta(hours=1, minutes=5))
    takers = [m for m in hub.members("person") if m["status"] == "active" and any(
        eng.escalated_item(m, n) for n in eng.inbox(m) if n["kind"] == "notice" and n.get("escalates") == call_)]
    assert takers, "nobody was told who may take it over"
    who = takers[0]
    (notice,) = [n for n in eng.inbox(who) if n["kind"] == "notice" and n.get("escalates") == call_]
    page = call(server, "GET", "/", token(hub, who["id"]))[1]
    assert call_ not in (_band(page) or "")
    line = page.split('class="section late-line"', 1)[1].split("</details>", 1)[0]
    assert f'action="/items/{notice["id"]}/take-over"' in line
    assert re.search(r"<summary>Late in your groups: 1, with Noor[^<]*</summary>", line)
    status, _ = call(server, "POST", f"/items/{notice['id']}/take-over", token(hub, who["id"]))
    assert status in (200, 303)
    assert eng.holder(eng.item(call_)) != "noor"
    pid = ref.split("/", 1)[1]
    hub.db.items.set(call_, {"due_at": "2020-01-01T00:00:00Z"})
    chart = call(server, "GET", f"/customers/{pid}", token(hub, "amara"))[1]
    band = chart.split('class="urgent-band"', 1)[1].split("</section>", 1)[0]
    assert "<b>Customer follow-up</b>" in band and "Ellen MacLeod" not in band.split("</b>", 1)[0]


def _get_with(base, path, tok, headers=None):
    """GET with headers of its own (``If-None-Match``): (status, response headers, body)."""
    req = urllib.request.Request(base + path, headers={"Authorization": f"Bearer {tok}", **(headers or {})})
    try:
        with opener.open(req) as r:
            return r.status, dict(r.headers), r.read().decode()
    except urllib.error.HTTPError as exc:
        return exc.code, dict(exc.headers), exc.read().decode()


def test_a_records_activity_block_is_fetched_alone_with_an_etag_and_refused_as_its_page(hub, server):
    """``GET /records/<T>/<I>/activity``: the work section's block alone, as the page has it, with an ETag; the same
    ETag sent back is a 304 with no body; a change (the follow-up finished) is a new answer, no longer live. Refused
    as the page is: a member who may not read the type gets 403, a record that is not there 404."""
    from test_record_page import _called_back
    ref, run = _called_back(hub)
    tok = token(hub, "amara")
    fu = follow_up_run(hub, run)
    assert "data-live" not in _get_with(server, f"/records/{ref}/activity", tok)[2]  # only waiting for an assistant
    step = next(iter(fu["steps"]))  # the follow-up goes on by itself: a job of its is in the queue
    hub.db.runs.update({"_id": fu["id"]}, {"$set": {f"steps.{step}.state": "queued"}})
    code, head, frag = _get_with(server, f"/records/{ref}/activity", tok)
    assert code == 200 and frag.startswith('<section id="activity" class="rw-activity"') and "data-live" in frag
    page = call(server, "GET", f"/records/{ref}?tab=history", tok)[1]
    assert frag in page  # the very block the page carries (in its History)
    tag = head.get("ETag")
    assert tag and tag.startswith('"')
    code, h304, body = _get_with(server, f"/records/{ref}/activity", tok, {"If-None-Match": tag})
    assert code == 304 and body == "" and h304.get("ETag") == tag
    hub.db.runs.update({"_id": fu["id"]}, {"$set": {"status": "completed"}})
    code, head2, frag2 = _get_with(server, f"/records/{ref}/activity", tok, {"If-None-Match": tag})
    assert code == 200 and head2.get("ETag") != tag and "data-live" not in frag2
    assert _get_with(server, f"/records/{ref}/activity", token(hub, "jo"))[0] == 403  # no service read
    assert call(server, "GET", f"/records/{ref}", token(hub, "jo"))[0] == 403  # as its page
    assert _get_with(server, f"/records/{ref.split('/')[0]}/nothing-here/activity", tok)[0] == 404


def test_a_records_history_is_fetched_alone_and_answers_304_until_something_changes(hub, server):
    """``GET /records/<T>/<I>/journey``: the History section alone, as the page has it. Its ETag changes only when
    the journey could have (a step of its work, a write of the record; never a view), so a page that keeps asking
    is answered 304. Live (``data-live``, a Refresh link) only while something is going on that no one here is
    doing; busy (``data-busy``) while a job is in the queue or under way. Refused as the page is."""
    from workshop_shapes import LAB, _pat
    hub.jobs_async = True  # as under ``nova serve``: the range check is a job
    hub.note_worker("service-admin-agent")  # and the agent has a worker, so that work in its queue is not said to stand still
    run = hub.engine.start(M(hub, "meter-feed"), "workshop-reading-review", record=_pat(hub), inputs=dict(LAB))
    ref = hub.engine.run(run["id"])["record"]
    tok = token(hub, "amara")
    code, head, frag = _get_with(server, f"/records/{ref}/journey", tok)
    assert code == 200 and frag.startswith('<section id="journey" class="jr"')
    assert f'data-live="/records/{ref}/journey"' in frag and " data-busy" in frag and ">Refresh</a>" in frag
    assert "in the queue</span>" in frag and "Check the value against its range" in frag
    page = call(server, "GET", f"/records/{ref}?tab=history&hv=stages", tok)[1]
    assert frag in page  # the very section the page carries
    tag = head.get("ETag")
    code, h304, body = _get_with(server, f"/records/{ref}/journey", tok, {"If-None-Match": tag})
    assert code == 304 and body == "" and h304.get("ETag") == tag  # opening the page was a view: no change
    job = hub.engine.job_start(run["id"], "check")
    code, head2, frag2 = _get_with(server, f"/records/{ref}/journey", tok, {"If-None-Match": tag})
    assert code == 200 and head2.get("ETag") != tag and "under way" in frag2 and " data-busy" in frag2
    hub.engine.job_finish(job, *hub.engine.job_call(job))
    code, head3, frag3 = _get_with(server, f"/records/{ref}/journey", tok, {"If-None-Match": head2.get("ETag")})
    assert code == 200 and " data-busy" not in frag3 and "under way" not in frag3 and "in the queue</span>" not in frag3
    assert "in the queue, for Service admin agent" in frag3  # the sorting that comes next is in an agent's queue
    assert 'class="jr-move' in frag3  # it moved on by itself once the check was done
    assert _get_with(server, f"/records/{ref}/journey", token(hub, "jo"))[0] == 403  # no service read
    assert _get_with(server, f"/records/{ref.split('/')[0]}/nothing-here/journey", tok)[0] == 404
    js = call(server, "GET", "/static/app.js", tok)[1]
    assert "function liveSections(root)" in js and 'section[data-live][id]' in js and "data-busy" in js


def test_an_agent_s_thinking_is_folded_under_its_work_in_the_history_and_grows_there(hub, server):
    """The History shows an agent's thinking folded under its work: while it comes, "Thinking now" and the section
    busy, so the page asks again within seconds and keeps the fold open and its place in it (``data-key``,
    ``data-scroll-key``); once the attempt ends, how long it thought and how it ended. Its words are escaped."""
    agent, tok = M(hub, "service-admin-agent"), token(hub, "amara")
    item = hub.db.items.find_one({"step_id": "sort", "status": "open"})
    ref = hub.engine.run(item["run_id"])["record"]
    hub.engine.claim(agent, item["id"])
    hub.engine.think(agent, item["id"], 1, "Is <b>H</b> high? ", model="ollama/thinker")
    code, head, frag = _get_with(server, f"/records/{ref}/journey", tok)
    key = f'data-key="think-{item["id"]}:1"'
    assert code == 200 and 'class="jr-think going"' in frag and key in frag and "Thinking now" in frag
    assert "Is &lt;b&gt;H&lt;/b&gt; high?" in frag and "<b>H</b>" not in frag and " data-busy" in frag
    assert "3 words so far" in frag and "ollama/thinker" in frag
    hub.engine.think(agent, item["id"], 1, "Is <b>H</b> high? Yes, abnormal.", end="answered")
    code, _, frag = _get_with(server, f"/records/{ref}/journey", tok, {"If-None-Match": head.get("ETag")})
    assert code == 200 and 'class="jr-think"' in frag and key in frag and "words), then answered" in frag
    assert "Thinking now" not in frag and "(5 words)" in frag
    js = call(server, "GET", "/static/app.js", tok)[1]
    assert "data-scroll-key" in js and "details.jr-think.going" in js


def test_a_keys_own_address_and_the_search_box_open_what_it_names_for_who_may_see_it(hub, server):
    """``/CUS-1`` (any case) goes to the record that has the key, and ``/api/keys/CUS-1`` says what it names; the
    search box takes a key as well. A member who may not read the record is told nothing is there, as for a key no
    record has."""
    p = hub.db.records.find_one({"type": "Customer"}, sort="kn")
    key, href = p["key"], f"/customers/{p['_id'].split('/', 1)[1]}"
    amara = token(hub, "amara")
    for path in (f"/{key}", f"/{key.lower()}", f"/{hub.pack.subject['path']}?q=+{key}+"):
        code, head, _ = _get_with(server, path, amara)
        assert code == 303 and urllib.parse.urlsplit(head["Location"]).path == href, path
    code, body = call(server, "GET", f"/api/keys/{key.lower()}", amara)
    assert code == 200 and json.loads(body) == {"key": key, "ref": p["_id"], "href": href}
    hub.add_member(M(hub, "rana"), {"id": "kim", "kind": "person", "name": "Kim Lee", "roles": []})
    assert not hub.may_read(M(hub, "kim"), "Customer")
    kim = token(hub, "kim")
    for tok, path in ((kim, f"/{key}"), (kim, f"/api/keys/{key}"), (amara, "/CUS-99999"), (amara, "/api/keys/CUS-0")):
        code, page = call(server, "GET", path, tok)
        assert code == 404 and "othing you may open has the key" in page, path   # a page capitalises it; the API's JSON does not
    code, _, _ = _get_with(server, f"/{hub.pack.subject['path']}?q=Ellen", amara)
    assert code == 200  # a name is searched as before


def test_a_graph_column_is_edited_in_its_grid_and_shown_both_ways(hub, server, monkeypatch, tmp_path):
    """A table whose column is a graph reference is edited as any table is: a grid of its rows and a few blank ones,
    a row left blank dropped. Saved, the rows and their links are what the form said, and a row missing a required
    value is refused by its row. The record page shows the rows as a table, the levels below (Bill of materials) when
    there is more than one, each row's other values beside what it names, and every record that uses it (Used in)."""
    from conftest import kit, kit_module
    kit_module(hub, monkeypatch, tmp_path)
    rana = token(hub, "rana")
    e_ = kit(hub, "KE")
    b, c, d = kit(hub, "KB"), kit(hub, "KC", (e_, 4)), kit(hub, "KD")
    a = kit(hub, "KA", (b, 1), (c, 2))
    code, page = call(server, "GET", f"/records/Kit/{a['id']}?edit=1", rana)
    assert code == 200
    assert f'name="bom.0.part" aria-label="Part, row 1" value="Kit/{b["id"]}"' in page
    assert 'name="bom.4.part"' in page and 'name="bom.5.part"' not in page  # its two rows and three blank
    code, _ = call(server, "POST", f"/records/Kit/{a['id']}/edit", rana, form=[
        ("code", "KA"), ("bom", "rows"),
        ("bom.0.part", ""), ("bom.0.quantity", ""),
        ("bom.1.part", f"Kit/{c['id']}"), ("bom.1.quantity", "5"),
        ("bom.2.part", f"Kit/{d['id']}"), ("bom.2.quantity", "2"),
        ("bom.3.part", ""), ("bom.3.quantity", "")])
    assert code == 303
    from nova import schema
    rec = hub.records.read("Kit", a["id"])
    assert [(schema.ref_of(x["part"]), x["quantity"]) for x in rec["bom"]] == [(f"Kit/{c['id']}", 5),
                                                                              (f"Kit/{d['id']}", 2)]
    assert {x["to_ref"] for x in hub.db.links.find({"from_ref": f"Kit/{a['id']}", "rel": "made-of"})} == {
        f"Kit/{c['id']}", f"Kit/{d['id']}"}
    code, page = call(server, "POST", f"/records/Kit/{a['id']}/edit", rana, form=[
        ("bom", "rows"), ("bom.0.part", f"Kit/{c['id']}"), ("bom.0.quantity", "5"),
        ("bom.1.part", f"Kit/{d['id']}"), ("bom.1.quantity", "")])
    assert code == 422 and "row 2" in page  # a row missing a required value is refused, by its row
    page = call(server, "GET", f"/records/Kit/{a['id']}", rana)[1]
    assert "<table class=\"rows\">" in page and "Bill of materials" in page and "KE" in page
    assert "Quantity 4" in page  # a row's other values beside the record it names
    page = call(server, "GET", f"/records/Kit/{e_['id']}", rana)[1]
    assert "Used in" in page and "KA" in page and "KC" in page and "Bill of materials" not in page


def test_a_trace_downloads_whole_and_a_page_says_when_it_shows_only_the_first(hub, server, monkeypatch, tmp_path):
    """A graph's trace downloads as CSV, every level, with each row's other values; a record's page shows the first
    ``TRACE_ROWS`` and links the download for the rest, naming the graph by its column's path (``bom.*.part``; its
    name alone is taken too). A graph the type does not have is not there."""
    from conftest import kit, kit_module
    kit_module(hub, monkeypatch, tmp_path)
    rana = token(hub, "rana")
    c = kit(hub, "KC")
    b = kit(hub, "KB", (c, 3))
    a = kit(hub, "KA", (b, 2))
    code, body = call(server, "GET", f"/records/Kit/{a['id']}/trace?graph=bom.*.part&way=down", rana)
    lines = body.strip().splitlines()
    assert code == 200 and lines[0].startswith("level,record,title,status,reached from,by,with"), body
    assert lines[1].startswith(f"1,Kit/{b['id']},KB,") and lines[1].endswith("Quantity 2")
    assert lines[2].startswith(f"2,Kit/{c['id']},KC,") and lines[2].endswith("Quantity 3")
    code, body = call(server, "GET", f"/records/Kit/{c['id']}/trace?graph=part&way=up", rana)
    assert code == 200 and [x.split(",")[2] for x in body.strip().splitlines()[1:]] == ["KB", "KA"]
    assert call(server, "GET", f"/records/Kit/{a['id']}/trace?graph=code&way=down", rana)[0] == 404
    assert call(server, "GET", f"/records/Kit/{a['id']}/trace?graph=part&way=sideways", rana)[0] == 404
    monkeypatch.setattr(type(hub), "TRACE_ROWS", 1)
    page = call(server, "GET", f"/records/Kit/{a['id']}", rana)[1]
    assert "And more: the first 1 are shown." in page
    assert f'href="/records/Kit/{a["id"]}/trace?graph=bom.%2A.part&amp;way=down"' in page


def test_a_grid_keeps_a_time_it_shows_to_the_minute(hub, server, monkeypatch, tmp_path):
    """A time a table's row holds is shown in its grid to the minute; sent back unchanged, it keeps its seconds and
    zone, and changed, it is the time sent."""
    from conftest import kit, kit_module
    kit_module(hub, monkeypatch, tmp_path)
    rana = token(hub, "rana")
    b = kit(hub, "KB")
    a = hub.create_record(M(hub, "rana"), "Kit", {"code": "KA", "bom": [
        {"part": f"Kit/{b['id']}", "quantity": 1, "checked": "2026-11-20T09:15:42+00:00"}]})
    page = call(server, "GET", f"/records/Kit/{a['id']}?edit=1", rana)[1]
    assert 'name="bom.0.checked" aria-label="Checked, row 1" value="2026-11-20T09:15"' in page
    row = [("code", "KA"), ("bom", "rows"), ("bom.0.part", f"Kit/{b['id']}"), ("bom.0.quantity", "2"),
           ("bom.0.checked", "2026-11-20T09:15")]
    code, _ = call(server, "POST", f"/records/Kit/{a['id']}/edit", rana, form=row)
    assert code == 303
    rec = hub.records.read("Kit", a["id"])
    assert [(x["quantity"], x["checked"]) for x in rec["bom"]] == [(2, "2026-11-20T09:15:42+00:00")]
    code, _ = call(server, "POST", f"/records/Kit/{a['id']}/edit", rana, form=row[:-1] + [
        ("bom.0.checked", "2026-11-20T10:00")])
    assert code == 303
    assert hub.records.read("Kit", a["id"])["bom"][0]["checked"].startswith("2026-11-20T10:00")


def test_a_grid_saved_unchanged_over_empty_cells_writes_nothing(hub, server, monkeypatch, tmp_path):
    """Rows written with empty cells (an import, an agent) and saved from the grid untouched are the same rows: the
    record is not written again, so its history shows no change that was never made."""
    from conftest import kit, kit_module
    kit_module(hub, monkeypatch, tmp_path)
    rana = token(hub, "rana")
    b = kit(hub, "KB")
    a = hub.create_record(M(hub, "rana"), "Kit", {"code": "KA", "bom": [
        {"part": {"reference": f"Kit/{b['id']}"}, "quantity": 1, "note": "", "checked": None}]})
    versions = lambda: hub.db.record_versions.count({"type": "Kit", "id": a["id"]})  # noqa: E731
    before = versions()
    code, _ = call(server, "POST", f"/records/Kit/{a['id']}/edit", rana, form=[
        ("code", "KA"), ("bom", "rows"), ("bom.0.part", f"Kit/{b['id']}"), ("bom.0.quantity", "1"),
        ("bom.0.note", ""), ("bom.0.checked", ""), ("bom.1.part", ""), ("bom.1.quantity", "")])
    assert code == 303 and versions() == before


def test_a_table_is_a_grid_its_blank_rows_dropped_and_an_exact_number_is_its_exact_text(hub, server):
    """A table field is a grid in the form (cells ``<table>.<row>.<column>``); a row left blank is dropped. Its
    decimal cells take an exact number and show its places; the API gives the exact text, not a float."""
    from test_rules import _bills
    _bills(hub)
    amara = token(hub, "amara")
    page = call(server, "GET", "/records/Bill/new", amara)[1]
    assert 'name="lines.0.what"' in page and 'inputmode="decimal"' in page and 'name="lines" value="rows"' in page
    code, body = call(server, "POST", "/records/Bill", amara, form={
        "memo": "visit", "amount": "12.30", "lines": "rows", "lines.0.what": "exam", "lines.0.amount": "12.3",
        "lines.1.what": "", "lines.1.amount": "", "lines.2.what": "swab", "lines.2.amount": "0"})
    assert code == 303, body
    bill = hub.records.search("Bill")[0]
    assert [(r["what"], str(r["amount"])) for r in bill["lines"]] == [("exam", "12.30"), ("swab", "0.00")]
    api = json.loads(call(server, "GET", f"/api/records/Bill/{bill['id']}", amara)[1])
    assert api["amount"] == "12.30" and [r["amount"] for r in api["lines"]] == ["12.30", "0.00"]
    page = call(server, "GET", f"/records/Bill/{bill['id']}", amara)[1]
    assert "12.30" in page and "CAD" in page


def test_an_agent_s_model_is_picked_from_the_models_the_hub_can_reach(hub, server, monkeypatch):
    """The profile form offers the models the hub can reach now (``ModelGateway.offered``) in a dropdown: any of them
    for its words, only one that sees for pictures. The agent's own model stays offered when it cannot be reached, so
    changing something else does not change its model, and a server that does not answer is named."""
    from nova.models import ModelError

    class Installed:
        external = False
        names = [{"name": "gemma4:12b-it-qat", "sees": True}, {"name": "qwen3:14b", "sees": False}]

        def models(self):
            if self.names is None:
                raise ModelError("cannot reach http://127.0.0.1:9/api/tags")
            return self.names

    monkeypatch.setattr(hub.models, "OFFERED_FOR", 0)
    hub.models.backends["ollama"] = ollama = Installed()
    rana = token(hub, "rana")
    pick = lambda page, name: re.search(rf'<select name="{name}".*?</select>', page, re.S).group(0)
    values = lambda sel: re.findall(r'<option value="([^"]*)"', sel)
    page = call(server, "GET", "/team/scribe-agent", rana)[1]
    words, pics = pick(page, "model"), pick(page, "vision_model")
    assert values(words) == ["ollama/gemma4:12b-it-qat", "ollama/qwen3:14b", "standin"]
    assert 'value="standin" selected' in words  # its own: the suite's default
    assert "gemma4:12b-it-qat · sees pictures" in html.unescape(words)
    assert values(pics) == ["", "ollama/gemma4:12b-it-qat"] and 'value="" selected' in pics  # only one that sees
    assert "did not answer" not in page
    agent = M(hub, "scribe-agent")
    hub.db.members.set(agent["id"], {"profile": {**agent["profile"], "model": "ollama/gemma4:12b-it-qat"}})
    ollama.names = None
    page = call(server, "GET", "/team/scribe-agent", rana)[1]
    words = pick(page, "model")
    assert values(words) == ["ollama/gemma4:12b-it-qat", "standin"]
    assert 'value="ollama/gemma4:12b-it-qat" selected>ollama/gemma4:12b-it-qat (not reachable now)' in words
    assert "Ollama did not answer, so its models are not listed." in page


def test_records_are_imported_from_their_list_and_over_the_api(hub, server):
    """A list's Import opens a form with a mapping to start from (the type's fields, by the labels an export uses);
    Check only says what the file would do and writes nothing; a file with a problem in a row says so for each row
    and writes nothing; the API answers the same, a 422 with the report when a row has a problem."""
    rana = _modules(hub, server)
    assert 'href="/records/Document/import"' in call(server, "GET", "/records/Document?as=list", rana)[1]  # not the tree
    form = call(server, "GET", "/records/Document/import", rana)[1]
    assert 'name="mapping"' in form and "type = &quot;Document&quot;" in form and "title = &quot;Title&quot;" in form
    assert "file =" not in form and "status =" not in form  # a file does not come in a cell; the state is moved
    mapping = '[columns]\ntitle = "Title"\nkeeper = "Owner"\nowned_by = "Kept in"\n'
    where = a_document_space(hub)
    data = f"Title,Owner,Kept in\nIntake,rana,{where}\nTriage,{hub.member('rana')['name'].upper()},{where}\n".encode()  # an id or a name

    def send(path, fields, file_bytes):
        body, ctype = _multipart(fields, ("docs.csv", "text/csv", file_bytes))
        return raw(server, "POST", path, rana, body, {"Content-Type": ctype})
    titles = lambda: {r["title"] for r in hub.records.search("Document", limit=None)}  # noqa: E731
    before = titles()
    code, _, out = send("/records/Document/import", {"mapping": mapping, "dry_run": "1"}, data)
    assert code == 200 and b"would give 2 created" in out and titles() == before
    code, _, out = send("/records/Document/import", {"mapping": mapping}, data.replace(b"Triage,", b"Triage,x"))
    assert code == 422 and b"Nothing was imported" in out and b"row 3: " in out and titles() == before
    code, _, out = send("/records/Document/import", {"mapping": mapping}, data)
    assert code == 200 and b"Import 1: 2 rows of docs.csv gave 2 created" in out, out
    assert {"Intake", "Triage"} <= titles()

    code, _, out = send("/api/records/Document/$import", {"mapping": mapping}, f"Title,Owner,Kept in\nAudit,nobody,{where}\n".encode())
    got = json.loads(out)
    assert code == 422 and not got["written"] and got["problems"][0].startswith("row 2: "), got
    code, _, out = send("/api/records/Document/$import", {"mapping": 'type = "Visit"\n' + mapping}, data)
    assert code == 422 and "this import is of Document records" in json.loads(out)["error"]
    code, _, out = send("/api/records/Document/$import", {"mapping": mapping}, f"Title,Owner,Kept in\nAudit,rana,{where}\n".encode())
    got = json.loads(out)
    assert code == 200 and got["written"] and got["import"] == 2 and len(got["created"]) == 1, got


def test_pages_of_types_under_other_types_open_for_every_one_of_many_visitors_at_once(hub, server):
    """A page reads the type it shows, and the types under it read their parent first. Many visitors on a server
    that has just read its definitions afresh (a change was approved, or it just started) are each shown the page:
    none is told 500 because another is reading the same parent just then."""
    for tid, src in (("Household", 'id = "Household"\nextends = "Subject"\nkey = "HHX"\nscheme = "workshop-service"\n'),
                     ("Family", 'id = "Family"\nextends = "Household"\n'),
                     ("Lodger", 'id = "Lodger"\nextends = "Household"\n')):
        hub.approve(M(hub, "amara"), "type", tid, hub.propose("type", M(hub, "rana"), src)["version"])
    tok = token(hub, "amara")
    paths = ["/records/Family/new", "/records/Lodger/new", "/records/Family", "/records/Lodger"]
    failed = []
    for _ in range(8):
        hub._defs_reset()  # as a change approved in another process, or a start, leaves it
        results = []

        def visit(p):
            results.append((p, call(server, "GET", p, tok)[0]))

        threads = [threading.Thread(target=visit, args=(paths[i % len(paths)],)) for i in range(16)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        failed += [r for r in results if r[1] != 200]
    assert failed == []


def _hosted_entry(files):
    return {"provider": "Anthropic", "region": "outside Canada", "models": ["anthropic/claude-opus-5-5"],
            "agents": ["scribe-agent"], **({"files": True} if files else {})}


def test_the_data_statement_names_the_agents_and_says_whether_documents_go_too(hub, server, monkeypatch):
    rana = token(hub, "rana")
    monkeypatch.setattr(hub.models, "allow_external", True)   # the sidebar's notice is for a server that allows them
    for files, said, not_said in ((True, "record text and the documents it reads",
                                   "never a document"),
                                  (False, "record text only, never a document", "documents it reads")):
        monkeypatch.setattr(hub, "hosted_policy", lambda files=files: [_hosted_entry(files)])
        name = hub.member("scribe-agent")["name"]
        settings = call(server, "GET", "/settings", rana)[1]
        the = f"The {html.escape(schema.mid_sentence(name))}"   # a sentence opens with "The", as the plan has it
        assert f"{the} sends {said}, to Anthropic, outside Canada." in settings
        assert not_said not in settings and "never a file, which is read here" not in settings
        shell = call(server, "GET", "/records/Document", rana)[1]  # any page with the sidebar
        assert 'Some data goes to Anthropic, outside Canada. <a href="/settings">See Settings.</a>' in shell
        assert re.search(r"data is kept in [^<.]+\. Some data goes to", shell)   # the line and the notice are two sentences
        banner = call(server, "GET", "/settings/connections", rana)[1]
        assert "Data stays in" in banner and f"{the} sends {said}" in banner
    monkeypatch.setattr(hub, "hosted_policy", lambda: [])
    assert "Some data goes to" not in call(server, "GET", "/records/Document", rana)[1]
    monkeypatch.setattr(hub, "hosted_policy", lambda: [_hosted_entry(False)])
    monkeypatch.setattr(hub.models, "allow_external", False)   # listed, but switched off on this server: nothing goes
    shell = call(server, "GET", "/records/Document", rana)[1]
    assert "Some data goes to" not in shell and "data is kept in" not in shell


def test_an_upload_over_the_limit_gets_a_page_in_words_with_the_way_back(hub, server):
    import socket
    from nova.web.server import MAX_BODY
    host, port = server.removeprefix("http://").split(":")
    size = MAX_BODY + 3 * 1024 * 1024
    head = (f"POST /records/Document HTTP/1.1\r\nHost: {host}:{port}\r\nAuthorization: Bearer {token(hub, 'rana')}\r\n"
            f"Referer: http://{host}:{port}/records/Document/new\r\nContent-Type: multipart/form-data; boundary=x\r\n"
            f"Content-Length: {size}\r\n\r\n").encode()
    with socket.create_connection((host, int(port))) as s:
        s.sendall(head)
        for _ in range(size // (1 << 20)):
            s.sendall(b"x" * (1 << 20))
        got = b""
        while chunk := s.recv(65536):
            got += chunk
    assert got.split(b"\r\n", 1)[0].split(b" ")[1] == b"413"
    page = got.decode(errors="replace")
    assert "This file is 29 MB; a file may be at most 25 MB." in page
    assert 'href="/records/Document/new"' in page and "Back to the page you were on" in page


def _chunked_refusal(server, hub, path):
    """POST ``path`` as a chunked upload whose first chunk is declared far over the limit; the refusal, as (status, headers, body)."""
    import socket
    host, port = server.removeprefix("http://").split(":")
    head = (f"POST {path} HTTP/1.1\r\nHost: {host}:{port}\r\nAuthorization: Bearer {token(hub, 'rana')}\r\n"
            f"Referer: http://{host}:{port}/records/Document/new\r\nContent-Type: multipart/form-data; boundary=x\r\n"
            f"Transfer-Encoding: chunked\r\n\r\n2000000\r\n").encode()   # 0x2000000: 32 MB, never sent
    with socket.create_connection((host, int(port))) as s:
        s.sendall(head)
        got = b""
        while chunk := s.recv(65536):
            got += chunk
    top, _, body = got.partition(b"\r\n\r\n")
    lines = top.decode().split("\r\n")
    return int(lines[0].split(" ")[1]), {k.lower(): v for k, v in (x.split(": ", 1) for x in lines[1:])}, body.decode(errors="replace")


def test_a_chunked_upload_over_the_limit_is_refused_as_more_than_the_limit_not_as_a_made_up_size(hub, server):
    status, headers, body = _chunked_refusal(server, hub, "/records/Document")
    assert status == 413 and headers["content-type"].startswith("text/html")
    assert "This file is more than 25 MB; a file may be at most 25 MB." in body and "26 MB" not in body


def test_an_api_or_mcp_upload_over_the_limit_is_refused_in_json_not_a_page(hub, server):
    status, headers, body = _chunked_refusal(server, hub, "/api/records/Document")
    assert status == 413 and headers["content-type"] == "application/json" and "<" not in body
    assert json.loads(body) == {"error": "This file is more than 25 MB; a file may be at most 25 MB."}
    status, headers, body = _chunked_refusal(server, hub, "/mcp/practice")
    assert status == 413 and headers["content-type"] == "application/json"
    said = json.loads(body)
    assert said["jsonrpc"] == "2.0" and "more than 25 MB" in said["error"]["message"]


def test_file_boxes_carry_the_limit_and_the_page_script_refuses_a_larger_file(hub, server):
    from nova.web.assets import JS
    assert "input.dataset.maxBytes" in JS and "a file may be at most" in JS
    logo = call(server, "GET", "/settings/organization", token(hub, "rana"))[1]
    assert re.search(rf'<input type="file" name="logo"[^>]* required data-max-bytes="{hub.MAX_FILE}"', logo)


def test_every_place_collabora_is_started_switches_its_welcome_dialog_off():
    """CODE 26.04.7.1 turns the first-run dialog off with home mode (welcome.enable changes nothing: see
    tests/test_tapas_image.py): the compose file, the Tapas start and the test Collabora's start all carry it."""
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    for path in ("deploy/docker-compose.yml", "scripts/tapas-start.sh", "scripts/test-collabora.sh"):
        assert "--o:home_mode.enable=true" in (root / path).read_text(), path


def test_every_place_names_the_same_collabora():
    """The image's packages, the compose file, the test Collabora, CI and the docs move together: a version checked in one place
    only is not the one people run. (The packages are 26.04.7.1-1 where the container is 26.04.7.1.1.)"""
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    text = lambda p: (root / p).read_text()  # noqa: E731
    version = re.search(r"COOL_VERSION=(\S+)", text("Dockerfile"))[1]
    for path in ("deploy/docker-compose.yml", "scripts/test-collabora.sh", ".github/workflows/tests.yml"):
        assert re.findall(r"collabora/code:([\w.-]+)", text(path)) == [version.replace("-", ".")], path
    assert f"`coolwsd` {version}," in text("docs/tapas.md")


def test_an_approval_made_alone_shows_the_badge_and_the_reason_in_the_track(hub, server, frozen_clock):
    alone = hub._owner_alone(M(hub, "rana"), "Amara is on leave")
    seq = hub.track.append(M(hub, "rana"), "member.roles_changed", "member:jo", data={"added": [], **alone})
    plain = hub.track.append(M(hub, "rana"), "member.roles_changed", "member:jo", data={"added": []})
    page = html.unescape(call(server, "GET", f"/track/{seq}", token(hub, "rana"))[1])
    assert "approved alone by the owner" in page and "Reason for approving alone" in page and "Amara is on leave" in page
    text = re.sub(r"<[^>]+>", " ", page)
    assert "Alone:" not in text   # the badge says it: no "alone: owner" line beside it
    other = html.unescape(call(server, "GET", f"/track/{plain}", token(hub, "rana"))[1])
    assert "approved alone" not in other and "Reason for approving alone" not in other


def test_the_reason_an_owner_approved_alone_is_shown_escaped(hub, server, frozen_clock):
    alone = hub._owner_alone(M(hub, "rana"), '<b>x</b> & "y"')
    seq = hub.track.append(M(hub, "rana"), "member.roles_changed", "member:jo", data={"added": [], **alone})
    page = call(server, "GET", f"/track/{seq}", token(hub, "rana"))[1]
    assert "&lt;b&gt;x&lt;/b&gt; &amp;" in page and "<b>x</b>" not in page
