"""One page for a person (#627, phase 2): the page of their record, with what is done to their account on it for whoever may do it
and for nobody else (nova/web/people_pages.py)."""
import html
import re
import urllib.parse

import pytest

from conftest import M
from nova.store import Collection
from nova.web.server import App
from test_core_is_neutral import yard  # noqa: F401  (the boatyard: una and finn manage members and own policy; bo and mel do not)

FORM = {"sec-fetch-site": "same-origin", "content-type": "application/x-www-form-urlencoded"}
VERBS = ("enable disable token roles approve-roles withdraw-roles sponsor profile approve-profile withdraw-profile ask-disable "
         "approve-disable withdraw-disable setup-code issue-passphrase revoke").split()


def get(app, who, path):
    code, head, body = app.handle("GET", path, {"cookie": f"nova_as={who}"}, b"")
    return code, dict(head), body.decode()


def post(app, who, path, **form):
    code, _, body = app.handle("POST", path, {"cookie": f"nova_as={who}", **FORM}, urllib.parse.urlencode(form).encode())
    return code, body.decode()


def main(page):
    return page[page.index("<main"):page.index("</main>")]


def offered(page):
    """What the page offers to do to an account."""
    return set(re.findall(r'action="/team/[\w-]+/([\w-]+)"', page))


@pytest.fixture
def app(yard):  # noqa: F811
    hub, _ = yard
    hub.update_record(M(hub, "una"), "Member/bo", {"title": "Shipwright", "phone": "902 555 0147", "manager": "una"})
    return App(hub, dev=True)


def test_a_colleague_reads_the_card_and_the_groups_and_is_offered_nothing_of_the_account(app):
    code, _, page = get(app, "mel", "/records/Member/bo")
    seen = main(page)
    assert code == 200 and all(x in seen for x in ("Bo Zwicker", "Shipwright", "902 555 0147", "Una Falk", 'id="groups"', "What they have"))
    assert ">Comments</h2>" in seen and 'action="/records/Person/bo/comments"' in seen
    assert offered(page) == set() and "MBR-" not in seen
    assert re.search(r'<nav class="crumbs"[^>]*><ol><li><a href="/records/Setup/setup">Setup</a></li><li><a href="/records/Person">People</a></li></ol></nav>', seen)   # their name is all they go by
    assert "Recent actions" not in seen and "What was done to the account" not in seen and "You may read this record" not in seen


def test_the_server_refuses_a_colleague_every_action_on_the_account_and_nothing_changes(app):
    hub = app.hub
    door = next(r[1].pattern for r in app.routes if r[0] == "POST" and "<verb>enable" in r[1].pattern)
    assert set(VERBS) == set(re.search(r"<verb>([^)]*)", door).group(1).split("|"))   # every one there is
    for mid in ("bo", "yard-agent"):
        was = (hub.db.members.get(mid), sorted(map(tuple, hub.authz.read())), hub.db.tokens.count({}))
        for verb in VERBS:
            code, _ = post(app, "mel", f"/team/{mid}/{verb}", roles="yard-lead", sponsor="mel", reason="x", version="1", credential="x",
                           max_risk="high")
            assert code >= 400, (mid, verb, code)
        assert (hub.db.members.get(mid), sorted(map(tuple, hub.authz.read())), hub.db.tokens.count({})) == was


def test_whoever_may_finds_every_action_on_the_persons_page(app):
    hub = app.hub
    assert offered(get(app, "una", "/records/Member/bo")[2]) == {"disable", "roles", "setup-code", "issue-passphrase"}
    assert offered(get(app, "una", "/records/Member/yard-agent")[2]) == {"disable", "roles", "sponsor", "profile", "token"}
    code, _, own = get(app, "bo", "/records/Member/bo")
    assert offered(own) == {"token"} and "Your settings" in main(own) and "Recent actions" in own and 'id="passphrase"' in own
    page = post(app, "bo", "/team/bo/token", label="desk")[1]     # what is shown once is shown on the person's page, where it was asked
    assert "shown once" in main(page) and 'class="member-card"' in page and offered(page) == {"token", "revoke"}
    hub._set_status(M(hub, "una"), hub.member("bo"), "disabled", "left")
    gone = get(app, "una", "/records/Member/bo")[2]
    assert offered(gone) >= {"enable"} and "Switched off" in main(gone) and "What was done to the account" in gone


