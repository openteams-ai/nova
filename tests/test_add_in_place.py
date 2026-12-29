"""A record added at the end of a list by its title alone (``nova/web/add_here.py``, #510): where the box is, what the new record
is given by the list it is typed in, that only what is still needed is asked, and why one is refused."""
import html as htmllib
import json
import re
import urllib.parse

import pytest

from nova import places, schema
from nova.hub import Invalid
from nova.web.server import App, Redirect, Rendered
from yardspace import BASIN, CHORE, CLAIM, LOCKER, NOTE, basins, html, shown, view_of

ERRAND = {**CHORE, "id": "Errand", "label": "Errand", "key": "ERR", "field": [
    *CHORE["field"], {"name": "size", "type": "choice", "choices": ["small", "large"]}, {"name": "lead", "type": "member"},
    {"name": "aboard", "type": "reference", "target": ["Locker"]}, {"name": "asked", "type": "date", "default": "today"}]}
WARRANT = {**CLAIM, "id": "Warrant", "label": "Warrant", "key": "WRT", "scheme": "yardwork",
           "field": [*CLAIM["field"], {"name": "reason", "label": "Reason", "required": True}, {"name": "note"}]}


@pytest.fixture
def yard(monkeypatch, tmp_path):
    hub, ids = basins(monkeypatch, tmp_path)
    for doc in (ERRAND, WARRANT):
        hub.approve(hub.member("finn"), "type", doc["id"], hub.propose("type", hub.member("una"), json.dumps(doc), "to add")["version"])
    return hub, ids


def _boxes(page: str) -> list[dict]:
    """The boxes a page draws, each with what it sends."""
    return [{"where": re.search(r'aria-label="([^"]*)" autocomplete', box).group(1),
             **{k: htmllib.unescape(v) for k, v in re.findall(r'type="hidden" name="([^"]+)" value="([^"]*)"', box)}}
            for box in re.findall(r'<form method="post" action="/records/\w+/add" class="aip".*?</form>', page, re.S)]


def _sent(hub, who, rtype, script=True, **form):
    """What the server answers to a box sent with ``form``: the JSON the script reads, or the page (or the address) without it."""
    app, me = App(hub, dev=False), hub.member(who)
    app._local.me = me
    req = {"me": me, "query": {}, "path": f"/records/{rtype}/add", "headers": {"x-modal": "1"} if script else {},
           "body": urllib.parse.urlencode(form).encode()}
    try:
        app.post_add_here(req, rtype)
    except Rendered as got:
        return json.loads(got.page) if script else (got.code, got.page)
    except Redirect as got:
        return got.to


def _read(hub, ref):
    return hub.records.read(*ref.split("/"))


# ------------------------------------------------------------------------------------------ which types, and where one is kept
def _type(**doc):
    return schema.parse(json.dumps({"id": "Thing", "scheme": "x", "field": [{"name": "name"}, {"name": "code"}, {"name": "due", "type": "date"}], **doc}))


@pytest.mark.parametrize("doc, typed", [
    ({"title": "{name}"}, "name"),
    ({"title": "{name} ({code})"}, None),                                                    # of two values
    ({"title": "{due}"}, None),                                                              # one that is picked
    ({}, None),                                                                              # nothing titles it
    ({"title": "{name}", "field": [{"name": "name", "by": "workflow"}]}, None),              # nobody types it
    ({"extends": "Page", "field": [{"name": "heading"}], "base": {"title": "heading"}}, "heading"),   # by its base's title
])
def test_a_record_is_added_by_its_title_when_that_is_one_line_a_person_types(doc, typed):
    assert (schema.typed_title(_type(**doc)) or {}).get("name") == typed


def test_a_new_record_is_kept_by_its_owner_field_or_its_parent():
    basin, locker, claim, note = (schema.parse(json.dumps(d)) for d in (BASIN, LOCKER, CLAIM, NOTE))
    assert places.home_field(note, basin)["name"] == "owned_by"
    assert places.home_field(claim, basin) is None and places.home_field(claim, locker)["name"] == "owned_by"
    leaf = _type(parent="above", field=[{"name": "name"}, {"name": "above", "type": "reference", "target": ["Thing"]}])
    assert places.home_field(leaf, leaf)["name"] == "above"


# ------------------------------------------------------------------------------------------ the box
IN_BASIN = {"type": "Errand", "where": "record.owned_by under of", "add": "Errand"}


@pytest.mark.parametrize("kind", ["table", "list"])
def test_a_list_ends_in_a_box_that_keeps_the_new_record_in_the_record_the_view_is_of(yard, kind):
    hub, ids = yard
    page = html(hub, "una", shown(hub, "una", of=ids["Harbour"], title="Errands", kind=kind, **IN_BASIN))
    assert _boxes(page) == [{"where": "Add an errand to Errands", "_in": ids["Harbour"], "_back": "/views/t"}]
    assert page.index("Nothing yet.") < page.index('class="aip"')
    assert "Add an errand</a>" not in page   # typed here, so no button that opens the form


