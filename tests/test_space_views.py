"""A space's own views (``nova/view_records.py``, ``nova/web/view_pages.py``, #554): tabs of its page, made and changed by whoever may edit it, seen by whoever
may open it, each listing what is kept in the space at any depth. The spaces are document control's: Manual, open to everyone, and
Hidden plans, a private one of Rana's (the ``spaces`` fixture of tests/test_view_records.py, with a view in each)."""

import html
import json
import re
import urllib.parse
from types import SimpleNamespace

import pytest

from conftest import M, make_doc, off_the_list
from nova import mcp_setup, query, schema
from nova import views as viewmod
from nova.hub import Denied, Invalid, NotFound
from nova.live import live_of
from nova.view_records import ViewRecordsMixin
from nova.web.server import App
from nova.web.view_pages import ViewPages
from dmstree import in_force
from test_view_records import get, own, page, post, spaces, workshop  # noqa: F401 - spaces, workshop: fixtures

pytestmark = pytest.mark.usefixtures("at_a_page")   # who sets a limit does it on a page

TABLE = {"kind": "table", "title": "Here", "type": "Document", "columns": ["title"]}


def save(h, who, space, **doc):
    return h.save_view(M(h, who), json.dumps({"id": "more", "title": "More", "widget": [TABLE], **doc}), space=space)


def rows(h, who, vid) -> list[str]:
    return sorted(h.title(r) for r in viewmod.compute(h, M(h, who), h.view(vid))[0]["rows"])


def tabs(space) -> list[str]:
    return [f"base-space-{layout}-{space.split('/')[1]}" for layout in ("list", "board", "calendar")]


def space_page(app, space, who, tab="") -> str:
    return page(app, f"/records/{space}" + (f"?tab=view-{tab}" if tab else ""), who)


# ------------------------------------------------------------------ what it lists
@pytest.mark.parametrize("widget, where", [
    ({"kind": "table", "type": "Memo"}, "record.kept_in under of"),
    ({"kind": "table", "type": "Memo", "where": "record.a == 1 or record.b == 2"}, "record.kept_in under of and (record.a == 1 or record.b == 2)"),
    ({"kind": "count", "type": "Record"}, "(record.place under of or record.listed == of)")])
def test_each_widget_is_of_what_is_kept_there(widget, where):
    memo = SimpleNamespace(owner={"field": "kept_in", "path": "kept_in"})
    said = ViewRecordsMixin.widget_here(SimpleNamespace(record_type=lambda t: memo), widget)
    assert said == {**widget, "where": where}


def test_it_may_hold_links_alone(spaces):  # noqa: F811
    h, manual, _ = spaces
    links = {"kind": "links", "title": "Where to go", "links": [{"label": "The calendar", "href": "/schedule"}]}
    save(h, "rana", manual, widget=[links])
    assert "The calendar" in space_page(App(h, dev=True), manual, "liam", "more")


def test_it_lists_what_is_kept_in_its_space_at_any_depth_and_nothing_else(spaces):  # noqa: F811
    h, manual, _ = spaces
    rana, at = M(h, "rana"), manual
    for n in range(4):
        at = f"DocumentFolder/{h.create_record(rana, 'DocumentFolder', {'title': f'Level {n}', 'owned_by': {'reference': at}, **({'parent': {'reference': at}} if n else {})})['id']}"
    make_doc(h, rana, {"title": "Far down", "parent": {"reference": at}})
    assert rows(h, "rana", "docs-0") == ["Far down", "In Manual"] and rows(h, "rana", "docs-1") == ["In Hidden plans"]
    save(h, "rana", manual, widget=[{**TABLE, "type": "Record", "columns": ["title", "type"]}])   # of any type
    assert rows(h, "rana", "more") == ["Far down", "In Manual", "Level 0", "Level 1", "Level 2", "Level 3"]
    assert "Manual" not in h.view("more").source and "under" not in h.view("more").source   # it says neither which space, nor how


@pytest.mark.parametrize("doc, why", [
    ({"widget": [{"kind": "table", "source": "items", "title": "Work"}]}, "widget Work: a view of a space lists the records kept in it"),
    ({"widget": [{**TABLE, "title": "Spaces", "type": "SPACE", "columns": []}]}, "space is kept in no space"),
    ({"roles": ["document-author"]}, "they are for no groups of their own"),
    ({"of": "Customer", "widget": [{"kind": "links", "title": "Go to", "links": [{"label": "Documents", "href": "/records/Document"}]}]},
     "not on every record of a type")])
def test_what_a_view_of_a_space_can_t_hold_is_said(spaces, doc, why):  # noqa: F811
    h, manual, _ = spaces
    doc = json.loads(json.dumps(doc).replace("SPACE", manual.split("/")[0]))
    with pytest.raises(Invalid) as no:
        save(h, "rana", manual, **doc)
    assert why in " ".join(no.value.problems) and h.view("more") is None


