"""Phase 8, navigation and errors: breadcrumbs follow where a record is kept, the top bar searches people, records and work
with suggestions drawn by the server, the first column is Your work and the spaces, a template's skeletons stay out of the Documents list, every
refusal and every missing page is one page style with a way back to where the person was, a refused move is a 4xx, the
dev sign-in picker leaves agents out, and the member pages and empty lists say what to do. Everything is invented."""
import re

import pytest

from conftest import tree_org
from dmstree import doc, folder, proposal_template, ref, space
from nova.web.server import App
from panel_yard import entries, marked, spaces_in
from test_web import call, server, token  # noqa: F401 - server is a fixture


@pytest.fixture
def dms(hub):
    tree_org(hub)
    return hub


def _get(app, hub, who, path, headers=None):
    h = {"authorization": f"Bearer {token(hub, who)}", **(headers or {})} if who else dict(headers or {})
    code, _, body = app.respond("GET", path, h, b"")
    return code, body.decode()


def _crumbs(page: str) -> list[str]:
    if '<nav class="crumbs"' in page:                               # a record's own page: its path, by names, to its key
        return re.findall(r">([^<>]+)</a>", page.split('<nav class="crumbs"', 1)[1].split("</nav>", 1)[0])
    bar = page.split('<div class="crumbs">', 1)[1].split("</div>", 1)[0]
    return [re.sub(r"<[^>]+>", "", x).strip() for x in bar.split('<span class="sep">/</span>')]


# ---------------------------------------------------------------------------------------------- navigation
def test_breadcrumbs_follow_where_a_record_is_kept_on_every_page_of_it(dms):
    h = dms
    where = space(h, "Quality")
    shelf = folder(h, "sam", "Procedures", where)
    one = doc(h, "sam", "Calibration plan", shelf)
    app = App(h, dev=False)
    code, page = _get(app, h, "sam", f"/records/{ref(one)}")
    assert code == 200 and _crumbs(page) == ["Quality", "Procedures", h.key_of(ref(one))]
    for path in (f"/records/{ref(one)}/move?to=review", f"/records/{ref(one)}/kind"):
        code, page = _get(app, h, "sam", path)
        if code != 200:
            continue
        crumbs = _crumbs(page)
        assert crumbs[0] == "Records" and crumbs[1].endswith("Quality") and crumbs[2].endswith("Procedures"), (path, crumbs)
    code, page = _get(app, h, "sam", f"/records/{ref(one)}/move?to=review")
    assert code == 200 and _crumbs(page)[3] == "Calibration plan"


def test_the_top_bar_searches_people_records_and_work_and_a_key_opens_its_record(dms):
    h = dms
    where = space(h, "Quality")
    plan = doc(h, "sam", "Calibration plan", where)
    app = App(h, dev=False)
    code, page = _get(app, h, "sam", "/")
    assert 'class="search" action="/search"' in page and "Search people, records and work" in page
    code, page = _get(app, h, "sam", "/search?q=calibration")
    assert code == 200 and "<h2>Records</h2>" in page and "Calibration plan" in page
    code, page = _get(app, h, "sam", "/search?q=" + h.member("rana")["name"].split()[0])
    assert "<h2>People</h2>" in page and f'href="/records/Person/rana"' in page
    code, _, headers = None, None, None
    got = app.respond("GET", f"/search?q={h.key_of(ref(plan))}", {"authorization": f"Bearer {token(h, 'sam')}"}, b"")
    assert got[0] == 303 and got[1]["Location"].endswith(f"{plan['id']}")   # a key opens its record
    code, page = _get(app, h, "sam", "/search?q=zzzzqq")
    assert code == 200 and "Nothing matches" in page and "empty-state" in page


