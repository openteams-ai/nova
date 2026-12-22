"""An organization may name no subject: ``[[subjects]]`` is one or none, and the openteams overlay (its SBIR work and the
agencies the solicitations come from) installs with none.

What they rely on: the overlay's pack has no subjects (and its Agency is a plain type with a sidebar entry of its own, through
``shortcuts``); the web app routes no subject's pages (an empty list would have built a route that matches ``/``), the sidebar has
no subject entry, the top bar's search goes to ``/records`` and finds a record there, the outbox, the access report and a new
workflow say what they say with no main subject; every GET route of the app renders for every kind of member, with no server
error and no traceback; the portal says in words that it needs a subject; and a hub that pinned a subject, upgraded to files that
name none, is shown the change cleanly and takes it on review and upgrade."""

import re
import shutil
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

import defs
from conftest import M, snapshot_hub
from openteams_people import PEOPLE, add_people
from nova import pack as packmod
from nova.portal import check_config
from nova.hub import Hub
from oldhub import install_as_before
from builders import openteams as ob
from nova.web.server import App, make_handler
from test_core_is_neutral import SKIP, _urls, _visible

NAME = "openteams"
OVERLAY = packmod.load(str(packmod.find(NAME)), run_code=False)
MEMBERS = list({(tuple(m["groups"]), m.get("kind", "person")): m["id"] for m in PEOPLE}.values())
DEFINED = {"types": "Agency", "views": "openteams-sbir-submissions", "skills": "openteams-sbir-review"}
TYPES = ("Agency",)


def _built(h):
    ob.build(h)
    me = h.member("sophie")
    agency = h.records.search("Agency", limit=1)[0]
    items = [i["id"] for i in h.db.items.find({"status": {"$in": ["open", "claimed"]}}, limit=2)]
    run = h.db.runs.find_one({})
    return {"Agency": agency["id"], "Job": agency["id"],
            "run": run["id"] if run else "run-none", "items": items or ["i-none"], "key": (agency.get("meta") or {}).get("key", "AGY-1"),
            "seq": h.track.list(limit=1)[0]["seq"], "me": me["id"]}


@pytest.fixture
def firm(monkeypatch):
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    return snapshot_hub("openteams:subjectless", NAME, _built, result=True)


def _client(hub, member="sophie"):
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(App(hub, dev=False)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    token = hub.issue_token(hub.member(member), member, "test")

    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **k):
            return None

    def get(path):
        req = urllib.request.Request(f"http://127.0.0.1:{httpd.server_port}{path}", headers={"Authorization": f"Bearer {token}"})
        try:
            with urllib.request.build_opener(NoRedirect).open(req, timeout=60) as r:
                return r.status, r.read().decode(), dict(r.headers)
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read().decode(), dict(exc.headers)
    return httpd, get


# ------------------------------------------------------------------------------------------------------- the overlay
def test_the_overlay_names_no_subject_and_its_agency_is_a_plain_type():
    assert OVERLAY.subjects == [] and OVERLAY.subject == {} and OVERLAY.subject_type == ""
    assert OVERLAY.subject_decl("Agency") is None
    agency = next(t for t in OVERLAY.type_sources if t == "Agency")
    assert agency == "Agency"
    assert "Agency" in OVERLAY.organization["shortcuts"]


def test_an_overlay_of_another_name_may_name_none_and_a_pack_that_names_several_still_does():
    assert packmod._subjects({}) == []
    assert packmod._subjects({"subjects": []}) == []
    assert [s["type"] for s in packmod._subjects({"subjects": [{"type": "Client"}, {"type": "Matter"}]})] == ["Client", "Matter"]
    with pytest.raises(ValueError, match="list of tables"):
        packmod._subjects({"subjects": ["Client"]})
    with pytest.raises(ValueError, match=r"\[subject\] is written"):
        packmod._subjects({"subject": {"type": "Client"}})


def test_a_hub_with_none_says_person_in_its_sentences(firm):
    hub, _ids = firm
    assert hub.pack.subjects == [] and hub.subject_word() == "person" and hub.subject_word("Agency/x") == "person"