def test_a_tab_of_a_space_with_a_limit_is_there_for_whoever_is_on_it_alone(spaces):  # noqa: F811
    h, manual, _ = spaces
    rana, app = M(h, "rana"), App(h, dev=True)
    save(h, "rana", manual)
    first = h.views_of_space(rana, manual)[0]
    h.save_view(rana, first.source, space=manual)   # the space's own in the place of its List
    seen = lambda who: {v.id for v in h.views_of_space(M(h, who), manual)}   # noqa: E731
    assert {"more", first.id} <= seen("rana") & seen("liam")
    for vid in ("more", first.id):
        h.set_limit(rana, h.view_ref(vid), "see", people=["rana"])
    assert {"more", first.id} <= seen("rana") and not {"more", first.id} & seen("liam") and seen("liam")   # no other List in its place
    assert get(app, "/views/more", "liam")[0] == 404 and "view-more" not in space_page(app, manual, "liam") and "view-more" in space_page(app, manual, "rana")


def test_whoever_may_edit_the_space_limits_its_views_whatever_the_lists_say(spaces):  # noqa: F811
    h, manual, _ = spaces
    save(h, "rana", manual)
    asked = h.propose_access(M(h, "rana"), ("scheme", "views"), {"edit": [M(h, "liam")["roles"][0]]})
    h.approve_policy(M(h, "amara"), asked["kind"], asked["key"], asked["version"])
    rana, liam = M(h, "rana"), M(h, "liam")
    assert h.can(liam, "editor", "scheme:views") and not h.can(rana, "editor", "scheme:views")
    assert h.may(rana, "limit", "View/more") and not h.may(liam, "limit", "View/more")


# ------------------------------------------------------------------ made, changed, moved, copied, deleted
def test_a_search_is_saved_as_a_tab_of_a_space_with_no_approval(spaces):  # noqa: F811
    h, manual, hidden = spaces
    rana, app = M(h, "rana"), App(h, dev=True)
    make_doc(h, rana, {"title": "Older", "owned_by": {"reference": manual}})
    q = 'type = Document AND text ~ "older" ORDER BY title DESC'
    found = page(app, "/search/advanced?" + urllib.parse.urlencode({"q": q, "cols": "updated"}), "rana")
    assert "Save as a view" in found and re.search(rf'<option value="{manual}"[^>]*>Manual</option>', found)
    code, _ = post(app, "/views/from-search", "rana", q=q, cols="updated", name="Oh, these", space=manual)
    [v] = [v for v in h.views_of_space(rana, manual) if v.title == "Oh, these"]
    assert code == 303 and v.id == "oh-these" and [c["path"] for c in v.widgets[0]["columns"]] == ["title", "state", "updated"]
    said = space_page(app, manual, "liam", v.id)   # whoever may open the space sees it at once
    assert rows(h, "liam", v.id) == ["Older"] and "Older" in said and "In Hidden plans" not in said and "Some records may not be shown." in said
    assert "Oh, these" not in space_page(app, hidden, "rana")
    save(h, "rana", manual, id="both", widget=[{**TABLE, "type": "Record", "query": 'type = Document ORDER BY title'}])
    assert [h.title(r) for r in viewmod.compute(h, rana, h.view("both"))[0]["rows"]] == ["In Manual", "Older"]   # (what changed last is "Older")


def test_a_search_saved_as_a_view_keeps_the_columns_it_showed(spaces):  # noqa: F811
    """With no columns chosen they are those of the type's own list: the view has them too."""
    h, manual, _ = spaces
    rana, app = M(h, "rana"), App(h, dev=True)
    found = page(app, "/search/advanced?" + urllib.parse.urlencode({"q": "type = Document"}), "rana")
    cols = html.unescape(re.search(r'action="/views/from-search".*?name="cols" value="([^"]*)"', found, re.S)[1])
    shown = [c.name for c in query.columns_of(h, rana, h.record_type("Document"))]
    assert shown and cols.split(",") == shown
    assert post(app, "/views/from-search", "rana", q="type = Document", cols=cols, name="As found", space=manual)[0] == 303
    assert [c["path"] for c in h.view("as-found").widgets[0]["columns"]] == ["title", "state", *(c for c in shown if c not in ("title", "state"))]


