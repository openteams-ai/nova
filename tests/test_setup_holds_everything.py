"""Whatever is a record is found in Setup and only there, what was done is under its Audit, and Settings is one short page of what holds for the
whole organization (#755). Which pages there are is read from the app itself, so one that is added later has to be put somewhere."""
import html
import re
import urllib.parse

import pytest

from conftest import M
from nova import space_panel
from nova.definition_records import type_of
from nova.setup_space import SETUP_REF, SETUP_TYPE
from nova.web.server import App
from test_core_is_neutral import yard  # noqa: F401  (una and finn own policy and manage members; bo and mel do neither)
from test_settings_policy import SCHEMA

HOME = f"/records/{SETUP_REF}"
AUDIT = {"/track", "/access", "/settings/access", "/settings/analytics", "/settings/deleted", "/settings/limits", "/outbox"}
# who -> which pages of the audit are theirs: as it was when each stood among the settings
READERS = {"una": AUDIT, "finn": AUDIT - {"/settings/limits"}, "bo": {"/settings/access"}, "emily": set()}


@pytest.fixture
def org(yard):  # noqa: F811
    """An owner (una), a second policy owner (finn), somebody who manages members and owns no policy (bo) and somebody in no group (emily), with
    settings of the organization's own and people who are signed in by a gateway."""
    from nova import pack as packmod
    hub, _ = yard
    hub.pack.settings = packmod.settings_schema(SCHEMA, "the organization")
    hub.authz.write([("organization:main", "member_admin", f"group:{M(hub, 'bo')['roles'][0]}#member")])
    hub.authz.delete([("organization:main", "owner", "member:finn")])   # (whose policy is by a group alone)
    hub._create_member(M(hub, "una"), {"id": "emily", "kind": "person", "name": "Emily Tremblay", "roles": []})
    assert hub.is_organization_owner(M(hub, "una")) and hub.is_policy_owner(M(hub, "finn")) and not hub.is_organization_owner(M(hub, "finn"))
    assert hub.can(M(hub, "bo"), "member_admin", "organization:main") and not hub.is_policy_owner(M(hub, "bo"))
    app = App(hub, dev=True)
    app.signed_in_by = "the gateway"
    return app


def opened(app, who, path) -> tuple[int, str, str]:
    """A page as somebody opens it, wherever its address leads on to: the answer, where it is, and the page."""
    for _ in range(4):
        code, head, body = app.handle("GET", path, {"cookie": f"nova_as={who}"}, b"")
        if code not in (301, 302, 303):
            return code, path, body.decode()
        path = urllib.parse.urljoin(path, dict(head)["Location"])
    raise AssertionError(f"{path} leads round and round")


def main(page: str) -> str:
    return page.split('<main id="main"', 1)[1].split("</main>")[0]


def links(markup: str) -> set[str]:
    return {html.unescape(h).split("#")[0] for h in re.findall(r'(?:href|action)="(/[^"]*)"', markup)}


def panel(app, who) -> str:
    """What the left panel has under Setup."""
    return app.page_panel_part({"me": M(app.hub, who), "query": {"node": SETUP_REF}, "path": "/panel/in"})


def lists_and_settings(app) -> list[str]:
    """Each address, with nothing to fill in, that a page of Setup, of the audit or of the settings is at."""
    at = [p.pattern.removesuffix("/?$").lstrip("^") for method, p, *_ in app.routes if method == "GET"]
    own = [p for p in at if re.match(r"/(?:settings|define|workflows|blocks|actions|modules|team|track|access|outbox)(?:/|$)", p)]
    kinds = [f"/define/{k}" for p in own if (m := re.fullmatch(r"/define/\(\?P<kinds>([\w|]+)\)", p)) for k in m[1].split("|")]
    declared = [f"/settings/declared/{key}" for key in app.hub.declared_groups()] if any(p.startswith("/settings/declared/(") for p in own) else []
    return sorted({p for p in own if re.fullmatch(r"[/\w-]+", p)} | set(kinds) | set(declared))


