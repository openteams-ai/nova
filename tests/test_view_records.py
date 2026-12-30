"""The organization's views are records (``nova/view_records.py``, #554): those there were are carried over once, one a module ships is a
record it ships, saving one puts it in force without an approval, and who sees and who changes one is said in one place. The yard of
tests/test_shipped_records.py, with a view its module ships and one its overlay does; spaces are document control's."""

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from conftest import M, dms_org, make_doc, private, remove_module
from nova import cli, defaults, mcp, query, remarks, view_records
from nova import views as viewmod
from nova.db import utcnow
from nova.hub import Conflict, Denied, Hub, Invalid, NotFound
from nova.shipped import NOVA
from nova.web.server import App
from test_shipped_records import modules, the_yard, upgrade, version, write  # noqa: F401 - modules: a fixture

pytestmark = pytest.mark.usefixtures("at_a_page")   # who sets a limit does it on a page

ROOT = Path(__file__).resolve().parent.parent
BOARD = "yard-checklists"
WIDGETS = [{"kind": "count", "title": "How many", "type": "Checklist"},
           {"kind": "table", "title": "All of them", "type": "Checklist", "columns": ["name", "note"], "sort": "name"}]
LEADS = {"id": "for-leads", "title": "For the leads", "roles": ["yard-lead"], "widget": [WIDGETS[1]]}


def ship(modules, **doc) -> None:  # noqa: F811
    write(modules / "yard" / "views" / f"{BOARD}.json", {"id": BOARD, "title": "Checklists", "nav": True, "widget": WIDGETS, **doc})


@pytest.fixture
def folder(tmp_path, modules):  # noqa: F811
    ship(modules)
    write(modules / "paint" / "extends" / "views" / f"{BOARD}.json", {"widget": [
        {"kind": "count", "title": "Coats", "type": "Checklist", "where": "record.name == 'Before a coat'"}]})
    d = the_yard(tmp_path)
    write(d / "views" / "for-leads.json", LEADS)
    return d


@pytest.fixture
def hub(tmp_path, folder):
    h = Hub(tmp_path / "state", pack=str(folder))
    h.install(str(folder))
    return h


def the(hub, vid=BOARD) -> dict | None:
    return hub.records.read("View", vid)


def titles(hub, vid=BOARD) -> list[str]:
    return [w["title"] for w in hub.view(vid).widgets]


def shown(hub, who, vid=BOARD) -> list:
    """The widgets of a view as ``who`` sees them: their kinds, titles, totals and rows."""
    return [(w["kind"], w["title"], w["total"], [r["id"] for r in w.get("rows") or []]) for w in viewmod.compute(hub, M(hub, who), hub.view(vid))]


def as_before(hub, *waiting: dict) -> None:
    """The organization as it was before views were records: each view a version put in force on the track, with no record, no type for
    them and no note of having carried them over. ``waiting``: changes proposed and not approved."""
    db, tid = hub.db, hub.view_type()
    for vid, row in sorted(hub._own_view_rows().items()):
        text = row["source"]
        if on := hub._limited_to(hub.view_ref(vid)):   # its text said whom it is for; the policy owners opened it anyway
            text = remarks.dumps({**json.loads(text), "roles": sorted({*on[1]} - {"yard-lead"}) or [*on[1]]})
            hub.take_limit_off(NOVA, hub.view_ref(vid), "see")
        put_old(hub, vid, text, module=hub._owner_of("view", vid) or "")
    for doc in waiting:
        put_old(hub, doc["id"], remarks.dumps(doc), status="proposed", author="kai")
    for coll in ("records", "record_versions", "titles"):
        db[coll].delete({"type": tid})
    db.shipped_records.delete({"_id": {"$regex": f"^{tid}/"}})
    db.type_versions.delete({"type_id": tid})
    db.data_classes.delete({"_id": "views"})
    hub.authz.delete([t for t in hub.authz.read() if t[0] == "scheme:views"])
    for k in (hub.VIEWS_CARRIED, hub.SHIPPED_SEEN):
        db.del_setting(k)
    hub._defs_reset()


def put_old(hub, vid, source, *, status="active", module="", author="hub") -> None:
    n = (hub.db.view_versions.max("version", {"view_id": vid}) or 0) + 1
    if status == "active":
        hub.db.view_versions.update({"view_id": vid, "status": "active"}, {"$set": {"status": "retired"}}, many=True)
    hub.db.view_versions.insert({"_id": f"{vid}@{n}", "view_id": vid, "version": n, "status": status, "source": source, "author": author,
                                 "note": f"Version {n}", "created_at": utcnow(), "module": module,
                                 **({"approved_by": "hub", "approved_at": utcnow()} if status == "active" else {})})
    hub.track.append(NOVA if status == "active" else M(hub, author), "view.installed" if status == "active" else "view.proposed", f"view:{vid}", data={
        "version": n, "module": module, "note": "", "source_sha256": hashlib.sha256(source.encode()).hexdigest()})


# ------------------------------------------------------------------ the text and the record say the same
def test_every_view_nova_ships_says_the_same_as_a_record_and_back():
    files = [*ROOT.glob("modules/*/views/*.json"), *ROOT.glob("tests/packs/**/views/*.json")]
    assert len(files) >= 8
    for f in (f for f in files if "extends" not in f.parts):
        text = f.read_text()
        again = view_records.text_of(f.stem, view_records.data_of(text))
        was, now = viewmod.parse(text), viewmod.parse(again)
        assert {**vars(was), "source": ""} == {**vars(now), "source": ""}, f
        assert view_records.data_of(again) == view_records.data_of(text), f