def test_the_editor_offers_only_types_that_the_space_holds(spaces):  # noqa: F811
    h, manual, _ = spaces
    app = App(h, dev=True)
    offered = lambda space: {t["id"] for t in app._dashboard_catalog(M(h, "rana"), space)["types"]}  # noqa: E731
    here, all_of_them = offered(manual), offered(None)
    assert {"Document", "DocumentFolder", "Record"} <= here
    assert {"Customer", "BlockDefinition", "Space", "View"} <= all_of_them and not {"Customer", "BlockDefinition", "Space", "View"} & here
    assert '"/records/Customer"' in page(app, f"/define/views/new?space={urllib.parse.quote(manual, safe='')}", "rana")   # (a link there may still lead to any list)


def test_a_reader_has_no_way_to_make_or_change_one(spaces):  # noqa: F811
    h, manual, _ = spaces
    app, seen = App(h, dev=True), {}
    for who in ("rana", "liam"):
        seen[who] = space_page(app, manual, who, "docs-0")
        assert ("New view</a>" in seen[who], "Change this view" in seen[who], ">Delete</a>" in seen[who]) == ((who == "rana"),) * 3
    new = f"/define/views/new?space={manual.replace('/', '%2F')}"
    assert get(app, new, "rana")[0] == 200 and get(app, new, "liam")[0] == 404
    before = h.db.records.count({"type": "View"})
    assert post(app, "/views/docs-0/copy", "liam", space=manual)[0] == 403
    assert post(app, "/views/from-search", "liam", q="type = Document", name="Mine", space=manual)[0] == 403
    assert post(app, "/define/views/design", "liam", source=json.dumps({"id": "mine", "title": "Mine", "widget": [TABLE]}), space=manual)[0] == 403
    save(h, "rana", manual)
    assert post(app, "/views/more/earlier", "liam")[0] == 403 and h.db.records.count({"type": "View"}) == before + 1


def test_a_space_that_is_closed_to_someone_answers_them_as_one_that_is_not_there(spaces):  # noqa: F811
    h, _, hidden = spaces
    app, none, said = App(h, dev=True), f"{hidden.split('/')[0]}/none", []
    for space in (hidden, none):
        asked = {"source": json.dumps({"id": "mine", "title": "Mine", "widget": [TABLE]}), "space": space}
        said.append([(code, body.replace(space, "").replace(urllib.parse.quote(space, safe=""), "")) for code, body in (
            get(app, f"/define/views/new?space={urllib.parse.quote(space, safe='')}", "liam"), post(app, "/define/views/design", "liam", **asked),
            post(app, "/views/from-search", "liam", q="type = Document", name="Mine", space=space), post(app, "/views/docs-0/copy", "liam", space=space))])
    assert said[0] == said[1] and all(code >= 400 for code, _ in said[0])


def test_two_people_changing_one_at_once_lose_nothing(spaces):  # noqa: F811
    h, manual, _ = spaces
    app, asked = App(h, dev=True), {"did": "docs-0", "_version": "1", "note": ""}
    text = json.loads(h.view("docs-0").source)
    editor = page(app, "/define/views/docs-0/edit", "rana")
    assert 'name="_version" value="1"' in editor and f'data-space="{manual}"' in editor
    assert post(app, "/define/views/design", "rana", source=json.dumps({**text, "title": "First"}), **asked)[0] == 303
    code, said = post(app, "/define/views/design", "rana", source=json.dumps({**text, "title": "Second"}), **asked)
    assert code == 409 and "Second" in said and h.view("docs-0").title == "First" and h.view("docs-0").space == manual


def test_who_makes_none_for_the_organization_is_asked_for_a_space(spaces):  # noqa: F811
    h, manual, hidden = spaces
    h.set_roles(M(h, "rana"), "sam", ["document-controller", "agent-sponsor"])
    app, words = App(h, dev=True), "views for the whole organization: the Create list of the type View says who. You may make one in a space you may edit."
    offered = lambda text: re.findall(r'<option value="([^"]+)"', text.split('id="view-where"')[1].split("</form>")[0])  # noqa: E731
    assert 'href="/define/views/new"' in page(app, "/records/View", "sam") and "/define/views/from-file" not in page(app, "/records/View", "sam")
    asked = page(app, "/define/views/new", "sam")
    assert words in html.unescape(asked) and manual in offered(asked) and hidden not in offered(asked)
    assert 'id="dash-editor"' not in asked and 'id="dash-editor"' in page(app, f"/define/views/new?space={manual}", "sam")
    assert 'id="view-where"' not in page(app, "/define/views/new", "rana")   # a policy owner goes on to the editor
    assert get(app, "/define/views/new", "liam")[0] == 403 and 'href="/define/views/new"' not in page(app, "/records/View", "liam")
    code, said = post(app, "/define/views/propose", "sam", source=json.dumps({"id": "whole", "title": "Whole", "widget": [TABLE]}))
    assert code == 403 and words[:-1] in html.unescape(said) and h.view("whole") is None
    asked = h.propose_access(M(h, "rana"), ("scheme", h.record_type("View").data_class), {"create": ["workshop-assistant"]})
    h.approve_policy(M(h, "amara"), asked["kind"], asked["key"], asked["version"])
    asked = page(app, "/define/views/new", "rana")   # a policy owner whom the list no longer names is asked the same
    assert words in html.unescape(asked) and {manual, hidden} <= set(offered(asked)) and 'id="dash-editor"' not in asked


