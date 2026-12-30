"""A picture of data as a tab of the space it is kept in (issue #511): a view of the space that is the picture and follows it. What matters: who
may not open the picture has no tab of it, and it is a tab of its own space, and of another only while that one lists it (#510), where it
still draws from its own. The spaces are document control's, and the types of picture
the test's own: everyone reads a Plan; a Sketch is read by Amara and Liam, not by Rana, who may edit the spaces too, nor by Jo."""
import json
import re

import pytest

from conftest import M, dms_org, make_doc, private
from nova import drawings, mcp_setup
from nova.hub import Denied, Invalid, NotFound, member_ref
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

    def tab(self, ref: str, name: str = "Written", who: str = "amara", space: str = "") -> tuple[int, str]:
        return post(self.app, f"/records/{ref}/tab", who, name=name, space=space or self.website)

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
    assert seen.count("Some records may not be shown.") == 1   # the picture says it, and the tab not once more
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


def test_a_view_of_a_space_shows_no_picture_that_it_neither_holds_nor_lists(tabs):
    hub, amara, ref = tabs.hub, M(tabs.hub, "amara"), tabs.picture()
    tabs.tab(ref)
    text = json.dumps({"id": "there", "title": "There", "widget": [{"kind": "picture", "picture": ref}]})
    for wrong in (lambda: hub.save_view(amara, text, space=tabs.fair), lambda: hub.copy_view(amara, "written", tabs.fair)):
        with pytest.raises(Invalid) as no:
            wrong()
        assert "this space neither holds nor lists such a picture" in " ".join(no.value.problems)
    said = tabs.page("amara")
    assert "Change this view" in said and "Copy to another space" not in said and "Save as a file" not in said
    with pytest.raises(Invalid) as no:
        hub.view_file(amara, "written")
    assert "it shows the picture" in " ".join(no.value.problems)
    hub.update_record(amara, ref, {"owned_by": at(tabs.fair)}, agreed=True)   # moved: it draws the other space now
    assert tabs.own("amara", tabs.website) == [] and "Book the hall" not in tabs.page("amara")


# ------------------------------------------------------------------ a tab of another space, which lists it
def test_a_space_that_lists_a_picture_may_have_it_as_a_tab_and_it_draws_from_its_own(tabs):
    ref = tabs.picture()
    assert tabs.tab(ref, space=tabs.fair)[0] == 422 and tabs.own("amara", tabs.fair) == []   # not listed there
    tabs.hub.add_to_space(M(tabs.hub, "amara"), ref, tabs.fair)
    assert tabs.tab(ref, space=tabs.fair)[0] == 303 and tabs.own("liam", tabs.fair) == ["written"] and tabs.own("liam", tabs.website) == []
    seen = tabs.page("liam", tabs.fair)   # (the space's own contents are on its page too, above its tabs)
    drawn = seen.partition(f'<h2><a href="/records/{ref}">What is written</a></h2>')[2].partition("view-acts")[0]
    assert "Write the pages" in drawn and "Book the hall" not in drawn
    tabs.hub.update_record(M(tabs.hub, "amara"), ref, {"title": "Written by June"})   # and it follows the picture
    assert "Written by June</a></h2>" in tabs.page("liam", tabs.fair)


def test_a_picture_taken_out_of_a_space_is_a_tab_there_no_more_and_is_again_once_it_is_back(tabs):
    hub, amara, ref = tabs.hub, M(tabs.hub, "amara"), tabs.picture()
    hub.add_to_space(amara, ref, tabs.fair)
    tabs.tab(ref, space=tabs.fair)
    hub.take_out_of_space(amara, ref, tabs.fair)
    assert tabs.own("amara", tabs.fair) == [] and "What is written" not in tabs.page("amara", tabs.fair)
    hub.add_to_space(amara, ref, tabs.fair)
    assert tabs.own("amara", tabs.fair) == ["written"]