# ------------------------------------------------------------------ carried over, once
def test_the_views_there_were_become_records_that_show_the_same(tmp_path, hub):
    hub.create_record(M(hub, "lee"), "Checklist", {"name": "Before a storm"})
    before = {vid: shown(hub, "lee", vid) for vid in (BOARD, "for-leads")}
    text = hub.view(BOARD).source
    as_before(hub)
    put_old(hub, BOARD, text, module="yard")   # its second version
    hub = Hub(tmp_path / "state")
    assert {vid: shown(hub, "lee", vid) for vid in before} == before and before[BOARD][0][2] == 3
    assert the(hub)["meta"]["versionId"] == "2" and hub.view(BOARD).widgets == viewmod.parse(text).widgets
    assert {r["_id"]: r["status"] for r in hub.db.view_versions.find({"view_id": BOARD})} == {f"{BOARD}@1": "retired", f"{BOARD}@2": "active"}
    [event] = hub.db.events.find({"action": "view.carried_over", "subject": f"View/{BOARD}"})
    assert event["actor"] == "hub" and event["data"]["source_sha256"] == hashlib.sha256(text.encode()).hexdigest()
    assert hub.verify()["ok"], hub.verify()["problems"]
    # nothing more the next time
    n = hub.db.events.count({})
    again = Hub(tmp_path / "state")
    assert again.db.events.count({}) == n and again.carry_views() == [] and again.db.record_versions.count({"type": "View"}) == 2


def test_a_failure_half_way_carries_none_over_and_they_are_read_as_they_were(tmp_path, hub, monkeypatch):
    as_before(hub)
    real = Hub._write_version

    def fails(self, rt, rec, *a, **k):
        if rec["id"] == BOARD:   # (the second, by name)
            raise RuntimeError("no room left")
        return real(self, rt, rec, *a, **k)
    with monkeypatch.context() as m:
        m.setattr(Hub, "_write_version", fails)
        half = Hub(tmp_path / "state")
        assert not half.db.records.count({"type": "View"}) and half.db.get_setting(half.VIEWS_CARRIED) is None
        assert half.view(BOARD).title == "Checklists" and {v.id for v in half.views_for(M(half, "lee")) if not v.generated} == {BOARD, "for-leads"}
    again = Hub(tmp_path / "state")
    assert again.db.records.count({"type": "View"}) == 2 and again.view(BOARD).title == "Checklists"


def test_a_change_that_waited_is_not_applied_and_someone_may_take_it_or_drop_it(tmp_path, hub):
    doc = json.loads(hub.view(BOARD).source)
    as_before(hub, {**doc, "title": "Our checklists"}, {**LEADS, "id": "brand-new", "title": "New one"})
    hub = Hub(tmp_path / "state")
    assert hub.view(BOARD).title == "Checklists" and hub.view("brand-new") is None
    assert [w["_id"] for w in hub.waiting_view_changes()] == ["brand-new@1", f"{BOARD}@2"]
    app = App(hub, dev=True)
    said = page(app, f"/define/views/{BOARD}", "lee")
    assert "A change that waited for approval" in said and "+  &quot;title&quot;: &quot;Our checklists&quot;" in said and "Take this change" in said
    assert "Take this change" not in page(app, f"/define/views/{BOARD}", "ada") and post(app, f"/define/views/{BOARD}/2/take", "ada")[0] == 403
    assert "brand-new" in page(app, "/records/View", "lee")
    assert post(app, f"/define/views/{BOARD}/2/take", "lee")[0] == 303
    assert hub.view(BOARD).title == "Our checklists" and hub.db.view_versions.get(f"{BOARD}@2")["status"] == "proposed"
    assert post(app, "/define/views/brand-new/1/drop", "lee")[0] == 303 and hub.view("brand-new") is None
    assert hub.waiting_view_changes() == [] and "waited for approval" not in page(app, f"/define/views/{BOARD}", "lee")
    assert post(app, f"/define/views/{BOARD}/2/take", "lee")[0] == 404   # once


def test_a_view_whose_old_text_was_tampered_with_is_not_carried_over(tmp_path, hub):
    hub.save_view(M(hub, "lee"), json.dumps({**LEADS, "id": "ours"}))
    as_before(hub)
    for vid in (BOARD, "ours"):
        hub.db.view_versions.set(f"{vid}@1", {"source": hub.db.view_versions.get(f"{vid}@1")["source"].replace('"title": "', '"title": "Not ', 1)})
    hub = Hub(tmp_path / "state")
    assert hub.view("ours") is None and hub.view(BOARD).title == "Checklists"   # one a module ships is made as its file says
    said = {e["subject"]: e["data"]["why"] for e in hub.db.events.find({"action": "view.not_carried_over"})}
    assert set(said) == {f"View/{BOARD}", "View/ours"} and all("not as it was approved" in why for why in said.values())