def test_the_tabs_are_put_in_another_order(spaces):  # noqa: F811
    h, manual, _ = spaces
    rana, app = M(h, "rana"), App(h, dev=True)
    for n in ("a", "b"):
        save(h, "rana", manual, id=n, title=f"More {n}")
    order = lambda: [v.id for v in own(h, "rana", manual)]  # noqa: E731
    assert order() == ["docs-0", "a", "b"]
    assert post(app, "/views/b/earlier", "rana")[0] == 303 and order() == ["docs-0", "b", "a"]
    assert post(app, "/views/docs-0/later", "rana")[0] == 303 and order() == ["b", "docs-0", "a"]
    assert re.findall(r'\?tab=view-([\w-]+)#tabs', space_page(app, manual, "liam")) == [*tabs(manual), "b", "docs-0", "a"]


def test_a_copy_in_another_space_is_of_that_space(spaces):  # noqa: F811
    h, manual, hidden = spaces
    out = h.copy_view(M(h, "rana"), "docs-0", hidden)
    vid = out["view_id"]
    assert "docs-0" not in vid and rows(h, "rana", vid) == ["In Hidden plans"] and rows(h, "rana", "docs-0") == ["In Manual"]   # (its id is of its title)
    with pytest.raises(NotFound):   # one they are told nothing of
        h.copy_view(M(h, "liam"), "docs-1", manual)


def test_a_copy_has_no_limit_of_the_view_it_was_made_from_and_links_to_that_for_whoever_may_open_it(spaces):  # noqa: F811
    h, manual, hidden = spaces
    rana, app, raw = M(h, "rana"), App(h, dev=True), lambda r: h.records.read(*r.split("/", 1))   # noqa: E731
    save(h, "rana", hidden, id="winter", title="Before winter", summary="What is left to do")
    copy = h.copy_view(rana, "winter", manual)
    again = h.copy_view(rana, copy["view_id"], hidden)
    assert schema.ref_of(raw(copy["ref"])["made_from"]) == "View/winter" and schema.ref_of(raw(again["ref"])["made_from"]) == copy["ref"]
    assert raw(copy["ref"])["widgets"] == raw("View/winter")["widgets"] and h.title(raw(copy["ref"])) == "Before winter"
    save(h, "rana", manual, id="mine")
    h.set_limit(rana, "View/mine", "see", people=["rana"])
    of_mine = h.copy_view(rana, "mine", manual)
    assert not h.db.records.get(of_mine["ref"]).get("limits") and of_mine["view_id"] in {v.id for v in h.views_of_space(M(h, "liam"), manual)}
    # on its tab and in its record's Details, for whoever may open the first
    for vid, ref, first in ((copy["view_id"], copy["ref"], "View/winter"), (of_mine["view_id"], of_mine["ref"], "View/mine")):
        link = f'<span class="key">{h.key_of(first)}</span> <a href="/records/{first}">'
        assert f"Copied from {link}" in space_page(app, manual, "rana", vid) and f"<th>Copied from</th><td>{link}" in page(app, f"/records/{ref}", "rana")
        for said in (space_page(app, manual, "liam", vid), page(app, f"/records/{ref}", "liam"), page(app, f"/records/{ref}?tab=history", "liam"),
                     json.dumps(h.read_record(M(h, "liam"), ref), default=str)):
            assert first not in said and "Copied from" not in said and "Hidden plans" not in said
        assert f">copy</span> <span class=\"key\">{h.key_of(ref)}</span> <a href=\"/records/{ref}\">" in page(app, f"/records/{first}?tab=links", "rana")
    # changed since, it says so still; its text and its file say nothing of it
    h.save_view(rana, h.view(copy["view_id"]).source.replace("Before winter", "Before spring"))
    assert schema.ref_of(raw(copy["ref"])["made_from"]) == "View/winter" and "View/winter" not in h.view_file(rana, copy["view_id"]) and "made_from" not in h.view_file(rana, copy["view_id"])
    h.delete_record(rana, "View/winter", "Done")
    assert "Before winter</a> <span class=\"muted\">(deleted)</span>" in space_page(app, manual, "rana", copy["view_id"])


