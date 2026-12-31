"""A view over a type that lists no states reads the states of the workflows its records follow, or will follow (#768)."""
import html
import json
import re

import pytest

from conftest import M, dms_org, item_for, snapshot_hub, tree_org
from nova import views, web_access
from nova.hub import Invalid
from nova.pack import MODULES_DIR
from nova.workflows import DefinitionError
from sbir_people import ORG, install_with_people
from specs import WORKFLOWS, approve, draft, follows, space
from test_check_together import in_force
from test_module_workflows import open_run
from test_web import browser, call, server, token  # noqa: F401 - server is a fixture

DEAL = {"id": "Deal", "extends": "Page", "scheme": "documents", "owner": ["Space"], "key": "DEAL", "label": "Deal", "plural": "Deals",
        "field": [{"name": "customer", "type": "string", "required": True}, {"name": "value", "type": "number"}]}
NOTE = {"id": "Scrap", "extends": "Page", "scheme": "documents", "owner": ["Space"], "key": "SCR", "label": "Scrap", "plural": "Scraps",
        "field": [{"name": "customer", "type": "string", "required": True}]}


def flow(fid: str, title: str, *states) -> dict:
    """A workflow of ``states`` (``(id, label, tone, finished)``), each moved by hand to the next, and to each finished one."""
    ids = [s[0] for s in states]
    ends = {s[0] for s in states if s[3]}
    edges = [(a, b) for i, a in enumerate(ids) if a not in ends for b in {*ids[i + 1:i + 2], *ends} if b != a]
    return {"id": fid, "title": title, "record": "Deal", "summary": "A deal, followed to its end.", "start": {"to": ids[0]},
            "state": [{"id": i, "label": label, "tone": tone, **({"terminal": True} if end else {"work": [
                {"id": f"follow-{i}", "title": "Follow it up", "kind": "task", "default_to": ["mover"], "gates": [{"gate": "a-person"}]}]})}
                for i, label, tone, end in states],
            "edge": [{"id": f"{a}-{b}", "from": a, "to": b, "label": f"To {b}"} for a, b in sorted(edges)]}


SALES = flow("sales-flow", "Sell", ("lead", "Lead", "waiting", False), ("qualified", "Qualified", "active", False),
             ("proposal", "Proposal", "attention", False), ("won", "Won", "done", True), ("lost", "Lost", "waiting", True))
SERVICE = flow("service-flow", "Serve", ("asked", "Asked", "waiting", False), ("doing", "Doing", "active", False),
               ("won", "Won", "done", True))


@pytest.fixture
def shop(hub):
    tree_org(hub)
    try:
        in_force(hub, ("type", DEAL), ("type", NOTE), ("workflow", SALES), ("workflow", SERVICE))
    except Exception as exc:
        raise AssertionError(exc.problems)
    spaces = {}
    for name, fid in (("Yard", "sales-flow"), ("Dock", "service-flow")):
        spec = approve(hub, draft(hub, WORKFLOWS, workflows=follows(Deal=fid)))
        spaces[name] = space(hub, name, workflow_specification=spec)
    return hub, spaces


def deal(hub, where: str, customer: str, *moves: str, value: int = 10) -> str:
    try:
        ref = "Deal/" + hub.create_record(M(hub, "rana"), "Deal", {"title": customer, "customer": customer, "value": value, "owned_by": {"reference": where}})["id"]
    except Exception as exc:
        raise AssertionError(exc.problems)
    at = hub.records.read(*ref.split("/", 1))["status"]
    for to in moves:   # the work of the state it is in moves it on
        item = item_for(hub, open_run(hub, hub.records.read(*ref.split("/", 1))["meta"]["workflow"], ref), f"follow-{at}")
        hub.engine.complete(M(hub, "rana"), item, {"outcome": f"{at}-{to}"})
        at = to
        assert hub.records.read(*ref.split("/", 1))["status"] == to
    return ref


def widgets(hub, who: str, *made: dict, **view) -> list[dict]:
    source = json.dumps({"id": "deals", "title": "Deals", "widget": [{"source": "records", "type": "Deal", **w} for w in made]}, **view)
    return views.compute(hub, M(hub, who), views.parse(source, hub))


CHART = {"kind": "chart", "group_by": "status"}
BOARD = {"kind": "board", "group_by": "status"}
TABLE = {"kind": "table", "columns": ["customer", "status"], "sort": "status"}