def test_an_export_from_before_is_carried_over_when_it_is_loaded(tmp_path, hub, monkeypatch):
    import secrets

    from nova import cli
    from nova.store import client_for
    from conftest import TEST_URI
    from oldhub import pinned
    as_before(hub)
    monkeypatch.delenv("NOVA_ANCHORS", raising=False)
    cli.main(["--state", str(tmp_path / "state"), "seed", "save", str(tmp_path / "seed")])
    other = f"nova_test_seed_{secrets.token_hex(4)}"
    try:
        cli.main(["--state", str(tmp_path / "two"), "seed", "load", str(tmp_path / "seed"), "--database", other, *pinned(tmp_path / "seed")])
        monkeypatch.setenv("NOVA_DATABASE_NAME", other)
        two = Hub(tmp_path / "two")
        assert two.db.name == other and the(two)["name"] == "Checklists" and two._limited_to("View/for-leads") == ((), ("yard-lead",))
        assert two.verify()["ok"], two.verify()["problems"]
    finally:
        client_for(TEST_URI).drop_database(other)


# ------------------------------------------------------------------ what a module ships
def test_a_modules_view_is_a_record_it_ships(hub, modules):  # noqa: F811
    assert hub.shipped_from(f"View/{BOARD}") == {"module": "yard", "version": "1"} and hub.module_of("view", BOARD) == "yard"
    assert the(hub)["sidebar"] is True and not hub.db.view_versions.count({})
    # one nobody changed takes the module's next text, and what another module adds is taken out with it
    version(modules, "yard", "2")
    ship(modules, title="Checklists of the yard")
    upgrade(hub)
    upgrade(hub, "paint")
    assert hub.view(BOARD).title == "Checklists of the yard" and titles(hub) == ["How many", "All of them", "Coats"]
    assert [w.get(remarks.ADDED_BY) for w in the(hub)["widgets"]] == [None, None, "paint"]   # the editor says whose it is
    # changed here: it stays, its page offers the newer text, and paint's widget still leaves with paint
    doc = json.loads(view_records.text_of(BOARD, {k: v for k, v in the(hub).items() if k not in ("id", "meta", "resourceType")}))
    hub.save_view(M(hub, "lee"), json.dumps({**doc, "title": "Ours"}))
    version(modules, "yard", "3")
    ship(modules, title="Another name")
    upgrade(hub)
    assert hub.view(BOARD).title == "Ours" and hub.shipped_offer(f"View/{BOARD}")["data"]["name"] == "Another name"
    remove_module(hub, M(hub, "lee"), "paint")
    assert titles(hub) == ["How many", "All of them"] and hub.view(BOARD).title == "Ours"
    hub.take_shipped(M(hub, "lee"), f"View/{BOARD}")
    assert hub.view(BOARD).title == "Another name"


def test_a_view_carried_over_goes_on_taking_what_its_module_ships(tmp_path, hub, modules):  # noqa: F811
    as_before(hub)
    put_old(hub, "for-leads", remarks.dumps({**LEADS, "title": "Changed here"}))
    hub = Hub(tmp_path / "state")
    version(modules, "yard", "2")
    ship(modules, title="Checklists of the yard")
    upgrade(hub)
    assert hub.view(BOARD).title == "Checklists of the yard" and hub.view("for-leads").title == "Changed here"


# ------------------------------------------------------------------ saving, and who may
def test_a_view_is_in_force_as_soon_as_it_is_saved(hub):
    lee = M(hub, "lee")
    made = hub.save_view(lee, json.dumps({**LEADS, "id": "ours", "roles": []}))
    assert made == {"view_id": "ours", "version": 1, "ref": "View/ours", "made": True}
    assert "ours" in {v.id for v in hub.views_for(M(hub, "kai"))} and hub.waiting_approvals(M(hub, "kai")) == []
    hub.save_view(lee, json.dumps({**LEADS, "id": "ours", "roles": [], "title": "Second"}), "a better name", expected_version=1)
    with pytest.raises(Conflict):
        hub.save_view(lee, json.dumps({**LEADS, "id": "ours", "roles": [], "title": "Third"}), expected_version=1)
    assert hub.view("ours").title == "Second" and [v["note"] for v in hub.definition_versions("view", "ours")] == ["a better name", ""]
    assert hub.db.events.find_one({"action": "record.updated", "subject": "View/ours"})["actor"] == "lee"


@pytest.mark.parametrize("change, why", [
    ({"widget": []}, "at least one"), ({"widget": [{"kind": "table", "type": "Nothing"}]}, "Nothing"), ({"title": ""}, "title")])
def test_a_view_with_a_problem_is_not_saved_whichever_way_it_comes(hub, change, why):
    lee, doc = M(hub, "lee"), {**LEADS, **change}
    with pytest.raises(Invalid) as no:
        hub.save_view(lee, json.dumps(doc))
    assert why in str(no.value.problems or no.value)
    fields = {"name": doc["title"], "widgets": doc["widget"]}
    with pytest.raises(Invalid):
        hub.update_record(lee, "View/for-leads", fields)
    assert hub.view("for-leads").title == "For the leads" and len(hub.view("for-leads").widgets) == 1


def test_an_agent_makes_changes_and_deletes_no_view(hub):
    hub.add_member(M(hub, "lee"), {"id": "helper", "kind": "agent", "name": "Yard agent", "sponsor": "kai", "roles": [],
                                   "profile": {"model": "standin", "max_risk": "low"}})
    agent = M(hub, "helper")
    for act in (lambda: hub.save_view(agent, json.dumps({**LEADS, "id": "theirs"})),
                lambda: hub.create_record(agent, "View", {"name": "Theirs", "widgets": WIDGETS}),
                lambda: hub.update_record(agent, f"View/{BOARD}", {"name": "Theirs"}),
                lambda: hub.delete_record(agent, f"View/{BOARD}", "no use")):
        with pytest.raises(Denied):
            act()
    assert hub.view(BOARD).title == "Checklists" and hub.view("theirs") is None
    assert hub.view_change_refusal(agent, None) == "an agent makes and changes no views"   # whatever its groups