def test_the_box_is_for_whoever_may_create_one_and_only_where_one_is_taken_now(yard):
    hub, ids = yard
    claims = {"kind": "list", "type": "Claim", "add": "Claim"}
    assert _boxes(html(hub, "una", shown(hub, "una", **claims)))
    assert not _boxes(html(hub, "bo", shown(hub, "bo", **claims)))   # reads claims, makes none
    ids["Slip"] = "Basin/" + hub.create_record(hub.member("una"), "Basin", {"name": "Slip"})["id"]
    d = shown(hub, "una", of=ids["Slip"], kind="list", **IN_BASIN)
    assert _boxes(html(hub, "una", d)) and not _boxes(html(hub, "una", d, live=False))   # the editor's preview adds nothing
    hub.delete_record(hub.member("una"), ids["Slip"], "filled in")
    assert not _boxes(html(hub, "una", d))


def test_a_section_a_column_and_a_lane_give_the_new_record_what_they_say(yard):
    hub, ids = yard
    for name, more in (("Buy rope", {"size": "large", "lead": "kit", "aboard": ids["Shelf"]}), ("Sort nails", {"size": "small"})):
        assert _sent(hub, "una", "Errand", name=name, _in=ids["Harbour"], **more).get("ok"), name
    split = html(hub, "una", shown(hub, "una", kind="list", type="Errand", order="rank", sections="aboard", add="Errand"))
    assert {(b["where"], b.get("aboard")) for b in _boxes(split)} == {("Add an errand to Shelf", ids["Shelf"]), ("Add an errand to Not in aboard", None)}
    by_size = _boxes(html(hub, "una", shown(hub, "una", kind="board", type="Errand", group_by="size", lanes="lead", add="Errand")))
    assert {(b.get("size"), b.get("lead")) for b in by_size} == {("large", "kit"), ("small", None)}
    # a board of its states: a new one is to do, so only there; so on a board of any type, by how far that is
    by_state = _boxes(html(hub, "una", shown(hub, "una", kind="board", type="Errand", group_by="status", add="Errand")))
    of_any = _boxes(html(hub, "una", shown(hub, "una", kind="board", add="Errand")))
    assert [b["where"] for b in by_state + of_any] == ["Add an errand to To do", "Add an errand to To do"]


def _kinds(page: str) -> list[tuple[str, list[str]]]:
    """Each box a page draws: where it is, and the kinds it lets a person pick from (the one it adds, where there is one)."""
    return [(b["where"], re.findall(r'<option value="(\w+)"', box) or re.findall(r'action="/records/(\w+)/add"', box))
            for b, box in zip(_boxes(page), re.findall(r'<form method="post" action="/records/\w+/add" class="aip".*?</form>', page, re.S))]


def test_a_list_of_any_type_adds_whatever_its_record_keeps_for_whoever_may_make_it(yard):
    hub, ids = yard
    any_kind = {"of": ids["Harbour"], "where": "record.place under of", "kind": "list", "title": "Here", "add": "Record"}
    page = html(hub, "una", shown(hub, "una", **any_kind))
    ((where, kinds),) = _kinds(page)
    assert where == "Add a record to Here" and {"Errand", "Locker"} <= set(kinds) and "Basin" not in kinds and "Claim" not in kinds   # a claim is a locker's
    assert kinds == sorted(kinds, key=lambda t: hub.record_type(t).label)
    on_shelf = [_kinds(html(hub, who, shown(hub, who, **{**any_kind, "of": ids["Shelf"]})))[0][1] for who in ("una", "bo")]
    assert "Claim" in on_shelf[0] and on_shelf[1] == [k for k in on_shelf[0] if k != "Claim"]   # Bo reads claims and makes none
    got = _sent(hub, "una", "Errand", _kind="Locker", _title="By the gate", _in=ids["Harbour"])
    assert got["ref"].startswith("Locker/") and schema.ref_of(_read(hub, got["ref"])["owned_by"]) == ids["Harbour"]
    # a type may say which come first; what isn't kept there is passed over
    hub.approve(hub.member("finn"), "type", "Basin", hub.propose("type", hub.member("una"), json.dumps({**BASIN, "adds": ["Claim", "Locker"]}), "first")["version"])
    assert _kinds(html(hub, "una", shown(hub, "una", **any_kind)))[0][1] == ["Locker", *(k for k in kinds if k != "Locker")]


def test_a_board_of_any_type_adds_a_kind_only_where_a_new_one_of_it_would_be(yard):
    hub, ids = yard
    boxes = _kinds(html(hub, "una", shown(hub, "una", of=ids["Harbour"], kind="board", where="record.place under of", title="Here", add="Record")))
    ((where, kinds),) = boxes
    assert where.endswith(" to To do") and "Errand" in kinds and "Locker" not in kinds   # no work is done on a locker, so no card is one


