"""Whom a view is for is its limit on who may see it (#682), as any record may have one: what each view's record said of that became one, the same
people open each view as before, and every place that shows, names or lists a view gives the one answer. The yard of tests/test_view_records.py."""
import json
import secrets

import pytest

from conftest import M, TEST_URI, remove_module
from nova import acting, cli, mcp, mcp_setup, view_records
from nova import views as viewmod
from nova.hub import Denied, Hub, Invalid, NotFound
from nova.limits import SEE
from nova.live import live_of
from nova.shipped import NOVA
from nova.store import client_for
from nova.web.server import App
from oldhub import pinned
from test_shipped_records import modules, upgrade, version, write  # noqa: F401 - modules: a fixture
from test_view_records import BOARD, WIDGETS, as_before, folder, get, hub, lists, page, post, reviewed, ship  # noqa: F401 - fixtures
from test_why import text

pytestmark = pytest.mark.usefixtures("at_a_page")   # who sets a limit does it on a page

HANDS = {"id": "for-hands", "title": "For the hands", "roles": ["yard-hand"], "widget": [WIDGETS[1]]}
OWNERS = {"lee", "kai"}   # the Yard leads, who are the policy owners
ALL = {"lee", "kai", "ada", "noa"}


@pytest.fixture
def yard(hub):  # noqa: F811
    """The yard with somebody who is in no group, a view for the hands, and one with links to it."""
    lee = M(hub, "lee")
    hub.add_member(lee, {"id": "noa", "kind": "person", "name": "Noa Kelly", "roles": []})
    hub.save_view(lee, json.dumps(HANDS))
    hub.save_view(lee, json.dumps({"id": "start", "title": "Start here", "widget": [{"kind": "links", "title": "Go to", "links": [
        {"label": "The hands", "href": "/views/for-hands"}, {"label": "The list", "href": "/records/Checklist"}]}]}))
    return hub


def limit(h, vid) -> tuple | None:
    return h._limited_to(h.view_ref(vid))


def says(h, vid) -> dict:
    return h.records.read("View", vid)


def as_it_said(h, vid, *groups) -> None:
    """The view as it was kept before whom it is for was its limit."""
    ref = h.view_ref(vid)
    h.take_limit_off(NOVA, ref, SEE)
    row = h.db.records.get(ref)
    data = {**row["data"], "groups": list(groups)}
    h.db.records.set(ref, {"data": data})
    h.db.record_versions.set(f"{ref}@{row['version']}", {"data": data})
    if h.db.shipped_records.exists({"_id": ref}):
        h.db.shipped_records.update({"_id": ref}, {"$set": {"content.groups": list(groups)}, "$unset": {"limited": ""}})


def opens(h, vid) -> set[str]:
    """Who may open a view, a chat for each person among them."""
    out = set()
    for m in h.members():
        if m["status"] == "active" and h.view_refusal(M(h, m["id"]), h.view(vid)) is None:
            out.add(m["id"])
        if m["kind"] == "person":
            with acting.acting_for(h, M(h, m["id"]), "a-chat") as chat:
                if h.view_refusal(chat, h.view(vid)) is None:
                    out.add(f"{m['id']} by a chat")
    return out


def by_chat_too(*who) -> set[str]:
    return {*who, *(f"{x} by a chat" for x in who)}


def ways(h, who, vid) -> dict[str, bool]:
    """Every way to a view, and whether ``who`` finds it there."""
    me, app, v = M(h, who), App(h, dev=True), h.view(vid)
    ref, found = h.view_ref(vid), lambda path, words: words in page(app, path, who)

    def reads(call) -> bool:
        try:
            return bool(call())
        except (Denied, NotFound):
            return False
    return {"its page": get(app, f"/views/{vid}", who)[0] == 200, "its versions": get(app, f"/define/views/{vid}", who)[0] == 200,
            "its record": reads(lambda: h.read_record(me, ref)), "a file of it": reads(lambda: h.view_file(me, vid)),
            "the sidebar": v in h.views_for(me), "a link to it": found("/views/start", v.title) or found("/views/start", "The hands"),
            "the Views page": found("/define/views", v.title), "a setting": vid in {x.href.rpartition("/")[2] for x in app.settings_held(me, "/define/views")},
            "a search": vid in {r["id"] for r in h.search_records(me, "View", limit=None)}, "a chat's tool": f"view_{mcp.slug(vid)}" in {
                t["name"] for t in mcp.tools(h, "organization", me)},
            "a chat's list of views": vid in {d["id"] for d in mcp_setup._list(h, me, {"kind": "view"})["definitions"]},
            "a chat's reading": reads(lambda: mcp_setup._read(h, me, {"kind": "view", "id": vid})),
            "an editor's list of pages": f"/views/{vid}" in {p["href"] for p in app._dashboard_catalog(me)["pages"]}}