def test_one_made_as_any_record_is_has_an_id_of_its_title_and_opens(hub):
    """A tool, the API or a step of a workflow makes a record without saying its id; a view's is its address, so it has one of its title."""
    lee, app = M(hub, "lee"), App(hub, dev=True)
    there = lambda: {r["_id"].split("/")[1] for r in hub.db.records.find({"type": "View"}, fields=["_id"])}  # noqa: E731
    before = there()
    out = mcp.call_tool(hub, "organization", lee, "create_view", {"name": "7 days' Work", "widgets": WIDGETS})
    assert not out.get("isError") and there() - before == {"view-7-days-work"}, out
    assert [hub.create_record(lee, "View", {"name": n, "widgets": WIDGETS})["id"] for n in ("7 Days Work", "New", "Lifts")] == ["view-7-days-work-2", "view-new", "lifts"]
    for vid in there() - before:
        assert "How many" in page(app, f"/views/{vid}", "lee") and f'/records/View/{vid}"' in page(app, "/records/View", "lee")
    assert mcp.tools(hub, "organization", M(hub, "ada"))   # everybody's list of tools reads every view


def test_views_are_made_on_their_page_and_not_from_start(hub):
    """They are made in Setup (``SidebarTypes.elsewhere``)."""
    app, lee = App(hub, dev=True), M(hub, "lee")
    offered = {t for t, _, _ in app._start_types(lee)}
    assert hub.may_create(lee, "View") and "View" not in offered and "Checklist" in offered


def lists(hub, **those) -> None:
    """Two policy owners change who may do what with the views of the whole organization."""
    now = hub.scheme_lists("views")
    if those := {a: gs for a, gs in those.items() if gs != now[a]}:
        asked = hub.propose_access(M(hub, "lee"), ("scheme", "views"), those)
        hub.approve_policy(M(hub, "kai"), asked["kind"], asked["key"], asked["version"])


def may_with_views(hub, who) -> dict:
    """What a member may do with the views of the whole organization, by every way of asking, each tried or looked at."""
    me, app, out = M(hub, who), App(hub, dev=True), {}
    asked = {a: hub.view_change_refusal(me, None, a) is None for a in ("create", "edit", "delete", "move")}
    record, tools = page(app, f"/records/View/{BOARD}", who), {t["name"] for t in mcp.tools(hub, "organization", me)}
    out["asked"] = set(asked.values())
    out["said before a row is edited"] = {hub.edit_refusal(me, hub.record_type("View"), f"View/{BOARD}", hub.records.read("View", BOARD)) is None}
    out["offered on a page"] = {"Change this view" in page(app, f"/views/{BOARD}", who), "Change this view" in record, "?edit=1" in record,
                                f"/records/View/{BOARD}/delete" in record, "/define/views/new" in page(app, "/records/View", who)}
    out["the editors"] = {get(app, at, who)[0] == 200 for at in ("/define/views/new", f"/define/views/{BOARD}/edit", f"/define/views/{BOARD}/edit?as=toml")}
    out["tools"] = {t in tools for t in ("create_view", "update_view", "delete_view")}

    def does(act) -> bool:
        try:
            act()
            return True
        except Denied as no:
            assert "views for the whole organization" in str(no)
            return False
    new = f"of-{who}"
    out["the hub"] = {does(lambda: hub.save_view(me, json.dumps({**LEADS, "id": new, "roles": []}))),
                      does(lambda: hub.create_record(me, "View", {"name": f"Fresh {who}", "widgets": WIDGETS})),
                      does(lambda: hub.update_record(me, f"View/{BOARD}", {"summary": f"By {who}"})),
                      does(lambda: app.live.restore(me, f"View/{BOARD}", 1)),
                      does(lambda: hub.delete_record(me, f"View/{new if hub.view(new) else BOARD}", "no use"))}
    out["the editor's Save"] = {post(app, "/define/views/design", who, source=json.dumps({**LEADS, "id": f"{new}-2", "roles": []}))[0] == 303}
    if "update_view" in tools:
        version = the(hub)["meta"]["versionId"]
        out["a tool"] = {not mcp.call_tool(hub, "organization", me, "update_view", {"id": BOARD, "version": version, "summary": "By a tool"}).get("isError")}
    return out


@pytest.mark.parametrize("named, who_may", [([], {"lee"}), (["yard-hand"], {"ada"}), (["yard-lead"], {"lee"})],
                         ids=["the lists name nobody", "they name others only", "they name the policy owners' group"])
def test_the_lists_alone_say_who_changes_the_organization_s_views_once_they_name_somebody(hub, named, who_may):
    lists(hub, **{a: named for a in ("create", "edit", "delete", "move")})
    assert hub.is_policy_owner(M(hub, "lee")) and not hub.is_policy_owner(M(hub, "ada"))
    for who in ("lee", "ada"):
        got = may_with_views(hub, who)
        assert got == {way: {who in who_may} for way in got}, who
    lists(hub, edit=["yard-hand", "yard-lead"])   # and the lists themselves stay the policy owners' to change
    assert hub.scheme_lists("views")["edit"] == ["yard-hand", "yard-lead"]


