"""A weekly report that the clock starts in each space that uses it: made from a released Word template that is kept somewhere else, in the space
the run is for (all invented)."""
import json
from datetime import datetime

import pytest
from conftest import M, give_workflow_to, item_for, notices_told, tree_org
from dmstree import decide, open_run, space
from test_dms_templates import docx, document_xml, fake, para, sdt  # noqa: F401
from test_by_space import space as spec_space, specification
from test_web import token

from nova import actions, approved, asks, limits, space_starts, state_moves, workflows
from nova.web.server import App

CLOCK = {"id": "clock", "kind": "automation", "name": "Nova", "status": "active"}
SUNDAY, MONDAY = datetime(2026, 12, 6, 12, 0), datetime(2026, 12, 7, 8, 0)
TYPE = {"id": "Report", "extends": "Document", "label": "Report", "plural": "Reports", "key": "RPT", "title": "{title}", "scheme": "documents",
        "workflow": {"id": "report-monday"}}
GATES = [{"gate": "dms-has-file"}]


def flow(template: str) -> str:
    return json.dumps({
        "id": "report-monday", "title": "How a report moves, from Monday", "record": "Report",
        "trigger": {"schedule": "weekly mon 08:00", "in_spaces": True},
        "start": {"to": "draft", "makes": "make", "do": [{"id": "make", "title": "Make the report from the template", "action": "dms.fill-template",
                                                          "params": {"template": template, "title": "Weekly sales report, {{run.today}}",
                                                                     "values": {"week": "{{run.today}}"}}}]},
        "state": [
            {"id": "draft", "label": "Draft", "work": [{"id": "write", "title": "Write the report", "kind": "task", "default_to": ["mover"],
                                                         "fields": [{"name": "change_summary", "label": "What changed", "type": "text"}]}]},
            {"id": "review", "label": "In review", "locked": True, "work": [{"id": "approve", "title": "Approve the report", "kind": "gate",
                                                                            "signer": "person", "meaning": "I approve this report",
                                                                            "say_why": ["return"], "unsigned": ["return"]}]},
            {"id": "released", "label": "Released", "in_force": True, "locked": True, "terminal": True}],
        "edge": [{"id": "send", "label": "Send for review", "from": "draft", "to": "review", "gates": GATES},
                 {"id": "approve", "label": "Approve", "from": "review", "to": "released"},
                 {"id": "return", "label": "Return to the author", "from": "review", "to": "draft"}]})


def propose(hub, source: str) -> int:
    return hub.propose_workflow(M(hub, "rana"), source, "weekly")["version"]


def made(hub, template: bool = True, title: str = "Weekly sales template") -> str:
    """A report made by hand, in the templates' space."""
    where = next((r for r in hub.records.search("Space", limit=None) if r["name"] == "Templates"), None) or space(hub)
    data = docx(para("Week: ", sdt(1, "week", "Week")))
    att = hub.add_file(M(hub, "rana"), "Report", data, "Weekly.docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document")
    rec = hub.create_record(M(hub, "rana"), "Report", {"title": title, "keeper": "rana", "file": att, "template": template,
                                                       "owned_by": {"reference": f"Space/{where['id']}"}})
    return f"Report/{rec['id']}"


def release(hub, ref: str) -> None:
    run = open_run(hub, "report-monday", ref)
    rana = M(hub, "rana")
    task = item_for(hub, run, "write")
    hub.engine.claim(rana, task)
    hub.engine.complete(rana, task, {"change_summary": "First issue."})
    if hub.records.read(*ref.split("/"))["status"] == "draft":
        hub.move_record(rana, ref, "review")
    decide(hub, ref, "approve", "amara", workflow="report-monday")
    assert hub.records.read(*ref.split("/"))["status"] == "released"


@pytest.fixture
def org(hub, fake):
    tree_org(hub)
    fake()
    hub.approve(M(hub, "amara"), "type", "Report", hub.propose("type", M(hub, "rana"), json.dumps(TYPE), "reports")["version"])
    hub.approve_workflow(M(hub, "amara"), "report-monday", propose(hub, flow("{{run.record}}")))
    hub.engine._now = SUNDAY
    return hub


def put_in_force(hub, template: str) -> None:
    version = propose(hub, flow(template))
    state_moves.say_for_version(hub, M(hub, "rana"), "report-monday", version, False, {})   # (reports made so far stay as they are)
    hub.approve_workflow(M(hub, "amara"), "report-monday", version)


def reports(hub, but: str) -> dict:
    return {r["owned_by"]["reference"]: f"Report/{r['id']}" for r in hub.records.search("Report", limit=None) if f"Report/{r['id']}" != but}