# ------------------------------------------------------------------ what each view said of itself becomes its limit
def test_each_view_is_open_to_the_same_people_as_before(yard, tmp_path):
    as_it_said(yard, "for-hands", "yard-hand")
    as_it_said(yard, "for-leads", "yard-lead")
    views = ("for-hands", "for-leads", BOARD, "start")
    before, texts, held = {v: opens(yard, v) for v in views}, {v: yard.view(v).widgets for v in views}, says(yard, "for-hands")
    assert before == {"for-hands": by_chat_too("ada", *OWNERS), "for-leads": by_chat_too(*OWNERS), BOARD: by_chat_too(*ALL), "start": by_chat_too(*ALL)}
    n = yard.db.record_versions.count({"type": "View"})
    h = Hub(tmp_path / "state")
    assert {v: opens(h, v) for v in views} == before and {v: h.view(v).widgets for v in views} == texts
    assert {v: limit(h, v) for v in views} == {"for-hands": ((), ("yard-hand", "yard-lead")), "for-leads": ((), ("yard-lead",)), BOARD: None, "start": None}
    assert says(h, "for-hands") == {k: v for k, v in held.items() if k != "groups"} and h.db.record_versions.count({"type": "View"}) == n   # no new version
    assert not h.db.records.exists({"type": "View", "data.groups": {"$exists": True}}) and h.verify()["ok"], h.verify()["problems"]
    event, = h.db.events.find({"action": "limit.set", "subject": "View/for-hands", "data.why": "The groups this view was for: Yard hand"})
    assert event["actor"] == "hub"
    n = h.db.events.count({})
    again = Hub(tmp_path / "state")
    assert again.db.events.count({}) == n and again.limit_views() == []


def test_one_answer_that_differs_and_nothing_is_changed(yard, tmp_path, monkeypatch):
    for vid, group in (("for-hands", "yard-hand"), ("for-leads", "yard-lead")):
        as_it_said(yard, vid, group)
    before = {v: opens(yard, v) for v in ("for-hands", "for-leads")}
    with monkeypatch.context() as m:
        m.setattr(Hub, "view_limit", lambda self, groups: {"people": [], "groups": [g for g in groups if g != "yard-lead"] or ["yard-hand"]})   # forgets the leads
        h = Hub(tmp_path / "state")
    assert {v: opens(h, v) for v in before} == before and limit(h, "for-hands") is None and says(h, "for-leads")["groups"] == ["yard-lead"]
    said, = h.db.events.find({"action": h.VIEWS_AS_THEY_WERE})
    assert said["data"]["differs"] == ["ada: for-leads", "kai: for-hands", "kai: for-leads", "lee: for-hands", "lee: for-leads"]
    # they go on by the groups they name, also when somebody changes them
    h.save_view(M(h, "lee"), json.dumps({**{k: v for k, v in HANDS.items() if k != "roles"}, "title": "The hands' own"}))
    assert opens(h, "for-hands") == before["for-hands"] and get(App(h, dev=True), "/views/for-hands", "noa")[0] == 403
    # and one of them that is said to be for others gets its limit there and then
    h.save_view(M(h, "lee"), json.dumps({**json.loads(h.view("for-leads").source), "roles": ["yard-hand"]}))
    assert limit(h, "for-leads") == ((), ("yard-hand", "yard-lead")) and "groups" not in says(h, "for-leads") and opens(h, "for-leads") == before["for-hands"]
    again = Hub(tmp_path / "state")   # and at the next start
    assert limit(again, "for-hands") and opens(again, "for-hands") == before["for-hands"] and again.view("for-hands").title == "The hands' own"


