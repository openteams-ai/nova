"""A picture on a view (the widget kind ``picture``, issue #511). What matters: a view keeps the version it was saved with, whatever the
picture says later; and someone who may not open the picture is not told that there is one, by a box, a tab, a gap or a line of the log."""
import html
import json
import re

import pytest

from conftest import M
from mcp_yard import call, ok
from nova import views as viewmod
from nova.hub import Invalid, member_ref
from nova.web.server import App
from nova.workflows import DefinitionError
from test_pictures import CODE, Plans
from yard_world import at

COUNT = {"kind": "count", "title": "All jobs", "type": "Job"}


class Boards(Plans):
    """The yard with its plans, and views that Rana writes."""

    def view(self, vid: str, *widgets: dict, **more) -> int:
        text = json.dumps({"id": vid, "title": vid.capitalize(), "nav": True, **more, "widget": list(widgets)})
        return self.hub.save_view(M(self.hub, "rana"), text)["version"]

    def widget(self, ref: str, **more) -> dict:
        return {"kind": "picture", "picture": ref, "version": self.hub.record_version(ref), **more}

    def get(self, who: str, path: str) -> tuple[dict, str]:
        status, headers, body = App(self.hub, dev=True).handle("GET", path, {"cookie": f"nova_as={M(self.hub, who)['id']}"}, b"")
        assert status == 200
        return headers, html.unescape(body.decode())


@pytest.fixture
def boards(hub):
    return Boards(hub)


def test_a_view_keeps_the_version_of_a_picture_it_was_saved_with(boards):
    hub, plan = boards.hub, boards.plan(chart="bars", data=[{"query": "type = Job AND status = done", "by": "status", "totals": "count as n"}])
    boards.view("morning", boards.widget(plan))
    hub.update_record(M(hub, "liam"), plan, {"title": "Something else", "data": [{"query": "type = Job AND status = in-hand", "by": "status", "totals": "count as n"}]})
    _, page = boards.get("liam", "/views/morning")
    assert f'<h2><a href="/records/{plan}">Load</a></h2>' in page and "Something else" not in page
    assert re.findall(r"scope='row'>([^<]+)<", page) == ["Done"]
    boards.job("Late", boards.open, "in-hand", "done")   # its data is today's
    assert "bar-n'>2<" in boards.get("liam", "/views/morning")[1]
    boards.view("morning", boards.widget(plan))
    _, page = boards.get("liam", "/views/morning")
    assert "Something else" in page and re.findall(r"scope='row'>([^<]+)<", page) == ["In hand"]


def test_who_may_not_open_a_picture_has_no_box_no_gap_and_no_line_in_the_log(boards):
    hub, plan = boards.hub, boards.plan(by="amara", under=boards.shut, chart="bars")
    place = [{"x": 0, "y": 0, "w": 12, "h": 5}, {"x": 0, "y": 5, "w": 12, "h": 2}]
    boards.view("mixed", boards.widget(plan, grid=place[0]), {**COUNT, "grid": place[1]})
    boards.view("only", boards.widget(plan))
    seen = {who: boards.get(who, "/views/mixed")[1] for who in ("amara", "liam")}
    assert "Load" in seen["amara"] and seen["amara"].count("dash-cell k-") == 2
    assert plan not in seen["liam"] and "k-picture" not in seen["liam"] and "grid-row:1/span 1" in seen["liam"] and seen["liam"].count("dash-cell k-") == 1
    assert 'href="/views/only"' in seen["amara"] and 'href="/views/only"' not in seen["liam"] and 'href="/views/mixed"' in seen["liam"]
    _, page = boards.get("liam", "/views/only")   # by its address
    assert "There is nothing here that you may see." in page and plan not in page
    told = [ev for ev in hub.db.events.find({"subject": plan}) if ev["actor"] == M(hub, "liam")["id"]]
    assert told == []


def test_a_record_s_tab_of_pictures_is_there_for_who_may_open_one(boards):
    hub, plan = boards.hub, boards.plan(by="amara", under=boards.shut)
    boards.view("drawn", boards.widget(plan), of="Site", nav=False)
    tabs = {who: [v.id for v in hub.record_views(M(hub, who), "Site")] for who in ("amara", "liam")}
    assert "drawn" in tabs["amara"] and "drawn" not in tabs["liam"]
    assert "?tab=view-drawn" in boards.get("amara", f"/records/{boards.open}")[1]
    hub.delete_record(M(hub, "amara"), plan, "Not needed")
    assert "drawn" not in [v.id for v in hub.record_views(M(hub, "amara"), "Site")]