def test_who_may_not_open_its_own_space_is_told_nothing_of_it_in_the_one_that_lists_it(tabs):
    """Rana may edit the space that lists it, and reads every Plan but those of a space that is shut to them."""
    hub, amara, rana = tabs.hub, M(tabs.hub, "amara"), M(tabs.hub, "rana")
    shut = private(hub, tabs.make("Space", **hub.space_defaults("Space"), name="Quiet plans"), ["amara", "liam"])
    ref = tabs.picture(shut)
    hub.add_to_space(amara, ref, tabs.fair)
    tabs.tab(ref, name="Between us", space=tabs.fair)
    assert {who: tabs.own(who, tabs.fair) for who in ("amara", "liam", "rana", "jo")} == {"amara": ["between-us"], "liam": ["between-us"], "rana": [], "jo": []}
    links = {"kind": "links", "title": "Before", "links": [{"label": "Before", "href": "/"}]}
    hub.save_view(amara, json.dumps({"id": "mixed", "title": "Mixed", "widget": [links, {"kind": "picture", "picture": ref}]}), space=tabs.fair)
    told = ref, ref.partition("/")[2], "What is written", "Quiet plans"
    theirs = [tabs.page("rana", tabs.fair, tab) for tab in ("between-us", "mixed")] + [hub.view_told(rana, "mixed", hub.view("mixed").source)]
    assert [x for text in theirs for x in told if x in text] == [] and SAID in theirs[-1] and "tab=view-between-us" not in theirs[0]
    assert ref not in {p["ref"] for p in tabs.app._dashboard_catalog(rana, space=tabs.fair)["pictures"]}
    with pytest.raises(Invalid) as no:   # nor may they put it on a view of theirs, and it is refused in the words of one that is not there
        hub.save_view(rana, json.dumps({"id": "mine", "title": "Mine", "widget": [{"kind": "picture", "picture": ref}]}), space=tabs.fair)
    with pytest.raises(Invalid) as none:
        hub.save_view(rana, json.dumps({"id": "mine", "title": "Mine", "widget": [{"kind": "picture", "picture": "Plan/none"}]}), space=tabs.fair)
    assert no.value.problems == none.value.problems
    assert [f(f"/records/{ref}/tab", "rana")[0] for f in (lambda *a: get(tabs.app, *a), lambda *a: post(tabs.app, *a, name="Mine", space=tabs.fair))] == [403, 403]


def test_the_dialog_offers_each_space_that_holds_or_lists_it_and_has_it_as_no_tab_yet(tabs):
    hub, amara, ref = tabs.hub, M(tabs.hub, "amara"), tabs.picture()
    choice = lambda: re.findall(r'<option value="([^"]*)"', page(tabs.app, f"/records/{ref}/tab", "amara"))  # noqa: E731
    links = lambda who="amara": re.findall(r'<a href="([^"]+)"(?: data-modal)?>(Open its tab[^<]*|Show as a tab…)</a>', page(tabs.app, f"/records/{ref}", who))  # noqa: E731
    mine, there, more = (f"/records/{tabs.website}?tab=view-written#tabs", "Open its tab"), (f"/records/{tabs.fair}?tab=view-at-the-fair#tabs", "Open its tab in Spring fair"), \
        (f"/records/{ref}/tab", "Show as a tab…")
    assert choice() == [] and "still draws from where it is kept" not in page(tabs.app, f"/records/{ref}/tab", "amara")   # one space: nothing to choose
    hub.add_to_space(amara, ref, tabs.fair)
    assert "<label>Space <select" in page(tabs.app, f"/records/{ref}/tab", "amara")   # its type's own word
    assert choice() == ["", tabs.website, tabs.fair] and "still draws from where it is kept" in page(tabs.app, f"/records/{ref}/tab", "amara")
    code, said = post(tabs.app, f"/records/{ref}/tab", "amara", name="Kept as sent")
    assert code == 422 and "Choose a space that holds or lists the picture" in said and 'value="Kept as sent"' in said
    assert tabs.tab(ref, name="At the fair", space=tabs.fair)[0] == 303
    assert links() == [there, more] and links("liam") == [there] and choice() == []
    assert [tabs.tab(ref, name="Again", space=tabs.fair)[0], tabs.tab(ref)[0]] == [303, 303]   # sent twice, and the other one
    assert links() == links("liam") == [mine, there] and tabs.own("amara", tabs.fair) == ["at-the-fair"]


def test_a_picture_s_menu_names_no_space_that_its_reader_may_not_open(tabs):
    hub, amara, ref = tabs.hub, M(tabs.hub, "amara"), tabs.picture()
    shut = private(hub, tabs.make("Space", **hub.space_defaults("Space"), name="Quiet plans"), ["amara"])
    hub.add_to_space(amara, ref, shut)
    assert tabs.tab(ref, name="Between us", space=shut)[0] == 303
    seen = {who: page(tabs.app, f"/records/{ref}", who) for who in ("amara", "liam")}
    assert {who: ("Open its tab in Quiet plans" in text, "Quiet plans" in text, "between-us" in text) for who, text in seen.items()} == {
        "amara": (True, True, True), "liam": (False, False, False)}


def test_the_editor_of_a_space_s_view_offers_the_pictures_it_lists(tabs):
    ref, other = tabs.picture(), tabs.picture()
    tabs.hub.add_to_space(M(tabs.hub, "amara"), ref, tabs.fair)
    offered = tabs.app._dashboard_catalog(M(tabs.hub, "amara"), space=tabs.fair)["pictures"]
    assert [p["ref"] for p in offered] == [ref] and other != ref


