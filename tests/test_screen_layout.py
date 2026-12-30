"""A screen's layout (issue #766): a field says a width, or on a view screen a place, beside its name. Whatever reads a screen's
fields reads either form, and a field its reader does not get takes its layout with it.

Walked on the boatyard of ``gates_yard``, whose day rates only the yard lead reads."""
import copy
import json
import re
from pathlib import Path

import pytest

import specs
from conftest import M
from gates_yard import a_yard
from nova import export, mcp, schema, schema_export, screens
from nova.web.definitions_pages import _without_field
from nova.web.records_pages import side_by_side
from nova.web.server import App
from test_module_added_pages import _at, _get
from nova.workflows import DefinitionError
from test_gates_asked import a_job, stored, the_item, version
from test_screens_on_moves import BIG, BIG_OFF, SIGN_OFF, flow, job, names, the_yard, to_checking
from test_screens_on_the_page import JOB, VIEW, panel
from test_screens import put
from test_structure_owners import TAG, propose, yard as shelves  # noqa: F401 - shelves is a fixture
from test_screen_canvas import BERTH as BARE, in_force, saved_unchanged


BERTH = {**BARE, "screen": [{"id": "create", "on": ["create"], "tab": [{"label": "Main", "fields": ["name", "depth"]},
                                                                      {"label": "Dates", "fields": ["since"]}]}]}


def at(x, y, w=6, h=2):
    return {"x": x, "y": y, "w": w, "h": h}


def a_screen(*tabs, **over):
    return {"id": "s", "title": "S", "tab": [{"label": label, "fields": fields} for label, fields in tabs], **over}


def parsed(*tabs):
    return screens.parse(json.dumps(a_screen(*tabs, shows=True)))


def refused(text, of=screens.parse) -> str:
    with pytest.raises(DefinitionError) as err:
        of(json.dumps(text))
    return " / ".join(err.value.problems)


# ---------------------------------------------------------------------------------------- the text
def test_an_entry_is_read_as_its_name_wherever_the_text_is_read():
    assert schema.entry_names(["title", {"field": "client", "width": 6}, {"field": "due", "at": at(0, 0)}]) == ["title", "client", "due"]
    tab = parsed(("A", ["title", {"field": "client", "width": 6}])).tabs[0]
    assert tab == {"label": "A", "fields": ["title", "client"], "widths": {"client": 6}}
    assert parsed(("A", ["title"])).tabs[0] == {"label": "A", "fields": ["title"]}


def test_placed_fields_are_read_top_to_bottom_and_then_left_to_right():
    sc = parsed(("A", [{"field": "c", "at": at(0, 4)}, {"field": "b", "at": at(6, 0)}, {"field": "a", "at": at(0, 0)}]))
    assert sc.fields == ["a", "b", "c"]


@pytest.mark.parametrize("fields, says", [
    ([{"field": "a", "width": 0}], "width is 1 to 12"),
    ([{"field": "a", "width": 13}], "width is 1 to 12"),
    ([{"field": "a", "width": True}], "width is 1 to 12"),
    ([{"field": "a", "width": 6, "at": at(0, 0)}], "not both"),
    ([{"field": "a", "colour": "red"}], "fields is a list of field names"),
    ([{"width": 6}], "fields is a list of field names"),
    ([{"field": "a", "at": at(8, 0)}], "at is"),
    ([{"field": "a", "at": {"x": 0, "y": 0}}], "at is"),
    ([{"field": "a", "at": at(0, 0)}, "b"], "all placed"),
    ([{"field": "a", "at": at(0, 0)}, {"field": "b", "width": 6}], "all placed"),
    ([{"field": "a", "at": at(0, 0)}, {"field": "b", "at": at(5, 1)}], "cells another field has"),
])
def test_a_layout_that_is_none_is_refused_in_words(fields, says):
    assert says in refused(a_screen(("A", fields)))


def test_what_another_writing_adds_to_a_placed_tab_stands_under_the_placed_ones():
    tabs: list = []
    problems: list = []
    schema.screen_tabs([{"label": "A", "fields": [{"field": "a", "at": at(0, 0)}]}], "s", problems, str, tabs)
    schema.screen_tabs([{"label": "A", "fields": ["b"]}], "s", problems, str, tabs)
    schema.screen_tabs([{"label": "A", "fields": [{"field": "c", "at": at(0, 0)}]}], "s", problems, str, tabs)
    assert not problems and tabs == [{"label": "A", "fields": ["a", "b", "c"], "at": {"a": at(0, 0)}}]


