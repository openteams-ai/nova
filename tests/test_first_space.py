"""The first space of a new organization (#561). Its first owner is in every group a person may be in from the moment they
are made, however they are made, so they can make it; nobody after them is given anything. The page of a tree that holds
nothing for its reader says so in the content: what one is for, and the button for whoever may make it, else who may and
whom to ask. It says the same with spaces that are private to others as with none.

The organization is the invented field station (tests/packs/station); the boatyard (tests/packs/neutral) has a tree that is no
module's."""

import re
import shutil
import threading
from http.server import ThreadingHTTPServer

import pytest

import station
from chrome_helper import chrome_tab
from conftest import private, snapshot_hub
from nova import cli
from nova.hub import Denied, Hub, member_ref
from nova.web.server import App, make_handler
from test_core_is_neutral import NEUTRAL
from test_gateway_auth import Browser, realm  # noqa: F401 - realm is a fixture
from test_page_tree import NOTICE
from test_tapas_auth import ALICE, Viewer, tapas_env  # noqa: F401 - tapas_env is a fixture

INSTALLER = {"id": "test", "kind": "installer"}
EVERY_GROUP = ["agent-sponsor", "director", "document-author", "document-controller", station.LEAD, station.MANAGER, station.MEMBER]
SUMMARY = "What an organization keeps its work in"
NEW = '<a class="btn primary" href="/records/Space/new" data-modal>New space</a>'
WHO = "<p>Only the Document controller group may make a space."


# ------------------------------------------------------------------------------------------------ the first owner
def by_init(tmp_path, monkeypatch, request):
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    monkeypatch.delenv("NOVA_ANCHORS", raising=False)
    cli.main(["--state", str(tmp_path / "state"), "init", "--overlay", station.NAME, "--owner", "Olivia Owner"])
    return Hub(tmp_path / "state")


def by_a_tapas_visit(tmp_path, monkeypatch, request):
    request.getfixturevalue("tapas_env")
    monkeypatch.setenv("NOVA_TAPAS_OWNER", ALICE)
    h = Hub(None, pack=station.NAME)
    h.install(station.NAME)
    assert Viewer(App(h)).get("/")[0] == 200
    return h


def by_a_gateway_visit(tmp_path, monkeypatch, request):
    request.getfixturevalue("realm")
    monkeypatch.setenv("NOVA_GATEWAY_OWNER", "sarah.martin")
    h = Hub(None, pack=station.NAME)
    h.install(station.NAME)
    assert Browser(App(h)).get("/")[0] == 200
    return h


@pytest.mark.parametrize("made", [by_init, by_a_tapas_visit, by_a_gateway_visit])
def test_the_first_owner_however_made_is_in_every_group_a_person_may_be_in_and_makes_the_first_space(made, tmp_path, monkeypatch, request):
    hub = made(tmp_path, monkeypatch, request)
    (owner,) = hub.members("person")
    assert sorted(owner["roles"]) == EVERY_GROUP   # and not the scout's, which is for agents only
    assert hub.member(station.AGENT)["roles"] == [station.AGENT] and hub.is_organization_owner(owner)
    told = hub.db.events.find_one({"action": "member.owner_first"})
    assert told["actor_kind"] == "installer" and sorted(told["data"]["roles"]) == EVERY_GROUP
    assert hub.records.search("Space", limit=None) == []
    space = hub.create_record(owner, "Space", {**hub.space_defaults("Space"), "name": "Field manual"})
    assert hub.records.read("Space", space["id"])["name"] == "Field manual"
    with pytest.raises(Denied, match="nobody changes their own groups"):   # as ever: they were put there, and can't do it themselves
        hub.set_roles(owner, owner["id"], ["director"])
    assert hub.track.verify()["ok"]