# ---------------------------------------------------------------------------------------------------------- the pages
def test_the_app_routes_no_subject_pages_and_the_sidebar_shows_none(firm):
    hub, ids = firm
    app = App(hub, dev=False)
    assert app.subjects == [] and app.main is None
    assert not any(rx.match("/") and fn.__name__ not in ("page_inbox",) for method, rx, fn, _a in app.routes if method == "GET")
    assert not [fn for method, rx, fn, _a in app.routes if method == "GET" and rx.match("/agencies")]
    httpd, get = _client(hub)
    try:
        code, page, _ = get("/")
        assert code == 200
        assert 'class="search" action="/search"' in page
        nav = dict(re.findall(r'<a [^>]*href="(/[A-Za-z/-]+)"[^>]*>(.*?)</a>', page.split("<nav", 1)[-1], flags=re.S))
        assert "/records/Agency" in nav and "Agencies" in re.sub(r"<[^>]+>", "", nav["/records/Agency"])
        assert "/subjects" not in nav and "/agencies" not in nav
        assert get("/agencies")[0] == 404 and get("/subjects")[0] == 404
        # the create page of an agency, and the list, are the ones every record has
        assert get("/records/Agency")[0] == 200
        code, page, _ = get("/records/Agency/new")
        assert code == 200 and "Owner" in page
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_the_top_bar_search_finds_a_record_at_records(firm):
    hub, ids = firm
    httpd, get = _client(hub)
    try:
        agency = hub.records.read("Agency", ids["Agency"])
        code, page, _ = get("/records?q=" + urllib.request.quote(agency["name"].split()[0]))
        assert code == 200 and "Matching" in page and f"/records/Agency/{ids['Agency']}" in page
        code, page, _ = get("/records?q=zzzznothing")
        assert code == 200 and "Nothing matches" in page
        code, _page, headers = get("/records?q=" + ids["key"])  # a key opens its record
        assert code in (302, 303) and "/records/" in headers.get("Location", "")
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_the_access_report_and_a_new_workflow_and_the_outbox_work_with_no_main_subject(firm):
    hub, ids = firm
    httpd, get = _client(hub)
    try:
        code, page, _ = get("/access")
        assert code == 200 and "Which record" in page and "Type/id" in page
        code, page, _ = get("/access?subject=Agency%2F" + ids["Agency"])
        assert code == 200
        code, page, _ = get("/access?subject=Agency")  # a name, with no subject to look it up in: told how to say it
        assert code == 200 and "Type/id" in page
        code, page, _ = get("/workflows/new")
        assert code == 200 and '&quot;record&quot;: &quot;&quot;' not in page and '"record": ""' not in page
        code, page, _ = get("/outbox")
        assert code in (200, 403) and "None" not in page and "Traceback" not in page
        app = App(hub, dev=False)
        assert app._catalog()["subject"] == "" and app._outbox_to() == "people"
        assert app._new_workflow(hub.member("sophie")).startswith('{\n  "id": "my-workflow"')
        assert '"record"' not in app._new_workflow(hub.member("sophie")).split('"trigger"')[0]
    finally:
        httpd.shutdown()
        httpd.server_close()


@pytest.mark.parametrize("member", MEMBERS)
def test_every_get_route_renders_for_every_kind_of_member(firm, member):
    """Every GET route the app has, with an address the organization's records, run, items and definitions give: no server error and
    no traceback, as each kind of member the overlay has (a person of each role set, an agent)."""
    hub, ids = firm
    app = App(hub, dev=True)
    pick = {"wid": ["openteams-sbir-batch"], "vid": ["openteams-sbir-submissions"], "mid": ["priya", "sbir-analyst"],
            "did": ["openteams-sbir-submissions"], "field": ["title"], "aid": ["docs-nobody"]}
    pages, failed, tracebacks, walked = 0, [], [], 0
    for method, rx, _fn, _auth in app.routes:
        pattern = rx.pattern.removesuffix("/?$")
        if method != "GET" or pattern in SKIP:
            continue
        for url in _urls(pattern, ids, hub.pack.subjects, types=TYPES, defined=DEFINED, pick=pick):
            assert rx.match(url), f"{url} does not match {pattern}"
            code, _headers, body = app.handle("GET", url, {"cookie": f"nova_as={member}"}, b"")
            walked += 1
            pages += code == 200
            text = _visible(body)
            if code >= 500:
                failed.append(f"{code} {url} as {member}")
            if "Traceback (most recent call last)" in text or "Internal Server Error" in text:
                tracebacks.append(f"{url} as {member}")
    assert failed == [] and tracebacks == [], (failed, tracebacks)
    assert pages > 40, (pages, walked)


# ----------------------------------------------------------------------------------------------------------- the portal
def test_the_portal_says_it_needs_a_subject_when_there_is_none(firm, monkeypatch):
    hub, _ids = firm
    pack = hub.pack
    monkeypatch.setattr(pack, "portal", {"member": "sophie", "privacy": "kept here"})
    said = check_config(pack)
    assert any("names no [[subjects]]" in p and "cannot have a portal yet" in p for p in said), said