def test_a_deleted_space_takes_its_views_out_of_sight_and_brings_them_back(spaces):  # noqa: F811
    h, manual, _ = spaces
    rana, app = M(h, "rana"), App(h, dev=True)
    kind = manual.split("/")[0]
    ref = f"{kind}/{h.create_record(rana, kind, {**h.space_defaults(kind), 'name': 'For now'})['id']}"
    save(h, "rana", ref)
    h.delete_record(rana, ref, "No longer needed")
    assert "view-more" not in space_page(app, ref, "rana") and "Change this view" not in space_page(app, ref, "rana")
    h.restore_record(rana, ref)
    assert "view-more" in space_page(app, ref, "rana")


# ------------------------------------------------------------------ in no list and no total of what the space holds
def test_a_space_s_views_are_not_among_what_it_holds(spaces):  # noqa: F811
    h, manual, _ = spaces
    rana, app, kind = M(h, "rana"), App(h, dev=True), manual.split("/")[0]
    space, count = h.records.read(*manual.split("/", 1)), lambda: app._links_count(rana, h.record_type(kind), space, manual)
    before = count(), h.outline(rana, kind)
    save(h, "rana", manual)
    assert (count(), h.outline(rana, kind)) == before and not [x for x in h.linked(rana, manual) if x["ref"].startswith("View/")]
    assert "View" not in h.outline_kinds(kind)
    said = page(app, "/records/View", "liam")
    assert "Documents of Manual" in said and f'<td><a href="/records/{manual}">Manual</a></td>' in said and "Hidden" not in said


# ------------------------------------------------------------------ a search in a widget, for each who opens it
def test_a_search_in_a_view_says_nothing_of_a_type_its_reader_may_not_read(spaces, monkeypatch):  # noqa: F811
    from nova import any_record, views_access
    h, manual, _ = spaces
    kind = manual.split("/")[0]
    rana = M(h, "rana")
    w = {"kind": "table", "source": "records", "type": schema.ROOT, "limit": 5, "columns": []}
    found = lambda q: any_record.found(h, rana, {**w, "query": q}, None, views_access.seen_by(h, rana, w), limit=5)[1:]  # noqa: E731
    both, one = f'type in (Document, {kind}) ORDER BY updated', 'type = Document AND status != released ORDER BY number'
    docs, held = (len(h.search_records(rana, t, limit=None)) for t in ("Document", kind))
    assert found(one) == (2, None) and found(both) == (docs + held, None) and docs > 1 and held > 1
    off_the_list(h, monkeypatch, ("Document",))
    assert found(one) == (0, None) and found(both) == (held, None)


@pytest.mark.parametrize("widget, why", [
    ({"query": "type = Nothing"}, "there is no record type 'Nothing'"), ({"query": "type = "}, "query: "),
    ({"query": "type = Document", "columns": ["nothing"]}, "has no column 'nothing'"),
    ({"query": "type = Document", "sort": "updated"}, "ordered by the search itself"), ({"query": "type = Document", "type": "Document"}, "query is an advanced search")])
def test_a_search_that_can_t_be_used_is_said_when_the_view_is_saved(spaces, widget, why):  # noqa: F811
    h, manual, _ = spaces
    with pytest.raises(Invalid) as no:
        save(h, "rana", manual, widget=[{"kind": "table", "title": "Found", "type": "Record", **widget}])
    assert why in " ".join(no.value.problems)


# ------------------------------------------------------------------ as a board, and as a calendar
def _type(**days):
    return schema.parse(json.dumps({"id": "Task", "key": "TSK", "label": "Task", "plural": "Tasks", "scheme": "work", "title": "{name}", "field": [
        {"name": "name", "type": "string"}, *({"name": n, "type": t} for n, t in days.items())]}))


def test_a_calendar_of_a_search_may_be_by_a_date_each_of_its_types_has():
    from nova.any_record import own_days
    a, b = _type(starts="date", seen="datetime", ends="date", updated="date", due="date"), _type(ends="date", starts="string", due="date")
    assert own_days([a]) == ["starts", "ends"] and own_days([a, b]) == ["ends"] and own_days([a, None]) == own_days([]) == []   # (due is every record's)


def test_a_calendar_saved_from_a_search_is_by_the_day_each_is_due_when_every_type_says_one():
    from dataclasses import replace
    said = {t: replace(_type(ends="date", due="date"), id=t, due=due) for t, due in (("Task", "due"), ("Errand", "ends"), ("Note", None))}
    hub = SimpleNamespace(record_type=said.get, record_types=lambda: said)
    day = lambda q: ViewPages._day_of_search(SimpleNamespace(hub=hub), None, q)   # noqa: E731
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr("nova.visibility.hidden_keys", lambda hub, me, t: {"due"} if t == "Note" else set())
        assert day("type in (Task, Errand)") == "due" and day("type in (Task, Note)") == "ends" and day('text ~ "slab"') == "updated"