def person(hub, mid, *groups, owner=False):
    hub._create_member(INSTALLER, {"id": mid, "kind": "person", "name": f"{mid.title()} Test", "roles": list(groups)})
    if owner:
        hub.authz.write([("organization:main", "owner", member_ref(mid))])
    return hub.member(mid)


def test_an_owner_of_an_organization_that_is_there_already_keeps_the_groups_they_have(tmp_path, tapas_env, monkeypatch):  # noqa: F811
    folder, state = tmp_path / "station", tmp_path / "state"
    shutil.copytree(station.OVERLAY, folder)
    hub = Hub(state, pack=str(folder))
    hub.install(str(folder))
    person(hub, "maya", "director", owner=True)   # as a first owner was made before
    person(hub, "omar", "director")
    pack = folder / "pack.json"
    pack.write_text(pack.read_text(encoding="utf-8").replace('"name": "Kestrel Field Station"', '"name": "Kestrel Station"'), encoding="utf-8")
    hub.review_pack(hub.member("omar"), str(folder))
    hub.upgrade_pack(hub.member("maya"))
    hub = Hub(state)   # and Nova started again
    assert hub.organization["name"] == "Kestrel Station" and hub.member("maya")["roles"] == ["director"]
    assert hub.make_first_owner("Noor Later") is None
    monkeypatch.setenv("NOVA_TAPAS_OWNER", ALICE)   # the name set for a first owner, once there is one: they join like anyone
    assert Viewer(App(hub)).get("/")[0] == 200
    assert hub.member_by_tapas(ALICE)["roles"] == [] and hub.member("maya")["roles"] == ["director"]


def test_a_second_owner_has_the_groups_they_were_given_and_no_more(monkeypatch):
    hub = new_org(monkeypatch)
    first = hub.make_first_owner("Olivia Owner")
    assert sorted(first["roles"]) == EVERY_GROUP
    hub.add_member(first, {"id": "second", "kind": "person", "name": "Second Owner", "roles": ["director"]})
    hub.approve_roles(first, "second", alone="we need a second owner")
    assert hub.is_policy_owner(hub.member("second")) and hub.member("second")["roles"] == ["director"]
    assert not hub.may_create(hub.member("second"), "Space")


# ------------------------------------------------------------------------------------------------ the page with nothing in it
def new_org(monkeypatch):
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    return snapshot_hub("station:new-org", station.NAME, lambda h: h.install(station.NAME))


@pytest.fixture
def org(monkeypatch):
    """The station with people and no space: two directors, a controller, an author, and someone in no group."""
    hub = new_org(monkeypatch)
    person(hub, "maya", "director", owner=True)
    person(hub, "omar", "director")
    person(hub, "cara", "document-controller")
    person(hub, "abel", "document-author")
    person(hub, "noor")
    return hub


def page(hub, who, path="/records/Space") -> str:
    tok = hub.issue_token(hub.member(who), who, "test")
    code, _, body = App(hub).handle("GET", path, {"authorization": f"Bearer {tok}"}, b"")
    assert code == 200, (path, code)
    return body.decode()


def content(html: str) -> str:
    """What the page's content holds, without its navigator and its foot."""
    return re.search(r'<div class="tree-empty">.*?</div>', html, re.S).group(0)


def lists(hub, scheme: str, **groups) -> None:
    row = hub.propose_access(hub.member("maya"), ("scheme", scheme), groups)
    hub.approve_policy(hub.member("omar"), "access", row["key"], row["version"])


def test_whoever_may_make_a_space_sees_the_button_and_what_one_is_for_in_the_content(org):
    for path in ("/records/Space", "/records/DocumentFolder"):   # a folder goes in a space: that comes first there too
        said = content(page(org, "cara", path))
        assert "<p>No spaces yet.</p>" in said and SUMMARY in said and NEW in said, path
        assert "Only the" not in said and "Pick something" not in said and "New document folder" not in said, path
    org.create_record(org.member("cara"), "Space", {**org.space_defaults("Space"), "name": "Field manual"})
    for path, there in (("/records/Space", "Field manual"), ("/records/DocumentFolder", "No document folders yet.")):   # with one, the page is what there is
        main = page(org, "cara", path).split("<main", 1)[1]
        assert there in main and "tree-empty" not in main and SUMMARY not in main, path


