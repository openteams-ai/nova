"""``<workflow>/<state>`` names that workflow's state where the records are known by the state's id too, and a state that no
workflow has is refused (#768)."""
import json
import re

import pytest

from conftest import M, tree_org
from nova import expr, listing, mcp, mcp_shapes, query, state_keys, views
from nova.hub import Invalid
from nova.workflows import DefinitionError
from specs import WORKFLOWS, approve, draft, follows, space
from test_check_together import in_force
from test_mcp import enable
from test_mcp_setup import SETUP, call, on, text_of
from test_views_of_workflow_states import deal, flow
from test_views_of_workflow_states import deal as sold, shop as own_shop  # noqa: F401 - a fixture

WAY = flow("deal-way", "Sell", ("lead", "Lead", "waiting", False), ("won", "Won", "done", True), ("lost", "Lost", "waiting", True))
DEAL = {"id": "Deal", "extends": "Page", "scheme": "documents", "owner": ["Space"], "key": "DEAL", "label": "Deal", "plural": "Deals",
        "workflow": "deal-way",
        "field": [{"name": "customer", "type": "string", "required": True}, {"name": "value", "type": "number"}]}


@pytest.fixture
def shop(hub):
    tree_org(hub)
    try:   # the type names the workflow, and so does the space's specification: the records are known by the bare id
        in_force(hub, ("type", {k: v for k, v in DEAL.items() if k != "workflow"}), ("workflow", WAY), ("type", DEAL))
    except Exception as exc:
        raise AssertionError(exc.problems)
    spec = approve(hub, draft(hub, WORKFLOWS, workflows=follows(Deal="deal-way")))
    yard = space(hub, "Yard", workflow_specification=spec)
    deal(hub, yard, "Roy", "won", value=30)
    deal(hub, yard, "Tremblay", value=5)
    return hub, yard


def view(*made: dict) -> str:
    return json.dumps({"id": "deals", "title": "Deals", "widget": [{"source": "records", "type": "Deal", **w} for w in made]})


def drawn(hub, who: str, *made: dict) -> list[dict]:
    return views.compute(hub, M(hub, who), views.parse(view(*made), hub))


def test_the_records_are_known_by_the_bare_id(shop):
    hub, _ = shop
    assert not state_keys.of(hub, M(hub, "rana"), hub.record_type("Deal"))


@pytest.mark.parametrize("where, total", [
    ("record.state == 'deal-way/won'", 1), ("record.status == 'deal-way/won'", 1), ("'deal-way/won' == record.status", 1),
    ("record.status != 'deal-way/won'", 1), ("record.status in ['deal-way/won', 'deal-way/lead']", 2),
    ("record.status == 'won'", 1)])
def test_a_view_reads_the_state_written_in_full(shop, where, total):
    hub, _ = shop
    count, = drawn(hub, "rana", {"kind": "count", "where": where})
    assert count["total"] == total and not count.get("aside")


def test_another_workflow_s_name_names_nothing(shop):
    hub, _ = shop
    count, = drawn(hub, "rana", {"kind": "count", "where": "record.status == 'other-way/won'"})
    assert count["total"] == 0
    assert "no record of Deal can have the state 'other-way/won': say lead or lost or won" in count["aside"]


def test_a_quick_filter_a_chart_a_number_and_a_board_s_columns(shop):
    hub, _ = shop
    open_only = "record.status != 'deal-way/won' and record.status != 'deal-way/lost'"
    chart, board, table = drawn(
        hub, "rana", {"kind": "chart", "group_by": "status", "measure": "sum(value)", "where": open_only},
        {"kind": "board", "group_by": "status", "column": [{"label": "Closed", "states": ["deal-way/won", "deal-way/lost"]}]},
        {"kind": "table", "columns": ["customer", {"label": "How", "cases": [
            {"when": "record.state == 'deal-way/won'", "say": "sold"}, {"say": "open"}]}]})
    assert chart["counts"] == {"Lead": 5}
    assert board["board_columns"][0]["states"] == ["won", "lost"]
    assert [table["value"](r, table["columns"][1]["path"]) for r in table["rows"]].count("sold") == 1


def test_a_search_a_list_s_filter_and_the_query(shop):
    hub, _ = shop
    me = M(hub, "rana")
    for words in ("state = 'deal-way/won'", "status = 'deal-way/won'"):
        got = query.run(hub, me, f"type = Deal and {words}")
        assert [r["title"] for r in got.rows] == ["Roy"], words
        with pytest.raises(query.QueryError):
            query.run(hub, me, f"type = Deal and {words.replace('deal-way', 'other-way')}")
    lst = listing.parse(hub, me, hub.record_type("Deal"), {"f.status": "deal-way/won"})
    assert [r["customer"] for r in hub.search_records(me, "Deal", match=lst.match)] == ["Roy"]


@pytest.mark.parametrize("word", ["deal-way/sold", "sold", "other-way/won", "Won"])
def test_the_check_refuses_a_state_no_workflow_has(shop, word):
    hub, _ = shop
    text = view({"kind": "count", "where": f"record.status == '{word}'"})
    with pytest.raises(DefinitionError) as no:
        hub.check_view_text(text, None, M(hub, "rana"))
    assert f"no record of Deal can have the state {word!r}: say lead or lost or won" in str(no.value.problems)


