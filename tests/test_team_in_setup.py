"""Who works here, the people, the agents, the services and the groups, is found in Setup beside the definitions, and nothing that holds for a
definition holds for it: who may read, change and limit it, and what an automation may do with it, is as it was (nova/setup_space.py)."""
import html
import json
import re
import threading
from http.server import ThreadingHTTPServer

import pytest

from chrome_helper import chrome_tab
from conftest import scheme_delete, M, off_the_list
from nova import query, remarks
from nova.groups import GROUP_TYPE, HUB
from nova.hub import Denied, Invalid
from nova.people import KIND_TYPES, MEMBER_TYPE, MEMBERS_SEEN
from nova.setup_space import SETUP_REF, SETUP_TYPE
from nova.store import Collection
from nova.web.server import App, make_handler
from panel_yard import marked
from test_core_is_neutral import yard  # noqa: F401  (una and finn manage members and own policy; bo and mel do not)
from test_definition_records import JOB, flow, refused
from yardspace import shown, view_of

HOME = f"/records/{SETUP_REF}"
KINDS = set(KIND_TYPES.values())   # Person, Agent and Service, the types their records are of


@pytest.fixture
def team(yard):  # noqa: F811
    """The yard, with a service and somebody in no group at all."""
    hub, _ = yard
    una = M(hub, "una")
    hub._create_member(una, {"id": "tide-feed", "kind": "service", "name": "Tide feed", "sponsor": "una"})
    hub._create_member(una, {"id": "emily", "kind": "person", "name": "Emily Tremblay", "roles": []})
    return hub


def page(hub, who, path, **app):
    code, head, body = App(hub, dev=True, **app).handle("GET", path, {"cookie": f"nova_as={who}", "sec-fetch-site": "same-origin"}, b"")
    return code, body.decode()


def section(text, start="Who works here</h2>"):
    return text.partition(start)[2].partition("</section>")[0]


def rows(hub, who) -> dict:
    """Setup's list of who works here: what each kind is called, how many there are, and where its New leads."""
    part = section(page(hub, who, HOME)[1])
    return {name: (int(n), html.unescape(new[0]) if (new := re.findall(r'<td><a href="([^"]+)"', rest)) else None)
            for name, n, rest in re.findall(r'<th scope="row"><a href="[^"]+">([^<]+)</a></th><td class="num">(\d+)(.*?)</tr>', part)}


def names(hub, who, path) -> list[str]:
    """What the second column of a page lists."""
    side = re.search(r'<nav class="subnav set-nav".*?</nav>', page(hub, who, path)[1], re.S)
    return [html.unescape(x) for x in re.findall(r'<span class="set-t">([^<]+)', side[0])] if side else []


def crumbs(text) -> list[str]:
    at = re.search(r'<nav class="crumbs".*?</nav>|<div class="crumbs">.*?</div>', text, re.S)[0]
    return [w for x in re.split(r"<[^>]+>", at) if (w := html.unescape(x).strip(" /\n"))]


def of(hub, kind) -> int:
    return hub.db.members.count({"kind": kind})


# ------------------------------------------------------------------------------------------ what each of them finds there
def test_setup_lists_who_works_here_and_offers_the_forms_to_whoever_may(team):
    groups = len(team.roles())
    assert rows(team, "una") == {"People": (of(team, "person"), "/team/new?kind=person"), "Agents": (of(team, "agent"), "/team/new?kind=agent"),
                                 "Services": (of(team, "service"), "/team/new?kind=service"), "Groups": (groups, "/settings/groups/new")}
    assert rows(team, "emily") == {"People": (of(team, "person"), None), "Agents": (of(team, "agent"), None), "Services": (of(team, "service"), None), "Groups": (groups, None)}
    for kind, title in (("agent", "Add an agent"), ("person", "Add a person"), ("service", "Add a service")):
        code, form = page(team, "una", f"/team/new?kind={kind}")
        assert code == 200 and title in form and re.search(rf'<input type="hidden" name="kind" value="{kind}">', form), kind
    assert page(team, "emily", "/team/new?kind=agent")[0] == 403


def test_no_person_is_added_where_people_sign_in_through_the_gateway(team, monkeypatch):
    app = App(team, dev=True)
    monkeypatch.setattr(app, "signed_in_by", "https://id.example.org/realms/team", raising=False)
    assert [k for k, _ in app.member_kinds_added(M(team, "una"))] == ["agent", "service"] and app.member_kinds_added(M(team, "emily")) == []
    assert [x["href"] for x in app.setup_makes(M(team, "una")) if x["of"] in KINDS] == ["/team/new?kind=agent", "/team/new?kind=service"]