def test_a_policy_owner_by_name_alone_still_opens_it(tmp_path, folder):  # noqa: F811
    said = json.loads((folder / "pack.json").read_text())
    said["access"]["organization"] = {"member_admin": ["yard-lead"]}   # lee and kai are owners by name
    write(folder / "pack.json", said)
    write(folder / "views" / "for-hands.json", HANDS)
    h = Hub(tmp_path / "state", pack=str(folder))
    h.install(str(folder))
    assert limit(h, "for-hands") == (("kai", "lee"), ("yard-hand",)) and {"ada", "kai", "lee"} <= opens(h, "for-hands")
    as_it_said(h, "for-hands", "yard-hand")
    assert h.limit_views() == ["for-hands"] and limit(h, "for-hands") == (("kai", "lee"), ("yard-hand",))


def test_a_view_from_before_views_were_records_gets_its_limit_too(yard, tmp_path):
    as_before(yard)
    assert not yard.db.records.exists({"type": "View"})
    h = Hub(tmp_path / "state")
    assert opens(h, "for-hands") == by_chat_too("ada", *OWNERS) and limit(h, "for-leads") == ((), ("yard-lead",)) and "groups" not in says(h, "for-leads")
    assert h.view("for-leads").title == "For the leads" and h.keep_shipped() == {"made": [], "updated": [], "aside": [], "waiting": []}


def test_an_export_whose_views_say_it_themselves_is_loaded_with_their_limits(yard, tmp_path, monkeypatch):
    for vid, group in (("for-hands", "yard-hand"), ("for-leads", "yard-lead")):
        as_it_said(yard, vid, group)
    before = {v: opens(yard, v) for v in ("for-hands", "for-leads", BOARD)}
    monkeypatch.delenv("NOVA_ANCHORS", raising=False)
    cli.main(["--state", str(tmp_path / "state"), "seed", "save", str(tmp_path / "seed")])
    other = f"nova_test_seed_{secrets.token_hex(4)}"
    try:
        cli.main(["--state", str(tmp_path / "two"), "seed", "load", str(tmp_path / "seed"), "--database", other, *pinned(tmp_path / "seed")])
        monkeypatch.setenv("NOVA_DATABASE_NAME", other)
        two = Hub(tmp_path / "two")
        assert two.db.name == other and {v: opens(two, v) for v in before} == before and two.verify()["ok"], two.verify()["problems"]
        assert limit(two, "for-hands") == ((), ("yard-hand", "yard-lead")) and "groups" not in says(two, "for-hands")
    finally:
        client_for(TEST_URI).drop_database(other)


def test_one_that_is_deleted_comes_back_with_its_limit(yard):
    as_it_said(yard, "for-hands", "yard-hand")
    lee = M(yard, "lee")
    yard.delete_record(lee, "View/for-hands", "not now")
    assert yard.limit_views() == ["for-hands"] and yard.view_id_out_of_sight(M(yard, "noa"), "for-hands")
    assert get(App(yard, dev=True), "/define/views/for-hands", "noa")[0] == 404 and get(App(yard, dev=True), "/define/views/for-hands", "lee")[0] == 200
    yard.restore_record(lee, "View/for-hands")
    assert opens(yard, "for-hands") == by_chat_too("ada", *OWNERS)


def test_one_that_is_being_revised_for_other_groups_waits_until_it_is_in_force(yard):
    lee, kai = M(yard, "lee"), M(yard, "kai")
    as_it_said(yard, "for-hands", "yard-hand")
    reviewed(yard, lee, kai)
    for to in ("released", "draft"):
        yard.move_record(lee, "View/for-hands", to, comment="For the leads alone")
    row = yard.db.records.get("View/for-hands")   # its draft, as the Nova before left it
    yard.db.records.set("View/for-hands", {"data": {**row["data"], "groups": ["yard-lead"]}})
    assert yard.view("for-hands").roles == ["yard-hand"] and yard.limit_views() == [] and limit(yard, "for-hands") is None
    assert opens(yard, "for-hands") == by_chat_too("ada", *OWNERS)
    yard.move_record(kai, "View/for-hands", "released")
    assert opens(yard, "for-hands") == by_chat_too(*OWNERS)   # what it says now, by itself
    assert yard.limit_views() == ["for-hands"] and opens(yard, "for-hands") == by_chat_too(*OWNERS)


