"""The views that read a field a record type's change removes (#554), named on the page where the change is approved: those the approver may
open, and no word of whether there are others (nova/views_access.py ``reads_lost``, nova/view_records.py ``views_that_read``)."""
import copy
import json
import re

import pytest

from conftest import M
from dmstree import in_force
from nova import views_access
from nova.web.server import App
from test_view_records import page, spaces, workshop  # noqa: F401 - spaces, workshop: fixtures

AREA = {"id": "Area", "label": "Area", "plural": "Areas", "scheme": "workshop-service", "title": "{name}", "field": [
    {"name": "name", "type": "string", "required": True}, {"name": "closed", "type": "boolean"}, {"name": "floor", "type": "string"}]}
DEFECT = {"id": "Defect", "label": "Defect", "plural": "Defects", "scheme": "workshop-service", "title": "{what}", "field": [
    {"name": "what", "type": "string", "required": True}, {"name": "severity", "label": "How bad", "type": "choice", "choices": ["low", "high"]},
    {"name": "cost", "type": "number"}, {"name": "found", "type": "date"}, {"name": "mended", "type": "date"},
    {"name": "area", "type": "reference", "target": ["Area"]}, {"name": "of_defect", "type": "reference", "target": ["Defect"]},
    {"name": "rank", "type": "string", "rank": True}]}
KEPT = {**DEFECT, "owner": ["Space"]}   # each kept in a space
OTHERS = "A view that you may not open is neither named nor counted here."
SEVERE = {"kind": "table", "title": "Bad ones", "type": "Defect", "columns": ["what", "severity"]}
PLAIN = {"kind": "table", "title": "All", "type": "Defect", "columns": ["what", "found"]}


def without(doc: dict, *names: str, **more) -> dict:
    out = {**copy.deepcopy(doc), **more}
    out["field"] = [f for f in out["field"] if f["name"] not in names]
    return out


def propose(h, doc: dict, who="rana") -> int:
    return h.propose("type", M(h, who), json.dumps(doc))["version"]


def note(html: str) -> str:
    """What the page says of the views, or ""."""
    got = re.search(r'<div class="reach views-lose">(.*?)</div>', html, re.S)
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", got[1])).strip() if got else ""


# ------------------------------------------------------------------ what a widget reads
READS = [
    # what it says, the type and the field that goes
    ({"kind": "table", "columns": ["what", "severity"]}, "Defect.severity"),
    ({"kind": "table", "columns": ["what"], "sort": "cost"}, "Defect.cost"),
    ({"kind": "table", "columns": ["what"], "where": "record.cost > 5"}, "Defect.cost"),
    ({"kind": "table", "columns": ["what", "area.floor"]}, "Area.floor"),
    ({"kind": "table", "columns": ["what", "area.floor"]}, "Defect.area"),
    ({"kind": "list", "columns": ["what"], "order": "rank", "sections": {"field": "area", "where": "record.closed != true"}}, "Area.closed"),
    ({"kind": "list", "columns": ["what"], "order": "rank", "sections": {"field": "area"}}, "Defect.area"),
    ({"kind": "list", "columns": ["what"], "order": "rank"}, "Defect.rank"),
    ({"kind": "count", "measure": "sum(cost)"}, "Defect.cost"),
    ({"kind": "count", "of": "Area", "via": "area"}, "Defect.area"),
    ({"kind": "count", "of": "Area", "via": "area", "where": "record.what == of.floor"}, "Area.floor"),
    ({"kind": "board", "group_by": "severity"}, "Defect.severity"),
    ({"kind": "board", "group_by": "severity", "lanes": "area"}, "Defect.area"),
    ({"kind": "board", "group_by": "severity", "quick": [{"label": "Dear", "where": "record.cost > 5"}]}, "Defect.cost"),
    ({"kind": "chart", "group_by": "severity"}, "Defect.severity"),
    ({"kind": "calendar", "date": "found"}, "Defect.found"),
    ({"kind": "timeline", "start": "found", "end": "mended"}, "Defect.mended"),
    ({"kind": "timeline", "start": "found", "end": "mended", "progress": {"type": "Defect", "via": "of_defect", "done": "record.cost > 0"}}, "Defect.cost"),
    ({"kind": "history", "days": 7, "group_by": "severity"}, "Defect.severity"),
    ({"kind": "table", "type": "Record", "columns": ["title"], "query": "type = Defect and severity = high"}, "Defect.severity"),
    ({"kind": "table", "type": "Record", "columns": ["title", "cost"], "query": "type = Defect"}, "Defect.cost"),
    ({"kind": "calendar", "type": "Record", "date": "found", "query": "type = Defect"}, "Defect.found"),
]


def test_a_view_reads_every_field_that_its_widgets_name_and_no_other(hub):
    in_force(hub, AREA, DEFECT)
    for widget, field in READS:
        w = {"title": "One", "type": "Defect", **widget}
        doc = {"id": "one", "title": "One", **({"of": w.pop("of")} if "of" in w else {}), "widget": [w]}
        v = hub.check_definition("view", json.dumps(doc))
        reads = {f"{t}.{f['name']}" for t in ("Area", "Defect") for f in hub.record_type(t).fields
                 if views_access.reads_lost(hub, v, {t: [f]})}
        assert field in reads, (widget, field, reads)
        said = json.dumps({**w, "type": ""})   # nothing that it doesn't say
        assert all(re.search(rf"\b{f.partition('.')[2]}\b", said) for f in reads), (widget, reads)