def test_every_list_and_every_setting_is_reached_from_setup_or_from_the_short_settings(org):
    pages = lists_and_settings(org)
    assert {"/settings/organization", "/define/types", "/workflows", "/modules", "/track", "/settings/declared/dock"} <= set(pages) and len(pages) > 25
    _, _, setup = opened(org, "una", HOME)
    _, _, settings = opened(org, "una", "/settings")
    _, _, types = opened(org, "una", "/define/types")   # (the record structure is a tab of it)
    make = opened(org, "una", "/start?in=setup")[2]
    there = {HOME, "/settings"} | links(main(setup)) | links(panel(org, "una")) | links(main(settings)) | links(main(types)) | links(make)
    reached = {opened(org, "una", x)[1].split("?")[0] for x in there if x.split("?")[0] in {*pages, HOME} or x.startswith("/records/")} | {
        x.split("?")[0] for x in there}
    lost = [p for p in pages if (at := opened(org, "una", p))[0] == 200 and at[1].split("?")[0] not in reached]
    assert lost == [], "put each on Setup's page and in its panel (nova/space_panel.py), or among App.settings_links"


def test_settings_has_no_page_of_a_record_and_setup_has_no_setting(org):
    me = M(org.hub, "una")
    settings = [href for href, *_ in org.settings_links(me)]
    assert settings[:3] == ["/settings/organization", "/settings/data-location", "/settings/connections"] and "/settings/declared/dock" in settings
    lines = [x for _, ls in org.setup_sections(me) for x in ls]
    assert not set(settings) & {x.href for x in lines}
    for href in settings:
        code, at, page = opened(org, "una", href)
        assert (code, at) == (200, href) and not at.startswith("/records/"), href
        assert re.search(r'<div class="crumbs"><a href="/settings">Settings</a>', page), href
    for x in lines:
        code, at, page = opened(org, "una", x.href)
        assert code == 200 and re.search(rf'<div class="crumbs"><a href="{HOME}">Setup</a>', page), x.href
        own = {f"/{s['path']}" for s in org.subjects}   # a type may have an address of its own
        assert at.startswith("/records/") or at in own if x.type else at in AUDIT, x.href
    assert "Nothing filled in yet" in main(opened(org, "emily", "/settings")[2])   # (how a group of its own settings stands)
    # nor does the page of the settings list any record, or a kind of them
    assert not [x for x in links(main(opened(org, "una", "/settings")[2])) if x.startswith("/records/") and x != HOME]


def test_each_type_found_in_setup_has_its_place_under_a_heading(org):
    hub, structure = org.hub, space_panel.entries(space_panel.SETUP)
    assert [s.text for s in structure] == ["People", "How work is done", "How it looks", "What spaces use", "Records", "Installed", "Audit"]
    named = {x.type for s in structure for x in s.under if x.type}
    kinds = {t: rt for t, rt in hub.types_found_in_setup().items() if not rt.abstract and t != type_of("setup")}
    assert len(kinds) > 10
    assert [t for t, rt in kinds.items() if t not in hub.types_in_no_space() and not any(hub.is_a(t, n) for n in named)] == [], "give each a row in space_panel.SETUP"
    rows = [x for s in structure for x in s.under]
    assert {x.page for x in rows if x.page} == set(org.setup_pages(M(hub, "una")))
    listed = [x.type for _, ls in org.setup_sections(M(hub, "una")) for x in ls if x.type]
    assert {*kinds, hub.view_type()} == set(listed) and type_of("setup") not in listed and SETUP_TYPE not in listed


