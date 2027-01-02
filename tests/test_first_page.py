"""What the first person of an organization that starts with nothing sees: Setup, and what to do next on it (#753)."""

import html
import re
import urllib.parse

import pytest

import station
from nova import cli
from nova.hub import Hub
from nova.setup_space import SETUP_REF
from nova.web.server import App
from panel_yard import entries, marked, spaces_in
from test_office import _page


def _open(app, path: str, who: str) -> tuple[int, dict, str]:
    code, head, page = _page(app, path, who)
    return code, dict(head), page if isinstance(page, str) else page.decode()


def _post(app, path: str, who: str, **fields) -> tuple[int, str]:
    code, _head, page = _page(app, path, who, "POST", urllib.parse.urlencode(fields).encode())
    return code, page.decode()


def _words(markup: str) -> list[str]:
    text = re.sub(r"<(script|style|svg)\b.*?</\1>", "", markup, flags=re.S)
    return [w for x in re.split(r"<[^>]+>", text) if (w := " ".join(html.unescape(x).split()))]


def _part(page: str, tag: str) -> list[str]:
    return _words(re.search(rf"<{tag}\b.*?</{tag}>", page, re.S)[0])


@pytest.fixture
def start(tmp_path, monkeypatch):
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    monkeypatch.delenv("NOVA_ANCHORS", raising=False)

    def made(*args):
        cli.main(["--state", str(tmp_path / "state"), "init", *args, "--owner", "Olivia Owner"])
        hub = Hub(tmp_path / "state")
        return hub, App(hub, dev=True)
    return made


NAMED = ("--name", "Northside Station", "--timezone", "America/Halifax")


def test_the_first_page_is_setup_and_the_sidebar_holds_nothing_else(start):
    _hub, app = start(*NAMED)
    code, head, _ = _open(app, "/", "olivia-owner")
    assert (code, head["Location"]) == (303, f"/records/{SETUP_REF}")
    code, _h, page = _open(app, f"/records/{SETUP_REF}", "olivia-owner")
    assert code == 200 and (entries(page), spaces_in(page)) == (["Your work"], ["Setup"])
    assert marked(page) == ["/records/Setup/setup"]
    code, _h, page = _open(app, "/your-work", "olivia-owner")   # still there, for what waits for them
    assert code == 200 and (entries(page), spaces_in(page)) == (["Your work"], ["Setup"]) and "Your board" not in page


def test_setup_says_what_to_do_next_until_it_is_done(start):
    hub, app = start(*NAMED)

    def steps():
        page = _open(app, f"/records/{SETUP_REF}", "olivia-owner")[2]
        card = re.search(r'<section class="card get-set-up".*?</section>', page, re.S)
        return re.findall(r'<li><a href="([^"]+)">', card[0]) if card else []
    assert steps() == ["/modules", "/team/new?kind=person", "/records/Space/new"]
    hub.db.set_setting("modules", ["spaces", "tasks"])
    assert steps() == ["/team/new?kind=person", "/records/Space/new"]
    with hub.db:
        hub._create_member({"id": "installer", "kind": "installer"}, {"id": "sam", "kind": "person", "name": "Sam Second", "roles": []})
    assert steps() == ["/records/Space/new"]
    assert 'class="card get-set-up"' not in _open(app, f"/records/{SETUP_REF}", "sam")[2]
    hub.records.create("Space", {"name": "North field"})
    assert steps() == []


def test_a_space_is_there_with_its_first_record(start):
    hub, app = start(*NAMED)
    with hub.db:
        hub._create_member({"id": "installer", "kind": "installer"}, {"id": "sam", "kind": "person", "name": "Sam Second", "roles": []})
    page = _open(app, "/", "sam")[2]   # who sets nothing up starts at their work
    assert (entries(page), spaces_in(page)) == (["Your work"], ["Setup"])
    (space,) = [t for t in hub.space_types() if t not in hub.types_ruled_by_setup()]
    hub.records.create(space, {"name": "North field"})
    code, _h, page = _open(app, "/", "olivia-owner")
    assert code == 200 and (entries(page), spaces_in(page)) == (["Your work"], ["Setup", "North field"])


def test_an_organization_from_an_overlay_keeps_its_sidebar_with_setup_added(start):
    _hub, app = start("--overlay", station.NAME)
    code, _h, page = _open(app, "/", "olivia-owner")
    assert code == 200 and entries(page) == ["Your work"]
    assert spaces_in(page)[0] == "Setup" and spaces_in(page).count("Setup") == 1   # before the other spaces
    assert 'class="card get-set-up"' not in _open(app, f"/records/{SETUP_REF}", "olivia-owner")[2]