def test_an_agent_and_somebody_off_the_list_find_nobody_there(team):
    agent, emily = M(team, "yard-agent"), M(team, "emily")
    assert team.who_works_here(agent) == []
    with pytest.raises(query.QueryError):
        query.run(team, agent, f'type = {MEMBER_TYPE} AND under "Setup"')
    scheme_delete(team, [MEMBERS_SEEN])   # everyone no longer reads the members: the organization took that away
    assert [x.words for x in team.who_works_here(emily)] == ["Groups"]
    code, text = page(team, "emily", HOME)
    assert code == 200 and not any(n in text for n in ("Bo Zwicker", "Tide feed", ">People</a>", ">Agents<", ">Services<", *(f'/records/{t}"' for t in (MEMBER_TYPE, *KINDS))))
    assert page(team, "emily", "/records/Member/bo")[0] in (403, 404) and names(team, "emily", "/records/Member/bo") == []
    assert not KINDS & {r["resourceType"] for r in query.run(team, emily, 'under "Setup"', limit=500).rows}


def test_whoever_reads_the_groups_alone_finds_the_groups_alone_and_the_other_way(team, monkeypatch):
    off_the_list(team, monkeypatch, [GROUP_TYPE], "emily")
    assert [x.words for x in team.who_works_here(M(team, "emily"))] == ["People", "Agents", "Services"]
    assert "Groups" in [x.words for x in team.who_works_here(M(team, "mel"))]


def test_a_group_with_a_limit_is_counted_and_listed_for_whoever_is_on_it_alone(team):
    """Nothing of a definition's rules holds for a group: a limit is put on it as on any record, and what Setup says goes by it."""
    una, emily = M(team, "una"), M(team, "emily")
    many = {x.words: x.n for x in team.who_works_here(emily)}["Groups"]
    team.write_limit(HUB, "UserGroup/yard-lead", "see", ["una"], [])
    assert [{x.words: x.n for x in team.who_works_here(m)}["Groups"] for m in (una, emily)] == [many, many - 1]
    lead, other = team.records.read(GROUP_TYPE, "yard-lead")["name"], next(r["id"] for r in team.roles() if r["id"] != "yard-lead")
    assert lead in names(team, "una", f"/records/UserGroup/{other}") and lead not in names(team, "emily", f"/records/UserGroup/{other}")
    with pytest.raises(Invalid):
        team.write_limit(HUB, JOB, "see", ["una"], [])


def test_a_customer_of_the_portal_reaches_none_of_it(hub):
    from test_portal import portal_app, portal_token, signed_in
    p, _ref, token = signed_in(hub)
    door = {"authorization": f"Bearer {portal_token(hub)}"}
    for path in (HOME, f"/records/{MEMBER_TYPE}", f"/records/{GROUP_TYPE}", "/team"):
        code, _, body = App(hub, dev=False).handle("GET", path, door, b"")
        assert code in (302, 303, 401, 403, 404) and b"Who works here" not in (body or b""), path
        code, _, body = portal_app(hub).handle("GET", path, {"cookie": f"portal={token}"}, b"")
        assert b"Who works here" not in (body or b"") and code != 200, path


# ------------------------------------------------------------------------------------------ the pages stand in Setup
@pytest.mark.parametrize("path, trail, beside", [
    ("/records/Person/bo", ["Setup", "People"], "Mel Tanner"), ("/records/Agent/yard-agent", ["Setup", "Agents"], None),
    ("/records/Service/tide-feed", ["Setup", "Services"], "Tide feed"), ("/records/UserGroup/yard-lead", ["Setup", "Groups"], None),
    ("/records/Member/bo", ["Setup", "People"], "Mel Tanner"),   # the address it had
    ("/team/bo", ["Setup", "People"], "Mel Tanner"), ("/team", ["Setup", "Team"], "Mel Tanner")])
def test_the_page_of_each_stands_in_setup_with_the_others_of_its_kind_beside_it(team, path, trail, beside):
    code, text = page(team, "una", path)
    assert code == 200 and crumbs(text) == trail and "Back to work" not in text
    line = {"People": "/records/Person", "Agents": "/records/Agent", "Services": "/records/Service", "Groups": f"/records/{GROUP_TYPE}"}
    assert marked(text) == [line.get(trail[1], HOME)]   # the line of its type under Setup, in the left panel; the whole team has none: Setup's own
    listed = names(team, "una", path)
    assert listed and (beside is None or beside in listed)
    if path != "/team":   # (which has everyone)
        assert not {"Bo Zwicker", "Tide feed"} <= set(listed)