def test_the_suggestions_are_links_the_server_draws_and_wait_for_two_letters(dms):
    h = dms
    plan = doc(h, "sam", "Calibration plan", space(h, "Quality"))
    app = App(h, dev=False)
    assert _get(app, h, "sam", "/search/suggest?q=c") == (200, "")
    code, frag = _get(app, h, "sam", "/search/suggest?q=calib")
    assert code == 200 and "<html" not in frag and "Calibration plan" in frag and 'role="option"' in frag
    assert f'href="/records/{ref(plan)}"' in frag and 'href="/search?q=calib"' in frag
    code, frag = _get(app, h, "sam", "/search/suggest?q=" + h.member("rana")["name"].split()[0])
    assert 'href="/records/Person/rana"' in frag and "Person" in frag
    assert _get(app, h, "sam", "/search/suggest?q=zzzzqq") == (200, "")
    from nova.web import assets
    assert "function searchSuggest" in assets.JS and "/search/suggest?q=" in assets.JS


def test_the_first_column_is_your_work_and_then_the_spaces(dms):
    h = dms
    where = ref(space(h, "Quality"))
    code, page = _get(App(h, dev=False), h, "sam", f"/records/{where}")
    assert code == 200 and entries(page) == ["Your work"] and spaces_in(page)[0] == "Setup" and "Quality" in spaces_in(page)
    assert marked(page) == [f"/records/{where}"]
    side = page.split('<aside class="side"', 1)[1].split("</aside>", 1)[0]
    assert side.index("Your work") < side.index('<ul class="ot-list ot-top"') < side.index("Quality")


def test_what_a_template_holds_stays_out_of_the_documents_list_and_view(dms):
    h = dms
    t = proposal_template(h)
    app = App(h, dev=False)
    real = doc(h, "sam", "Calibration plan", space(h, "Quality"))
    for path in ("/records/Document?as=list", "/views/dms-documents"):
        code, page = _get(app, h, "sam", path)
        page = page.split("<main", 1)[1]   # the page's content: the left panel is the tree, template and all
        page = re.sub(r"<option.*?</option>", "", page)   # and the filter's own pickers name every record
        assert code == 200 and "Calibration plan" in page, path
        assert "Cover letter" not in page and "Technical volume" not in page, path   # skeletons of the template
    code, page = _get(app, h, "sam", f"/records/{t['template']}")
    assert "Technical volume" in page or "Cover letter" in page   # the template's own page still shows what it holds
    rows = h.search_records(h.member("sam"), "Document", limit=None)
    assert {r["title"] for r in rows} >= {"Cover letter", "Calibration plan"}   # still records: search and links find them
    assert {r["title"] for r in h.without_patterns(rows)} >= {"Calibration plan"}
    assert "Cover letter" not in {r["title"] for r in h.without_patterns(rows)}
    assert h.record_type("Template").package["pattern"] is True and h.record_type("DocumentPackage").package["pattern"] is False


# ---------------------------------------------------------------------------------------------- errors
def test_a_missing_page_is_friendly_and_goes_back_to_where_the_person_was(dms):
    h = dms
    app = App(h, dev=False)
    code, page = _get(app, h, "sam", "/no/such/page", {"referer": "/records/Document?as=list", "host": "x"})
    assert code == 404 and "We could not find that page" in page and "plain" not in page
    assert "There is nothing at this address." in page.split('class="error"')[1]   # and what is wrong with it
    assert 'href="/records/Document?as=list"' in page and "Back to the page you were on" in page
    assert 'class="error"' in page and "Search" in page   # the one error style, inside the person's own layout
    code, page = _get(app, h, None, "/no/such/page")      # nobody signed in: the same words on the quiet card
    assert code == 404 and "We could not find that page" in page and "Not found" not in page.split("<h1>")[0].replace("could not find", "")
    code, page = _get(app, h, "sam", "/records/Document/Nope-1")
    assert code == 404 and 'class="error"' in page and "We could not find that" in page
    assert _get(app, h, "sam", "/api/no/such")[0] == 404   # the API keeps its JSON