def test_whoever_may_not_make_one_is_told_the_group_that_may_and_the_people_who_can_put_them_in_it(org):
    html = page(org, "noor")
    said = content(html)
    ask = '<a href="/records/Person/maya">Maya Test</a> or <a href="/records/Person/omar">Omar Test</a>'
    assert f"{WHO} To be put in the group, ask {ask}.</p>" in said and SUMMARY in said
    assert "/records/Space/new" not in html and "Pick something" not in html
    assert 'href="/records/Person/maya"' in page(org, "noor", "/team")   # the Team page names them to anyone here
    # one of the two asks the other; whoever is alone in managing members can't be told to ask themselves
    assert f'{WHO} To be put in the group, ask <a href="/records/Person/omar">Omar Test</a>.</p>' in content(page(org, "maya"))
    lists(org, "spaces", create=["document-controller", "document-author", station.LEAD])
    assert "<p>Only the Document author, Document controller or HSE lead groups may make a space. To be put in one of the groups, ask " \
        in content(page(org, "noor"))
    assert NEW in content(page(org, "abel"))


def test_the_only_person_who_manages_members_is_told_how_someone_else_can_put_them_in_the_group(monkeypatch):
    hub = new_org(monkeypatch)
    person(hub, "maya", "director", owner=True)
    said = content(page(hub, "maya"))
    assert (f'{WHO} Nobody changes their own groups, and nobody else here manages members: on the <a href="/team">Team page</a>, put '
            'someone else in a group that does, and they can put you in the group. Or a policy owner changes who may make one, in '
            '<a href="/define/types/Space/access">Settings</a>.</p>') in said
    person(hub, "noor")
    hub.db.members.set("maya", {"status": "disabled"})   # nobody to name (no page lets it come to that)
    assert f"{WHO} To be put in the group, ask a member admin.</p>" in content(page(hub, "noor"))


def test_a_create_list_that_names_no_group_is_said_with_where_it_is_changed(org):
    lists(org, "spaces", create=[])
    nobody = "<p>Nobody may make a space yet: no group is on the list of who may. A policy owner changes the access lists in "
    for who in ("noor", "cara"):
        html = page(org, who)
        assert nobody + "Settings.</p>" in content(html) and "/access" not in content(html), who
        assert "/records/Space/new" not in html
    there = "/define/types/Space/access"
    assert f'{nobody}<a href="{there}">Settings</a>.</p>' in content(page(org, "maya"))
    assert "Who may do what with <b>Space</b> records" in page(org, "maya", there)
    lists(org, "spaces", create=["everyone"])
    assert NEW in content(page(org, "noor"))


def test_spaces_that_are_private_to_others_read_exactly_as_none(org):
    def drawn(who, path):   # the whole page, but for the number a form's control takes and the address of a style or script
        return re.sub(r'(?<=[?"-])\d+(?=")|nonce="[^"]*"', "", page(org, who, path))
    paths = ("/records/Space", "/records/DocumentFolder")
    before = {(who, p): drawn(who, p) for who in ("noor", "maya") for p in paths}
    cara = org.member("cara")
    space = private(org, org.create_record(cara, "Space", {**org.space_defaults("Space"), "name": "Salvage plans"}), ["cara"])
    owner = {"reference": f"Space/{space['id']}"}
    org.create_record(cara, "DocumentFolder", {"title": "Wrecks", "owned_by": owner})
    assert "Salvage plans" in page(org, "cara").split("<main", 1)[1] and "Wrecks" in page(org, "cara", "/records/DocumentFolder")
    for (who, p), was in before.items():
        assert drawn(who, p) == was, (who, p)
    assert "<p>No spaces yet.</p>" in content(page(org, "noor"))


