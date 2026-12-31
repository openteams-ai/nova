"""Deleting any record, and restoring it (#231; ``nova/deletion.py``): a record is put aside, never erased. A type with no state to
put a record aside in gets a mark, by one function that the API and the tools call too. Here: that nothing is erased, when it is
refused and in what words, that nothing is written on a deleted record, that every reader leaves it out, and restoring. A type
whose lifecycle puts a record aside is in ``test_dms_delete.py``, the pages in ``test_delete_pages.py``.

On the workshop organization with two types of its own: a shelf, and the crates kept on it. Liam and Amara are on their Delete
list; Amara is a policy owner too; Rana owns the organization and may not read them."""
import json

import pytest

from conftest import M, _workshop, snapshot_hub, workshop_overlay
from nova import acting, export, mcp, sources
from nova import views as viewmod
from nova.hub import Conflict, Denied, Invalid
from nova.live import live_of
from test_web import call, server, token  # noqa: F401 - server is a fixture

SHELF = '''id = "Shelf"
extends = "Page"
key = "SHF"
label = "Shelf"
plural = "Shelves"
scheme = "workshop-service"
[navigator]
tops = "Shelves"
[[field]]
name = "parent"
label = "Under"
type = "reference"
target = ["Shelf"]
rel = "parent"
[[link]]
rel = "beside"
label = "Beside"
to = ["Shelf"]
'''
CRATE = '''id = "Crate"
key = "CRT"
label = "Crate"
plural = "Crates"
scheme = "workshop-service"
owner = ["Shelf"]
title = "{name}"
unique = ["code"]
[[field]]
name = "name"
required = true
[[field]]
name = "code"
[[field]]
name = "serial"
label = "Serial number"
identifier = true
[[field]]
name = "made_of"
label = "Made of"
type = "reference"
list = true
target = ["Crate"]
rel = "made-of"
graph = { down = "Made of", up = "Goes into" }
[[field]]
name = "owned_by"
label = "On the shelf"
[[field]]
name = "near"
label = "Near"
type = "reference"
target = ["Shelf"]
rel = "near"
back = "Crates near it"
[[field]]
name = "kilos"
type = "number"
[[field]]
name = "size"
type = "choice"
choices = ["small", "large"]
'''
COUNT = '''id = "Stocktake"
key = "STK"
label = "Stocktake"
plural = "Stocktakes"
scheme = "workshop-service"
title = "{name}"
[[field]]
name = "name"
required = true
[[field]]
name = "status"
type = "choice"
choices = ["open", "agreed", "filed"]
[lifecycle]
terminal = ["filed"]
field = "status"
initial = "open"
locked = ["agreed"]
final = ["filed"]
[[lifecycle.transition]]
from = ["open"]
to = "agreed"
[[lifecycle.transition]]
from = ["agreed"]
to = "filed"
[[lifecycle.transition]]
from = ["agreed"]
to = "open"
'''
WHY = "Entered twice"


def _build(h):
    _workshop(h)
    for src, tid in ((SHELF, "Shelf"), (CRATE, "Crate"), (COUNT, "Stocktake")):
        h.approve(M(h, "amara"), "type", tid, h.propose("type", M(h, "rana"), src)["version"])
    h.create_record(M(h, "liam"), "Shelf", {"title": "Store"})
    h._create_member(M(h, "rana"), {"id": "nora", "kind": "person", "name": "Nora Bell", "roles": ["workshop-director"]})   # reads them, deletes none


@pytest.fixture
def h(monkeypatch):
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    return snapshot_hub("delete-record", workshop_overlay(), _build)


@pytest.fixture
def hub(h):
    """What ``server`` serves: this file's organization."""
    return h


def ref(r):
    return f"{r['resourceType']}/{r['id']}"


def to(r):
    return {"reference": r if isinstance(r, str) else ref(r)}


def shelf(h, title, **more):
    return ref(h.create_record(M(h, "liam"), "Shelf", {"title": title, **more}))