def test_the_check_takes_the_state_in_full(shop):
    hub, _ = shop
    hub.check_view_text(view({"kind": "count", "where": "record.state == 'deal-way/won'"}), None, M(hub, "rana"))


def test_a_query_and_a_filter_name_the_states_there_are(shop):
    hub, _ = shop
    me = M(hub, "rana")
    with pytest.raises(query.QueryError, match="no state is called 'other-way/won': say lead or lost or won"):
        query.run(hub, me, "type = Deal and state = 'other-way/won'")
    with pytest.raises(Invalid, match="not one of its choices"):
        hub.save_filter(me, "Sold", "Deal", {"f.status": "other-way/won"})
    hub.save_filter(me, "Sold", "Deal", {"f.status": "deal-way/won"})


def test_a_view_in_force_with_a_word_that_matches_nothing_says_so_to_whoever_may_change_it(shop, monkeypatch):
    hub, _ = shop
    text = view({"kind": "count", "where": "record.status == 'sold'"})
    monkeypatch.setattr(type(hub), "state_word_problems", lambda self, member, widgets: [])
    hub.save_view(M(hub, "rana"), text)   # as one kept before the check refused it
    monkeypatch.undo()
    saved = hub.view("deals")
    theirs, = views.compute(hub, M(hub, "rana"), saved)
    assert "no record of Deal can have the state 'sold': say lead or lost or won" in theirs["aside"]
    other, = views.compute(hub, M(hub, "sam"), saved)
    assert "sold" not in (other.get("aside") or "")


def test_the_chat_s_check_of_a_view_and_its_query(shop):
    hub, _ = shop
    on(hub)

    def view_of(word):
        return {"kind": "view", "id": "deals", "text": view({"kind": "count", "where": f"record.status == '{word}'"})}
    refused = text_of(call(hub, SETUP, "rana", "check_change", view_of("other-way/won")))
    assert "can have the state 'other-way/won': say lead or lost or won" in str(refused["problems"])
    assert not text_of(call(hub, SETUP, "rana", "check_change", view_of("deal-way/won"))).get("problems")
    enable(hub, "core")
    got = call(hub, "core", "rana", "query_records", {"query": "type = Deal and state = 'deal-way/won'"})
    assert [r["title"] for r in text_of(got)["records"]] == ["Roy"], got


def test_a_workflow_s_own_state_in_a_column_of_cases(own_shop):
    hub, at = own_shop
    sold(hub, at["Yard"], "Roy", "qualified", "proposal", "won")
    sold(hub, at["Dock"], "Gagnon", "doing", "won")
    table, = views.compute(hub, M(hub, "rana"), views.parse(view({"kind": "table", "columns": ["customer", {"label": "How", "cases": [
        {"when": "record.status == 'sales-flow/won'", "say": "sold"}, {"say": "other"}]}]}), hub))
    cell = table["columns"][1]["path"]
    assert {table["value"](r, "customer"): table["value"](r, cell) for r in table["rows"]} == {"Roy": "sold", "Gagnon": "other"}


@pytest.mark.parametrize("sign, word", [("||", "or"), ("&&", "and")])
def test_the_refusal_of_a_condition_says_the_word_to_write(sign, word):
    with pytest.raises(expr.ExprError, match=re.escape(f"write {word}, not {sign}")):
        expr.Parser(f"record.status == 'won' {sign} record is open").parse()


def test_the_example_a_chat_is_given_works(shop):
    hub, _ = shop
    said = mcp_shapes.VIEW[0][-1]
    widget = json.loads(said[said.index("{"):said.rindex("}") + 1].replace("sum(amount)", "sum(value)").replace("order-way/held", "deal-way/lead"))
    deal(hub, shop[1], "Gagnon", value=7)
    chart, = drawn(hub, "rana", {**widget, "where": "record is open"})
    assert chart["counts"] == {"Lead": 12}
    chart, = drawn(hub, "rana", widget)
    assert chart["counts"] == {}


def test_the_states_by_id_are_worked_out_once_in_a_request(shop, monkeypatch):
    hub, _ = shop
    asked = []
    real = state_keys.by_id
    monkeypatch.setattr(state_keys, "by_id", lambda hub, tids, member=None: asked.append(member) or real(hub, tids, member))
    with hub.definitions_read_once(request=True):
        drawn(hub, "rana", *({"kind": "count", "where": f"record.status == 'sold-{i}'"} for i in range(6)))
    assert len([m for m in asked if m]) == 1


def test_the_chat_s_search_takes_the_state_by_its_id_and_in_full(shop):
    hub, _ = shop
    enable(hub, "core")
    sid = next(s for s in ("core", "organization") if any(t["name"] == "search_deal" for t in mcp.tools(hub, s, M(hub, "rana"))))
    tool = next(t for t in mcp.tools(hub, sid, M(hub, "rana")) if t["name"] == "search_deal")
    assert {"won", "deal-way/won"} <= set(tool["inputSchema"]["properties"]["state"]["enum"])
    for word in ("won", "deal-way/won"):
        got = call(hub, sid, "rana", "search_deal", {"state": word})
        assert [r["title"] for r in text_of(got)["records"]] == ["Roy"], (word, got)
