"""A picture of data as a tab of the space it is kept in (issue #511): a view of the space that is the picture and follows it. What matters: who
may not open the picture has no tab of it, and it is a tab of its own space alone. The spaces are document control's, and the types of picture
the test's own: everyone reads a Plan; a Sketch is read by Amara and Liam, not by Rana, who may edit the spaces too, nor by Jo."""
import json
import re

import pytest

from conftest import M, dms_org, make_doc
from nova import drawings
from nova.hub import Invalid, member_ref
from nova.web.server import App
from test_pictures import CODE
from test_view_records import get, page, post
from yard_world import approved, at

PICTURE = """id = "{0}"
label = "{0}"
plural = "{0}s"
key = "{1}"
scheme = "{2}"
extends = "Visualization"
owner = ["Space", "DocumentFolder"]
title = "{{title}}"
"""
DOCS = {"query": "type = Document ORDER BY title", "columns": "record"}


class Tabs:
    """Two open spaces with a document each, and pictures that Amara makes."""

    def __init__(self, hub):
        dms_org(hub)
        self.hub, self.app = hub, App(hub, dev=True)
        hub.authz.write([("group:document-controller", "member", member_ref("amara"))])
        for kind in (("Plan", "PLN", "workshop-visits"), ("Sketch", "SKT", "workshop-service")):
            approved(hub, PICTURE.format(*kind))
        self.website, self.fair = (self.make("Space", **hub.space_defaults("Space"), name=n) for n in ("Website", "Spring fair"))
        for title, space in (("Write the pages", self.website), ("Book the hall", self.fair)):
            make_doc(hub, M(hub, "amara"), {"title": title, "owned_by": at(space)})

    def make(self, kind: str, *, by: str = "amara", **data) -> str:
        r = self.hub.create_record(M(self.hub, by), kind, data)
        return f"{r['resourceType']}/{r['id']}"

    def picture(self, space: str = "", kind: str = "Plan", **more) -> str:
        return self.make(kind, title="What is written", owned_by=at(space or self.website), data=[DOCS], **more)

    def tab(self, ref: str, name: str = "Written", who: str = "amara") -> tuple[int, str]:
        return post(self.app, f"/records/{ref}/tab", who, name=name)

    def page(self, who: str, space: str = "", tab: str = "written") -> str:
        return page(self.app, f"/records/{space or self.website}?tab=view-{tab}", who)

    def own(self, who: str, space: str) -> list[str]:
        return [v.id for v in self.hub.views_of_space(M(self.hub, who), space) if not v.generated]


@pytest.fixture
def tabs(hub):
    return Tabs(hub)


def test_a_picture_is_a_tab_of_its_own_space_for_who_may_open_it(tabs):
    ref = tabs.picture(kind="Sketch")
    code, _ = tabs.tab(ref)
    assert code == 303 and {who: tabs.own(who, tabs.website) for who in ("amara", "liam", "rana", "jo")} == {
        "amara": ["written"], "liam": ["written"], "rana": [], "jo": []}
    seen = tabs.page("liam")
    assert f'<h2><a href="/records/{ref}">What is written</a></h2>' in seen and "Write the pages" in seen and "Book the hall" not in seen
    for who in ("rana", "jo"):
        assert not re.search("tab=view-written|>Written<|<h2><a[^>]*>What is written", tabs.page(who))   # no tab, and nothing of it in its place
    assert tabs.own("amara", tabs.fair) == [] and "tab=view-written" not in tabs.page("amara", tabs.fair)


def test_a_view_of_a_picture_and_more_is_a_tab_for_all_who_may_open_the_space_and_shows_the_picture_to_some(tabs):
    ref = tabs.picture(kind="Sketch")
    widgets = [{"kind": "picture", "picture": ref}, {"kind": "count", "title": "How many", "type": "Document"}]
    tabs.hub.save_view(M(tabs.hub, "amara"), json.dumps({"id": "both", "title": "Both", "widget": widgets}), space=tabs.website)
    assert [tabs.own(who, tabs.website) for who in ("liam", "rana")] == [["both"], ["both"]]
    seen, theirs = (tabs.page(who, tab="both") for who in ("liam", "rana"))
    assert "What is written" in seen and "How many" in seen and "How many" in theirs and "What is written" not in theirs and ref not in theirs


def test_the_tab_changes_with_the_picture_and_one_that_keeps_a_version_does_not(tabs):
    hub, ref = tabs.hub, tabs.picture()
    tabs.tab(ref)
    hub.save_view(M(hub, "amara"), json.dumps({"id": "kept", "title": "Kept", "widget": [{"kind": "picture", "picture": ref, "version": 1}]}), space=tabs.website)
    hub.update_record(M(hub, "amara"), ref, {"title": "Written by June"})
    assert "Written by June" in tabs.page("liam") and "What is written</a></h2>" not in tabs.page("liam")
    assert "What is written</a></h2>" in tabs.page("liam", tab="kept") and "Written by June</a></h2>" not in tabs.page("liam", tab="kept")