def test_an_organization_whose_policy_owners_are_named_by_person_begins_with_the_lists_empty(tmp_path, folder):
    said = json.loads((folder / "pack.json").read_text())
    said["access"]["organization"] = {"member_admin": ["yard-lead"]}   # lee and kai are owners by name
    write(folder / "pack.json", said)
    hub = Hub(tmp_path / "state", pack=str(folder))
    hub.install(str(folder))
    assert hub.scheme_lists("views") == {"view": ["everyone"], "create": [], "edit": [], "delete": [], "move": [], "limit": []}
    assert hub.is_policy_owner(M(hub, "lee")) and hub.view_change_refusal(M(hub, "lee"), None) is None
    assert hub.view_change_refusal(M(hub, "ada"), None) == "a policy owner changes views for the whole organization, until the Edit list of the type View names who does"


def test_the_lists_of_views_start_with_the_policy_owners_group_and_an_overlay_s_upgrade_leaves_them(hub, folder):
    assert hub.scheme_lists("views") == {"view": ["everyone"], **{a: ["yard-lead"] for a in ("create", "edit", "delete", "move")}, "limit": []}
    with pytest.raises(Denied, match="the Yard lead group changes views for the whole organization: the Edit list of the type View says who"):
        hub.update_record(M(hub, "ada"), f"View/{BOARD}", {"name": "Mine"})
    assert hub.db.events.find_one({"action": "access.denied", "actor": "ada", "data.relation": "editor"})["subject"] == "scheme:views"
    lists(hub, create=["yard-hand", "yard-lead"], edit=["yard-hand"])
    said = json.loads((folder / "pack.json").read_text())   # which says nothing of views
    said["groups"].append({"id": "yard-visitor", "name": "Yard visitor", "description": "Comes and goes."})
    write(folder / "pack.json", said)
    hub.review_pack(M(hub, "lee"))
    hub.upgrade_pack(M(hub, "kai"))
    assert hub.scheme_lists("views") == {"view": ["everyone"], "create": ["yard-hand", "yard-lead"], "edit": ["yard-hand"],
                                         "delete": ["yard-lead"], "move": ["yard-lead"], "limit": []}


def test_a_view_of_the_organization_is_deleted_by_a_policy_owner_and_restored(hub, modules):  # noqa: F811
    hub.delete_record(M(hub, "lee"), f"View/{BOARD}", "no use")
    assert hub.view(BOARD) is None and BOARD not in {v.id for v in hub.views_for(M(hub, "lee"))}
    version(modules, "yard", "2")
    ship(modules, title="Checklists of the yard")
    upgrade(hub)
    assert hub.view(BOARD) is None   # not made again
    hub.restore_record(M(hub, "lee"), f"View/{BOARD}")
    assert hub.view(BOARD).title == "Checklists"


def test_a_view_for_some_groups_is_kept_from_the_others_as_it_was(hub):
    app = App(hub, dev=True)
    assert "For the leads" in page(app, "/views/for-leads", "kai")
    code, said = get(app, "/views/for-leads", "ada")
    assert code == 404 and "There is no view for-leads" in said and "Yard lead" not in said   # (its limit: tests/test_view_limits.py)
    assert "for-leads" not in {v.id for v in hub.views_for(M(hub, "ada"))}


def reviewed(hub, one, two) -> None:
    """The organization gives views a workflow: a draft, released by a move."""
    src = json.loads(hub._active_row("type", "View")["source"])
    src["field"] = [{"name": "status", "label": "Status", "type": "choice", "choices": ["draft", "released"]}]
    src["lifecycle"] = {"field": "status", "initial": "draft", "in_use": "released", "terminal": ["released"], "transition": [
        {"from": ["draft"], "to": "released", "label": "Release"}, {"from": ["released"], "to": "draft", "label": "Revise"}]}
    hub.approve(two, "type", "View", hub.propose("type", one, json.dumps(src))["version"])


def test_an_organization_that_gives_views_a_review_shows_what_was_released(hub):
    lee, kai = M(hub, "lee"), M(hub, "kai")
    reviewed(hub, lee, kai)
    assert hub.view(BOARD).title == "Checklists"   # those there were stay as they are
    ours, app = {**LEADS, "id": "ours", "roles": []}, App(hub, dev=True)
    hub.save_view(lee, json.dumps(ours))
    assert hub.view("ours") is None and "Nobody sees it yet" in page(app, "/records/View/ours", "lee")
    assert get(app, "/views/ours", "lee")[0] == 404 and get(app, "/define/views/ours/edit", "lee")[0] == 200
    with pytest.raises(Denied):
        hub.move_record(M(hub, "ada"), "View/ours", "released")
    hub.move_record(kai, "View/ours", "released")
    assert hub.view("ours").title == "For the leads"
    hub.move_record(lee, "View/ours", "draft", comment="To add a column")
    hub.save_view(lee, json.dumps({**ours, "title": "Better"}))
    assert hub.view("ours").title == "For the leads" and hub.view_as_written("ours").title == "Better"
    lists(hub, edit=[], move=["yard-hand"])
    for read in (lambda who: hub.read_record(who, "View/ours"), lambda who: next(r for r in hub.search_records(who, "View", as_seen=True) if r["id"] == "ours")):
        assert [read(M(hub, who))["name"] for who in ("lee", "ada")] == ["Better", "For the leads"]   # the draft is for those who may change it
    assert [hub.revising_refs(M(hub, who), "View") for who in ("lee", "ada")] == [["View/ours"], []]
    with pytest.raises(Denied, match="a policy owner changes views"):
        hub.update_record(M(hub, "ada"), "View/ours", {"name": "Mine"})
    hub.move_record(M(hub, "ada"), "View/ours", "released")   # on the list of who moves them, and on no other
    assert hub.view("ours").title == "Better"


