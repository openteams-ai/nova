"""A kind of document with a workflow of its own, whose first draft an agent with internet access writes (#768): an organization
from before goes on having it written after documents say no states, and a briefing stays a draft while its scout is done."""
import json
import shutil
from pathlib import Path

import pytest

import access_records
import station
from builders import org as orgs
from conftest import M, quiet, snapshot_hub
from dmstree import space
from nova import pack as packmod, remarks, web_access
from nova.models import ModelGateway
from nova.agents.runner import run_all_local
from test_guard_once import ANSWER
from nova.hub import Denied, Invalid
from test_dms_documents_let_go import BEFORE as DMS_BEFORE, FLOW, REPORT, made, upgrade
from test_dms_states_let_go import module_files

BEFORE = Path(__file__).parent / "data" / "station_before_documents"


def old_station(tmp_path, monkeypatch, narrowing: bool):
    """The station installed with document control as it was; ``narrowing``: its briefing also takes document moves away."""
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    monkeypatch.setenv(web_access.ENV, "1")
    web_access.forget_tools()
    now = packmod.MODULES_DIR
    shutil.copytree(now, tmp_path / "modules", ignore=shutil.ignore_patterns("__pycache__"))
    module_files(tmp_path / "modules" / "dms", DMS_BEFORE)
    monkeypatch.setattr(packmod, "MODULES_DIR", tmp_path / "modules")
    org = tmp_path / f"station-{int(narrowing)}"
    shutil.copytree(Path(station.NAME), org)
    briefing = remarks.loads((BEFORE / "Briefing.json").read_text(encoding="utf-8"))
    if not narrowing:
        del briefing["lifecycle"]
    (org / "types" / "Briefing.json").write_text(json.dumps(briefing), encoding="utf-8")
    shutil.copy(BEFORE / "station-brief.json", org / "workflows")

    def build(h):   # ``station.build``, of this copy
        station.install_with_people(h, str(org))
        h._create_member(h.member("priya"), {"id": "jacob", "kind": "person", "name": "Jacob Martin", "roles": []})
        h.db.members.set(station.AGENT, {"profile": {"model": "standin", "max_risk": "low", "skills": ["station-brief", "station-fill"]}})
        station.spaces(h)
    return snapshot_hub(f"station:before:{int(narrowing)}", str(org), build), now


def scout_drafts(h) -> tuple[str, str, str]:
    """A new briefing, and the scout's turn at it: ``(where its run stands, the record's state, the refusal if any)``."""
    ref = station.briefing(h)
    standins = {**h.pack.standins, "research:station-brief": lambda ctx: {"text": "", "calls": []},
                "station-brief": lambda ctx: {"answer": {**ANSWER, "title": "Draft"}, "escalate": False, "reason": "drafted"}}
    run_all_local(h, ModelGateway(h, standins=standins), log=quiet)
    run = station.run_of(h, ref, "station-brief")
    return run["at"], h.records.read(*ref.split("/", 1))["status"], run["status"]


def moves(h, ref: str) -> tuple[list, dict]:
    """The moves people make by hand that the briefing's type lists, and what comes of trying each state on ``ref``."""
    rt = h.type_for(h.record_type("Briefing"), h.records.read(*ref.split("/", 1)))
    tried = {}
    for who in ("priya", "ethan", "sophie", "chloe"):
        for to in ("review", "discarded", "released", "retiring", "superseded"):
            m = h.member(who)
            tried[who, to] = [access_records._tried(h, lambda: h.move_record(m, ref, to, comment="x")),
                              access_records._tried(h, lambda: h.update_record(m, ref, {"status": to, "discarded_because": "x",
                                                                                         "change_summary": "x", "obsolete_reason": "x"}))]
    return [(t["label"], t["from"], t["to"]) for t in rt.lifecycle["transition"] if t["by"] != "workflow"], tried


def test_the_scout_goes_on_drafting_after_the_upgrade(tmp_path, monkeypatch):
    h, now = old_station(tmp_path, monkeypatch, False)
    before = scout_drafts(h)
    assert before == ("deciding", "draft", "running"), before
    upgrade(h, tmp_path, now)
    assert h.record_type("Document").written is not None
    assert scout_drafts(h) == before
    agent = h.member(station.AGENT)
    h.set_roles(h.member("sophie"), station.AGENT, list(agent["roles"]))   # and it is still seated where it was
    wf = h.workflow("station-brief")[0]
    assert web_access.problems_in(h, wf, set(agent["roles"])) == []


def test_a_briefing_that_takes_moves_away_holds_the_upgrade_and_keeps_them_away(tmp_path, monkeypatch):
    h, now = old_station(tmp_path, monkeypatch, True)
    ref = station.briefing(h, title="Kept")
    was = moves(h, ref)
    said = []
    try:
        upgrade(h, tmp_path, now)
    except AssertionError as held:
        said.append(str(held))
    said += [str(r.get("note")) for r in h.db.type_versions.find({"type_id": "Document", "status": "proposed"})]
    assert any("take lifecycle and package out of Briefing" in w for w in said), said
    assert h.record_type("Document").written is None and moves(h, ref) == was   # nothing changed
    plain = remarks.loads((BEFORE / "Briefing.json").read_text(encoding="utf-8"))
    del plain["lifecycle"]
    h.approve(h.member("sophie"), "type", "Briefing", h.propose("type", h.member("priya"), json.dumps(plain), "as told")["version"])
    assert "yes" not in [x for got in moves(h, ref)[1].values() for x in got]   # nobody moves it meanwhile
    upgrade(h, tmp_path, now)
    assert h.record_type("Document").written is not None
    assert moves(h, ref) == was
    assert scout_drafts(h) == ("deciding", "draft", "running")


READ = "I have read and understood this document"


@pytest.mark.parametrize("marked", [True, False], ids=["a-state-in-force", "no-state-in-force"])
def test_a_kind_with_its_own_workflow_is_read_and_signed_only_where_it_is_in_force(hub, marked):
    """An organization from now on: the signature a controlled document asks of its readers is given where the kind's own
    workflow marks a state in force, and nowhere where it marks none."""
    orgs.build_dms(hub)
    hub.set_roles(M(hub, "rana"), "sam", ["document-author", "agent-sponsor"])
    flow = json.loads(json.dumps(FLOW))
    if not marked:
        del flow["state"][2]["in_force"]
    hub.approve(M(hub, "amara"), "type", "Report", hub.propose("type", M(hub, "rana"), json.dumps(REPORT), "ours")["version"])
    hub.approve_workflow(M(hub, "amara"), "report-flow", hub.propose_workflow(M(hub, "rana"), json.dumps(flow))["version"])
    where = space(hub, "Reports")
    for state in ("draft", "review", "released"):
        ref = made(hub, "Report", f"{state} report", where)
        hub.records.update("Report", ref.split("/")[1], {**hub.records.read(*ref.split("/", 1)), "status": state})
        if marked and state == "released":
            assert hub.sign_record(M(hub, "rana"), ref, READ)
        else:
            with pytest.raises((Invalid, Denied)):
                hub.sign_record(M(hub, "rana"), ref, READ)