def test_the_old_address_is_the_same_page_and_everyone_is_linked_to_the_new_one(app):
    def plain(page):
        return re.sub(r'name="_?(csrf|nonce)" value="[^"]*"', "", main(page))
    assert plain(get(app, "mel", "/team/bo")[2]) == plain(get(app, "mel", "/records/Person/bo")[2]) == plain(get(app, "mel", "/records/Member/bo")[2])
    team = get(app, "mel", "/team")[2]
    assert 'href="/records/Person/bo"' in main(team) and 'href="/records/Agent/yard-agent"' in main(team) and 'href="/team/bo"' not in main(team)
    assert 'href="/records/Person/mel"' in team                                    # "Your profile", in the menu
    assert get(app, "mel", "/records/Member/nobody")[0] == 404
    side = {at: re.search(r'<nav[^>]*aria-label="(Main|Settings)"', get(app, "una", at)[2]).group(1) for at in ("/records/Member/bo", "/team/bo", "/team/una")}
    assert side == {"/records/Member/bo": "Main", "/team/bo": "Main", "/team/una": "Main"}   # in Setup, at either address


def test_what_they_have_is_told_only_to_who_may_read_the_work(app, monkeypatch):
    from nova import visibility
    hub = app.hub
    item = {"id": "it-1", "run_id": "r-1", "kind": "task", "step_id": "s"}
    monkeypatch.setattr(hub.engine, "work_of", lambda mid: [item] if mid == "bo" else [])
    monkeypatch.setattr(hub.engine, "run", lambda rid: {"id": rid, "record": ""})
    monkeypatch.setattr(hub.engine, "what", lambda i: "Paint the <hull>")
    monkeypatch.setattr(hub, "run_title", lambda *a, **k: "Yard job")
    monkeypatch.setattr(visibility, "may_see_item", lambda h, me, *a: me["id"] == "una")
    has = '<a href="/items/it-1">Paint the &lt;hull&gt;</a>'
    assert has in app.member_work(M(hub, "una"), hub.member("bo")) and "Paint" not in app.member_work(M(hub, "mel"), hub.member("bo"))
    assert "No open work" in app.member_work(M(hub, "una"), hub.member("finn"))


def test_the_team_lists_the_records_and_reads_each_person_once(app, monkeypatch):
    hub = app.hub
    page = main(get(app, "mel", "/team")[2])
    people = html.unescape(page[page.index("<h2>People</h2>"):page.index("<h2>Agents</h2>")])
    assert all(f"<th>{x}</th>" in people for x in ("Job title", "Phone", "Manager", "Groups", "Account"))
    row = next(r for r in people.split("<tr>") if "Bo Zwicker</a>" in r and "902 555 0147" in r)
    assert "Shipwright" in row and "Una Falk" in row and "Switched on" in row
    drawn, made, asked, read = [], hub._member_made, [], Collection._read
    monkeypatch.setattr(hub, "_member_made", lambda row, mid: drawn.append(mid) or made(row, mid))
    monkeypatch.setattr(Collection, "_read", lambda self, key, load, **k: read(
        self, key, lambda: (self.name == "members" and asked.append(key)) or load(), **k))   # what the database is asked for

    def counted():
        app.handle("GET", "/team", {"cookie": "nova_as=mel"}, b"")
        drawn.clear(), asked.clear()
        app.handle("GET", "/team", {"cookie": "nova_as=mel"}, b"")
        return len(drawn), len(asked)
    few = counted()
    for i in range(5):
        hub._create_member(M(hub, "una"), {"id": f"new-{i}", "kind": "person", "name": f"New {i}", "roles": ["shipwright"]})
    many = counted()
    assert many[1] == few[1]          # nobody in a query of their own
    assert many[0] - few[0] <= 5 * 10  # so many for each new one, by the page's sections: not all of them again for each row


def test_where_the_organization_keeps_no_such_records_a_member_still_has_their_page(app, monkeypatch):
    real = app.hub.record_type
    monkeypatch.setattr(app.hub, "record_type", lambda tid, *a, **k: real("Job" if tid == "Member" else tid, *a, **k))   # another thing by that name
    monkeypatch.setattr(app.hub, "member_kind_types", dict)
    code, _, page = get(app, "una", "/team/bo")
    assert code == 200 and offered(page) == {"disable", "roles", "setup-code", "issue-passphrase"} and "Switched on" in main(page)
    assert 'href="/team/bo"' in main(get(app, "una", "/team")[2])


@pytest.mark.integration   # a browser
@pytest.mark.parametrize("width", [1440, 390])
def test_a_persons_page_and_the_team_do_not_scroll_sideways(hub, width):
    from test_settings_column import OVER, tab
    hub.update_record(M(hub, "rana"), "Member/amara", {"title": "Lead of the front desk and of everything that comes through it",
                                                       "phone": "902 555 0147 extension 1234"})
    pages = ["/records/Member/amara", "/records/Member/rana", "/team"]
    with tab(hub, "/", width) as (run, go):
        assert {p: go(p, OVER) for p in pages} == dict.fromkeys(pages, 0)