def test_the_list_of_views_names_one_that_nobody_is_shown_to_whoever_may_read_its_record(tabs):
    ref = tabs.picture(kind="Sketch")
    tabs.tab(ref)
    row = {who: re.search(r'<a href="([^"]+)">Written</a>', page(tabs.app, "/records/View", who)) for who in ("amara", "liam", "rana", "jo")}
    def may(who):
        try:
            return bool(tabs.hub.read_record(M(tabs.hub, who), "View/written"))
        except (Denied, NotFound):
            return False
    assert {who: m and m[1] for who, m in row.items()} == {who: "/records/View/written" if may(who) else None for who in row} and may("amara")
    tabs.hub.delete_record(M(tabs.hub, "amara"), ref, "Not needed")
    assert tabs.own("amara", tabs.website) == []
    assert '<a href="/records/View/written">Written</a>' in page(tabs.app, "/records/View", "amara")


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


# ------------------------------------------------------------------ what a view's text tells of a picture that its reader may not open
SAID = "a picture that is not open to you"


@pytest.fixture
def shut(tabs):
    """A tab of the Website with a Sketch, which Rana, who may edit the space, may not open, between two texts of her own; and the same picture
    on a view of the whole organization, which every reader may open. ``tabs.ref``: the picture."""
    tabs.ref = tabs.picture(kind="Sketch")
    for n in range(6):
        tabs.hub.update_record(M(tabs.hub, "amara"), tabs.ref, {"title": f"What is written, {n}"})
    links = [{"kind": "links", "title": t, "links": [{"label": t, "href": "/"}]} for t in ("Before", "After")]
    shown = {"kind": "picture", "title": "Our secret plan", "picture": tabs.ref, "version": 7}
    for vid, space in (("mixed", tabs.website), ("whole", None)):
        tabs.hub.save_view(M(tabs.hub, "amara"), json.dumps({"id": vid, "title": "Mixed", "widget": [links[0], shown, links[1]]}), space=space)
    tabs.shown = shown
    return tabs


def tells(text: str, tabs) -> list[str]:
    """What a text gives away of the picture."""
    rid = tabs.ref.partition("/")[2]
    return [x for x in (tabs.ref, rid, "Our secret plan") if x in text] + re.findall(r'(?:"|&quot;)version(?:"|&quot;): ?7\b', text)


def held(tabs, vid="mixed") -> list[dict]:
    return tabs.hub.records.read("View", vid)["widgets"]


def test_every_way_to_a_view_s_text_leaves_out_which_picture_it_is(shut):
    hub, tid = shut.hub, shut.hub.view_type()
    hub.save_view(M(hub, "amara"), json.dumps({"id": "whole", "title": "Whole", "widget": [shut.shown]}))   # a second version, and the first in its history
    ways = {
        "its text": lambda who: page(shut.app, "/define/views/whole", who),
        "its record": lambda who: page(shut.app, "/records/View/mixed", who),
        "its history": lambda who: page(shut.app, "/records/View/mixed?tab=history", who) + page(shut.app, "/records/View/whole?tab=history", who),
        "a version of it": lambda who: get(shut.app, "/records/View/whole/revisions/1", who)[1],
        "as it was handed out": lambda who: json.dumps([hub.read_record(M(hub, who), f"{tid}/{v}") for v in ("mixed", "whole")]),
        "its versions": lambda who: json.dumps(hub.record_history(M(hub, who), f"{tid}/whole"), default=str),
        "the chat's": lambda who: json.dumps([mcp_setup.run(hub, M(hub, who), "setup_read", {"kind": "view", "id": "whole", **v}) for v in ({}, {"version": 1})]),
        "the editor's": lambda who: "".join(page(shut.app, f"/define/views/mixed/edit{q}", who) for q in ("", "?as=json"))}
    for way, read in ways.items():
        assert tells(read("rana"), shut) == [], way
    for way in ("its text", "as it was handed out", "its versions", "the chat's", "the editor's"):
        assert SAID in ways[way]("rana"), way
        assert shut.ref in ways[way]("amara") and SAID not in ways[way]("amara"), way
    with pytest.raises(Invalid) as no:
        hub.view_file(M(hub, "rana"), "mixed")
    assert no.value.problems == [f"widget 2: it shows {SAID}, which is one record here"]
    with pytest.raises(Invalid) as no:
        hub.view_file(M(hub, "amara"), "mixed")
    assert shut.ref in no.value.problems[0]