def of_type(**screen):
    return {"id": "Boat", "scheme": "yardwork", "field": [{"name": "due", "type": "date"}], "screen": [
        {"tab": [{"fields": [{"field": "due", "at": at(0, 0)}]}], **screen}]}


@pytest.mark.parametrize("screen", [{"id": "create"}, {"id": "edit"}, {"id": "main", "on": ["create", "view"]}, {"id": "sign-off"}])
def test_places_on_a_form_are_refused(screen):
    assert "a form is filled in from top to bottom" in refused(of_type(**screen), schema.parse)


def test_places_on_a_screen_a_move_names_are_refused():
    doc = of_type(id="view")
    doc["field"].append({"name": "stage", "type": "choice", "choices": ["a", "b"]})
    doc["lifecycle"] = {"field": "stage", "initial": "a", "transition": [{"from": ["a"], "to": "b", "screen": "view"}]}
    assert "a form is filled in from top to bottom" in refused(doc, schema.parse)


@pytest.mark.parametrize("screen", [{"id": "view"}, {"id": "main", "on": ["view"]}])
def test_a_view_screen_may_place_its_fields(screen):
    assert schema.parse(json.dumps(of_type(**screen))).own_screen("view").tabs[0]["at"] == {"due": at(0, 0)}


def test_a_shared_screen_that_places_is_shown_to_view_alone():
    boat = schema.parse(json.dumps({"id": "Boat", "scheme": "yardwork", "field": [{"name": "due", "type": "date"}]}))
    sc = screens.parse(json.dumps(a_screen(("A", [{"field": "due", "at": at(0, 0)}]), shows=True)))
    assert screens.misfits(boat, "view", sc) == []
    for name in ("create", "edit", "sign-off"):
        assert "a form is filled in" in " ".join(screens.misfits(boat, name, sc))


def test_the_published_schema_takes_every_form_of_an_entry():
    said = a_screen(("A", ["a", {"field": "b", "width": 6}, {"field": "c", "at": at(0, 0), "remark": "why"}]))
    sch = schema_export.schemas()[schema_export.schema_for(Path("modules/x/screens/s.json"))]
    assert schema_export.validate(sch, said) == []
    assert schema_export.validate(sch, a_screen(("A", [{"width": 6}])))


def test_a_field_taken_off_a_type_is_taken_off_its_screens_in_either_form():
    doc = {"field": [{"name": "a"}, {"name": "b"}], "screen": [{"id": "create", "tab": [{"fields": [{"field": "a", "width": 6}, "b"]}]}]}
    _without_field(doc, "a")
    assert doc["screen"][0]["tab"][0]["fields"] == ["b"]


# ---------------------------------------------------------------------------------------- what draws it
def test_a_field_with_nothing_to_draw_leaves_no_cell_and_places_stay():
    items = [("a", "<i>a</i>"), ("b", ""), ("c", "<i>c</i>")]
    ordered = side_by_side({"widths": {"a": 6, "b": 6}}, items)
    assert re.findall(r'style="([^"]*)"', ordered) == ["grid-column:span 6", "grid-column:span 12"]
    placed = side_by_side({"at": {"a": at(0, 0), "b": at(6, 0)}}, items)
    assert re.findall(r'style="([^"]*)"', placed) == ["grid-column:1/span 6;grid-row:1/span 2", "grid-column:1/-1;grid-row:3"]
    assert side_by_side({}, [("a", "")]) == ""


def test_a_tab_never_names_a_field_left_out_of_it():
    sc = parsed(("A", [{"field": "what", "width": 6}, {"field": "rate", "width": 6}]), ("B", [{"field": "due", "at": at(0, 0)}]))
    shown = screens.page_tabs(sc, {"rate"})
    assert shown[0] == {"id": "screen-a", "label": "A", "fields": ["what"], "widths": {"what": 6}}
    assert shown[1]["at"] == {"due": at(0, 0)}


# ---------------------------------------------------------------------------------------- moves, work, the chat
def wide(doc, width=6):
    out = copy.deepcopy(doc)
    for t in out["tab"]:
        t["fields"] = [{"field": n, "width": width} for n in t["fields"]]
    return out