# ------------------------------------------------------------------------------------------- a hub that pinned a subject
SUBJECT = {"remark": "Who the SBIR work is for.", "type": "Agency", "label": "Agency", "plural": "Agencies", "path": "agencies",
           "registered_event": "agency.registered", "register_label": "Add an agency"}


def _installed_with_agency_as_its_subject(tmp_path, monkeypatch):
    """A hub installed from the overlay as it was (Agency extending the core's Subject and named in ``[[subjects]]``), whose files
    then change to the overlay as shipped: no subject. Its state, its copy of the files, and the files as they were."""
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    copy = tmp_path / "overlays" / NAME
    shutil.copytree(packmod.find(NAME), copy, ignore=shutil.ignore_patterns("__pycache__"))
    state = tmp_path / "state"
    now = (defs.load(copy / "pack"), defs.load(copy / "types" / "Agency"))
    defs.edit(copy / "pack", lambda d: d.update(subjects=[SUBJECT]))
    defs.edit(copy / "types" / "Agency", lambda d: d.update(extends="Subject", base={"identifier": "identifier"}))
    hub = Hub(state, pack=str(copy))
    install_as_before(hub, copy, monkeypatch)  # as a hub of that time was, with no copy of the files kept
    add_people(hub)
    assert hub.pack.subjects[0]["type"] == "Agency" and hub.db.get_setting("pack_config")["subjects"][0]["path"] == "agencies"
    defs.write(copy / "pack", now[0])  # a later version, on disk: the overlay as shipped today
    defs.write(copy / "types" / "Agency", now[1])
    return state, copy


def test_a_hub_that_pinned_a_subject_proposes_the_change_when_the_overlay_names_none(tmp_path, monkeypatch):
    """A hub installed with Agency as its one subject, whose overlay then names none: it keeps the subject it was put into force
    with (its pages at /agencies), says the files differ, and after a review and an upgrade pins none: ``/agencies`` is gone and
    the agencies are the plain records they are, with their own sidebar entry."""
    state, _copy = _installed_with_agency_as_its_subject(tmp_path, monkeypatch)
    hub = Hub(state)
    assert hub.pack.subjects[0]["type"] == "Agency" and hub.pack.subject_type == "Agency"
    assert hub.pack_problem and "another upgrades to it" in hub.pack_problem
    httpd, get = _client(hub, "sophie")
    try:
        assert get("/agencies")[0] == 200  # what was put into force stands until the change is reviewed
    finally:
        httpd.shutdown()
        httpd.server_close()
    owners = [m["id"] for m in hub.members("person") if hub.is_policy_owner(m)]
    hub.review_pack(M(hub, owners[0]))
    hub.upgrade_pack(M(hub, owners[1]))
    hub = Hub(state)
    assert hub.pack_problem is None
    assert hub.pack.subjects == [] and hub.db.get_setting("pack_config")["subjects"] == []
    httpd, get = _client(hub, "sophie")
    try:
        assert get("/agencies")[0] == 404 and get("/records/Agency")[0] == 200 and get("/")[0] == 200
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_a_hub_pinned_with_the_older_single_subject_is_carried_then_dropped_on_upgrade(tmp_path, monkeypatch):
    """The pinned ``subject`` of a hub from before ``[[subjects]]`` is carried (kept in force, in the new form) and the files that
    name none are then upgraded to: nothing is pinned, and the older setting is gone."""
    state, _copy = _installed_with_agency_as_its_subject(tmp_path, monkeypatch)
    hub = Hub(state)
    cfg = dict(hub.db.get_setting("pack_config"))
    old = {k: v for k, v in cfg.pop("subjects")[0].items() if k not in ("icon", "search_hint")}
    hub.db.set_setting("pack_config", {**cfg, "subject": old})
    hub = Hub(state)
    assert [s["type"] for s in hub.pack.subjects] == ["Agency"] and "subject" not in hub.db.get_setting("pack_config")
    owners = [m["id"] for m in hub.members("person") if hub.is_policy_owner(m)]
    hub.review_pack(M(hub, owners[0]))
    hub.upgrade_pack(M(hub, owners[1]))
    hub = Hub(state)
    assert hub.pack.subjects == [] and hub.db.get_setting("pack_config")["subjects"] == []
    assert "subject" not in hub.db.get_setting("pack_config")