def test_a_field_of_who_has_a_record_is_read_too(hub):
    members = hub.member_record_type().id
    v = hub.check_definition("view", json.dumps({"id": "one", "title": "One", "widget": [
        {"kind": "table", "title": "One", "type": "Record", "columns": ["title"], "where": "record.assignee.manager == me"}]}))
    fields = {f["name"]: f for f in hub.record_type(members).fields}
    assert views_access.reads_lost(hub, v, {members: [fields["manager"]]})
    assert not views_access.reads_lost(hub, v, {members: [f for n, f in fields.items() if n != "manager"]})


def test_a_type_under_the_one_that_changes_loses_what_it_does_not_keep_itself(hub):
    leak = {"id": "Leak", "label": "Leak", "plural": "Leaks", "extends": "Defect", "field": [{"name": "litres", "type": "number"}]}
    kept = {**leak, "id": "Crack", "label": "Crack", "plural": "Cracks", "field": [{"name": "severity", "type": "choice", "choices": ["low", "high"]}]}
    in_force(hub, AREA, DEFECT, leak, kept)
    gone = hub.fields_removed_by("Defect", json.dumps(without(DEFECT, "severity")))
    assert {t: [f["name"] for f in fields] for t, fields in gone.items()} == {"Defect": ["severity"], "Leak": ["severity"]}
    assert hub.fields_removed_by("Defect", json.dumps(DEFECT)) == {} == hub.fields_removed_by("Defect", "no type")
    assert "severity" in {f["name"] for f in hub.record_type("Leak").fields}   # nothing of it came into force


# ------------------------------------------------------------------ the page where it is approved
@pytest.fixture
def defects(spaces):  # noqa: F811
    """A view of each kind that reads how bad a defect is, and one that doesn't: the organization's, Manual's, and one of Hidden plans, a
    space of Rana's alone."""
    h, manual, hidden = spaces
    in_force(h, AREA, KEPT)
    for vid, title, space, w in (("bad", "Bad ones", None, SEVERE), ("all", "All of them", None, PLAIN), ("here", "Bad ones here", manual, SEVERE),
                                 ("shut", "Bad ones in the plans", hidden, SEVERE)):
        h.save_view(M(h, "amara" if space is None else "rana"), json.dumps({"id": vid, "title": title, "widget": [w]}), space=space)
    return h, App(h, dev=True)


def test_whoever_approves_is_told_which_of_their_views_read_a_field_that_goes(defects):
    h, app = defects
    propose(h, without(KEPT, "severity"))
    said = page(app, "/define/types/Defect", "amara")
    assert note(said) == ("Views that read what it removes 2 views that you may open read a field this removes: Bad ones : How bad "
                          f"Bad ones here , in SPACE-2 Manual : How bad {OTHERS}")
    assert 'href="/views/bad"' in said and "?tab=view-here" in said
    assert "Hidden plans" not in note(said) and "in the plans" not in said   # nor how many there are
    theirs = note(page(app, "/define/types/Defect", "rana"))
    assert "3 views that you may open" in theirs and re.search(r"Bad ones in the plans , in SPACE-\d+ Hidden plans : How bad", theirs) and theirs.endswith(OTHERS)


def test_the_same_is_said_when_only_views_they_may_not_open_read_it_as_when_none_does(defects):
    h, app = defects
    for vid in ("bad", "here"):
        h.save_view(M(h, "amara" if vid == "bad" else "rana"), json.dumps({"id": vid, "title": "Changed", "widget": [PLAIN]}))
    propose(h, without(KEPT, "severity"))
    shut = note(page(app, "/define/types/Defect", "amara"))
    assert shut == f"Views that read what it removes No view that you may open reads a field this removes. {OTHERS}"
    assert "1 view that you may open reads a field this removes:" in note(page(app, "/define/types/Defect", "rana"))
    h.save_view(M(h, "rana"), json.dumps({"id": "shut", "title": "Changed", "widget": [PLAIN]}))
    assert note(page(app, "/define/types/Defect", "amara")) == shut


def test_nothing_is_said_of_views_where_no_field_goes_nor_once_it_is_decided(defects):
    h, app = defects
    first = propose(h, {**KEPT, "field": [*KEPT["field"], {"name": "seen_by", "type": "string"}]})
    assert "views-lose" not in page(app, "/define/types/Defect", "amara")
    h.withdraw(M(h, "rana"), "type", "Defect", first)
    second = propose(h, without(KEPT, "severity"))
    assert "views-lose" in page(app, "/define/types/Defect", "amara")
    h.withdraw(M(h, "rana"), "type", "Defect", second)
    assert "views-lose" not in page(app, "/define/types/Defect", "amara")


def test_a_change_to_several_types_names_them_once_and_for_each_reader_their_own(defects):
    h, app = defects
    items = [{"kind": "type", "id": d["id"], "source": json.dumps(d)} for d in (without(AREA, "floor"), without(KEPT, "severity", "found"))]
    tid = h.propose_together(M(h, "jo"), items, "simpler")["together"]
    said = note(page(app, f"/define/together/{tid}", "amara"))
    assert "3 views that you may open" in said and "All of them : Found Bad ones : How bad Bad ones here , in SPACE-2 Manual : How bad" in said
    theirs = note(page(app, f"/define/together/{tid}", "rana"))   # (worked out once for both)
    assert "4 views that you may open" in theirs and "Bad ones in the plans" in theirs and "in the plans" not in said