def said(d: dict) -> list[tuple]:
    """A chart's bars or a board's columns, each with its words and number."""
    return [(d["stage_words"].get(k, k), n) for k, n in d["counts"].items()]


def columns(d: dict) -> list[str]:
    return [d["stage_words"][k] for k in d["reach"]]


def test_a_chart_a_board_a_table_and_a_number_read_the_workflow_s_states(shop):
    hub, at = shop
    deal(hub, at["Yard"], "Roy", "qualified", "proposal", "won")
    deal(hub, at["Yard"], "Tremblay")
    deal(hub, at["Yard"], "Gagnon", "qualified")
    chart, board, table, count = widgets(hub, "rana", CHART, BOARD, TABLE,
                                         {"kind": "count", "where": "record.status != 'sales-flow/won'"})
    assert said(chart) == [("Lead", 1), ("Qualified", 1), ("Won (Sell)", 1)]
    assert columns(board) == ["Lead", "Qualified", "Proposal", "Won (Sell)", "Lost", "Asked", "Doing", "Won (Serve)"]
    assert [(table["value"](r, "customer"), table["value"](r, "status")) for r in table["rows"]] == [
        ("Tremblay", "Lead"), ("Gagnon", "Qualified"), ("Roy", "Won (Sell)")]
    assert count["total"] == 2


def test_state_is_taken_as_status_is_and_so_are_a_state_s_words(shop, at_a_page):
    hub, at = shop
    hub.set_limit(M(hub, "rana"), at["Dock"], "see", ["rana"])   # sam reads the one space, so one workflow
    deal(hub, at["Yard"], "Roy", "qualified", "proposal", "won")
    deal(hub, at["Yard"], "Tremblay", value=5)
    chart, table, worked, numbers, quick = widgets(
        hub, "sam", {"kind": "chart", "group_by": "state"}, {"kind": "table", "columns": ["state"], "where": "record.state == 'Lead'"},
        {"kind": "chart", "group_by": "state", "measure": "sum(value)"}, {"kind": "count", "where": "record.status in ['Won']"},
        {"kind": "table", "columns": ["status"], "where": "record.status != 'Lead'"})
    assert said(chart) == [("Lead", 1), ("Won", 1)]
    assert [table["value"](r, "status") for r in table["rows"]] == ["Lead"]
    assert list(worked["counts"].items()) == [("Lead", 5), ("Won", 10)]
    assert numbers["total"] == 1 and [r["customer"] for r in quick["rows"]] == ["Roy"]


def test_a_board_with_no_card_has_the_states_of_the_workflow_a_space_gives(shop):
    hub, _ = shop
    board, = widgets(hub, "rana", BOARD)
    assert sorted(columns(board)) == sorted(["Lead", "Qualified", "Proposal", "Won (Sell)", "Lost", "Asked", "Doing", "Won (Serve)"])


def test_two_spaces_with_different_workflows_in_one_view(shop):
    hub, at = shop
    deal(hub, at["Yard"], "Roy", "qualified", "proposal", "won")
    deal(hub, at["Dock"], "Tremblay", "doing", "won")
    deal(hub, at["Dock"], "Gagnon")
    chart, board = widgets(hub, "rana", CHART, BOARD)
    assert said(chart) == [("Won (Sell)", 1), ("Asked", 1), ("Won (Serve)", 1)]
    summed, = widgets(hub, "rana", {"kind": "chart", "group_by": "status", "measure": "sum(value)"})
    assert list(summed["counts"].items()) == [("Won (Sell)", 10), ("Asked", 10), ("Won (Serve)", 10)]
    assert columns(board) == ["Lead", "Qualified", "Proposal", "Won (Sell)", "Lost", "Asked", "Doing", "Won (Serve)"]
    asked, = widgets(hub, "rana", {"kind": "count", "where": "record.status == 'won'"})
    assert "more than one workflow has a state 'won'" in asked["note"]


def test_a_reader_of_one_space_is_told_that_space_s_states_and_counts_its_records(shop, at_a_page):
    hub, at = shop
    deal(hub, at["Yard"], "Roy")
    deal(hub, at["Dock"], "Tremblay", "doing")
    hub.set_limit(M(hub, "rana"), at["Dock"], "see", ["rana"])
    chart, board, count = widgets(hub, "sam", CHART, BOARD, {"kind": "count", "where": "record.status != 'Won'"})
    assert said(chart) == [("Lead", 1)] and count["total"] == 1
    assert columns(board) == ["Lead", "Qualified", "Proposal", "Won", "Lost"]
    assert set(board["stage_words"].values()) == {"Lead", "Qualified", "Proposal", "Won", "Lost"}