def test_the_lists_are_found_from_setup_and_stand_in_it(team):
    links = re.findall(r'<th scope="row"><a href="([^"]+)">', section(page(team, "emily", HOME)[1]))
    assert len(links) == 4
    for href, word, there in zip(links, ("People", "Agents", "Services", "Groups"), ("Bo Zwicker", None, "Tide feed", None)):
        code, text = page(team, "emily", html.unescape(href))
        assert code == 200 and crumbs(text) == ["Setup", word] and re.search(rf"<h1[^>]*>{word}</h1>", text) and (there is None or there in text), href
    assert "Tide feed" not in page(team, "emily", html.unescape(links[0]))[1]
    assert 'href="/team"' in section(page(team, "emily", HOME)[1])


def test_a_long_list_beside_one_of_them_is_cut_and_says_where_all_are(team, monkeypatch):
    from nova.web import setup_make
    monkeypatch.setattr(setup_make, "BESIDE", 2)
    text = page(team, "una", "/records/Member/mel")[1]
    assert "Mel Tanner" in names(team, "una", "/records/Member/mel") and f"All {of(team, 'person')} people" in text
    assert len(names(team, "una", "/records/Member/mel")) <= 3   # the first two, and the one that is open


# ------------------------------------------------------------------------------------------ and a search by place finds them
@pytest.mark.parametrize("q, found", [
    ('type = Member AND under "Setup"', "all"), ('type = Member AND in folder "Setup"', "all"), ('type = Member AND NOT under "Setup"', "none"),
    ('type = Person AND under "Setup"', "all"), ('type = Service AND under "Setup"', "all"), ('type = UserGroup AND under "Setup"', "all"), ('type = Member AND under "Setup" AND name = "Bo Zwicker"', "bo")])
def test_a_search_of_what_is_under_setup_finds_them(team, q, found):
    rtype = q.split()[2]
    every = {r["id"] for r in team.db.records.find({"type": {"$in": team.family(rtype)}}, fields=["id"])}
    assert {r["id"] for r in query.run(team, M(team, "emily"), q, limit=500).rows} == {"all": every, "none": set(), "bo": {"bo"}}[found]


def test_a_search_of_everything_under_setup_has_them_and_one_that_names_no_place_does_not(team):
    emily = M(team, "emily")
    kinds = lambda q: {r["resourceType"] for r in query.run(team, emily, q, limit=500).rows}  # noqa: E731
    assert {*KINDS, GROUP_TYPE} <= kinds('under "Setup"')
    assert not KINDS & kinds('text ~ "Zwicker"')   # as before: a person's name is not every search's business


def test_a_list_of_every_type_says_that_they_are_in_setup(team):
    d = shown(team, "emily", query="type in (Member, UserGroup)", columns=["title", "place"], limit=500)
    kept = {r["name"]: d["value"](r, "place") for r in d["rows"]}
    assert {"Bo Zwicker", "Tide feed"} <= set(kept) and len(set(kept.values())) == 1 and "Setup" in kept["Bo Zwicker"]
    under = shown(team, "emily", query="type = Member", where=f"record.place under '{SETUP_REF}'", limit=500)
    assert {r["id"] for r in under["rows"]} == {m["id"] for m in team.db.members.find({}, fields=["id"])}


def test_a_view_that_asks_what_they_are_kept_under_says_where_they_are(team):
    said = view_of(team, {"type": MEMBER_TYPE, "columns": ["name"], "where": "record.name under 'Setup'"})[1]
    assert [x for x in said if "are all in Setup" in x], said


# ------------------------------------------------------------------------------------------ and no rule of a definition's holds for them
def test_only_the_definitions_go_by_setups_rules(team):
    for t in (MEMBER_TYPE, *KINDS, GROUP_TYPE):
        assert team.found_in_setup(f"{t}/x") and not team.ruled_by_setup(f"{t}/x") and t not in team.types_not_automated()
    assert team.found_in_setup(JOB) and team.ruled_by_setup(JOB) and team.ruled_by_setup(SETUP_REF) and not team.found_in_setup(SETUP_REF)
    assert not team.found_in_setup("Job/x") and not team.ruled_by_setup("Job/x") and not team.found_in_setup(None)
    for rec in (team.records.read(MEMBER_TYPE, "bo"), team.records.read(GROUP_TYPE, "yard-lead")):
        assert team.direct_owner(rec) is None and team.found_where(rec) == SETUP_REF   # nothing is written on the record
    assert team.setup_counts(M(team, "una")) and not {MEMBER_TYPE, *KINDS, GROUP_TYPE} & {rt.id for rt, _ in team.setup_counts(M(team, "una"))}