def test_a_draft_of_a_space_s_view_is_shown_to_whoever_may_edit_the_space_whatever_the_lists_say(spaces):
    h, manual, _ = spaces
    rana, doc = M(h, "rana"), {"id": "plans", "title": "Plans", "widget": [{"kind": "table", "title": "Here", "type": "Document", "columns": ["title"]}]}
    reviewed(h, rana, M(h, "amara"))
    h.save_view(rana, json.dumps(doc), space=manual)
    h.move_record(rana, "View/plans", "released")
    h.move_record(rana, "View/plans", "draft", comment="To add a column")
    h.save_view(rana, json.dumps({**doc, "title": "Better plans"}))
    asked = h.propose_access(rana, ("scheme", "views"), {"edit": [M(h, "liam")["roles"][0]]})
    h.approve_policy(M(h, "amara"), asked["kind"], asked["key"], asked["version"])
    liam = M(h, "liam")
    assert h.can(liam, "editor", "scheme:views") and h.view_change_refusal(liam, manual) and not h.can(rana, "editor", "scheme:views")
    for read in (lambda who: h.read_record(who, "View/plans"), lambda who: next(r for r in h.search_records(who, "View", as_seen=True) if r["id"] == "plans")):
        assert [read(who)["name"] for who in (rana, liam)] == ["Better plans", "Plans"]
    assert [h.revising_refs(who, "View") for who in (rana, liam)] == [["View/plans"], []]
    assert [[h.count_records(who, "View", match={"$eq": ["$data.name", n]}) for n in ("Better plans", "Plans")] for who in (rana, liam)] == [[1, 0], [0, 1]]


def test_whoever_reviews_a_version_reads_whom_a_view_it_changes_is_for(hub, modules, folder, capsys, monkeypatch):  # noqa: F811
    ship(modules, roles=["yard-lead"])
    version(modules, "yard", "2")
    assert hub.module_plan("yard")["records"] == [f"View/{BOARD}: takes the new text. It is for Yard lead instead of everyone"]
    assert "It is for Yard lead instead of everyone" in page(App(hub, dev=True), "/modules/yard", "kai")
    monkeypatch.setattr(cli, "build_hub", lambda args: hub)
    cli.cmd_module_plan(SimpleNamespace(name="yard"))
    assert "a record it ships" in (said := capsys.readouterr().out) and "It is for Yard lead instead of everyone" in said
    write(folder / "views" / "for-leads.json", {**LEADS, "roles": ["yard-hand"]})
    assert hub.shipped_plan(hub.overlay_to_review(in_force=True).pack, "") == ["View/for-leads: takes the new text. It is for Yard hand instead of Yard lead"]
    ship(modules, title="The checklists")   # nobody new: nothing is said of it
    assert hub.module_plan("yard")["records"] == [f"View/{BOARD}: takes the new text"]


# ------------------------------------------------------------------ in no list and no total
def test_a_view_is_in_no_list_or_total_of_records_and_is_found_by_its_words(hub):
    lee = M(hub, "lee")
    every = {r["resourceType"] for r in hub.search_records(lee, limit=None)}
    assert "Checklist" in every and "View" not in every
    for asked, there in (("", False), ('text ~ "Checklists"', True), ("type = View", True)):   # the search page, and the chat's
        found = query.run(hub, lee, asked).rows
        assert ("View" in {r["resourceType"] for r in found}) is there, asked
    assert [r["id"] for r in hub.search_records(lee, text="Checklists") if r["resourceType"] == "View"] == [BOARD]
    assert "base-view-list" not in defaults.generate(hub) and "View" not in {t for v in defaults.generate(hub).values() for w in v.widgets for t in [w.get("type")]}
    assert {r["id"] for r in hub.search_records(lee, "View", limit=None)} == {BOARD, "for-leads"}   # asked for by its type


# ------------------------------------------------------------------ the pages
def get(app, path, who):
    code, _, body = app.handle("GET", path, {"cookie": f"nova_as={who}", "sec-fetch-site": "same-origin"}, b"")
    return code, body.decode()


def page(app, path, who) -> str:
    code, body = get(app, path, who)
    assert code == 200, body[-2000:]
    return body[body.index("<main"):]


def post(app, path, who, **form):
    from urllib.parse import urlencode
    code, _, body = app.handle("POST", path, {"cookie": f"nova_as={who}", "sec-fetch-site": "same-origin", "content-type": "application/x-www-form-urlencoded"},
                               urlencode(form).encode())
    return code, body.decode()