def crate(h, name, on=None, **more):
    """A crate on a shelf: ``on``, else the one called Store."""
    on = on or next(ref(r) for r in h.records.search("Shelf", limit=None) if r["title"] == "Store")
    return ref(h.create_record(M(h, "liam"), "Crate", {"name": name, "owned_by": to(on), **more}))


def stored(h, r):
    return h.records.read(*r.split("/", 1))


def delete(h, r, who="liam", why=WHY, **k):
    return h.delete_record(M(h, who), r, why, **k)


def refused(h, r, who="liam", why=WHY, kind=(Denied, Invalid), **k):
    """The words Delete is refused with; the record is as it was."""
    before = stored(h, r)
    with pytest.raises(kind) as no:
        delete(h, r, who, why, **k)
    assert stored(h, r) == before
    return str(no.value)


def on_track(h, r, action):
    return h.db.events.find({"subject": r, "action": action}, sort=[("seq", 1)])


# ---------------------------------------------------------------------------------------------------- put aside, not erased
def test_a_deleted_record_is_put_aside_with_who_when_and_why_and_nothing_of_it_is_erased(h):
    r = crate(h, "Blue crate", kilos=3)
    h.update_record(M(h, "liam"), r, {"kilos": 4})
    before, versions = stored(h, r), h.db.record_versions.count({"type": "Crate", "id": r.split("/")[1]})
    delete(h, r)
    now = stored(h, r)
    mark = now["meta"].pop("deleted")
    assert mark["by"] == "liam" and mark["why"] == WHY and mark["at"]
    assert now == before                                                      # its fields and its version are as they were
    assert h.db.record_versions.count({"type": "Crate", "id": r.split("/")[1]}) == versions == 2
    (ev,) = on_track(h, r, "record.deleted")
    assert ev["actor"] == "liam" and ev["data"]["why"] == WHY
    assert h.is_gone(stored(h, r)) and h.verify()["ok"]
    # it opens by its link for who could read it, marked, with its history; and for no one else
    assert h.read_record(M(h, "amara"), r)["meta"]["deleted"]["why"] == WHY
    assert [v["version"] for v in h.record_history(M(h, "amara"), r)] == [2, 1]
    told = h.record_timeline(M(h, "amara"), r)[-1]
    assert (told["who"], told["text"]) == (h.member("liam")["name"], f"Deleted: {WHY}")
    with pytest.raises(Denied):
        h.read_record(M(h, "jo"), r)


# ---------------------------------------------------------------------------------------------------- from a chat
def test_a_chat_brings_a_deleted_record_back_for_whoever_may_on_the_page(h):
    r = crate(h, "Blue crate")
    delete(h, r)
    for who in ("liam", "jo", "rana"):   # no policy owner; no reader either; a policy owner who may not read it
        with acting.acting_for(h, M(h, who), "desk-model") as me, pytest.raises(Denied):
            h.restore_record(me, r)
    with pytest.raises(Denied):
        h.restore_record(h.members("agent")[0], r)
    assert h.is_gone(stored(h, r))
    with acting.acting_for(h, M(h, "amara"), "desk-model") as me:
        got = h.deleted_records(me)
        assert [x["ref"] for x in got["rows"]] == [r] and got["hidden"] is False
        h.restore_record(me, r)
    assert not h.is_gone(stored(h, r))


def test_a_policy_owner_through_a_group_for_people_only_restores_on_the_page_alone(h):
    r = crate(h, "Blue crate")
    delete(h, r)
    for group in M(h, "amara")["roles"]:
        h.db.roles.set(group, {"people_only": 1})
    with acting.acting_for(h, M(h, "amara"), "desk-model") as me:
        with pytest.raises(Denied, match="do it on the record's page"):
            h.restore_record(me, r)
    h.restore_record(M(h, "amara"), r)
    assert not h.is_gone(stored(h, r))