def test_what_the_organization_automates_goes_on_reading_and_starting_on_them(team):
    for t in (MEMBER_TYPE, *KINDS, GROUP_TYPE):
        team.check_workflow(flow(record=t))
        team.check_workflow(flow(trigger={"event": f"record.updated:{t}"}))
        assert team.automation_refusal(team.record_type(t), HUB, None) is None and team.automation_refusal(team.record_type(t), M(team, "una"), "run-1") is None
    refused(lambda: team.check_workflow(flow(record="TypeDefinition")), "record: no workflow is about definitions")
    with pytest.raises(Invalid, match="does not run on a definition"):
        team.engine.start(M(team, "una"), "yard-job", record="TypeDefinition/Job")


def test_each_is_changed_by_whom_it_was_and_by_its_own_way(team):
    una, bo = M(team, "una"), M(team, "bo")
    team.update_record(una, "Member/bo", {"title": "Shipwright", "manager": "una"})   # at once: nobody approves it
    team.update_record(bo, "Member/bo", {"phone": "902 555 0147"})
    assert team.records.read(MEMBER_TYPE, "bo")["title"] == "Shipwright"
    for who, change in ((bo, {"title": "Manager"}), (M(team, "emily"), {"phone": "1"})):
        with pytest.raises(Denied):
            team.update_record(who, "Member/bo", change)
    acts = ("create", "edit", "move", "delete", "comment", "view")
    table = lambda ref: {a: [w for w in ("una", "bo", "emily", "yard-agent") if team.may(M(team, w), a, ref)] for a in acts}  # noqa: E731
    assert table("Member/bo")["view"] == ["una", "bo", "emily"] and table("UserGroup/yard-lead")["view"][:3] == ["una", "bo", "emily"]
    assert table("Member/bo")["delete"] == table("UserGroup/yard-lead")["delete"] == []


# ------------------------------------------------------------------------------------------ an organization that was there before
def test_one_from_before_needs_no_step_and_no_record_is_written_again(team):
    seen = {t: [(r["id"], json.dumps(r["data"], sort_keys=True, default=str)) for r in team.db.records.find({"type": t}, sort=[("id", 1)])]
            for t in (MEMBER_TYPE, *KINDS, GROUP_TYPE)}
    was = team.db.events.count({})
    assert team.sync_member_records() == {"made": [], "changed": []}
    team.sync_group_records()
    team.sync_definition_records()
    now = {t: [(r["id"], json.dumps(r["data"], sort_keys=True, default=str)) for r in team.db.records.find({"type": t}, sort=[("id", 1)])]
           for t in (MEMBER_TYPE, *KINDS, GROUP_TYPE)}
    assert now == seen and team.db.events.count({}) == was and team.verify()["ok"]


@pytest.mark.parametrize("own", [MEMBER_TYPE, GROUP_TYPE, SETUP_TYPE])
def test_one_with_a_type_of_its_own_by_that_name_goes_on_with_it(team, own):
    hub, una = team, M(team, "una")
    theirs = {"id": own, "label": "Club thing", "plural": "Club things", "extends": "Record", "scheme": "berths", "key": "CLUB", "title": "{name}",
              "field": [{"name": "name", "type": "string", "label": "Name"}]}
    for table, where in (("records", {"type": own}), ("record_versions", {"type": own}), ("type_versions", {"type_id": own})):
        hub.db[table].delete(where)
    hub._install_put(una, "", None, "type", own, remarks.dumps(theirs), own)
    hub._defs_reset()
    rest = {MEMBER_TYPE: ["Groups"], GROUP_TYPE: ["People", "Agents", "Services"], SETUP_TYPE: []}[own]
    # (a type no space holds: found there with the other records, not with who works here)
    assert own in hub.types_in_no_space() and not hub.ruled_by_setup(f"{own}/x") and [x.words for x in hub.who_works_here(una)] == rest
    assert page(hub, "una", "/team")[0] == 200 and page(hub, "una", "/team/bo")[0] == 200
    code, text = page(hub, "una", f"/records/{own}")   # (of the organization's own Member that address leads to the team, as before)
    assert code == 303 if own == MEMBER_TYPE else code == 200 and "Club things" in text and "Who works here" not in text