def test_an_older_version_is_put_back_and_those_from_before_are_shown_under_the_history(tmp_path, hub):
    text = hub.view(BOARD).source
    as_before(hub)
    put_old(hub, BOARD, text.replace("Checklists", "Second"))   # changed here
    hub = Hub(tmp_path / "state")
    assert hub.view(BOARD).title == "Second"
    app = App(hub, dev=True)
    said = page(app, f"/records/View/{BOARD}?tab=history", "lee")
    assert "Before views were records" in said and "What version 1 said" in said
    record = page(app, f"/records/View/{BOARD}", "lee")
    assert f'href="/views/{BOARD}">Open the view</a>' in record and f'href="/define/views/{BOARD}/edit"' in record
    assert post(app, f"/define/views/{BOARD}/1/back", "lee")[0] == 303
    assert hub.view(BOARD).title == "Checklists" and the(hub)["meta"]["versionId"] == "3"


# ------------------------------------------------------------------ a view of a space
@pytest.fixture
def spaces(request, monkeypatch):
    """Document control, with an open space, a private one of Rana's, and a view in each."""
    h = request.getfixturevalue("workshop")
    dms_org(h)
    rana, kind = M(h, "rana"), "Space"
    refs = {name: f"{kind}/{h.create_record(rana, kind, {**h.space_defaults(kind), 'name': name})['id']}" for name in ("Manual", "Hidden plans")}
    private(h, refs["Hidden plans"], ["rana"])
    for i, (name, ref) in enumerate(refs.items()):
        make_doc(h, rana, {"title": f"In {name}", "owned_by": {"reference": ref}})
        h.save_view(rana, json.dumps({"id": f"docs-{i}", "title": f"Documents of {name}", "widget": [
            {"kind": "table", "title": "Here", "type": "Document", "columns": ["title"]}]}), space=ref)
    return h, refs["Manual"], refs["Hidden plans"]


@pytest.fixture
def workshop(monkeypatch):
    from conftest import _workshop, snapshot_hub, workshop_overlay
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    return snapshot_hub("workshop", workshop_overlay(), _workshop)


def own(h, who, space) -> list:
    """A space's views but for the three every space has."""
    return [v for v in h.views_of_space(M(h, who), space) if not v.generated]


def test_a_view_of_a_space_is_seen_by_whoever_may_open_it_and_answers_the_others_as_none(spaces):
    h, manual, hidden = spaces
    app = App(h, dev=True)
    assert [v.id for v in own(h, "liam", manual)] == ["docs-0"] and h.views_of_space(M(h, "liam"), hidden) == []
    assert [v.id for v in own(h, "rana", hidden)] == ["docs-1"]
    assert get(app, "/views/docs-0", "liam")[0] == 303 and get(app, "/views/docs-1", "rana")[0] == 303   # to the tab of its space's page
    gone, none = get(app, "/views/docs-1", "liam"), get(app, "/views/docs-9", "liam")
    assert gone[0] == none[0] == 404 and gone[1].replace("docs-1", "docs-9") == none[1]
    assert get(app, "/records/View/docs-1", "liam")[0] == 404 and get(app, "/define/views/docs-1/edit", "liam")[0] == 404
    for text in ("Hidden", "Documents"):
        assert "docs-1" not in {r["id"] for r in h.search_records(M(h, "liam"), text=text, limit=None)}
    assert "docs-1" not in {r["id"] for r in h.search_records(M(h, "liam"), "View", limit=None)}


def test_it_is_changed_by_whoever_may_edit_the_space_and_by_nobody_else(spaces):
    h, manual, _ = spaces
    liam, rana = M(h, "liam"), M(h, "rana")
    assert h.may_read(liam, manual.split("/")[0]) and not h.may_write(liam, manual.split("/")[0])
    words = "a view of a space is made and changed by those who may edit the space"
    for act in (lambda: h.save_view(liam, json.dumps({"id": "mine", "title": "Mine", "widget": WIDGETS[:0] + [
                    {"kind": "count", "title": "n", "type": "Document"}]}), space=manual),
                lambda: h.update_record(liam, "View/docs-0", {"name": "Mine"}), lambda: h.delete_record(liam, "View/docs-0", "no use")):
        with pytest.raises(Denied, match=words):
            act()
    h.update_record(rana, "View/docs-0", {"name": "Kept here"})
    assert h.view("docs-0").title == "Kept here"
    with pytest.raises(Denied, match=words):   # nor moved out of the space, or into it, by someone who edits only one end
        h.update_record(liam, "View/docs-0", {"space": None})
    h.delete_record(rana, "View/docs-0", "no use")
    assert own(h, "rana", manual) == []