# ---------------------------------------------------------------------------------------------------- refused, in words
def test_only_who_is_on_the_delete_list_deletes_and_a_reason_is_asked(h):
    r = crate(h, "Blue crate")
    assert "delet" in refused(h, r, "jo", kind=Denied)
    assert h.may_read(M(h, "nora"), "Crate") and "delet" in refused(h, r, "nora", kind=Denied)
    assert "eleting a crate" in h.delete_refusal(M(h, "nora"), r)
    assert refused(h, r, why="  ") == "Say why it is deleted: the reason is kept with the record."
    assert refused(h, r, why="x" * 501) == "The reason is at most 500 characters."
    assert h.delete_refusal(M(h, "jo"), r) and h.delete_refusal(M(h, "liam"), r) is None
    assert not on_track(h, r, "record.deleted")
    delete(h, r)
    assert refused(h, r) == "It was deleted already."


def test_a_record_that_holds_others_says_what_it_holds_until_they_are_deleted(h):
    s = shelf(h, "Top shelf")
    under = shelf(h, "Small shelf", parent=to(s))
    a, b = crate(h, "A", s), crate(h, "B", s)
    assert refused(h, s) == "It still holds 2 crates and 1 shelf. Move or delete them first."
    delete(h, a)
    delete(h, under)
    assert refused(h, s) == "It still holds 1 crate. Move or delete it first."
    assert h.delete_refusal(M(h, "liam"), s) == "It still holds 1 crate. Move or delete it first."
    delete(h, b)
    delete(h, s)
    assert h.is_gone(stored(h, s))


def test_a_signed_record_is_kept_until_it_says_something_else(h):
    r = crate(h, "Blue crate")
    h.sign_record(M(h, "amara"), r, "I counted it")
    name = h.member("amara")["name"]
    assert refused(h, r) == f"{name} signed it (I counted it): a signed record is kept."
    h.update_record(M(h, "liam"), r, {"kilos": 2})   # what she signed is no longer what it says
    delete(h, r)
    assert h.is_gone(stored(h, r))


def test_a_locked_record_and_a_final_one_are_kept(h):
    liam = M(h, "liam")
    r = ref(h.create_record(liam, "Stocktake", {"name": "Spring count"}))
    h.move_record(liam, r, "agreed")
    assert refused(h, r) == "A stocktake that is agreed is not deleted: it is kept."
    h.move_record(liam, r, "open")
    assert h.delete_refusal(liam, r) is None
    h.move_record(liam, r, "agreed")
    h.move_record(liam, r, "filed")
    assert refused(h, r) == "A stocktake that is filed is not deleted: it is kept."


def test_a_record_that_work_is_open_on_is_not_deleted_until_the_work_ends(h):
    amara = M(h, "amara")
    run = next(r for r in h.db.runs.find({"status": "running"}) if r.get("record") and h.may_delete(amara, r["record"].split("/")[0])
               and not h.holds(r["record"]))
    said = refused(h, run["record"], "amara")
    assert said.endswith("Finish or cancel that work first.") and "still open" in said


def test_a_limit_on_a_file_is_ended_before_it_is_deleted(h):
    limit = next(ref(r) for r in h.records.search("Consent", limit=None) if r["status"] == "active")
    assert refused(h, limit, "rana") == "It limits who sees a file, and it is in force: end it first."


def test_a_delete_that_read_an_older_version_is_refused(h):
    r = crate(h, "Blue crate")
    h.update_record(M(h, "amara"), r, {"kilos": 9})
    assert "was changed since you read it" in refused(h, r, kind=Conflict, expected_version="1")
    delete(h, r, expected_version="2")
    assert h.is_gone(stored(h, r))


def test_nobody_deletes_a_group_it_is_not_a_record_written_by_hand(h):
    for who in ("amara", "rana"):
        assert h.delete_refusal(M(h, who), "UserGroup/workshop-technician")
    refused(h, "UserGroup/workshop-technician", "amara", kind=Denied)