# ------------------------------------------------------------------------------------------ and it stays quick
def reads(monkeypatch, make) -> list[str]:
    """What the database is asked for while ``make`` runs: the collection, for each time."""
    n, read, aggregate = [], Collection._read, Collection.aggregate
    with monkeypatch.context() as patch:
        patch.setattr(Collection, "_read", lambda self, key, load, **k: read(self, key, lambda: n.append(f"{self.name} {str(key)[:90]}") or load(), **k))
        patch.setattr(Collection, "aggregate", lambda self, *a, **k: n.append(self.name) or aggregate(self, *a, **k))
        make()
    return sorted(n)


def test_no_page_asks_more_of_the_database_with_more_people(team, monkeypatch):
    una = M(team, "una")
    paths = (HOME, "/records/Member", "/records/Person", "/records/Person/bo", "/your-work")
    ask = lambda: {p: reads(monkeypatch, lambda p=p: page(team, "una", p)) for p in paths}  # noqa: E731
    for n in range(50):   # (a page of a list has as many as it holds)
        team._create_member(una, {"id": f"mate-{n}", "kind": "person", "name": f"Mate {n}"})
    ask()   # (what is worked out once and kept)
    few = ask()
    for n in range(40):
        team._create_member(una, {"id": f"hand-{n}", "kind": "person", "name": f"Deck Hand {n}"})
    ask()
    many = ask()
    assert {p: len(x) for p, x in many.items()} == {p: len(x) for p, x in few.items()} and rows(team, "una")["People"][0] == of(team, "person") > 40


# ------------------------------------------------------------------------------------------ in the browser
@pytest.mark.integration   # a browser
@pytest.mark.parametrize("wide", [1440, 390])
def test_an_agent_is_added_from_setup_with_the_keyboard_alone_and_no_page_runs_off_the_screen(team, wide):
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(App(team, dev=True)))
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    at = f"http://127.0.0.1:{httpd.server_port}"
    try:
        with chrome_tab(at + HOME, cookie=("nova_as", "una"), window=(wide, 900)) as (chrome, tab, run):
            def press(key):
                more = {"text": "\r"} if key == "Enter" else {}
                for kind in ("keyDown", "keyUp"):
                    chrome.call("Input.dispatchKeyEvent", {"type": kind, "key": key, "code": key, "windowsVirtualKeyCode": {"Tab": 9, "Enter": 13}[key], **more}, tab)

            def tab_to(what):
                for _ in range(60):
                    press("Tab")
                    if run(f"document.activeElement.matches({what!r})"):
                        return True
                return False
            off = "document.documentElement.scrollWidth - document.documentElement.clientWidth"
            assert run(off) == 0 and run("(t => t.scrollWidth - t.clientWidth)(document.querySelector('.setup-holds table'))") == 0
            if wide == 1440:   # (the left panel is folded away on a phone)
                assert tab_to(".ot-panel a.ot-plus") and run("getComputedStyle(document.activeElement).boxShadow") != "none"
            assert tab_to(".rec-add > summary")
            press("Enter")
            assert run("document.querySelector('.rec-add').open") and tab_to('.rec-add a[href="/team/new?kind=agent"]')
            press("Enter")
            run("""new Promise(r => { const see = () => document.querySelector('dialog[open] input[name=name]') ? r(true) : requestAnimationFrame(see); see() })""")
            assert run("document.querySelector('dialog[open] input[type=hidden][name=kind]').value") == "agent"
            for path in ("/records/Member?f.kind=person", "/records/Member/bo", "/records/UserGroup/yard-lead", "/team"):
                run(f"location.href = {path!r}")
                chrome.event("Page.loadEventFired")
                assert run(off) == 0, path
    finally:
        httpd.shutdown()
        httpd.server_close()
        t.join()


@pytest.mark.integration   # a browser
def test_an_agent_is_added_with_novas_own_model_and_no_skill_ticked(team):
    """Only a field the page marks as required is asked for: a model left at Nova's own and no skill are answers too."""
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(App(team, dev=True)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        with chrome_tab(f"http://127.0.0.1:{httpd.server_port}/team/new?kind=agent", cookie=("nova_as", "una"), window=(1440, 900)) as (_, _, run):
            asked = run("[...document.querySelectorAll('form select[name=model], form input[name=skills], form [name=sponsor]')].filter(c => c.required).map(c => c.name)")
            assert "model" not in asked and "skills" not in asked
            assert run("document.querySelector('select[name=model]').selectedOptions[0].text") == "Nova's own"
            assert run("""(() => { const f = document.querySelector('select[name=model]').form; f.name.value = 'Tally helper';
                return [...f.elements].filter(c => c.willValidate && !c.checkValidity()).map(c => c.name) })()""") in ([], ["sponsor"])
    finally:
        httpd.shutdown()