@pytest.mark.parametrize("who", READERS)
def test_each_reader_finds_the_pages_of_the_audit_that_are_theirs_and_no_word_of_the_others(org, who):
    opens = {p for p in AUDIT if opened(org, who, p)[0] == 200}
    assert opens == READERS[who] and all(opened(org, who, p)[0] == 403 for p in AUDIT - opens)
    code, _, page = opened(org, who, HOME)
    side = panel(org, who)
    found = org.settings_search(M(org.hub, who), "a")
    assert code == 200 and links(main(page)) & AUDIT == links(side) & AUDIT == {f.href for f in found} & AUDIT == opens
    assert ("Audit" in main(page)) == ("Audit" in side) == bool(opens)
    # everybody reads what the organization works by, and the settings
    for href, *_ in org.settings_links(M(org.hub, who)):
        assert opened(org, who, href)[0] == 200, href
    for x in (x for _, ls in org.setup_sections(M(org.hub, who)) for x in ls):
        assert opened(org, who, x.href)[0] == 200, x.href
        assert x.href.split("?")[0] in links(side) | {y.split("?")[0] for y in links(side)}, x.href


@pytest.mark.parametrize("who", READERS)
def test_the_settings_are_in_the_menu_under_everybodys_name(org, who):
    page = opened(org, who, "/settings/organization")[2]
    menu = re.search(r'<details class="[^"]*avatar-menu[^"]*".*?</details>|<div class="[^"]*avatar-menu.*?</div>\s*</div>', page, re.S)[0]
    assert '<a role="menuitem" href="/settings"' in menu
    side = re.search(r'<aside id="side".*?</aside>|<aside\b.*?</aside>', page, re.S)[0].replace("Settings pages", "")   # (a kind of definition)
    assert "Settings" not in re.sub(r"<[^>]+>", " ", side).split()


OLD = [("/workflows?q=job", "/records/WorkflowDefinition?q=job"), ("/define/types?q=ves&sort=name", "/records/TypeDefinition?q=ves&sort=name"),
       ("/blocks", "/records/BlockDefinition"), ("/actions", "/records/ActionDefinition"), ("/define/skills", "/records/SkillDefinition"),
       ("/define/screens", "/records/ScreenDefinition"), ("/define/gates", "/records/GateDefinition"), ("/modules?q=x", "/records/NovaModule?q=x"),
       ("/define/setup", "/define/setup/setup"), ("/settings/setup", HOME), ("/settings/practice", "/settings/organization"), ("/define/structure", "/define/structure"),
       ("/settings/search?q=time", "/settings/search?q=time"), ("/team", "/team"), ("/track?who=una", "/track?who=una"), ("/access", "/access"),
       ("/settings/access", "/settings/access"), ("/settings/analytics", "/settings/analytics"), ("/settings/deleted", "/settings/deleted"),
       ("/settings/limits", "/settings/limits"), ("/outbox", "/outbox"), ("/settings/data-location", "/settings/data-location"),
       ("/settings/connections", "/settings/connections"), ("/define/types/Vessel", "/define/types/Vessel"), ("/workflows/yard-job", "/workflows/yard-job")]


@pytest.mark.parametrize("old, now", OLD)
def test_an_address_from_before_opens_the_same_thing_with_what_was_asked_of_it(org, old, now):
    code, at, page = opened(org, "una", old)
    assert (code, at) == (200, now)
    if "?q=" in old and at.startswith("/records/"):
        assert f'value="{re.search(r"q=(\w+)", old)[1]}"' in page


def test_the_views_from_before_lead_to_the_list_of_the_views(org):
    assert opened(org, "una", "/define/views?q=yard")[:2] == (200, f"/records/{org.hub.view_type()}?q=yard")


def test_whoever_reads_no_records_of_a_kind_has_the_plain_list_of_it_at_the_older_address(org):
    agent = next(m["id"] for m in org.hub.members("agent"))   # (an agent reads the definitions, and no records of them)
    for path, name in (("/workflows", "Yard job"), ("/define/types", "Haulout"), ("/define/gates", "The person is in a group")):
        code, at, page = opened(org, agent, path)
        assert (code, at) == (200, path) and name in main(page), path
    for path in ("/blocks", "/actions", "/define/skills", "/define/screens", "/define/views"):
        assert opened(org, agent, path)[:2] == (200, path)
    assert opened(org, "una", "/workflows")[1] == "/records/WorkflowDefinition"