# ---------------------------------------------------------------------------------------------------- nothing is written on it
def test_a_deleted_record_is_not_changed_moved_signed_linked_commented_on_or_named_by_another(h):
    liam = M(h, "liam")
    s, other = shelf(h, "Top shelf"), shelf(h, "Other shelf")
    r = crate(h, "Blue crate", s)
    said = live_of(h).comment(liam, r, "Which one is this?")["id"]
    delete(h, r)
    delete(h, other)
    before = stored(h, r)
    for doing in (lambda: h.update_record(liam, r, {"kilos": 1}),
                  lambda: h.sign_record(liam, r, "I checked this"),
                  lambda: h.link(liam, s, "beside", other),
                  lambda: h.link(liam, other, "beside", s),
                  lambda: live_of(h).comment(liam, r, "Is it?"),
                  lambda: live_of(h).reply(liam, r, said, "This one"),
                  lambda: live_of(h).resolve(liam, r, said),
                  lambda: live_of(h).delete(liam, r, said)):
        with pytest.raises(Invalid) as no:
            doing()
        assert "was deleted" in str(no.value) and "restored first" in str(no.value)
    assert stored(h, r) == before
    # another record is not made to name it, nor kept in it; one that names it already may still be changed
    for data in ({"name": "C", "near": to(other), "owned_by": to(s)}, {"name": "C", "owned_by": to(other)}):
        with pytest.raises(Invalid) as no:
            h.create_record(liam, "Crate", data)
        assert "deleted" in json.dumps([str(no.value), *no.value.problems]) or "no such place" in str(no.value.problems)


def test_a_record_that_names_a_deleted_one_is_still_changed_and_keeps_naming_it(h):
    liam, near = M(h, "liam"), shelf(h, "Near shelf")
    r = crate(h, "Blue crate", near=to(near))
    delete(h, near)
    h.update_record(liam, r, {"kilos": 2})
    assert stored(h, r)["near"]["reference"] == near and stored(h, r)["kilos"] == 2


# ---------------------------------------------------------------------------------------------------- every reader
TABLE = {"id": "crates", "title": "Crates", "widget": [
    {"kind": "table", "title": "All", "type": "Crate", "columns": ["name"]},
    {"kind": "count", "title": "How many", "type": "Crate"},
    {"kind": "count", "title": "Kilos", "type": "Crate", "measure": "sum(kilos)"},
    {"kind": "board", "title": "By size", "type": "Crate", "group_by": "size"},
    {"kind": "chart", "title": "Sizes", "type": "Crate", "group_by": "size", "measure": "sum(kilos)"},
    {"kind": "history", "title": "Over time", "type": "Crate", "days": 7}]}


def _views(h, who="amara"):
    """Every widget of a view over the crates, worked out for ``who``."""
    widgets = []
    for i, w in enumerate(TABLE["widget"]):
        one, wrong = viewmod.widget(dict(w), i)
        assert not wrong, wrong
        widgets.append(one)
    view = viewmod.View(id="t", title="T", widgets=widgets)
    assert h.check_view(view) == []
    return viewmod.compute(h, M(h, who), view)