def test_no_address_of_its_record_tells_it_either(shut):
    """Every way the site hands a record out: to whoever may open the picture some of them say which it is, to Rana none."""
    ends = ("", "/history.csv", "/history", "/activity", "/changes", "/journey", "/revisions/1", "/links", "/trace", "/signatures", "/$everything",
            "/export?format=json", "/export?format=csv")
    ways = [f"{api}/records/View/{vid}{end}" for api in ("", "/api") for vid in ("mixed", "whole") for end in ends] \
        + ["/records/View", "/records/View/export?format=csv", "/api/records/View/$export?format=csv", "/api/records/View/$export?format=ods"]

    def out(who: str, way: str) -> tuple[int, str]:
        code, _, body = shut.app.handle("GET", way, {"cookie": f"nova_as={who}", "sec-fetch-site": "same-origin"}, b"")
        return code, body.decode("utf-8", "replace") if isinstance(body, bytes) else json.dumps(body, default=str)
    hers = {way: out("rana", way) for way in ways}
    assert {way: said for way, (_, body) in hers.items() if (said := tells(body, shut))} == {}
    assert sum(code == 200 for code, _ in hers.values()) > 10 and any(shut.ref in out("amara", way)[1] for way in ways)


def test_a_picture_stays_on_a_view_that_somebody_changes_who_may_not_open_it(shut):
    hub, rana = shut.hub, M(shut.hub, "rana")
    text = json.loads(hub.view_told(rana, "mixed", hub.view("mixed").source))
    first, closed, last = text["widget"]
    assert closed == {"kind": "picture", "title": SAID, "closed": closed["closed"]} and re.fullmatch("[0-9a-f]{16}", closed["closed"])
    moved = {**closed, "grid": {"x": 6, "y": 0, "w": 6, "h": 5}}
    hub.save_view(rana, json.dumps({**text, "widget": [last, first, moved]}))   # by its text, in another place
    assert held(shut) == [last, first, {**shut.shown, "grid": moved["grid"]}]
    told = hub.read_record(rana, "View/mixed")
    hub.update_record(rana, "View/mixed", {"widgets": [*told["widgets"][2:], first]}, expected_version=told["meta"]["versionId"])   # by its record
    assert held(shut) == [{**shut.shown, "grid": moved["grid"]}, first]
    hub.update_record(rana, "View/mixed", {"widgets": [first]})   # and it is theirs to take off
    assert held(shut) == [first]


def test_the_mark_of_a_picture_opens_nothing_elsewhere_and_nothing_else_of_it_is_changed(shut):
    hub, rana = shut.hub, M(shut.hub, "rana")
    text = json.loads(hub.view_told(rana, "mixed", hub.view("mixed").source))
    closed, before = text["widget"][1], held(shut)
    wrong = [("mixed", {**closed, "title": "Mine"}), ("mixed", {**closed, "version": 2}), ("mixed", {**closed, "closed": "0" * 16}), ("mine", closed), ("mixed", closed, closed)]
    for vid, *widgets in wrong:
        with pytest.raises(Invalid) as no:
            hub.save_view(rana, json.dumps({"id": vid, "title": "Mine", "widget": widgets}), space=None if vid == "mixed" else shut.website)
        assert any(SAID in p for p in no.value.problems), widgets
    assert held(shut) == before and hub.records.read("View", "mine") is None
    with pytest.raises(Invalid) as no:
        hub.copy_view(rana, "mixed", shut.fair)
    assert not tells(" ".join([str(no.value), *no.value.problems]), shut)


def test_the_editor_draws_a_picture_that_is_not_open_as_one_that_stays_and_saves_it_so(shut):
    hub, rana = shut.hub, M(shut.hub, "rana")
    source = hub.view_told(rana, "mixed", hub.view("mixed").source)

    def draft(**body) -> dict:
        code, _, got = shut.app.handle("POST", "/api/views/draft", {"cookie": "nova_as=rana", "sec-fetch-site": "same-origin", "content-type": "application/json"},
                                       json.dumps({**body, "space": shut.website}).encode())
        assert code == 200, got
        return json.loads(got)
    got = draft(source=source)
    assert got["problems"] == [] and "It stays as it is." in got["widgets"][1]["html"]
    drawn = draft(doc=got["doc"])   # what the canvas sends: each widget with its place
    assert drawn["problems"] == [] and not tells(json.dumps([got, drawn]), shut)
    code, _ = post(shut.app, "/define/views/design", "rana", source=drawn["source"], did="mixed", _version=str(hub.view("mixed").version), note="")
    assert code == 303 and [{k: v for k, v in w.items() if k != "grid"} for w in held(shut)][1] == shut.shown and "grid" in held(shut)[1]
    said = mcp_setup.run(hub, rana, "setup_check", {"kind": "view", "id": "mixed", "text": source.replace("Before", "Earlier")})
    assert not said.get("problems") and not tells(json.dumps(said), shut)


def test_a_search_finds_a_view_by_its_title_and_never_by_its_picture(shut):
    found = lambda who, words: {r["id"] for r in shut.hub.search_records(M(shut.hub, who), "View", text=words)}  # noqa: E731
    assert [found(who, "secret") for who in ("rana", "amara")] == [set(), set()]
    assert found("rana", "mixed") == found("amara", "mixed") == {"mixed", "whole"}