def test_it_is_made_once_and_by_whoever_may_edit_the_space(tabs):
    ref, elsewhere = tabs.picture(), tabs.picture(tabs.make("DocumentFolder", title="Drafts", owned_by=at(tabs.website)))
    menu = {who: page(tabs.app, f"/records/{ref}", who) for who in ("amara", "liam")}
    assert f'href="/records/{ref}/tab" data-modal>Show as a tab' in menu["amara"] and f"{ref}/tab" not in menu["liam"] and "Open its tab" not in menu["liam"]
    assert f'/records/{elsewhere}/tab' not in page(tabs.app, f"/records/{elsewhere}", "amara")   # in a folder, not right in the space
    assert 'value="What is written"' in page(tabs.app, f"/records/{ref}/tab", "amara")
    assert [f(who)[0] for who in ("liam",) for f in (lambda w: get(tabs.app, f"/records/{ref}/tab", w), lambda w: tabs.tab(ref, who=w))] == [403, 403]
    code, said = tabs.tab(ref, name=" ")
    assert code == 422 and "Give the tab a name." in said and tabs.own("amara", tabs.website) == []
    assert [tabs.tab(ref)[0], tabs.tab(ref, name="Again")[0]] == [303, 303] and tabs.own("amara", tabs.website) == ["written"]
    for who in ("amara", "liam"):
        assert f'<a href="/records/{tabs.website}?tab=view-written#tabs">Open its tab</a>' in page(tabs.app, f"/records/{ref}", who)


def test_a_view_of_a_space_shows_no_picture_of_another(tabs):
    hub, amara, ref = tabs.hub, M(tabs.hub, "amara"), tabs.picture()
    tabs.tab(ref)
    text = json.dumps({"id": "there", "title": "There", "widget": [{"kind": "picture", "picture": ref}]})
    for wrong in (lambda: hub.save_view(amara, text, space=tabs.fair), lambda: hub.copy_view(amara, "written", tabs.fair)):
        with pytest.raises(Invalid) as no:
            wrong()
        assert "no such picture is kept in this space" in " ".join(no.value.problems)
    said = tabs.page("amara")
    assert "Change this view" in said and "Copy to another space" not in said and "Save as a file" not in said
    with pytest.raises(Invalid) as no:
        hub.view_file(amara, "written")
    assert "it shows the picture" in " ".join(no.value.problems)
    hub.update_record(amara, ref, {"owned_by": at(tabs.fair)})   # moved: it draws the other space now
    assert tabs.own("amara", tabs.website) == [] and "Book the hall" not in tabs.page("amara")


def test_a_view_nobody_is_shown_is_named_to_who_may_delete_it(tabs):
    ref = tabs.picture(kind="Sketch")
    tabs.tab(ref)
    row = {who: re.search(r'<a href="([^"]+)">Written</a>', page(tabs.app, "/define/views", who)) for who in ("amara", "liam", "rana", "jo")}
    there = f"/records/{tabs.website}?tab=view-written#tabs"
    assert {who: m and m[1] for who, m in row.items()} == {"amara": there, "liam": there, "rana": "/records/View/written", "jo": None}
    tabs.hub.delete_record(M(tabs.hub, "amara"), ref, "Not needed")
    assert tabs.own("amara", tabs.website) == []
    assert '<a href="/records/View/written">Written</a>' in page(tabs.app, "/define/views", "amara")


def test_a_drawing_runs_on_the_tab_only_under_the_policy_that_keeps_its_frame_in(tabs):
    hub, amara = tabs.hub, M(tabs.hub, "amara")
    code = tabs.make("Drawing", by="liam", name="Boxes", code=CODE)
    hub.move_record(M(hub, "liam"), code, "review")
    hub.move_record(amara, code, "in-force", signature={"meaning": drawings.APPROVED, "seen": hub.record_digest(amara, code)})
    tabs.tab(tabs.picture(drawing=at(code)))
    policy, drawn = {}, {}
    for tab in ("written", f"base-space-list-{tabs.website.split('/')[1]}"):
        _, headers, body = tabs.app.handle("GET", f"/records/{tabs.website}?tab=view-{tab}", {"cookie": "nova_as=liam"}, b"")
        policy[tab], drawn[tab] = headers.get("Content-Security-Policy", ""), body.decode().count("NovaViewport.show(")
    assert ["frame-src 'self'" in p for p in policy.values()] == [True, False] and list(drawn.values()) == [1, 0]


def test_the_editor_of_a_space_s_view_offers_the_pictures_kept_there(tabs):
    deep = tabs.picture(tabs.make("DocumentFolder", title="Drafts", owned_by=at(tabs.website)))
    here, other = tabs.picture(), tabs.picture(tabs.fair)
    offered = lambda **space: {p["ref"] for p in tabs.app._dashboard_catalog(M(tabs.hub, "amara"), **space)["pictures"]}  # noqa: E731
    assert offered(space=tabs.website) == {here, deep} and offered() == {here, deep, other}
