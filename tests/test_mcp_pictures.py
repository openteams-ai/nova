"""Pictures over MCP (``nova/mcp_pictures.py``, issue #511): a person's chat asks what can be drawn, draws, and changes what it drew. What
matters: it goes by names and never tells one that is out of sight; its numbers are what the person may read, less what no model is shown;
and the code it writes is a draft that nothing here can approve."""
import json

import pytest

from conftest import M
from mcp_yard import CLIENT, call, ok, refused
from nova import acting, data_request, drawings, mcp
from nova.hub import member_ref
from test_mcp_model import SECRET, harbour  # noqa: F401 - a fixture
from test_pictures import CODE, Plans
from yard_world import at

LOAD = {"data": [{"query": "type = Job AND status != done", "by": "status", "totals": "count as n"}], "chart": "bars"}


@pytest.fixture
def plans(hub):
    return Plans(hub)


def chat(plans, who: str, tool: str, **args) -> dict:
    return call(plans.hub, who, tool, args, sid="core", model=True)


def now(hub, ref: str) -> str:
    """The version a chat read: what a change names."""
    return str(hub.records.read(*ref.split("/"))["meta"]["versionId"])


def test_a_picture_is_drawn_and_changed_by_name_and_answers_with_its_numbers_and_a_link(plans):
    got = ok(chat(plans, "liam", "draw_picture", place="Open site", title="Open work", about="How much is open here?", **LOAD))
    assert got["link"] == f"/records/{got['ref']}" and got["key"].startswith("PLN-") and got["note"].startswith("Some records may not be shown")
    assert [(r["status"], r["n"]) for r in got["data"][0]["rows"]] == [("To do", 3), ("In hand", 1)] and "to_approve" not in got
    liam = M(plans.hub, "liam")
    rec = plans.hub.read_record(liam, got["ref"])
    assert (rec["owned_by"]["reference"], rec["about"], rec["chart"]) == (plans.open, "How much is open here?", "bars")
    less = ok(chat(plans, "liam", "change_picture", picture=got["key"], version=got["version"], about="Only what is due by February",
                   data=[{**LOAD["data"][0], "query": "type = Job AND due < 2026-02-01"}]))
    assert less["ref"] == got["ref"] and [(r["status"], r["n"]) for r in less["data"][0]["rows"]] == [("In hand", 1)]
    rec = plans.hub.read_record(liam, got["ref"])
    assert (rec["title"], rec["about"], rec["chart"]) == ("Open work", "How much is open here?\n\nOnly what is due by February", "bars")
    refused(chat(plans, "liam", "change_picture", picture=got["key"], version=got["version"], about="Again", title="Late"), "conflict", "invalid")


def test_what_can_be_drawn_gives_the_fields_the_person_may_read_and_the_picture_as_it_is(plans):
    told = {who: ok(chat(plans, who, "what_can_be_drawn", place="Open site", types=["job"])) for who in ("amara", "jo")}
    fields = {who: {f["name"] for f in got["types"][0]["fields"]} for who, got in told.items()}
    assert fields["amara"] - fields["jo"] == {"cost"} and [t["type"] for t in told["jo"]["types"]] == ["Job"] and told["jo"]["kinds"] == ["Plan"]
    text = chat(plans, "amara", "what_can_be_drawn", place="Open site")["content"][0]["text"]
    assert "one row for each group" in text and "function draw" in text
    plan = plans.plan(chart="bars")
    got = ok(chat(plans, "liam", "what_can_be_drawn", place=plan))
    assert got["picture"]["data"][0]["query"] == "type = Job ORDER BY title" and got["version"] == now(plans.hub, plan)


def test_two_places_of_one_name_are_both_answered_and_one_out_of_sight_is_never_named(plans):
    second = plans.make("Site", name="Open site", owned_by=at(plans.other))
    hidden = plans.make("Site", name="Open site", owned_by=at(plans.yard), people=["amara"], private=True)
    draw = lambda who, place: chat(plans, who, "draw_picture", place=place, title="Open work", about="What is open?", **LOAD)
    asks = draw("liam", "Open site")
    assert refused(asks, "which") and {m["ref"] for m in asks["structuredContent"]["matches"][0]["matches"]} == {plans.open, second}
    assert hidden not in json.dumps(asks) and plans.hub.key_of(hidden) not in json.dumps(asks)
    none, shut = (refused(draw("liam", name), "invalid") for name in ("Shed site", "Shut site"))
    assert none.replace("Shed", "Shut") == shut
    of = lambda who: refused(chat(plans, who, "draw_picture", place=plans.open, title="T", about="?", chart="bars",
                                  data=[{**LOAD["data"][0], "place": "Shut site"}]), "invalid")
    assert "names no record you may read" in of("liam")