def test_no_list_search_count_view_or_picker_has_a_deleted_record(h, server):
    amara, who = M(h, "amara"), token(h, "amara")
    s = shelf(h, "Top shelf")
    keep, gone = crate(h, "Marigold kept", s, near=to(s), kilos=5), crate(h, "Marigold lost", s, near=to(s), kilos=7)
    key = h.db.records.get(gone)["key"]

    def found() -> dict:
        got = {
            "search": {ref(r) for r in h.search_records(amara, "Crate")},
            "words": {ref(r) for r in h.search_records(amara, None, text="Marigold")},
            "records": {ref(r) for r in h.records.search("Crate", limit=None)},
            "children": {x["from_ref"] for x in h.db.links.find({"to_ref": s})},
            "holds": h.holds(s).get("Crate", 0),
            "count": h.count_records(amara, "Crate"),
            "names": {x["ref"] for x in h.names_starting(amara, "CRT-")},
            "key": h.find_listed(amara, key),
            "bulk": export.records_list(h, amara, "Crate", "csv", every=True).body.decode(),
            "file": export.records_list(h, amara, "Crate", "csv").body.decode(),
        }
        got["pages"] = {p: call(server, "GET", p, who) for p in
                        ("/records/Crate", "/records/Crate?as=list", "/search?q=Marigold", f"/search/suggest?q={key}",
                         f"/records/{s}", "/api/records/Crate/$export")}
        return got
    was = found()
    delete(h, gone)
    now = found()
    for n in ("search", "words", "records", "children"):
        assert {keep, gone} <= was[n] and keep in now[n] and gone not in now[n], n
    assert (was["holds"], now["holds"]) == (2, 1) and now["count"] == was["count"] - 1
    assert gone in was["names"] and gone not in now["names"] and keep in now["names"]
    assert was["key"]["ref"] == gone and now["key"] is None and h.find_key(amara, key)["ref"] == gone   # its address still finds it
    for n in ("bulk", "file"):
        assert "Marigold lost" in was[n] and "Marigold lost" not in now[n] and "Marigold kept" in now[n], n
    for p, (code, html) in was["pages"].items():
        assert code == 200 and gone.split("/")[1] in html, p
    for p, (code, html) in now["pages"].items():
        assert code == 200 and gone.split("/")[1] not in html, p


def test_no_widget_counts_lists_or_adds_up_a_deleted_record(h):
    crate(h, "Marigold kept", kilos=5, size="small")
    gone = crate(h, "Marigold lost", kilos=7, size="large")
    lost = gone.split("/")[1]

    def said():
        table, count, kilos, board, chart, history = _views(h)
        return {"listed": lost in json.dumps(table["rows"], default=str), "on the board": lost in json.dumps(board, default=str),
                "how many": count["total"], "kilos": kilos["number"], "bars": sum(chart["counts"].values()), "over time": history["total"]}
    assert said() == {"listed": True, "on the board": True, "how many": 2, "kilos": 12, "bars": 12, "over time": 2}
    delete(h, gone)
    assert said() == {"listed": False, "on the board": False, "how many": 1, "kilos": 5, "bars": 5, "over time": 1}


def test_a_page_named_by_its_title_or_under_another_is_not_offered_or_shown_once_deleted(h):
    amara = M(h, "amara")
    top = shelf(h, "Top shelf")
    gone = shelf(h, "Lost shelf", parent=to(top))
    says = shelf(h, "Says", body="See [[Lost shelf]].")
    assert h.db.titles.get(gone) and h.children(amara, top)
    assert says in {x["ref"] for x in h.linked(amara, gone)}
    delete(h, gone)
    assert not h.db.titles.get(gone) and not h.children(amara, top)
    nav = h.navigator(amara, "Shelf", top)
    assert gone not in json.dumps(nav, default=str)
    h.restore_record(amara, gone)
    assert h.db.titles.get(gone) and [ref(r) for r in h.children(amara, top)] == [gone]
    assert says in {x["ref"] for x in h.linked(amara, gone)}


def test_a_deleted_record_that_named_another_is_out_of_that_ones_backlinks(h):
    amara, near = M(h, "amara"), shelf(h, "Near shelf")
    r = crate(h, "Blue crate", near=to(near))
    assert r in {x["ref"] for x in h.linked(amara, near)}
    delete(h, r)
    assert r not in {x["ref"] for x in h.linked(amara, near)}