@pytest.fixture
def moves_hub(tmp_path_factory, monkeypatch):
    return a_yard(tmp_path_factory.getbasetemp() / "layout-on-moves", monkeypatch, key="layout-on-moves", job=job(), flow=flow(), edit=the_yard,
                  files={"types/BigJob.json": BIG, "screens/yard-sign-off.json": wide(SIGN_OFF), "screens/yard-big-off.json": wide(BIG_OFF)})


def test_a_dialog_for_work_lays_the_screens_fields_side_by_side(moves_hub):
    hub = moves_hub
    ref = to_checking(hub)
    got = _get(hub, "bo", f"/items/{the_item(hub, ref)['id']}/answer?outcome=pass")
    got = got[got.index("<main"):]
    assert names(got)[:5] == ["outcome", "record:hours", "record:due", "record:slip_note", "record:paint"]
    assert got.count('class="scr-cell" style="grid-column:span 6"') == 4 and "Day rate" not in got


def test_a_move_by_hand_and_a_chats_tool_ask_a_screen_with_widths(moves_hub):
    hub = moves_hub
    ref = to_checking(hub)
    args = {"id": ref.split("/")[1], "to": "working", "version": version(hub, ref), "answer": {"note": "so"}}
    said = mcp.call_tool(hub, "organization", M(hub, "bo"), "move_job", args)
    assert said["isError"] and "Due" in json.dumps(said)
    said = mcp.call_tool(hub, "organization", M(hub, "bo"), "move_job", {**args, "due": "2027-03-01", "assign": "Bo Zwicker"})
    assert not said.get("isError"), said
    assert stored(hub, ref)["due"] == "2027-03-01"


def test_the_screen_as_somebody_sees_it_names_no_field_they_may_not_read(moves_hub):
    hub = moves_hub
    ref = to_checking(hub)
    item = the_item(hub, ref)
    run = hub.engine.run(item["run_id"])
    view = hub.engine.screen_view(M(hub, "bo"), run, hub.engine.step_of(item)[2], "pass")
    assert [set(t.get("widths", {})) for t in view["tabs"]] == [{f["name"] for f in t["fields"]} for t in view["tabs"]]
    assert "rate" not in json.dumps(view["tabs"])


# ---------------------------------------------------------------------------------------- the record's page, a new record, export
def placed_view():
    out = {**copy.deepcopy(VIEW), "shows": True}
    out["tab"][0]["fields"] = [{"field": "hours", "width": 6}, {"field": "paint", "width": 6}]
    out["tab"][1]["fields"] = [{"field": "rate", "at": at(0, 0)}]
    out["tab"][2]["fields"] = [{"field": "due", "at": at(6, 0)}, {"field": "keeper", "at": at(0, 2)}]
    out["tab"][3]["fields"] = ["report", "what"]
    return out


@pytest.fixture
def page_hub(tmp_path_factory, monkeypatch):
    return a_yard(tmp_path_factory.getbasetemp() / "layout-on-the-page", monkeypatch, key="layout-on-the-page", job=JOB, edit=the_yard,
                  files={"screens/yard-job-page.json": placed_view()})


def test_the_record_page_lays_out_its_view_screen_for_each_reader(page_hub):
    hub = page_hub

    def page(ref, who="bo", q=""):
        code, headers, said = App(hub, dev=False).handle("GET", f"/records/{ref}{q}", _at(hub, who), b"")
        if code == 303:   # a job is read inside its berth holder
            code, headers, said = App(hub, dev=False).handle("GET", dict(headers)["Location"], _at(hub, who), b"")
        assert code == 200, (code, headers)
        got = said.decode()
        return got[got.index("<main"):]
    ref = a_job(hub, due="2027-03-01", hours=3, keeper="bo", paint="red")
    hub.update_record(M(hub, "una"), ref, {"rate": 90})
    first = panel(page(ref))
    assert first.count('class="scr-cell" style="grid-column:span 6"') == 2
    when = panel(page(ref, q="?tab=screen-when-how-long"))
    assert re.findall(r'style="(grid-column:[^"]*)"', when) == ["grid-column:7/span 6;grid-row:1/span 2",
                                                                "grid-column:1/span 6;grid-row:3/span 2"]
    assert "90" in panel(page(ref, "una", "?tab=screen-money"))
    kept = page(ref, "bo", "?tab=screen-money")
    assert "Day rate" not in kept and "screen-money" not in kept