def test_a_view_runs_a_drawing_only_under_the_policy_that_keeps_its_frame_in(boards):
    boards.view("drawn", boards.widget(boards.plan(drawing=at(boards.drawing()))), boards.widget(boards.plan(chart="bars")))
    boards.view("plain", COUNT)
    headers, page = boards.get("sam", "/views/drawn")
    assert "frame-src 'self'" in headers["Content-Security-Policy"] and page.count("NovaViewport.show(") == 1 and CODE.split("\n")[0] in page
    headers, page = boards.get("sam", "/views/plain")
    assert "Content-Security-Policy" not in headers and "NovaViewport" not in page
    boards.view("site", boards.widget(boards.plan(drawing=at(boards.drawing()))), of="Site", nav=False)   # on a tab of a record
    headers, page = boards.get("sam", f"/records/{boards.open}?tab=view-site")
    assert "frame-src 'self'" in headers["Content-Security-Policy"] and page.count("NovaViewport.show(") == 1


def test_the_widget_says_a_picture_and_a_version_and_nothing_else(boards):
    def wrong(**w) -> str:
        with pytest.raises(DefinitionError) as exc:
            viewmod.parse(json.dumps({"id": "x", "title": "X", "widget": [w]}))
        return " | ".join(exc.value.problems)
    ref = boards.plan()
    assert "which picture it shows" in wrong(kind="picture", version=1) and "which version" in wrong(kind="picture", picture=ref)
    assert "so it has no where" in wrong(kind="picture", picture=ref, version=1, where="record.status == 'done'")
    assert "version is for a picture" in wrong(kind="count", type="Job", version=1)
    kept = viewmod.to_text({"id": "x", "title": "X", "widget": [{"kind": "picture", "picture": ref, "version": 1, "type": "Job", "sort": "due"}]})
    assert json.loads(kept)["widget"] == [{"kind": "picture", "picture": ref, "version": 1}]
    with pytest.raises(Invalid) as exc:
        boards.view("jobs", {"kind": "picture", "picture": "Job/1", "version": 1})
    assert "'Job' is not a type of picture" in " | ".join(exc.value.problems)


def test_the_editor_offers_the_pictures_its_reader_may_open_with_the_version_each_is_at(boards):
    hub, app = boards.hub, App(boards.hub, dev=True)
    plan, shut = boards.plan(), boards.plan(by="amara", under=boards.shut)
    hub.update_record(M(hub, "liam"), plan, {"title": "Load in March"})
    offered = {who: {p["ref"]: (p["label"], p["version"]) for p in app._dashboard_catalog(M(hub, who))["pictures"]} for who in ("amara", "liam")}
    assert offered["liam"] == {plan: (f"{hub.key_of(plan)} Load in March", 2)} and set(offered["amara"]) == {plan, shut}
    req = {"me": M(hub, "liam"), "query": {}, "headers": {}, "path": "/api/views/draft"}
    mine, not_there = (app._draft_widget(req, w, 0) for w in (boards.widget(plan), {**boards.widget(plan), "version": 9}))
    assert "Load in March" in mine["html"] and "no such version" in not_there["problems"][0]
    assert app._draft_widget(req, boards.widget(shut), 0)["problems"] == not_there["problems"]


def test_a_chat_is_told_where_a_picture_is_and_nothing_of_one_out_of_sight(boards):
    plan = boards.plan(by="amara", under=boards.shut)
    boards.view("mixed", boards.widget(plan), COUNT)
    got = {who: ok(call(boards.hub, who, "view_mixed", {}, sid="organization"))["widgets"] for who in ("amara", "liam")}
    assert got["amara"][0] == {"title": "Load", "kind": "picture", "picture": plan, "version": 1, "link": f"/records/{plan}"}
    assert [w["kind"] for w in got["liam"]] == ["count"]


def test_a_view_still_shows_a_picture_whose_type_has_another_name(boards):
    plan = boards.plan(chart="bars")
    boards.view("morning", boards.widget(plan), {**COUNT, "title": plan})
    kind, rid = plan.split("/")
    boards.hub._views_say_types({kind: "Figure", "Job": "Task"})   # what a module's upgrade does after it has moved the records
    assert [w.get("picture") or (w["type"], w["title"]) for w in boards.hub.records.read("View", "morning")["widgets"]] == [f"Figure/{rid}", ("Task", plan)]


def test_a_space_s_view_may_show_a_picture_and_is_a_tab_for_who_may_open_one(boards):
    hub, plan = boards.hub, boards.plan(by="amara", under=boards.shut)
    hub.authz.write([("group:document-controller", "member", member_ref("amara"))])
    [kind], amara = hub.space_types(), M(hub, "amara")
    space = f"{kind}/{hub.create_record(amara, kind, {**hub.space_defaults(kind), 'name': 'Works'})['id']}"
    for vid, more in (("drawn", ()), ("both", (COUNT,))):
        hub.save_view(amara, json.dumps({"id": vid, "title": vid.capitalize(), "widget": [boards.widget(plan), *more]}), space=space)
    tabs = {who: {v.id for v in hub.views_of_space(M(hub, who), space)} & {"drawn", "both"} for who in ("amara", "liam")}
    assert tabs == {"amara": {"drawn", "both"}, "liam": {"both"}}
    assert "Load" in boards.get("amara", f"/records/{space}?tab=view-both")[1] and plan not in boards.get("liam", f"/records/{space}?tab=view-both")[1]