def test_a_refusal_is_the_same_page_and_a_bug_is_too(dms, monkeypatch):
    h = dms
    app = App(h, dev=False)
    code, page = _get(app, h, "sam", "/team/new")                       # sam may not add people
    assert code == 403 and "You may not do that" in page and 'class="error"' in page and "Back to your work" in page
    boom = next(i for i, (m, rx, fn, a) in enumerate(app.routes) if m == "GET" and fn.__name__ == "page_board")
    m, rx, _, a = app.routes[boom]

    def raising(req):
        raise RuntimeError("a bug")
    app.routes[boom] = (m, rx, raising, a)
    code, page = _get(app, h, "sam", "/board")
    assert code == 500 and "Something went wrong" in page and 'class="error"' in page and "a bug" not in page
    assert "it has been logged" in page.split('class="error"')[1]


def test_a_move_the_workflow_does_not_allow_is_refused_with_a_4xx(dms, server):
    h = dms
    one = doc(h, "sam", "Calibration plan", space(h, "Quality"))
    code, page = call(server, "POST", f"/records/{ref(one)}/move", token(h, "sam"), form={"to": "superseded"})
    assert 400 <= code < 500 and "may not" in page or 400 <= code < 500
    code, page = call(server, "POST", f"/records/{ref(one)}/move", token(h, "sam"), form={"to": "no-such-state"})
    assert 400 <= code < 500
    assert h.records.read("Document", one["id"])["status"] == "draft"


# ---------------------------------------------------------------------------------------------- sign-in, members, empty lists
def test_the_dev_sign_in_picker_lists_people_and_leaves_agents_and_services_out(dms):
    h = dms
    agents = [m for m in h.members() if m["status"] == "active" and m["kind"] != "person"]
    assert agents, "the workshop has agents"
    app = App(h, dev=True)
    code, _, body = app.respond("GET", "/login", {}, b"")
    page = body.decode()
    shown = re.findall(r'class="pick-nm">([^<]*)<', page)
    assert code == 200 and h.member("sam")["name"] in shown
    assert not {m["name"] for m in agents} & set(shown)


def test_a_member_page_has_its_crumb_a_labelled_token_box_and_actions_only_for_the_member_and_admins(dms):
    h = dms
    app = App(h, dev=False)
    admin = next(m for m in h.members("person") if h.can(m, "member_admin", "organization:main"))["id"]
    plain = next(m["id"] for m in h.members("person") if m["id"] != admin and not h.can(m, "member_admin", "organization:main")
                 and not h.is_policy_owner(m) and m["status"] == "active")
    other = next(m["id"] for m in h.members("person") if m["id"] not in (admin, plain) and m["status"] == "active")
    code, page = _get(app, h, plain, f"/team/{plain}")
    assert code == 200 and "<h2>Recent actions</h2>" in page and 'for="token-label"' in page and "Your settings" in page
    assert ">People</a>" in page and "My settings" not in page
    assert "Recent actions" not in _get(app, h, plain, f"/team/{other}")[1]
    assert "<h2>Recent actions</h2>" in _get(app, h, admin, f"/team/{other}")[1]
    code, page = _get(app, h, plain, "/me/settings")
    assert "Your settings" in page and "My settings" not in page


def test_the_passphrase_form_is_closed_until_it_has_something_to_say(dms):
    h = dms
    app = App(h, dev=False)
    code, page = _get(app, h, "sam", "/team/sam")
    details = page.split('id="passphrase"', 1)[1].split("</details>", 1)[0]
    assert "<details>" in details and "<details open" not in details and "your passphrase" in details


def test_an_empty_list_says_what_to_do_next(dms):
    h = dms
    app = App(h, dev=False)
    code, page = _get(app, h, "sam", "/runs?q=zzzzqq")
    assert "No work matches." in page and "to see more" in page
    code, page = _get(app, h, "sam", "/records/Document?q=zzzzqq")
    assert "match 'zzzzqq'. Check the spelling" in page