def test_someone_who_reads_spaces_but_not_what_is_kept_in_them_is_told_the_same(org):
    """Their page is the outline of the spaces, with no navigator beside it."""
    lists(org, "documents", view=["document-author"], create=["document-author"], edit=["document-author"], delete=[], move=[])
    assert 'class="subnav"' not in page(org, "noor")
    assert f"{WHO} To be put in the group, ask " in content(page(org, "noor"))
    html = page(org, "cara")
    assert SUMMARY in content(html) and html.count(NEW) == 1 and NEW in content(html)   # not a second one at the top of the page
    org.create_record(org.member("cara"), "Space", {**org.space_defaults("Space"), "name": "Field manual"})
    html = page(org, "cara")
    assert html.count(NEW) == 1 and "tree-empty" not in html   # with one there, the button is at the top as before


def yard(monkeypatch, *says: str):
    """The boatyard with notices, a tree of pages that no space holds, and none written yet."""
    monkeypatch.setenv("NOVA_SECRET", "test-secret")

    def build(h):
        h.install(NEUTRAL)
        src = NOTICE.replace('plural = "Notices"', "\n".join(['plural = "Notices"', 'summary = "What the yard tells everyone."', *says]))
        h.approve(h.member("finn"), "type", "Notice", h.propose("type", h.member("una"), src, "pages")["version"])
        for mid, group in (("wren", "shipwright"), ("dora", "dock-office")):
            h._create_member(INSTALLER, {"id": mid, "kind": "person", "name": mid.title(), "roles": [group]})
    return snapshot_hub(f"neutral:empty-tree:{len(says)}", NEUTRAL, build)


def test_a_tree_with_no_spaces_says_the_same_of_its_own_pages_in_its_own_words(monkeypatch):
    hub = yard(monkeypatch)
    said = content(page(hub, "dora", "/records/Notice"))
    assert "<p>No notices yet.</p>" in said and "What the yard tells everyone." in said
    assert '<a class="btn primary" href="/records/Notice/new" data-modal>New notice</a>' in said
    said = content(page(hub, "wren", "/records/Notice"))
    assert "<p>Only the Dock office or Yard lead groups may make a notice. To be put in one of the groups, ask " in said and "/new" not in said


def test_what_only_a_workflow_makes_is_said_in_its_types_words_and_offered_to_nobody(monkeypatch):
    hub = yard(monkeypatch, 'made_by = { workflow = "yard-job", says = "each yard job posts its own notice" }')
    for who in ("dora", "wren"):
        said = content(page(hub, who, "/records/Notice"))
        assert "<p>No notices yet.</p>" in said and "<p>Each yard job posts its own notice.</p>" in said, who
        assert "/new" not in said and "Only the" not in said, who


@pytest.mark.integration   # a browser
@pytest.mark.parametrize("who,sees", [("cara", ".btn.primary"), ("noor", 'a[href="/records/Person/omar"]')])
def test_on_a_phone_the_words_and_the_button_fit_the_page(org, who, sees):
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(App(org, dev=True)))
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    try:
        with chrome_tab(f"http://127.0.0.1:{httpd.server_port}/records/Space", cookie=("nova_as", who), window=(390, 844)) as (_, _, run):
            got = run(f"""(() => {{
                const b = document.querySelector('.tree-empty {sees}').getBoundingClientRect(), d = document.documentElement;
                return {{ left: b.left, right: b.right, top: b.top, bottom: b.bottom, high: b.height, wide: d.scrollWidth - d.clientWidth }};
            }})()""")
        assert got["wide"] == 0 and got["left"] >= 0 and got["right"] <= 390 and got["high"] > 0 and 0 < got["top"] < got["bottom"] <= 844, got
    finally:
        httpd.shutdown()
        httpd.server_close()
        t.join()