def _makes(markup: str) -> list[tuple[str, bool]]:
    """What a menu or a list offers to make: each address, and whether it opens in a dialog."""
    return [(h, bool(m)) for h, m in re.findall(r'<li><a href="([^"]+)"( data-modal)?', markup)]


OFFERED = [("/records/Space/new", True), ("/records/SpaceSpecification/new", True), ("/records/RecordSpecification/new", True), ("/records/WorkflowSpecification/new", True),
           ("/records/ScreenSpecification/new", True), ("/records/PermissionSpecification/new", True), ("/define/types/new", False),
           ("/define/screens/new", False), ("/define/skills/new", False), ("/workflows/new", False), ("/define/gates/new", False),
           ("/blocks/new", False), ("/actions/new", False), ("/define/settings/new", False), ("/team/new?kind=person", True), ("/team/new?kind=agent", True), ("/team/new?kind=service", True),
           ("/settings/groups/new", True), ("/records/NovaModule#add-module", False),
           ("/records/NovaConnector#add-connector", False), ("/define/files", False), ("/define/views/new", False)]


def test_setup_makes_what_it_holds_as_any_space_does(start):
    _hub, app = start(*NAMED)
    page = _open(app, f"/records/{SETUP_REF}", "olivia-owner")[2]
    assert _makes(re.search(r'<details class="menu-pop rec-menu rec-add">.*?</details>', page, re.S)[0]) == OFFERED
    rows = dict(m.groups() for tr in page.split("<tr>") if (m := re.match(r'<th scope="row"><a href="/records/(\w+)">.*?<td><a href="([^"]+)"', tr)))
    assert "Who works here" in page and rows["UserGroup"] == "/settings/groups/new" and rows["GateDefinition"] == "/define/gates/new" and rows["RecordSpecification"] == "/records/RecordSpecification/new" and "SetupDefinition" not in rows
    assert re.search(r'<a class="ot-plus" href="/start\?in=setup"[^>]* data-modal', page) and 'href="/start" data-modal accesskey="c"' in page
    assert _makes(_open(app, "/start?in=setup", "olivia-owner")[2]) == OFFERED
    start_work = _open(app, "/start", "olivia-owner")[2]
    assert [x for x in _makes(start_work) if x in OFFERED[1:]] == OFFERED[1:] and "<details open><summary>In Setup" in start_work


def test_who_owns_no_policy_is_offered_no_group_and_nothing_of_setup_at_start_work(start):
    hub, app = start(*NAMED)
    with hub.db:
        hub._create_member({"id": "installer", "kind": "installer"}, {"id": "sam", "kind": "person", "name": "Sam Second", "roles": []})
    offered = [h for h, _ in _makes(_open(app, "/start?in=setup", "sam")[2])]
    assert "/define/gates/new" in offered and not {"/settings/groups/new", "/team/new?kind=person", "/team/new?kind=agent"} & set(offered)
    assert "In Setup" not in _open(app, "/start", "sam")[2]


@pytest.mark.parametrize("path, crumbs, line", [
    ("/define/types/new", ["Setup", "Record types"], "TypeDefinition"), ("/workflows/new", ["Setup", "Workflows"], "WorkflowDefinition"), ("/blocks/new", ["Setup", "Blocks"], "BlockDefinition"),
    ("/records/GateDefinition", ["Setup", "Gates"], "GateDefinition"), ("/team/new", ["Setup", "Add a person, an agent or a service"], "Person"), ("/team/new?kind=agent", ["Setup", "Add an agent"], "Agent"), ("/define/views/new", ["Setup", "Views"], "View"), ("/records/NovaModule", ["Setup", "Modules"], "NovaModule"), ("/settings/groups/new", ["Setup", "Groups", "New group"], "UserGroup"),
    ("/records/UserGroup", ["Setup", "Groups"], "UserGroup"), ("/team", ["Setup", "Team"], "Setup/setup"), ("/records/RecordSpecification/new", ["Setup", "Record specifications", "Create"], "RecordSpecification")])
def test_what_is_made_there_is_made_in_setup_s_frame(start, path, crumbs, line):
    _hub, app = start(*NAMED)
    code, _h, page = _open(app, path, "olivia-owner")
    assert code == 200 and (entries(page), spaces_in(page)) == (["Your work"], ["Setup"])
    said = re.search(r'<div class="crumbs">(.*?)</div>', page, re.S)[1]
    said = re.sub(r'<span class="learn-this".*?<span role="status"></span></span>', "", said)   # "Learn this" (#789), no crumb
    assert [x for x in re.sub(r"<[^>]+>", "\n", said).split("\n") if x.strip(" /")] == crumbs
    assert marked(page) == [f"/records/{line}"] and 'data-id="Setup/setup" open' in page