def test_a_search_is_saved_as_a_board_or_a_calendar(spaces, monkeypatch):  # noqa: F811
    from datetime import datetime, timezone

    from nova import clock
    h, manual, _ = spaces
    rana, app = M(h, "rana"), App(h, dev=True)
    monkeypatch.setattr(clock, "real", lambda: datetime(2026, 12, 11, 15, 0, tzinfo=timezone.utc))
    for name, day in (("In December", "2026-12-24"), ("Next spring", "2027-04-02")):
        ref = f"Document/{make_doc(h, rana, {'title': name, 'owned_by': {'reference': manual}})['id']}"
        h.db.records.update({"_id": ref}, {"$set": {"data.effective": day}})   # (only its workflow sets it)
    for kind in ("board", "calendar"):
        assert post(app, "/views/from-search", "rana", **{"q": "type = document ORDER BY title", "name": f"As a {kind}", "as": kind, "space": manual})[0] == 303
    board, month = (viewmod.compute(h, rana, h.view(f"as-a-{kind}"))[0] for kind in ("board", "calendar"))
    assert sorted(h.title(r) for r in board["groups"]["todo"]) == ["In December", "In Manual", "Next spring"] and board["total"] == 3
    assert month["date"] == "effective" and month["total"] == 1
    assert {d: [h.title(r) for r in rs] for d, rs in month["days"].items()} == {"2026-12-24": ["In December"]}
    assert "In December" in space_page(app, manual, "liam", "as-a-calendar")


# ------------------------------------------------------------------ the three every space has
def test_every_space_opens_with_a_list_a_board_and_a_calendar_of_all_it_holds(spaces, monkeypatch):  # noqa: F811
    from datetime import datetime, timezone

    from nova import clock
    h, manual, hidden = spaces
    monkeypatch.setattr(clock, "real", lambda: datetime(2031, 5, 14, 15, 0, tzinfo=timezone.utc))
    make_doc(h, M(h, "rana"), {"title": "Of today", "owned_by": {"reference": manual}})
    in_force(h, {"id": "DatedDocument", "label": "Dated document", "extends": "Document", "due": "wanted",
                 "field": [{"name": "wanted", "label": "Wanted by", "type": "date"}]})
    h.create_record(M(h, "rana"), "DatedDocument", {"title": "Wanted", "keeper": "rana", "wanted": "2031-05-20", "owned_by": {"reference": manual}}, start_workflow=False)
    liam, app, n = M(h, "liam"), App(h, dev=True), h.db.records.count({"type": "View"})
    kind = manual.split("/")[0]
    new = f"{kind}/{h.create_record(M(h, 'rana'), kind, {**h.space_defaults(kind), 'name': 'Website'})['id']}"
    assert [(v.id, v.title) for v in h.views_of_space(liam, new)] == list(zip(tabs(new), ("List", "Board", "Calendar")))
    listed, board, month = (viewmod.compute(h, liam, v)[0] for v in h.views_of_space(liam, manual)[:3])
    for d in (listed["rows"], board["groups"]["todo"]):
        assert sorted(h.title(r) for r in d) == ["In Manual", "Of today", "Wanted"]
    assert {d: [h.title(r) for r in rs] for d, rs in month["days"].items()} == {"2031-05-20": ["Wanted"]} and month["undated"] == 2
    assert "2 with no date." in space_page(app, manual, "liam", tabs(manual)[2])
    said = space_page(app, manual, "liam", tabs(manual)[0])
    assert "In Manual" in said and "History and comments" not in said and "Change this view" not in said
    assert [c["label"] for c in listed["columns"]] == ["Name", "Type", "Status", "Assignee", "Due", "Last changed"]
    (wanted,) = [r for r in board["groups"]["todo"] if h.title(r) == "Wanted"]
    for d in (listed, board):   # who has each and when it is due are said in the list and on its card
        assert [d["value"](wanted, p) for p in ("assignee", "due")] == [M(h, "rana")["name"], "2031-05-20"]
    card = space_page(app, manual, "liam", tabs(manual)[1]).split("Wanted</div>", 1)[1].split("</div>", 1)[0]
    assert M(h, "rana")["name"] in card and "2031-05-20" in card
    assert h.db.records.count({"type": "View"}) == n   # nothing is stored
    gone, none = (get(app, f"/views/{tabs(s)[0]}", "liam") for s in (hidden, f"{kind}/none"))
    assert gone[0] == none[0] == 404 and gone[1].replace(hidden.split("/")[1], "none") == none[1]
    assert not {v.id for v in h.views_for(liam)} & {*tabs(manual), *tabs(hidden)}