def test_one_that_is_with_somebody_its_groups_leave_out_goes_to_who_may_open_it(yard):
    as_it_said(yard, "for-hands", "yard-hand")
    yard.db.records.set("View/for-hands", {"assignee": "noa"})
    before = opens(yard, "for-hands")
    assert "noa" not in before and yard.limit_views() == ["for-hands"] and opens(yard, "for-hands") == before
    assert yard.db.records.get("View/for-hands")["assignee"] in OWNERS and yard.verify()["ok"], yard.verify()["problems"]


def test_one_that_is_signed_as_it_stands_keeps_its_signature_and_its_groups_until_its_next_version(yard):
    lee, before = M(yard, "lee"), by_chat_too("ada", *OWNERS)
    as_it_said(yard, "for-hands", "yard-hand")
    yard.sign_record(lee, "View/for-hands", "I checked this")
    assert yard.limit_views() == [] and [s["current"] for s in yard.signatures(lee, "View/for-hands")] == [True] and opens(yard, "for-hands") == before
    yard.save_view(lee, json.dumps({**{k: v for k, v in HANDS.items() if k != "roles"}, "title": "Another name"}))
    assert opens(yard, "for-hands") == before
    assert yard.limit_views() == ["for-hands"] and "groups" not in says(yard, "for-hands") and opens(yard, "for-hands") == before
    # one that was limited before it is signed is signed without a word of it
    yard.sign_record(lee, "View/for-hands", "I checked this")
    yard.set_limit(lee, "View/for-hands", SEE, groups=["yard-lead"])
    assert [s["current"] for s in yard.signatures(lee, "View/for-hands")] == [True, False]


# ------------------------------------------------------------------ one answer
def test_every_place_gives_the_same_answer(yard):
    for who, may in (("ada", True), ("lee", True), ("noa", False)):
        got = ways(yard, who, "for-hands")
        assert got == dict.fromkeys(got, may), who
    app = App(yard, dev=True)
    assert "For your groups" in get(app, "/views/start", "ada")[1] and "For your groups" not in get(app, "/views/start", "noa")[1]
    # and whoever is put on it or taken off it, in the same moment
    lee = M(yard, "lee")
    yard.set_limit(lee, "View/for-hands", SEE, people=["noa"], groups=["yard-lead"])
    assert opens(yard, "for-hands") == by_chat_too("noa", *OWNERS) and not any(ways(yard, "ada", "for-hands").values())
    yard.lift_limit(lee, "View/for-hands", SEE)
    assert opens(yard, "for-hands") == by_chat_too(*ALL) and all(ways(yard, "noa", "for-hands").values())


def test_a_view_as_a_tab_goes_by_it_too(yard):
    lee = M(yard, "lee")
    yard.save_view(lee, json.dumps({"id": "its-links", "title": "About this one", "of": "Checklist", "roles": ["yard-hand"], "widget": [
        {"kind": "links", "title": "Go to", "links": [{"label": "All", "href": "/records/Checklist"}]}]}))
    tabs = lambda who: {v.id for v in yard.record_views(M(yard, who), "Checklist")}   # noqa: E731
    assert "its-links" in tabs("ada") & tabs("lee") and "its-links" not in tabs("noa")
    yard.lift_limit(lee, "View/its-links", SEE)
    assert "its-links" in tabs("noa")


def test_a_group_that_is_gone_lets_nobody_in(yard):
    rows = yard.authz.read(obj="group:yard-hand", relation="member")
    yard.authz.delete(rows)
    assert opens(yard, "for-hands") == by_chat_too(*OWNERS) and limit(yard, "for-hands") == ((), ("yard-hand", "yard-lead"))


def test_a_nova_from_before_limits_shows_it_to_nobody(yard):
    """That one looks for the organization's views by the column they had then."""
    there = lambda: {r["_id"].partition("/")[2] for r in yard.db.records.find({"view_in": view_records.EVERYONE})}   # noqa: E731
    lee = M(yard, "lee")
    assert there() == {BOARD, "start"}
    yard.save_view(lee, json.dumps({**HANDS, "title": "Another name"}))
    assert there() == {BOARD, "start"}   # also once it is changed
    yard.lift_limit(lee, "View/for-hands", SEE)
    assert "for-hands" in there()
    yard.set_limit(lee, "View/for-hands", SEE, groups=["yard-lead"])
    assert there() == {BOARD, "start"} and yard.verify()["ok"], yard.verify()["problems"]