def test_any_kind_is_added_to_a_record_and_never_to_nothing(yard):
    hub, _ = yard
    said = "any kind of record that the record of the view keeps"
    for more in ({}, {"type": "Chore"}):   # one of the whole organization: nothing keeps what is added
        with pytest.raises(Invalid) as no:
            hub.save_view(hub.member("una"), json.dumps({"id": "all", "title": "All", "widget": [{"kind": "table", "type": "Record", "title": "All of it", "add": "Record", **more}]}))
        assert any(said in x for x in no.value.problems), more
    assert any(said in x for x in view_of(hub, {"kind": "list", "add": "Record", "type": "Chore", "via": "owned_by"}, of="Basin")[1])
    for add, why in (("Bason", "there is no record type 'Bason'"), ("Claim", "a scrape claim is not kept in a basin")):   # nor one there is none of, in a list of any type
        assert any(why in x for x in view_of(hub, {"where": "record.place under of", "add": add}, of="Basin")[1]), add


# ------------------------------------------------------------------------------------------ made
def test_a_typed_title_makes_the_record_where_the_list_is_as_its_create_form_would_start_it(yard):
    hub, ids = yard
    got = _sent(hub, "una", "Errand", name="  Fetch   the paint ", _in=ids["Shelf"], size="large")
    rec = _read(hub, got["ref"])
    assert got["ok"] and got["title"] == rec["name"] == "Fetch the paint" and got["href"] == f"/records/{got['ref']}"
    assert schema.ref_of(rec["owned_by"]) == ids["Shelf"] and rec["size"] == "large" and rec["status"] == "todo"
    assert rec["asked"] == hub.engine.now().date().isoformat()   # what the form would have started with
    last = _read(hub, _sent(hub, "una", "Errand", name="And the brushes", _in=ids["Shelf"])["ref"])
    assert last["rank"] > rec["rank"]   # each comes after the one before it
    # a form of the browser's own, with no script, comes back to the list
    assert _sent(hub, "una", "Errand", script=False, name="By hand", _in=ids["Shelf"], _back="/views/t") == "/views/t"


def test_only_what_is_still_needed_is_asked_and_the_rest_goes_with_it(yard):
    hub, ids = yard
    got = _sent(hub, "una", "Warrant", name="Seize the hull", _in=ids["Shelf"], due="2026-12-10")
    names = re.findall(r'<(?:input|textarea|select)(?![^>]*type="hidden")[^>]* name="([^"]+)"', got["asks"])
    assert not got["ok"] and sorted(names) == ["name", "reason"] and "Seize the hull" in got["asks"]
    assert 'role="alert"' not in got["asks"]   # nothing was wrong: something was missing
    assert not hub.records.search("Warrant", limit=None)
    form = {k: htmllib.unescape(v) for k, v in re.findall(r'type="hidden" name="([^"]+)" value="([^"]*)"', got["asks"])}
    again = _sent(hub, "una", "Warrant", **{**form, "name": "Seize the hull", "reason": " "})   # left empty: asked again, and why
    assert 'role="alert"' in again["asks"] and "Reason" in again["asks"]
    rec = _read(hub, _sent(hub, "una", "Warrant", **{**form, "name": "Seize the hull", "reason": "Unpaid"})["ref"])
    assert (rec["name"], rec["reason"], rec["due"], schema.ref_of(rec["owned_by"])) == ("Seize the hull", "Unpaid", "2026-12-10", ids["Shelf"])


def test_one_that_may_not_be_added_says_why_and_nothing_is_made(yard):
    hub, ids = yard
    before = hub.count_records(hub.member("una"), "Claim")
    assert "may not add" in _sent(hub, "bo", "Claim", name="Mine", _in=ids["Shelf"])["error"]
    assert "is not added there now" in _sent(hub, "una", "Claim", name="A basin holds none", _in=ids["Harbour"])["error"]
    # a place out of the reader's reach is said as one that takes nothing: no more is told of it
    assert _sent(hub, "una", "Errand", name="x", _in=ids["Vault"])["error"] == _sent(hub, "una", "Errand", name="x", _in="Basin/none")["error"]
    code, page = _sent(hub, "una", "Errand", script=False, name=" ", _in=ids["Shelf"])
    assert code == 422 and "Type the name first" in page
    assert hub.count_records(hub.member("una"), "Claim") == before and not hub.records.search("Errand", limit=None)


# ------------------------------------------------------------------------------------------ what a view may say
def test_a_view_says_what_it_adds_and_how_that_is_tied_to_the_record_it_is_of(yard):
    hub, _ = yard
    assert not view_of(hub, {"kind": "list", "type": "Chore", "add": "Chore"})[1]
    assert not view_of(hub, {"kind": "list", "type": "Claim", "add": "Claim", "where": "record.owned_by under of"}, of="Locker")[1]
    wrong = view_of(hub, {"kind": "list", "type": "Claim", "add": "Claim", "where": "record.owned_by under of"}, of="Basin")[1]
    assert len(wrong) == 1 and "a scrape claim is not kept in a basin" in wrong[0]
    assert "add is for a table, a list, a board or a tree of records" in view_of(hub, {"kind": "count", "type": "Chore", "add": "Chore"})[1][0]