def test_a_changed_one_takes_the_place_of_its_own_only(spaces):  # noqa: F811
    h, manual, hidden = spaces
    app, (first, *rest) = App(h, dev=True), tabs(manual)
    asked = {"did": first, "_version": "0", "note": "Documents alone"}
    assert 'name="_version" value="0"' in page(app, f"/define/views/{first}/edit", "rana")
    text = {**json.loads(h.view(first).source), "title": "Papers", "widget": [TABLE]}
    assert post(app, "/define/views/design", "liam", source=json.dumps(text), **asked)[0] == 403
    assert post(app, "/define/views/design", "rana", source=json.dumps(text), **asked)[0] == 303
    assert [(v.id, v.title) for v in h.views_of_space(M(h, "liam"), manual)][:3] == [(first, "Papers"), (rest[0], "Board"), (rest[1], "Calendar")]
    assert [v.title for v in h.views_of_space(M(h, "rana"), hidden)][:3] == ["List", "Board", "Calendar"]
    code, _ = post(app, "/define/views/design", "rana", source=json.dumps({**text, "title": "Mine"}), **asked)   # opened before it was changed
    assert code == 409 and h.view(first).title == "Papers"
    said = space_page(app, manual, "rana", first)
    assert "Move left" not in said and "Move right" not in said and ">Delete</a>" not in said and "History and comments" in said
    live_of(h).restore(M(h, "rana"), h.view(first).ref, 1)   # the first version is Nova's own
    assert h.view(first).title == "List" and h.view(first).widgets[0]["type"] == "Record"


def test_the_id_of_one_is_of_its_space_alone(spaces):  # noqa: F811
    h, manual, hidden = spaces
    h.set_roles(M(h, "rana"), "sam", ["document-controller", "agent-sponsor"])
    said = []
    for who, vid, space in (("rana", tabs(hidden)[0], manual), ("sam", tabs(hidden)[0], manual), ("sam", "base-space-list-none", manual)):   # sam may not open it
        with pytest.raises(Invalid) as no:
            save(h, who, space, id=vid)
        said.append(" ".join(no.value.problems).replace(vid, "it"))
    assert said == ["id: it is kept for a tab of one space"] * 3
    out = h.copy_view(M(h, "rana"), tabs(manual)[0], hidden)
    assert out["view_id"] == "list" and h.view("list").space == hidden
    assert json.loads(h.view_file(M(h, "rana"), tabs(manual)[1]))["id"] == "board"


def test_a_refused_save_of_a_new_one_opens_the_editor_again_for_the_same_space(spaces):  # noqa: F811
    """Sam makes views in a space and none for the whole organization: what is wrong is said over what was written, in both editors."""
    h, manual, _ = spaces
    h.set_roles(M(h, "rana"), "sam", ["document-controller", "agent-sponsor"])
    app, space = App(h, dev=True), f'name="space" value="{manual}"'
    bad = json.dumps({"id": "more", "title": "More", "widget": [{**TABLE, "columns": ["nothing"]}]})
    for path in ("/define/views/design", "/define/views/propose"):
        code, said = post(app, path, "sam", source=bad, space=manual)
        assert code == 422 and "It was not saved" in said and space in said and "nothing" in said
    code, said = post(app, "/define/views/design-from-text", "sam", source=bad, space=manual)   # from the text to the canvas
    assert code == 200 and space in said and 'id="dash-editor"' in said
    code, said = post(app, "/define/views/design", "liam", source=bad, space=manual)   # who only reads the space is told who may
    assert code == 403 and "is made and changed by those who may edit the space" in said


def test_the_text_of_one_is_checked_as_it_stands_in_its_space(spaces):  # noqa: F811
    h, manual, _ = spaces
    app, vid = App(h, dev=True), tabs(manual)[0]
    said = page(app, f"/define/views/{vid}/edit?as=toml", "rana")
    at = html.unescape(re.search(r'data-check="([^"]+)"', said)[1])
    assert "Nova accepts this." in said and at == f"/api/define/views/check?space={urllib.parse.quote(manual, safe='')}"
    head = {"cookie": "nova_as=rana", "sec-fetch-site": "same-origin", "content-type": "application/json"}
    checked = [json.loads(app.handle("POST", path, head, json.dumps({"source": h.view(vid).source}).encode())[2])["ok"] for path in (at, at.partition("?")[0])]
    assert checked == [True, False]   # (its box adds whatever kinds the space keeps: not in a view of the whole organization)