# ------------------------------------------------------------------ who may say it, and where
def test_a_text_that_names_groups_sets_the_limit_and_one_that_names_none_leaves_it(yard):
    lee, text = M(yard, "lee"), lambda **more: json.dumps({**{k: v for k, v in HANDS.items() if k != "roles"}, **more})
    yard.save_view(lee, text(title="No word of it"))
    assert limit(yard, "for-hands") == ((), ("yard-hand", "yard-lead")) and yard.view("for-hands").title == "No word of it"
    yard.save_view(lee, text(roles=["yard-lead"]))
    assert limit(yard, "for-hands") == ((), ("yard-lead",)) and "groups" not in says(yard, "for-hands")
    n = yard.db.events.count({"action": "limit.changed"})
    yard.save_view(lee, text(roles=["yard-lead"], title="The same groups"))
    assert yard.db.events.count({"action": "limit.changed"}) == n
    with pytest.raises(Invalid) as no:
        yard.save_view(lee, text(roles=["no-such"], title="Lost"))
    assert "there is no group 'no-such'" in " ".join(no.value.problems) and yard.view("for-hands").title == "The same groups"


def test_the_record_itself_says_nothing_of_it(yard):
    lee = M(yard, "lee")
    for call in (lambda: yard.update_record(lee, "View/start", {"groups": ["yard-lead"]}),
                 lambda: yard.create_record(lee, "View", {"name": "Mine", "groups": ["yard-lead"], "widgets": [WIDGETS[1]]})):
        with pytest.raises(Invalid) as no:
            call()
        assert no.value.problems == ["View: groups is not a field of this record type"]
    assert limit(yard, "start") is None and "groups" not in {f["name"] for f in yard.record_type("View").fields}


def test_whoever_may_change_a_view_may_limit_it_and_only_a_person(yard):
    may = lambda who, ref="View/start": bool(yard.may(M(yard, who), "limit", ref))   # noqa: E731
    assert may("lee") and not may("ada") and not may("noa")
    lee = M(yard, "lee")
    with acting.acting_for(yard, lee, "a-chat") as chat:
        with pytest.raises(Denied, match="only a person says who may see a view"):
            yard.save_view(chat, json.dumps({**HANDS, "roles": ["yard-lead"]}))
        with pytest.raises(Denied, match="only a person says who may see a view"):
            yard.save_view(chat, json.dumps({**HANDS, "id": "new-one"}))
        assert any("only a person" in p for p in mcp_setup._prepare(yard, chat, {"kind": "view", "id": "new-two", "text": json.dumps({**HANDS, "id": "new-two"})})["problems"])
        for doc in (HANDS, {k: v for k, v in HANDS.items() if k != "roles"}):   # the groups it is for already, or no word of them
            got = mcp_setup._prepare(yard, chat, {"kind": "view", "id": "for-hands", "text": json.dumps({**doc, "title": "By a chat"})})
            assert not got["problems"] and not any("It is for" in x for x in got["impact"]), got["impact"]
        yard.save_view(chat, json.dumps({**HANDS, "title": "By a chat"}))
        yard.save_view(chat, json.dumps({k: v for k, v in HANDS.items() if k != "roles"}))
    assert limit(yard, "for-hands") == ((), ("yard-hand", "yard-lead")) and yard.view("new-one") is None and yard.view("new-two") is None
    with pytest.raises(Denied):
        yard.set_limit(M(yard, "ada"), "View/start", SEE, people=["ada"])


def test_whoever_says_whom_a_view_is_for_stays_on_it_themselves(yard):
    """The one rule of every limit. A policy owner always is: the limit made of ``roles`` has them on it."""
    hub, app = yard, App(yard, dev=True)
    lists(hub, create=["yard-hand"], edit=["yard-hand"])
    ada, text = M(hub, "ada"), json.dumps({**HANDS, "id": "for-others", "roles": ["yard-lead"]})
    with pytest.raises(Invalid) as no:
        hub.save_view(ada, text)
    assert no.value.problems == ["roles: you are not on it yourself, and would no longer open the view: add yourself, or a group you are in"]
    assert hub.view("for-others") is None and not hub.db.records.exists({"_id": "View/for-others"})
    for path in ("/define/views/design", "/define/views/propose"):   # the canvas and the text: the page comes back, with the one press
        code, said = post(app, path, "ada", source=text)
        assert code == 422 and '<button class="secondary" name="and_me" value="1">Save it for them and me</button>' in said and hub.view("for-others") is None
    assert "and_me" not in get(app, "/define/views/new", "ada")[1]
    assert post(app, "/define/views/design", "ada", source=text, and_me="1")[0] == 303
    assert limit(hub, "for-others") == (("ada",), ("yard-lead",)) and opens(hub, "for-others") == by_chat_too("ada", *OWNERS)