def test_a_number_or_a_title_taken_again_names_the_record_that_has_it_now(h):
    liam, s = M(h, "liam"), shelf(h, "Top shelf")
    old = crate(h, "Old crate", serial="SN-100")
    delete(h, old)
    assert h.find_key(liam, "SN-100")["ref"] == old               # alone, the number still opens it
    assert h.find_listed(liam, "SN-100") is None                  # and no picker offers it
    new = crate(h, "New crate", serial="SN-100")
    h.db.records.update({"_id": old}, {"$set": {"updated_at": "9999-01-01T00:00:00Z"}})   # whichever was written last
    assert [(f(liam, "SN-100") or {}).get("ref") for f in (h.find_key, h.find_listed)] == [new, new]
    delete(h, s)
    again = shelf(h, "Top shelf")
    assert h.mention_ref(h.record_type("Shelf"), "Top shelf") == again


def test_what_a_record_is_made_of_and_goes_into_leaves_out_a_deleted_one(h):
    liam = M(h, "liam")
    small, other = crate(h, "Small crate"), crate(h, "Other crate")
    big = crate(h, "Big crate", made_of=[to(small), to(other)])
    pallet = crate(h, "Pallet", made_of=[to(big)])
    walked = lambda r, way: ({x[1] for x in h.graph_reach(liam, r, "made-of", way)["rows"]}, h.graph_reach(liam, r, "made-of", way)["hidden"])
    assert walked(pallet, "down") == ({big, small, other}, 0) and walked(small, "up") == ({big, pallet}, 0)
    delete(h, small)                                              # what it was made of: its field still names it
    assert walked(pallet, "down") == ({big, other}, 0)
    delete(h, big)
    assert walked(pallet, "down") == (set(), 0) and walked(other, "up") == (set(), 0)


def test_a_link_a_step_wants_is_not_met_by_a_deleted_record(h):
    from types import SimpleNamespace
    near = shelf(h, "Near shelf")
    a, b = crate(h, "A", near=to(near)), crate(h, "B", near=to(near))
    wants = lambda **k: SimpleNamespace(requires_links=[{"rel": "near", "outcomes": None, **k}])
    assert h.missing_links(wants(**{"from": "Crate", "min": 2}), near) == []
    delete(h, a)
    (words,) = h.missing_links(wants(**{"from": "Crate", "min": 2}), near)
    assert words.endswith("(2 needed, 1 so far)")
    assert h.missing_links(wants(**{"from": None, "min": 1}), b) == []
    delete(h, near)                                               # the crate still names it, and it is not there
    assert h.missing_links(wants(**{"from": None, "min": 1}), b)


def test_an_agent_s_sources_leave_out_what_was_deleted(h):
    s = shelf(h, "Top shelf")
    keep, gone = shelf(h, "Kept", parent=to(s), body="Marigold words"), shelf(h, "Lost", parent=to(s), body="Marigold words")
    spec = sources.parse_source(f"tree:{s}")
    refs = lambda: {d["ref"] for d in sources.resolve(h, [spec])}
    assert {keep, gone} <= refs()
    delete(h, gone)
    assert keep in refs() and gone not in refs()


def test_the_whole_export_leaves_it_out_and_says_how_many(h):
    gone = crate(h, "Marigold lost")
    crate(h, "Marigold kept")
    delete(h, gone)
    amara = M(h, "amara")
    got = export.records_list(h, amara, "Crate", "csv", every=True)
    assert "Marigold lost" not in got.body.decode() and "Marigold kept" in got.body.decode() and (got.count, got.left_out) == (1, 0)
    files, manifest = export.everything(h, amara)      # the whole organization's records: it says how many were deleted
    assert "Marigold kept" in files["Crate.ndjson"].decode() and "Marigold lost" not in "".join(b.decode() for b in files.values())
    assert {"type": "Crate", "count": 1, "reason": "deleted"} in manifest["left_out"]