def test_a_chart_and_a_board_by_where_each_is_kept_name_the_places(spaces):  # noqa: F811
    h, manual, hidden = spaces
    app = App(h, dev=True)
    save(h, "rana", None, widget=[{"kind": kind, "title": kind, "type": "Document", "group_by": "owned_by"} for kind in ("chart", "board")])
    for who, seen in (("rana", {"Hidden plans": hidden, "Manual": manual}), ("liam", {"Manual": manual})):
        chart, board = viewmod.compute(h, M(h, who), h.view("more"))
        assert {k: n for k, n in chart["counts"].items() if k in ("Manual", "Hidden plans")} == dict.fromkeys(seen, 1)
        assert not any("/" in k for k in [*chart["counts"], *board["group_names"].values()])   # no address
        assert {n: ref for ref, k in board["group_names"].items() if (n := k.partition(" ")[2]) in ("Manual", "Hidden plans")} == seen   # after its key
        titles = [board["group_names"][ref].casefold() for ref in board["groups"] if ref != "none"]
        assert titles == sorted(titles)
        said = page(app, "/views/more", who)
        assert all(said.count(name) > 1 for name in seen) and f">{manual}<" not in said and f">{hidden}<" not in said and ("Hidden" in said) == (who == "rana")


def test_what_differs_between_two_versions_is_shown_and_the_older_is_put_back(spaces):  # noqa: F811
    """A view's record has no row for its widgets: the page that compares two versions shows them as the view's text has them."""
    h, manual, _ = spaces
    app = App(h, dev=True)
    save(h, "rana", manual)
    save(h, "rana", manual, widget=[{**TABLE, "title": "There"}])
    said = html.unescape(page(app, "/records/View/more/compare?a=1&b=2", "rana"))
    assert re.search(r'<span class="del">-\s+"title": "Here",</span>\n<span class="add">\+\s+"title": "There",</span>', said)
    assert "say the same" not in said and "Put back what version 1 says" in said
    assert "say the same" in page(app, "/records/View/more/compare?a=2&b=2", "rana")
    assert post(app, "/records/View/more/restore", "rana", version="1")[0] == 303
    assert h.view("more").widgets[0]["title"] == "Here" and h.view("more").version == 3


def test_the_list_every_space_has_keeps_the_box_that_adds_when_it_is_changed_or_read_in(spaces):  # noqa: F811
    """Its box adds whatever kinds the space keeps, which only a view of a space can ask: the text is checked as it stands in one."""
    h, manual, hidden = spaces
    rana, app, vid = M(h, "rana"), App(h, dev=True), tabs(manual)[0]
    text = {**json.loads(h.view(vid).source), "title": "All of it"}
    head = {"cookie": "nova_as=rana", "sec-fetch-site": "same-origin", "content-type": "application/json"}
    assert text["widget"][0]["add"] == "Record"
    got = [json.loads(app.handle("POST", "/api/views/draft", head, json.dumps({"source": json.dumps(text), "space": at}).encode())[2]) for at in (manual, None)]
    assert got[0]["problems"] == [] and "it is for a view of one" in " ".join(got[1]["problems"])   # (None: a view of the whole organization)
    assert post(app, "/define/views/design", "rana", did=vid, source=json.dumps(text))[0] == 303
    file = h.view_file(rana, vid)
    into = h.read_view(rana, file, space=hidden)["view_id"]
    assert h.view(vid).title == "All of it" and [h.view(v).widgets[0]["add"] for v in (vid, into)] == ["Record"] * 2
    with pytest.raises(Invalid):
        h.read_view(rana, file)


# ------------------------------------------------------------------ from the chat
def test_a_person_s_chat_makes_one_as_that_person_may(spaces):  # noqa: F811
    h, manual, hidden = spaces
    asked = {"kind": "view", "id": "chat", "text": json.dumps({"id": "chat", "title": "From the chat", "widget": [TABLE]}), "space": "Manual"}
    assert mcp_setup.run(h, M(h, "rana"), "setup_check", asked, None)["impact"] == ["A new tab on the page of Manual, for whoever may open it."]
    out = mcp_setup.run(h, M(h, "rana"), "setup_propose", asked, None)
    assert out["status"] == "active" and h.view("chat").space == manual
    listed = {x["id"]: x.get("space") for x in mcp_setup.run(h, M(h, "liam"), "setup_list", {"kind": "view"}, None)["definitions"]}
    assert listed["chat"] == manual and "docs-1" not in listed
    with pytest.raises((Denied, Invalid)):
        mcp_setup.run(h, M(h, "liam"), "setup_propose", {**asked, "id": "chat-2", "text": asked["text"].replace('"chat"', '"chat-2"')}, None)
    assert h.view("chat-2") is None
    said, new = [], {**asked, "id": "chat-3", "text": asked["text"].replace('"chat"', '"chat-3"')}
    for space in (hidden, f"{hidden.split('/')[0]}/none"):   # one they may not open answers as one that isn't there
        with pytest.raises(NotFound) as no:
            mcp_setup.run(h, M(h, "liam"), "setup_check", {**new, "space": space}, None)
        said.append(str(no.value).replace(space, ""))
    assert said[0] == said[1]