def test_the_report_is_made_from_a_template_kept_elsewhere_in_the_space_the_run_is_for(org):
    template = made(org)
    release(org, template)
    put_in_force(org, template)
    north = f"Space/{space(org, 'North shed')['id']}"
    org.engine.tick(SUNDAY)
    org.engine.tick(MONDAY)
    got = reports(org, template)
    assert north in got
    rec = org.records.read(*got[north].split("/"))
    assert rec["status"] == "draft" and rec["made_from"]["reference"] == template
    assert "2026-12-07" in document_xml(org.db.get_file(rec["file"]["blob"])[0])
    assert [r["workflow_id"] for r in org.engine.runs(record=got[north])] == ["report-monday"]


def test_a_template_limited_to_some_people_is_not_copied_where_others_would_read_it(org):
    template = made(org)
    release(org, template)
    put_in_force(org, template)
    north = f"Space/{space(org, 'North shed')['id']}"
    org.engine.tick(SUNDAY)
    org.write_limit(limits.NOVA, template, limits.SEE, ["rana", "amara"], [])
    org.engine.tick(MONDAY)
    assert north not in reports(org, template)
    (run,) = [r for r in (org.engine.run(x["id"]) for x in org.engine.runs(limit=100)) if r.get("space") == north]
    assert run["status"] == "cancelled" and "kept from some people" in run["steps"]["make"]["error"]


@pytest.mark.parametrize("which, says", [("key", "is not how a template is named here"), ("draft", "not in force"),
                                         ("plain", "is not a template")])
def test_a_template_that_would_fail_on_the_day_is_refused_where_it_is_proposed(org, which, says):
    ref = made(org, template=which != "plain")
    if which == "plain":
        release(org, ref)
    named = org.key_of(ref) if which == "key" else ref
    with pytest.raises(workflows.DefinitionError) as refused:
        org.check_workflow(flow(named), member=M(org, "rana"))
    assert any(says in p for p in refused.value.problems), refused.value.problems


def test_the_approval_page_says_that_the_template_is_not_in_force(org, monkeypatch):
    template = made(org)
    with monkeypatch.context() as m:   # (proposed as a version from before the check was)
        m.setattr(org, "_action_checks", lambda *a: [])
        version = propose(org, flow(template))
    said = org.action_check_notes("report-monday", version, M(org, "amara"))
    assert said and "not in force" in said[0]
    page = App(org, dev=False).respond("GET", "/workflows/report-monday", {"authorization": f"Bearer {token(org, 'amara')}"}, b"")[2].decode()
    assert "would fail when it runs" in page and "not in force" in page


def page_of(hub, who: str, path: str) -> str:
    route, _, query = path.partition("?")
    got = App(hub, dev=False).respond("GET", route + ("?" + query if query else ""), {"authorization": f"Bearer {token(hub, who)}"}, b"")
    assert got[0] == 200, got
    return got[2].decode()


@pytest.fixture
def clocked(org):
    template = made(org)
    release(org, template)
    put_in_force(org, template)
    north = f"Space/{space(org, 'North shed')['id']}"
    give_workflow_to(org, "report-monday", "document-controller")
    org.engine.tick(SUNDAY)
    return org, template, north


def test_the_workflow_page_says_in_which_spaces_it_starts_and_counts_those_the_reader_may_not_open(clocked):
    hub, _, north = clocked
    said = page_of(hub, "amara", "/workflows/report-monday")
    assert "Starts every Monday at 08:00 in each space that uses it:" in said and "North shed" in said
    hub.write_limit(limits.NOVA, north, limits.SEE, ["rana"], [])
    said = page_of(hub, "amara", "/workflows/report-monday")
    assert "1 other space you may not open" in said and "North shed" not in said


def test_the_workflow_page_says_so_where_no_space_uses_it(clocked, monkeypatch):
    hub = clocked[0]
    monkeypatch.setattr(space_starts, "spaces", lambda *a: [])
    assert "No space uses it yet" in page_of(hub, "amara", "/workflows/report-monday")


def test_a_space_s_page_says_what_starts_there_and_when_next_and_it_is_started_there_by_hand(clocked):
    hub, template, north = clocked
    said = App(hub, dev=False).clock_here(M(hub, "amara"), north)
    assert "Starts by the clock here" in said and "next Monday 2026-12-07 at 08:00" in said
    offered = page_of(hub, "rana", f"/start?workflow=report-monday&space={north}")
    assert f'<option value="{north}" selected>North shed</option>' in offered
    server = App(hub, dev=False)
    body = f"_workflow=report-monday&_space={north.replace('/', '%2F')}".encode()
    got = server.respond("POST", "/start", {"authorization": f"Bearer {token(hub, 'rana')}",
                                            "content-type": "application/x-www-form-urlencoded"}, body)
    assert got[0] in (200, 303), got
    assert north in reports(hub, template)