# ---------------------------------------------------------------------------------------------------- restoring
def test_a_policy_owner_restores_it_where_it_was_and_the_track_says_so(h):
    s = shelf(h, "Top shelf")
    r = crate(h, "Blue crate", s, kilos=3)
    before = stored(h, r)
    delete(h, r)
    for who in ("liam", "jo"):   # on the Delete list or not: restoring is for who runs the organization
        with pytest.raises(Denied) as no:
            h.restore_record(M(h, who), r)
        assert "only an organization owner or a policy owner restores" in str(no.value)
        with pytest.raises(Denied):
            h.deleted_records(M(h, who))
    (row,) = h.deleted_records(M(h, "amara"))["rows"]
    assert (row["ref"], row["name"], row["why"], row["refusal"]) == (r, h.member("liam")["name"], WHY, None)
    h.restore_record(M(h, "amara"), r, "It was the right one")
    assert stored(h, r) == before and h.holds(s) == {"Crate": 1}
    assert r in {ref(x) for x in h.search_records(M(h, "liam"), "Crate")}
    (ev,) = on_track(h, r, "record.restored")
    assert ev["actor"] == "amara"
    assert ev["data"] == {"why": "It was the right one", "deleted_by": "liam", "deleted_because": WHY, "deleted_at": ev["data"]["deleted_at"]}
    assert not h.deleted_records(M(h, "amara"))["rows"] and h.verify()["ok"]
    h.update_record(M(h, "liam"), r, {"kilos": 4})   # and it is written again
    with pytest.raises(Invalid):
        h.restore_record(M(h, "amara"), r)


def test_records_deleted_in_the_same_second_are_listed_the_last_deleted_first(h, monkeypatch):
    a, b, c = (crate(h, name) for name in ("One", "Two", "Three"))
    monkeypatch.setattr("nova.deletion.utcnow", lambda: "2026-12-08T14:00:00Z")
    for r in (b, a, c):
        delete(h, r)
    assert [row["ref"] for row in h.deleted_records(M(h, "amara"))["rows"]] == [c, a, b]


def test_an_owner_who_may_not_read_a_record_is_told_some_are_kept_from_them_and_cannot_restore_it(h):
    r = crate(h, "Blue crate")
    delete(h, r)
    got = h.deleted_records(M(h, "rana"))
    assert got["rows"] == [] and got["hidden"] is True
    with pytest.raises(Denied):
        h.restore_record(M(h, "rana"), r)
    assert h.is_gone(stored(h, r))


def test_links_made_by_hand_are_kept_with_a_deleted_record_and_come_back_with_it(h):
    liam, amara = M(h, "liam"), M(h, "amara")
    a, b, c = (shelf(h, n) for n in ("A", "B", "C"))
    h.link(liam, a, "beside", b)
    h.link(liam, b, "beside", c)
    delete(h, b)
    assert h.hand_links(liam, a) == {} and not h.linked(amara, c)
    delete(h, a)                       # the other end is deleted too: the link waits for both
    h.restore_record(amara, b)
    assert h.hand_links(liam, b) == {"beside": [c]} and h.hand_links(liam, a) == {}
    h.restore_record(amara, a)
    assert h.hand_links(liam, a) == {"beside": [b]}


def test_a_deleted_record_that_becomes_one_of_another_type_keeps_the_links_made_by_hand(h):
    """An upgrade that merges two types turns every record of one into one of the other, also those that are deleted."""
    rack = SHELF.replace('id = "Shelf"', 'id = "Rack"').replace("SHF", "RCK").replace('label = "Shelf"', 'label = "Rack"').replace('[navigator]\ntops = "Shelves"\n', "").replace("Shelves", "Racks")
    h.approve(M(h, "amara"), "type", "Rack", h.propose("type", M(h, "rana"), rack)["version"])
    a, b = shelf(h, "A"), shelf(h, "B")
    h.link(M(h, "liam"), a, "beside", b)
    delete(h, a)
    h.convert_record({"id": "hub", "kind": "automation", "name": "Nova"}, a, "Rack", {"title": "A"})
    now = f"Rack/{a.partition('/')[2]}"
    assert h.deleted_mark(stored(h, now)) and h.hand_links(M(h, "liam"), now) == {}
    h.restore_record(M(h, "amara"), now)
    assert h.hand_links(M(h, "liam"), now) == {"beside": [b]}