def test_whoever_is_not_on_it_learns_nothing_by_its_id(yard):
    yard.set_limit(M(yard, "lee"), "View/for-hands", SEE, people=["lee"])
    kai, app = M(yard, "kai"), App(yard, dev=True)   # who changes views, and isn't on this one
    with pytest.raises(Invalid, match="the id for-hands is taken: give the view another one"):
        yard.save_view(kai, json.dumps(HANDS))
    with pytest.raises(NotFound):
        yard.copy_view(kai, "for-hands", "Space/none")
    assert get(app, "/define/views/for-hands/edit", "kai")[0] == 404 and post(app, "/define/views/for-hands/1/back", "kai")[0] == 404
    assert yard.view("for-hands").title == "For the hands"


def test_an_older_version_that_is_put_back_changes_nothing_of_who_sees_it(yard):
    lee = M(yard, "lee")
    as_it_said(yard, "for-hands", "yard-hand")
    yard.save_view(lee, json.dumps({**HANDS, "title": "Second"}))   # its first version says the groups still
    assert yard.limit_views() == ["for-hands"]
    yard.set_limit(lee, "View/for-hands", SEE, groups=["yard-lead"])
    assert post(App(yard, dev=True), "/define/views/for-hands/1/back", "lee")[0] == 303
    assert yard.view("for-hands").title == "For the hands" and limit(yard, "for-hands") == ((), ("yard-lead",))
    history = page(App(yard, dev=True), "/records/View/for-hands?tab=history", "lee")
    assert "Second" in history and yard.verify()["ok"], yard.verify()["problems"]
    live_of(yard).restore(lee, "View/for-hands", 1)
    assert "groups" not in says(yard, "for-hands") and limit(yard, "for-hands") == ((), ("yard-lead",))


def test_a_file_of_it_says_the_groups_and_read_in_it_is_limited_again(yard):
    lee = M(yard, "lee")
    doc = json.loads(yard.view_file(lee, "for-hands"))
    assert doc["roles"] == ["yard-hand"] and "roles" not in json.loads(yard.view_file(lee, "start"))
    made = yard.read_view(lee, json.dumps(doc))
    assert limit(yard, made["view_id"]) == ((), ("yard-hand", "yard-lead"))
    yard.set_limit(lee, "View/for-hands", SEE, people=["noa", "lee"])
    with pytest.raises(Invalid, match="a file names groups only"):
        yard.view_file(lee, "for-hands")


# ------------------------------------------------------------------ what a module and an overlay ship
def test_the_limit_of_a_shipped_view_follows_its_file_until_somebody_here_says_otherwise(yard, modules):  # noqa: F811
    lee, n = M(yard, "lee"), iter(range(2, 9))

    def shipped(**doc):
        ship(modules, **doc)
        version(modules, "yard", str(next(n)))
        plan = yard.module_plan("yard")["records"]
        upgrade(yard)
        return plan
    assert limit(yard, "for-leads") == ((), ("yard-lead",)) and limit(yard, BOARD) is None
    plan = shipped(roles=["yard-hand"])
    assert plan == [f"View/{BOARD}: takes the new text. It is for Yard hand instead of everyone"] and limit(yard, BOARD) == ((), ("yard-hand", "yard-lead"))
    assert yard.keep_shipped() == {"made": [], "updated": [], "aside": [], "waiting": []}
    shipped()   # for everyone again
    assert limit(yard, BOARD) is None
    # changed here: its text waits to be taken, and whom it is for goes on following the file
    yard.save_view(lee, json.dumps({**json.loads(yard.view(BOARD).source), "title": "Ours"}))
    plan = shipped(title="Theirs", roles=["yard-lead"])
    assert plan == [f"View/{BOARD}: changed here: it stays, and is offered the new text. It is for Yard lead instead of everyone"]
    assert limit(yard, BOARD) == ((), ("yard-lead",)) and yard.view(BOARD).title == "Ours"
    # limited here: that stays, and the text goes on following
    yard.take_shipped(lee, f"View/{BOARD}")
    yard.set_limit(lee, f"View/{BOARD}", SEE, people=["noa", "lee"])
    plan = shipped(title="Theirs again", roles=["yard-hand"])
    assert plan == [f"View/{BOARD}: takes the new text"] and limit(yard, BOARD) == (("lee", "noa"), ()) and yard.view(BOARD).title == "Theirs again"