def test_a_type_that_follows_no_workflow_has_no_status(shop):
    hub, _ = shop
    with pytest.raises(DefinitionError) as no:
        views.parse(json.dumps({"id": "scraps", "title": "Scraps", "widget": [
            {"kind": "board", "source": "records", "type": "Scrap", "group_by": "status"}]}), hub)
    assert "Scrap has no field 'status'" in " ".join(no.value.problems)


def test_the_view_builder_offers_state_and_saves_it(shop, server):
    hub, at = shop
    deal(hub, at["Yard"], "Roy")
    code, page = call(server, "GET", "/define/views/new", token(hub, "rana"))
    boot = json.loads(re.search(r'id="dz-boot">(.*?)</script>', page, re.S).group(1))
    offered = {t["id"]: t for t in boot["catalog"]["types"]}
    state = next(f for f in offered["Deal"]["fields"] if f["name"] == "status")
    assert state["filter"] and offered["Deal"]["lifecycle"] == "status"
    assert state["labels"]["sales-flow/lead"] == "Lead" and state["labels"]["service-flow/won"] == "Won (Serve)"
    assert not [f for f in offered["Scrap"]["fields"] if f["name"] == "status"] and offered["Scrap"]["lifecycle"] is None
    source = views.to_text({"id": "pipeline", "title": "Pipeline", "widget": [
        {"kind": "board", "type": "Deal", "group_by": "status",
         "filter": {"match": "all", "rules": [{"path": "status", "op": "!=", "value": "sales-flow/won"}]}}]})
    send = browser(server, f"nova_session={hub.start_session(M(hub, 'rana'))}")
    code, _ = send("POST", "/define/views/design", {"source": source, "note": ""})
    assert code == 303 and hub.view("pipeline").widgets[0]["group_by"] == "status"
    code, page = call(server, "GET", "/views/pipeline", token(hub, "rana"))
    assert code == 200 and "Qualified" in page and "sales-flow/qualified</" not in page


def test_a_card_moves_only_along_its_own_workflow(shop, server):
    hub, at = shop
    ref = deal(hub, at["Dock"], "Tremblay")
    hub.save_view(M(hub, "rana"), json.dumps({"id": "pipeline", "title": "Pipeline", "widget": [
        {"kind": "board", "type": "Deal", "group_by": "status"}]}), "")
    send = browser(server, f"nova_session={hub.start_session(M(hub, 'rana'))}")
    code, page = send("GET", "/views/pipeline")
    offered = json.loads(html.unescape(re.search(r"data-moves=['\"](\{.*?\})['\"]", page).group(1)))
    assert code == 200 and offered and all(k.startswith("service-flow/") for k in offered)   # where a drop is taken
    code, page = send("POST", f"/records/{ref}/move", {"to": "sales-flow/qualified", "_back": "/views/pipeline", "_ask": "1"})
    assert code == 422 and "moves only along the states of its own workflow" in page
    assert hub.records.read(*ref.split("/", 1))["status"] == "asked"


def test_the_list_of_the_type_filters_and_sorts_by_its_state(shop, server):
    hub, at = shop
    refs = [deal(hub, at["Yard"], "Roy", "qualified"), deal(hub, at["Yard"], "Tremblay"), deal(hub, at["Dock"], "Gagnon")]
    rana = token(hub, "rana")

    def listed(query: str) -> list[str]:
        """The deals the list at ``query`` links to, in the order it does."""
        code, page = call(server, "GET", f"/records/Deal{query}", rana)
        assert code == 200
        main = page[page.index("<main"):]
        return sorted((r for r in refs if f'href="/records/{r}"' in main), key=lambda r: main.index(f'href="/records/{r}"'))

    code, page = call(server, "GET", "/records/Deal", rana)
    assert re.search(r'<option value="sales-flow/qualified"[^>]*>Qualified<', page)
    assert listed("?f.status=Qualified") == [refs[0]]
    assert listed("?sort=status") == [refs[1], refs[0], refs[2]]   # each workflow's own order