def test_a_screen_a_space_s_specification_gives_is_laid_out_there(hub):
    """The same record type, another order and widths: the screen is a definition of its own, chosen by the space."""
    specs.lending(hub)
    put(hub, "screen", {"id": "loan-intake", "title": "Intake", "tab": [{"label": "Intake", "fields": [
        {"field": "due", "width": 4}, {"field": "item", "width": 8}, "owned_by"]}]})
    put(hub, "screen", {"id": "loan-face", "title": "Face", "shows": True, "tab": [{"label": "Face", "fields": [
        {"field": "due", "at": at(6, 0)}, {"field": "item", "at": at(0, 0)}]}]})
    ref = specs.approve(hub, specs.draft(hub, specs.SCREENS, screens=[
        {"type": "EquipmentLoan", "action": "create", "screen": "loan-intake"}, {"type": "EquipmentLoan", "action": "view", "screen": "loan-face"}]))
    shed = specs.space(hub, "Shed", screen_specification=ref)
    form = _get(hub, "amara", f"/records/EquipmentLoan/new?owned_by={shed}")
    assert re.findall(r'class="scr-cell" style="([^"]*)"', form) [:2] == ["grid-column:span 4", "grid-column:span 8"]
    assert form.index('name="due"') < form.index('name="item"')
    loan = hub.create_record(M(hub, "amara"), "EquipmentLoan", {"item": "Ladder", "due": "2027-03-01", "owned_by": {"reference": shed}})
    got = _get(hub, "amara", f"/records/EquipmentLoan/{loan['id']}")
    # (the item is the record's title, so it is said above and is no row; the date stays where it was placed)
    assert re.findall(r'class="scr-cell" style="([^"]*)"', got) == ["grid-column:7/span 6;grid-row:1/span 2"]


def test_an_export_reads_a_laid_out_screen_in_its_order(page_hub):
    hub = page_hub
    ref = a_job(hub, due="2027-03-01", hours=3)
    rtype, rid = ref.split("/")
    rows = export.record_rows(hub, M(hub, "una"), hub.record_type(rtype), hub.records.read(rtype, rid))
    said = [label for label, _ in rows]
    assert said.index("Hours") < said.index("Due")


# ---------------------------------------------------------------------------------------- the canvas, and forms
def berth():
    doc = copy.deepcopy(BERTH)
    doc["screen"][0]["tab"][0]["fields"] = [{"field": "name", "width": 6}, {"field": "depth", "width": 6}]
    doc["screen"].append({"id": "view", "tab": [{"label": "Main", "fields": [
        {"at": at(6, 0), "field": "depth"}, {"field": "name", "at": at(0, 0), "remark": "first"}]},
        {"label": "Dates", "fields": [{"field": "since"}]}]})
    return doc


def test_a_laid_out_screen_opened_and_saved_unchanged_keeps_its_text(hub):
    put(hub, "type", BARE)
    for sid, screen in (("made", {"tab": [{"label": "Main", "fields": [{"field": "name", "width": 6}, {"field": "depth", "width": 6}]}]}),
                        ("face", {"shows": True, "tab": [{"label": "Main", "fields": [
                            {"at": at(6, 0), "field": "depth"}, {"field": "name", "at": at(0, 0), "remark": "first"}]},
                            {"label": "Dates", "fields": [{"field": "since"}]}]})):
        put(hub, "screen", {"id": sid, "title": sid, "for": "Berth", **screen})
        assert saved_unchanged(hub, sid) == in_force(hub, "screen", sid), sid


def test_a_create_form_puts_two_fields_side_by_side_and_one_without_widths_is_as_before(hub):
    put(hub, "type", berth())
    got = _get(hub, "amara", "/records/Berth/new")
    assert got.count('class="scr-cell" style="grid-column:span 6"') == 2
    assert got.index('name="name"') < got.index('name="depth"')
    put(hub, "type", BERTH)
    assert 'class="scr' not in _get(hub, "amara", "/records/Berth/new")


def test_a_change_of_what_a_type_is_part_of_finds_the_field_on_its_screen_in_either_form(shelves):  # noqa: F811
    screen = {"id": "create", "on": ["create"], "tab": [{"fields": [{"field": "on", "width": 6}, {"field": "title", "width": 6}]}]}
    una, finn = shelves.member("una"), shelves.member("finn")
    shelves.approve(finn, "type", "Tag", shelves.propose("type", una, json.dumps({**TAG, "screen": [screen]}), "a screen")["version"])
    code, doc = propose(shelves, "Tag", "add-owner", "Rack")
    assert code == 303 and doc["screen"] == [screen], doc