def test_code_is_a_draft_a_model_wrote_and_no_chat_can_approve_it(plans):
    hub = plans.hub
    got = ok(chat(plans, "amara", "draw_picture", place=plans.open, title="Boxes", about="Boxes", code=CODE,
                  data=[{"query": "type = Job", "columns": "record, points as size"}]))
    ref = got["to_approve"]["link"].removeprefix("/records/")
    assert hub.read_record(M(hub, "amara"), ref)["status"] == drawings.DRAFT and drawings.by_model(hub, ref)
    assert plans.page("sam", got["ref"]).given is None and plans.page("amara", got["ref"]).given["code"] == CODE
    ok(call(hub, "amara", "move_drawing", {"id": ref, "to": "review", "version": now(hub, ref)}, sid="organization", model=True))
    no = call(hub, "amara", "move_drawing", {"id": ref, "to": "in-force", "version": now(hub, ref)}, sid="organization", model=True)
    assert "a person's to decide" in refused(no, "denied") and no["structuredContent"]["link"] == f"/records/{ref}"
    assert f"/records/{ref}" in mcp._with_data(no)["content"][-1]["text"]   # a chat that gives its model the words alone has the way there too
    late = chat(plans, "amara", "change_picture", picture=got["ref"], version="0", about="Again", title="Late")
    assert mcp._with_data(late) == late   # (one that says it all is not said twice)
    assert drawings.in_force(hub, M(hub, "amara"), ref) is None


def test_other_data_leaves_the_drawing_as_it_was(plans):
    plan = plans.plan(drawing=at(plans.drawing()))
    got = ok(chat(plans, "liam", "change_picture", picture=plan, version=now(plans.hub, plan), about="Only what is open",
                  data=[{"query": "type = Job AND status = todo", "columns": "record, points as size"}]))
    assert "to_approve" not in got and "not_drawn" not in got and len(got["data"][0]["rows"]) == 3
    assert len(plans.hub.search_records(M(plans.hub, "liam"), "Drawing", limit=5)) == 1


def test_a_request_that_does_not_work_is_refused_in_words_and_nothing_is_saved(plans):
    draw = lambda who="jo", **more: refused(chat(plans, who, "draw_picture", place=plans.open, title="T", about="?",
                                                    **{k: v for k, v in {**LOAD, **more}.items() if v}), "invalid", "denied")
    hidden, invented = (draw(data=[{"query": "type = Job", "by": "status", "totals": f"sum({f}) as n"}]) for f in ("cost", "cosx"))
    assert hidden.replace("cost", "cosx") == invented
    assert "or else code" in draw(chart=None)   # neither a chart nor code
    assert plans.hub.search_records(M(plans.hub, "amara"), "Plan", limit=5) == []


def test_no_model_is_shown_what_only_people_are(harbour):  # noqa: F811
    hub, _ = harbour
    una = M(hub, "una")
    asked = data_request.parse([{"name": "notes", "query": "type = Note", "columns": "record, about", "place": "everywhere"},
                                {"name": "kinds", "by": "type", "totals": "count", "place": "everywhere"}])
    def said(me):
        return json.dumps([a.rows for a in data_request.run(hub, me, asked, None)])
    assert SECRET in said(una) and "Dispute" in said(una)
    with acting.acting_for(hub, una, CLIENT) as me:
        got = said(me)
    assert "Tide table" in got and SECRET not in got and "Dispute" not in got


def test_the_tools_are_a_person_s_who_may_make_or_change_a_picture(hub, monkeypatch):
    drawn = {"what_can_be_drawn", "draw_picture", "change_picture"}
    names = lambda who: {t["name"] for t in mcp.tools(hub, "core", M(hub, who))} & drawn
    assert hub.record_type("SpacePicture") and names("liam") == names("rana") == set()   # a type of picture is there, and neither may make one
    Plans(hub)
    assert names("liam") == drawn and hub.may_read(M(hub, "rana"), "Plan") and names("rana") == set()
    hub.authz.write([("group:document-controller", "member", member_ref("rana"))])   # who makes spaces makes their pictures
    assert names("rana") == drawn
    may = hub.may_create
    monkeypatch.setattr(hub, "may_create", lambda who, t: t not in ("Plan", "SpacePicture") and may(who, t))
    assert names("liam") == drawn - {"draw_picture"}   # who may only change one
    monkeypatch.undo()
    assert names("scribe-agent") == set()