def test_a_shipped_view_that_said_its_groups_itself_goes_on_following_its_file(yard, modules):  # noqa: F811
    ship(modules, roles=["yard-hand"])
    version(modules, "yard", "2")
    upgrade(yard)
    as_it_said(yard, BOARD, "yard-hand")
    assert yard.limit_views() == [BOARD]
    ship(modules, roles=["yard-lead"], title="Second")
    version(modules, "yard", "3")
    upgrade(yard)
    assert limit(yard, BOARD) == ((), ("yard-lead",)) and yard.view(BOARD).title == "Second"
    # and one whose groups were changed here does not
    as_it_said(yard, BOARD, "yard-lead")
    yard.db.shipped_records.update({"_id": f"View/{BOARD}"}, {"$set": {"content.groups": ["yard-hand"]}})
    assert yard.limit_views() == [BOARD]
    ship(modules, title="Third")
    version(modules, "yard", "4")
    upgrade(yard)
    assert limit(yard, BOARD) == ((), ("yard-lead",)) and yard.view(BOARD).title == "Third"


def test_going_back_an_upgrade_puts_back_whom_a_view_was_for(yard, modules):  # noqa: F811
    lee = M(yard, "lee")
    ship(modules, roles=["yard-hand"])   # the groups alone: its text is the same
    version(modules, "yard", "2")
    upgrade(yard)
    n = yard.db.record_versions.count({"type": "View", "id": BOARD})
    assert limit(yard, BOARD) == ((), ("yard-hand", "yard-lead")) and n == 1
    yard.roll_back_module(lee, "yard", "Not for them alone")
    assert limit(yard, BOARD) is None and yard.db.record_versions.count({"type": "View", "id": BOARD}) == n
    assert yard.keep_shipped()["updated"] == [] and limit(yard, BOARD) is None   # it is not made again at the next start
    # one that somebody here limited since stays as they said
    ship(modules, title="Second", roles=["yard-hand"])
    version(modules, "yard", "3")
    upgrade(yard)
    yard.set_limit(lee, f"View/{BOARD}", SEE, groups=["yard-lead"])
    yard.roll_back_module(lee, "yard", "Not for them alone")
    assert limit(yard, BOARD) == ((), ("yard-lead",))


def test_a_view_of_a_module_that_leaves_and_comes_back_is_limited_as_its_file_says_then(yard, modules):  # noqa: F811
    lee, coats = M(yard, "lee"), {"id": "paint-coats", "title": "Coats", "widget": [WIDGETS[1]]}
    write(modules / "paint" / "views" / "paint-coats.json", {**coats, "roles": ["yard-hand"]})
    upgrade(yard, "paint")
    assert opens(yard, "paint-coats") == by_chat_too("ada", *OWNERS)
    remove_module(yard, lee, "paint")
    assert yard.view("paint-coats") is None and yard.view_id_out_of_sight(M(yard, "noa"), "paint-coats")
    write(modules / "paint" / "views" / "paint-coats.json", {**coats, "roles": ["yard-lead"]})
    upgrade(yard, "paint")
    assert limit(yard, "paint-coats") == ((), ("yard-lead",)) and opens(yard, "paint-coats") == by_chat_too(*OWNERS)
    assert yard.verify()["ok"], yard.verify()["problems"]


def test_one_that_is_no_longer_used_here_is_named_to_nobody_who_was_not_on_its_limit(yard):
    lee, kai = M(yard, "lee"), M(yard, "kai")
    yard.set_limit(lee, f"View/{BOARD}", SEE, groups=["yard-lead"])
    yard.propose_leave_out(lee, "view", BOARD, "Nobody looks at it")
    yard.approve_leave_out(kai, "view", BOARD)
    assert yard.view(BOARD) is None and [x["id"] for x in yard.left_out_entries("view")] == [BOARD]
    app = App(yard, dev=True)
    assert BOARD in page(app, "/define/views", "kai") and BOARD not in page(app, "/define/views", "noa")