def test_who_edits_a_space_and_is_no_policy_owner_makes_views_there_and_none_for_the_organization(spaces):
    h, manual, _ = spaces
    h.set_roles(M(h, "rana"), "sam", ["document-controller", "agent-sponsor"])
    h.save_view(M(h, "rana"), json.dumps({"id": "whole", "title": "Everyone's", "widget": [{"kind": "count", "title": "n", "type": "Document"}]}))
    sam, app, kind = M(h, "sam"), App(h, dev=True), manual.split("/")[0]
    assert h.may_write(sam, kind) and not h.is_policy_owner(sam) and not any(
        h.can(sam, on, "scheme:views") for on in ("creator", "editor", "deleter", "mover"))   # the lists name others
    doc = json.dumps({"id": "mine", "title": "Mine", "widget": [{"kind": "count", "title": "n", "type": "Document"}]})
    data = {"name": "Of the API", "widgets": [{"kind": "count", "title": "n", "type": "Document"}]}
    # there: as its text, as a record, with a tool, and on its page
    assert h.save_view(sam, doc, space=manual)["made"] and h.view("mine").space == manual
    made = h.create_record(sam, "View", {**data, "space": {"reference": manual}})
    h.update_record(sam, "View/mine", {"name": "Better"})
    tool = lambda called, **a: mcp.call_tool(h, "organization", sam, called, a)  # noqa: E731
    assert {"create_view", "update_view", "delete_view"} <= {t["name"] for t in mcp.tools(h, "organization", sam)}
    said = tool("update_view", id="mine", version=h.records.read("View", "mine")["meta"]["versionId"], name="By a tool")
    assert not said.get("isError") and h.view("mine").title == "By a tool"
    record = page(app, "/records/View/mine", "sam")
    assert "?edit=1" in record and "/records/View/mine/delete" in record and get(app, "/define/views/mine/edit", "sam")[0] == 200
    App(h, dev=True).live.restore(sam, "View/mine", 1)
    assert h.view("mine").title == "Mine"
    h.delete_record(sam, f"View/{made['id']}", "not needed")
    # for the organization: by none of these, nor by taking one out of the space
    whole = json.dumps({**json.loads(doc), "id": "for-all"})
    for does, act in (("make", lambda: h.save_view(sam, whole)), ("make", lambda: h.create_record(sam, "View", data)),
                      ("change", lambda: h.update_record(sam, "View/whole", {"name": "Mine"})),
                      ("change", lambda: h.update_record(sam, "View/mine", {"space": None})),
                      ("delete", lambda: h.delete_record(sam, "View/whole", "no use"))):
        with pytest.raises(Denied, match=f"groups {does} views for the whole organization"):
            act()
    assert tool("update_view", id="whole", version="1", name="Mine")["isError"] and h.view("whole").title == "Everyone's"
    record = page(app, "/records/View/whole", "sam")
    assert "?edit=1" not in record and "/records/View/whole/delete" not in record and "Change this view" not in record


def test_a_space_s_views_are_none_of_the_organization_s_and_cost_who_has_the_space_closed_no_more_reads(spaces, monkeypatch):
    h, manual, _ = spaces
    rana = M(h, "rana")
    assert not {"docs-0", "docs-1"} & {v.id for v in h.views_for(rana)} and not {"docs-0", "docs-1"} & set(h._def_ids("view"))
    monkeypatch.setattr("nova.restrictions._TTL", 3600.0)   # (read again every other second, else)

    def reads() -> int:
        n, coll = [], type(h.db.records)
        with monkeypatch.context() as m:
            for name in ("find", "find_one", "get", "aggregate"):
                real = getattr(coll, name)
                m.setattr(coll, name, lambda self, *a, _real=real, **k: (n.append(1), _real(self, *a, **k))[1])
            h._defs_reset()
            h.views_for(rana)
            assert "docs-0" not in str(h.panel(rana))
        return len(n)
    reads()
    before = reads()
    template = h.db.records.get("View/docs-0")
    h.db.records.insert_many([{**template, "_id": f"View/more-{i}", "id": f"more-{i}", "key": None, "kn": None, "data": {
        **template["data"], "id": f"more-{i}"}} for i in range(1000)]) if hasattr(h.db.records, "insert_many") else [
        h.db.records.insert({**template, "_id": f"View/more-{i}", "id": f"more-{i}", "key": f"MORE-{i}", "kn": i,
                             "data": {**template["data"], "id": f"more-{i}"}}) for i in range(200)]
    assert reads() == before > 0


def test_a_space_s_views_are_under_it_in_the_left_panel_of_who_may_open_it(spaces):
    h, manual, hidden = spaces
    for who in ("rana", "liam"):
        h.panel_fold(M(h, who), [manual, hidden])
    under = lambda who: {h.title(s.rec): [n.view.title for heading, lines in s.parts or () for n in lines if n.what == "view" and not n.view.generated]   # noqa: E731
                         for s in h.panel(M(h, who)).spaces if s.id in (manual, hidden)}
    assert under("rana") == {"Manual": ["Documents of Manual"], "Hidden plans": ["Documents of Hidden plans"]}
    assert under("liam") == {"Manual": ["Documents of Manual"]}
    said = get(App(h, dev=True), "/", "liam")[1]
    assert "Documents of Manual" in said and "Hidden plans" not in said


def test_a_view_is_of_a_space_that_is_one_and_opens_with_it_when_it_is_shut(spaces):
    h, manual, _ = spaces
    rana, liam = M(h, "rana"), M(h, "liam")
    doc = f"Document/{h.records.search('Document', limit=1)[0]['id']}"
    with pytest.raises(Invalid) as no:
        h.save_view(rana, json.dumps({"id": "odd", "title": "Odd", "widget": [{"kind": "count", "title": "n", "type": "Document"}]}), space=doc)
    assert "belongs to a space" in str(no.value.problems)
    private(h, manual, ["rana"])   # shut: its view is out of sight at once
    assert h.views_of_space(liam, manual) == [] and h.view_out_of_sight(liam, h.view("docs-0"))
    with pytest.raises(NotFound):
        h.read_record(liam, "View/docs-0")
    with pytest.raises(Invalid, match="is taken") as no:   # and one made with its id says nothing of it
        h.save_view(liam, json.dumps({"id": "docs-0", "title": "Mine", "widget": [{"kind": "count", "title": "n", "type": "Document"}]}))
    assert "space" not in str(no.value)