def test_the_page_of_a_view_draws_every_kind_of_widget(shop, server, at_a_page):
    hub, at = shop
    hub.set_limit(M(hub, "rana"), at["Dock"], "see", ["rana"])
    deal(hub, at["Yard"], "Roy", "qualified", "proposal", "won")
    deal(hub, at["Yard"], "Tremblay")
    hub.save_view(M(hub, "rana"), json.dumps({"id": "pipeline", "title": "Pipeline", "roles": ["document-author"], "widget": [
        {**CHART, "type": "Deal"}, {**CHART, "type": "Deal", "measure": "sum(value)", "stack": True}, {**BOARD, "type": "Deal"},
        {**BOARD, "type": "Deal", "lanes": "customer"}, {**TABLE, "type": "Deal"}, {"kind": "list", "type": "Deal", "columns": ["status"]},
        {"kind": "count", "type": "Deal", "where": "record.status != 'sales-flow/won'"}]}), "")
    for who in ("rana", "sam"):
        code, page = call(server, "GET", "/views/pipeline", token(hub, who))
        assert code == 200 and "Qualified" in page and "sales-flow/qualified<" not in page


def test_a_bare_word_that_names_no_one_state_is_refused_with_the_ones_that_work(shop):
    """A word one workflow has reads as that state; one that two have, or none, is refused where the view is written."""
    hub, _ = shop

    def view(where: str, **widget) -> str:
        return json.dumps({"id": "deals", "title": "Deals", "widget": [
            {"kind": "table", "source": "records", "type": "Deal", "columns": ["customer"], "where": where, **widget}]})

    both = "more than one workflow has a state 'won': say sales-flow/won or service-flow/won"
    none = "no record of Deal can have the state 'gone': say sales-flow/lead or "
    for where, told in (("record.status == 'won'", both), ("record.state != 'won'", both), ("row.status in ['lead', 'won']", both),
                        ("record.status == 'gone'", none)):
        with pytest.raises(DefinitionError) as got:
            hub.check_view_text(view(where), None, M(hub, "rana"))
        assert [p for p in got.value.problems if told in p], (where, got.value.problems)
    for where in ("record.status == 'qualified'", "record.status == 'Doing'", "record.status == 'sales-flow/won'"):
        hub.check_view_text(view(where), None, M(hub, "rana"))
    for saved in (view("record.status == 'lead'", kind="board", group_by="status",
                       quick=[{"label": "Won", "where": "record.status == 'won'"}]), view("record.status == 'won'")):
        with pytest.raises(Invalid) as refused:
            hub.save_view(M(hub, "rana"), saved)
        assert [p for p in refused.value.problems if both in p], refused.value.problems
    with pytest.raises(Invalid) as made:   # a record of the view, however it is written
        hub.create_record(M(hub, "rana"), hub.view_type(), {"id": "deals", "name": "Deals", "widgets": [
            {"kind": "count", "source": "records", "type": "Deal", "where": "record.status == 'won'"}]})
    assert [p for p in made.value.problems if both in p], made.value.problems


def test_the_view_s_code_side_says_the_same_in_the_browser(shop, server):
    hub, _ = shop
    text = json.dumps({"id": "deals", "title": "Deals", "widget": [{"kind": "count", "source": "records", "type": "Deal",
                                                                     "where": "record.status == 'won'"}]})
    for path, sent in (("/api/define/views/check", {"source": text}), ("/api/views/draft", {"source": text})):
        code, got = call(server, "POST", path, token(hub, "rana"), sent)
        assert code == 200 and "say sales-flow/won or service-flow/won" in " ".join(json.loads(got)["problems"]), (path, got)


def test_no_shipped_view_compares_a_state_with_a_word_that_is_refused(hub):
    dms_org(hub)
    shipped = [json.loads(p.read_text()) for p in sorted(MODULES_DIR.glob("dms/views/*.json"))]
    assert "dms-training" in {v["id"] for v in shipped}
    for m in hub.db.members.find():
        assert not [(v["id"], p) for v in shipped for p in hub.state_word_problems(M(hub, m["_id"]), v["widget"])]


def test_nor_does_a_view_of_the_module_that_builds_on_documents(monkeypatch):
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    monkeypatch.setenv(web_access.ENV, "1")
    web_access.forget_tools()
    hub = snapshot_hub("sbir:popup", str(ORG), install_with_people)
    shipped = [json.loads(p.read_text()) for p in sorted(MODULES_DIR.glob("sbir/views/*.json"))]
    assert "sbir-submissions" in {v["id"] for v in shipped}
    for m in hub.db.members.find():
        assert not [(v["id"], p) for v in shipped for p in hub.state_word_problems(M(hub, m["_id"]), v.get("widget"))]