def test_what_a_restored_record_needs_must_still_be_there_and_free(h):
    amara, s = M(h, "amara"), shelf(h, "Top shelf")
    r = crate(h, "Blue crate", s, code="C-1")
    delete(h, r)
    second = crate(h, "New crate", code="C-1")   # the code is free while it is deleted
    with pytest.raises(Invalid) as no:
        h.restore_record(amara, r)
    assert "C-1" in json.dumps([str(no.value), *no.value.problems])
    delete(h, second)
    delete(h, s)
    with pytest.raises(Invalid) as no:
        h.restore_record(amara, r)
    assert str(no.value) == "Top shelf, which it was kept in, is deleted too: restore that first."
    h.restore_record(amara, s)
    h.restore_record(amara, r)
    assert h.holds(s) == {"Crate": 1}


# ---------------------------------------------------------------------------------------------------- the API and the tools
def test_the_api_deletes_and_restores_by_the_same_function(h, server):
    liam, amara = token(h, "liam"), token(h, "amara")
    r = crate(h, "Blue crate")
    code, said = call(server, "DELETE", f"/api/records/{r}", liam, body={"reason": WHY})
    assert code == 422 and "say which version you delete" in said
    code, said = call(server, "DELETE", f"/api/records/{r}", liam, body={"_version": "1"})
    assert code == 422 and "Say why it is deleted" in said
    code, said = call(server, "DELETE", f"/api/records/{r}", token(h, "jo"), body={"reason": WHY, "_version": "1"})
    assert code == 403
    code, said = call(server, "DELETE", f"/api/records/{r}", liam, body={"reason": WHY, "_version": "7"})
    assert code == 422 and "was changed since you read it" in said and not h.is_gone(stored(h, r))   # (a stale change too)
    code, said = call(server, "DELETE", f"/api/records/{r}", liam, body={"reason": WHY, "_version": "1"})
    assert code == 200 and json.loads(said)["meta"]["deleted"]["why"] == WHY
    code, said = call(server, "GET", f"/api/records/{r}", liam)
    assert code == 200 and json.loads(said)["meta"]["deleted"]["by"] == "liam"
    assert call(server, "POST", f"/api/records/{r}/restore", liam, body={})[0] == 403
    assert call(server, "POST", f"/api/records/{r}/restore", amara, body={"reason": "Wrong one"})[0] == 200
    assert not h.is_gone(stored(h, r)) and on_track(h, r, "record.restored")[0]["data"]["why"] == "Wrong one"


def test_the_tools_offer_delete_to_who_may_and_refuse_in_the_same_words(h):
    s = shelf(h, "Top shelf")
    crate(h, "Blue crate", s)
    tool = lambda who: next((t for t in mcp.tools(h, "organization", M(h, who)) if t["name"] == "delete_shelf"), None)
    assert "read_shelf" in {t["name"] for t in mcp.tools(h, "organization", M(h, "nora"))} and tool("nora") is None and tool("jo") is None
    assert "reason" in tool("liam")["inputSchema"]["required"]
    go = lambda r, **a: mcp.call_tool(h, "organization", M(h, "liam"), f"delete_{r.split('/')[0].lower()}",
                                      {"id": r.split("/")[1], "version": stored(h, r)["meta"]["versionId"], **a})
    got = go(s, reason=WHY)
    assert got["isError"] and "It still holds 1 crate. Move or delete it first." in json.dumps(got)
    lone = shelf(h, "Lone shelf")
    assert not go(lone, reason=WHY).get("isError") and stored(h, lone)["meta"]["deleted"]["why"] == WHY
    got = mcp.call_tool(h, "organization", M(h, "liam"), "read_shelf", {"id": lone.split("/")[1]})
    assert '"deleted"' in json.dumps(got).replace("\\", "")