def test_a_file_with_a_group_that_is_not_here_waits(yard, modules):  # noqa: F811
    write(modules / "yard" / "views" / "yard-other.json", {"id": "yard-other", "title": "Other", "roles": ["no-such"], "widget": [WIDGETS[1]]})
    version(modules, "yard", "2")
    yard.approve_module_code(M(yard, "lee"), "yard")
    try:
        yard.upgrade_module(M(yard, "kai"), "yard")
    except Invalid as exc:
        assert "there is no group 'no-such'" in str(exc) + " ".join(exc.problems)
    assert yard.view("yard-other") is None and says(yard, "yard-other") is None


def test_the_text_a_module_offers_brings_whom_it_is_for(yard, modules):  # noqa: F811
    """A view made here under the id a module ships one: the module's is offered, and nothing of it holds before somebody takes it."""
    lee = M(yard, "lee")
    yard.save_view(lee, json.dumps({"id": "yard-other", "title": "Ours", "widget": [WIDGETS[1]]}))
    write(modules / "yard" / "views" / "yard-other.json", {"id": "yard-other", "title": "Theirs", "roles": ["yard-hand"], "widget": [WIDGETS[1]]})
    version(modules, "yard", "2")
    upgrade(yard)
    assert limit(yard, "yard-other") is None and yard.shipped_offer("View/yard-other")["data"]["name"] == "Theirs"
    assert "It is for Yard hand: with the text, that and the policy owners become who may see it." in page(App(yard, dev=True), "/records/View/yard-other/offered", "lee")
    yard.take_shipped(lee, "View/yard-other")
    assert limit(yard, "yard-other") == ((), ("yard-hand", "yard-lead")) and yard.view("yard-other").title == "Theirs"


# ------------------------------------------------------------------ the pages
def test_its_page_and_its_editor_say_who_may_see_it_and_lead_to_the_panel(yard):
    app = App(yard, dev=True)
    said = page(app, "/views/for-hands", "lee")
    assert "Limited to 3 people" in said and "/records/View/for-hands/limits" in said and "Who may see this…" in said
    assert "Limited to" not in page(app, "/views/start", "lee") and "Who may see this…" not in page(app, "/views/for-hands", "ada")
    boot = lambda path: json.loads(get(app, path, "lee")[1].split('id="dz-boot">', 1)[1].split("</script>", 1)[0])   # noqa: E731
    there, new = boot("/define/views/for-hands/edit"), boot("/define/views/new")
    assert not there["asks_groups"] and "roles" not in there["doc"] and new["asks_groups"]
    for how in ("", "?as=json"):
        assert "Who may see it: Yard hand and Yard lead." in page(app, f"/define/views/for-hands/edit{how}", "lee")
        assert "Who may see it: everyone." in page(app, f"/define/views/start/edit{how}", "lee")
    # the panel itself, from a view's page and back to it
    panel = page(app, "/records/View/for-hands/limits?_back=/views/for-hands", "lee")
    assert 'name="_back" value="/views/for-hands"' in panel and "Yard hand" in panel
    code, _ = post(app, "/define/views/design", "lee", source=json.dumps({**HANDS, "id": "made-here"}))
    assert code == 303 and limit(yard, "made-here") == ((), ("yard-hand", "yard-lead"))


def test_why_somebody_can_t_open_a_view_is_its_limit_and_whoever_may_edit_it_may_limit_it(yard):
    asked = lambda who: text(page(App(yard, dev=True), f"/records/View/for-hands/why?person={who}", "lee"))   # noqa: E731
    said = asked("noa")
    assert "Noa Kelly can’t open this view" in said and "This view is limited to Yard hand and Yard lead, and Noa Kelly is not one of them." in said
    said = asked("kai")
    assert "Kai Murray may open this view" in said and "Limit: yes" in said and "which may limit" in said


def test_a_link_to_a_view_among_others_is_left_out_and_the_rest_stay(yard):
    links = lambda who: [ln["label"] for w in viewmod.compute(yard, M(yard, who), yard.view("start")) for ln in w["links"]]   # noqa: E731
    assert links("ada") == ["The hands", "The list"] and links("noa") == ["The list"]