def test_an_editor_says_who_approves_what_is_written_there(start):
    hub, app = start(*NAMED)
    with hub.db:
        hub._create_member({"id": "installer", "kind": "installer"}, {"id": "sam", "kind": "person", "name": "Sam Second", "roles": []})
    for path in ("/define/types/new", "/define/skills/new", "/define/gates/new"):
        for who, alone in (("olivia-owner", ", or you alone, as the organization&#x27;s owner, with a reason,"), ("sam", "")):
            assert f"a policy owner who did not write it approves and signs it{alone} before the organization uses it." in _open(app, path, who)[2], (path, who)


def test_nobody_is_told_that_setup_itself_is_not_theirs_to_change(start):
    hub, app = start(*NAMED)
    with hub.db:
        hub._create_member({"id": "installer", "kind": "installer"}, {"id": "sam", "kind": "person", "name": "Sam Second", "roles": []})
    for who in ("olivia-owner", "sam"):
        code, _h, page = _open(app, f"/records/{SETUP_REF}", who)
        assert code == 200 and "<h1>Setup</h1>" in page and "You may read this record but not change it" not in page


def test_the_form_that_adds_one_asks_what_its_kind_needs_and_no_more(start):
    hub, app = start(*NAMED)
    form = lambda q: re.search(r"<form.*?</form>", _open(app, f"/team/new{q}", "olivia-owner")[2].partition("<main")[2], re.S)[0]   # noqa: E731
    one = form("?kind=agent")
    assert '<input type="hidden" name="kind" value="agent">' in one and "<legend>Kind</legend>" not in one and "(agents and services)" not in one
    assert '<option value="olivia-owner" selected>' in one   # one person may answer for it: who does is no question
    assert "<legend>Kind</legend>" in form("")
    # refused, it is the same form, with what was typed
    page = _post(app, "/team", "olivia-owner", kind="agent", only="agent", name="Night clerk", id="Not An Id", sponsor="olivia-owner")
    assert page[0] == 422 and "<h1>Add an agent</h1>" in page[1] and 'value="Night clerk"' in page[1] and "<legend>Kind</legend>" not in page[1]
    with hub.db:
        hub._create_member({"id": "installer", "kind": "installer"}, {"id": "sam", "kind": "person", "name": "Sam Second", "roles": []})
    assert '<option value="olivia-owner" selected>' in form("?kind=agent") and "Sam Second" not in form("?kind=agent")
    with hub.db:
        hub._create_member({"id": "installer", "kind": "installer"}, {"id": "kim", "kind": "person", "name": "Kim Third", "roles": ["agent-sponsor"]})
    sponsor = re.search(r'<select name="sponsor".*?</select>', form("?kind=agent"), re.S)[0]   # two may answer for it: it is asked
    assert "Kim Third" in sponsor and not re.findall(r'<option value="[^"]+" selected', sponsor)


def test_the_plus_says_what_each_thing_is_for(start):
    _hub, app = start(*NAMED)
    said = dict(re.findall(r'<li><a href="[^"]+"(?: data-modal)?><b>([^<]+)</b><span class="muted">([^<]*)</span>', _open(app, "/start?in=setup", "olivia-owner")[2]))
    assert len(said) == len(OFFERED) and all(len(x.split()) > 4 and x.endswith(".") for x in said.values()) and len(set(said.values())) == len(said)
    assert not [k for k, x in said.items() if "the organization runs by" in x]


def test_a_lone_owner_with_a_change_of_their_own_lands_on_your_work(start):
    """Nothing else is in the organization, but what they proposed waits for them alone: the first page shows it, not Setup."""
    hub, app = start(*NAMED)
    assert _open(app, "/", "olivia-owner")[0] == 303
    with hub.db:
        hub.propose("type", hub.member("olivia-owner"), '{"id": "Repair", "label": "Repair", "field": [{"name": "what", "type": "string"}]}')
    code, _h, page = _open(app, "/", "olivia-owner")
    assert code == 200 and "You may approve these alone" in page and "/define/types/Repair#v1" in page
    assert "<td>You alone</td>" in page and "<td>You, or a second person</td>" not in page
    assert _open(app, "/your-work", "olivia-owner")[0] == 200