def test_a_specification_and_a_type_that_bring_it_into_spaces_say_that_it_will_start_there(clocked):
    hub = clocked[0]
    assert [w.id for w in space_starts.brings(hub, {"workflows": [{"type": "Report", "workflow": "report-monday"}]})] == ["report-monday"]
    now = hub.record_type("Report")
    notes = hub._workflow_impact(type("Old", (), {"workflow": None, "id": "Report", "label": "Report", "plural": "Reports"})(), now)
    assert any("starts by the clock in each space that uses it" in n for n in notes)


def test_the_next_time_of_a_schedule():
    at = datetime(2026, 12, 6, 12, 3)
    assert space_starts.next_time("weekly mon 08:00", at) == datetime(2026, 12, 7, 8, 0)
    assert space_starts.next_time("every 15m", at) == datetime(2026, 12, 6, 12, 15)
    assert space_starts.next_time("hourly", at) == datetime(2026, 12, 6, 13, 0)
    assert space_starts.next_time("monthly last 17:00", at) == datetime(2026, 12, 31, 17, 0)


def test_an_own_action_held_to_its_own_space_reads_nothing_of_another(clocked):
    hub, template, north = clocked
    hub.engine.tick(MONDAY)
    mine = reports(hub, template)[north]
    for within, sees in (("own-space", 1), (None, len(hub.records.search("Report", limit=None)))):
        source = json.dumps({"id": "add-up", "title": "Add up", "record": "Report", "asks": {"Report": ["title"]},
                             "code": "def run(input, nova):\n    return {}\n", **({"within": within} if within else {})})
        block = actions.OwnBlock(actions.parse(source), 1)
        block.follows = hub.reach(None).follows(mine)
        step = workflows.Step(id="add", title="Add", kind="automation", action="own.add-up", reads=["Report"])
        ask = asks.Asks(hub, block, step, mine, CLOCK, hub.track.append(CLOCK, "test.clicked", ""))
        assert len(ask("records.find", {"type": "Report"})) == sees, within
        assert bool(ask("records.one", {"ref": template})) == (within is None)
        assert (actions.ONLY_OWN_SPACE in actions.parse(source).asks_in_words(hub)) == bool(within)


NARROW = {a: ["document-controller"] for a in ("view", "create", "edit")}


def templates_under(hub, **types) -> str:
    """The templates' space, made under a permission specification of its own, and that specification."""
    by = specification(hub, "Controllers", **types)
    spec_space(hub, "Templates", by)
    return by


def narrow(hub, by: str) -> None:
    """The specification ``by`` says from now on: only document control reads a report under it."""
    data = hub.records.read(*by.split("/", 1))
    said = [{k: v for k, v in x.items() if k != "lists"} | {"types": [t for t in x["types"] if t != "Report"]} for x in data["lines"]]
    approved.put_again(hub, by, {"lines": [x for x in said if x["types"]] + [{"types": ["Report"], "comment": "view", "limit": [], **NARROW}]},
                       "narrowed")
    with hub._definitions_change():
        pass


def test_a_template_fewer_people_read_than_the_space_is_refused_where_it_is_proposed(org):
    templates_under(org, Report=NARROW)
    template = made(org)
    org.db.records.set(template, {"data.status": "released"})   # (its own space lists nobody who would take it there)
    space(org, "North shed")
    with pytest.raises(workflows.DefinitionError) as refused:
        org.check_workflow(flow(template), member=M(org, "rana"))
    assert any("kept from some people" in p for p in refused.value.problems), refused.value.problems


def test_a_template_narrowed_after_the_approval_is_refused_at_the_run_and_the_managers_are_told(org):
    by = templates_under(org)
    template = made(org)
    org.db.records.set(template, {"data.status": "released"})
    put_in_force(org, template)
    north = f"Space/{space(org, 'North shed')['id']}"
    org.engine.tick(SUNDAY)
    narrow(org, by)
    org.engine.tick(MONDAY)
    assert north not in reports(org, template)
    (run,) = [r for r in (org.engine.run(x["id"]) for x in org.engine.runs(limit=100)) if r.get("space") == north]
    assert run["failed"] and "kept from some people" in run["steps"]["make"]["error"]
    told = notices_told(org, {"run_id": run["id"]})
    assert told and "kept from some people" in told[0]["title"]
