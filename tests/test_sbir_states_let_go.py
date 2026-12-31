"""SBIR record types no longer say where a record stands (#768): their workflows do. An organization from before keeps each
record's state, what it means, and who may take which way on. In the SBIR test firm."""
import hashlib
import json
import shutil
from pathlib import Path
from urllib.parse import parse_qsl

from builders.sbir import ORG
from nova import pack as packmod
from nova import listing, permission_lines, views
from nova import schema
from nova.hub import Denied, Invalid
from nova.agents.runner import run_all_local
from conftest import item_for, quiet
from states_let_go import refused, stored_states, table
from test_sbir import AGENT, firm_of, ref_of, run_of

BEFORE = Path(__file__).parent / "data" / "sbir_before"
STAGES = ("rfi", "draft-rfp", "final-rfp")
PEOPLE = ("priya", "ethan", "daniel", "jacob", AGENT)


def module_files(to: Path, source: Path) -> None:
    for f in source.rglob("*.json"):
        shutil.copy(f, to / f.relative_to(source))


def old_firm(tmp_path, monkeypatch):
    """The firm, installed with the module as it was when its types said their states."""
    now = packmod.MODULES_DIR
    shutil.copytree(now, tmp_path / "modules", ignore=shutil.ignore_patterns("__pycache__"))
    module_files(tmp_path / "modules" / "sbir", BEFORE)
    (tmp_path / "modules" / "sbir" / "workflows" / "sbir-solicitation-page.json").unlink()
    monkeypatch.setattr(packmod, "MODULES_DIR", tmp_path / "modules")
    said = hashlib.sha256(b"".join(f.read_bytes() for f in sorted(BEFORE.rglob("*.json")))).hexdigest()[:8]
    org = tmp_path / f"before-{said}"
    shutil.copytree(Path(ORG), org)
    h = firm_of(monkeypatch, str(org))
    # a fresh install counts every upgrade step as done; one installed before the step existed does not
    h.db.set_setting("pack_upgrades_done", [u for u in h.db.get_setting("pack_upgrades_done") if u != "sbir-7-page-state"])
    return h, now


def upgrade(h, tmp_path, now) -> None:
    module_files(tmp_path / "modules" / "sbir", now / "sbir")
    shutil.copy(now / "sbir" / "workflows" / "sbir-solicitation-page.json", tmp_path / "modules" / "sbir" / "workflows")
    owners = [m["id"] for m in h.members("person") if h.is_policy_owner(m)]
    h.approve_module_code(h.member(owners[0]), "sbir")
    h.upgrade_module(h.member(owners[-1]), "sbir")


def page(h, stage: str) -> str:
    return ref_of("SolicitationPage", h.create_record(h.member("priya"), "SolicitationPage",
                                                       {"title": f"A topic at {stage}", "address": "https://example.invalid/topic",
                                                        "watcher": "priya", "stage": stage}))


def stored(h, ref) -> dict:
    return h.records.read(*ref.split("/", 1))


def test_each_page_keeps_where_it_is_and_who_could_change_it(tmp_path, monkeypatch):
    h, now = old_firm(tmp_path, monkeypatch)
    cases = [(who, was, to) for who in PEOPLE for was in STAGES for to in STAGES if was != to]
    kept = {s: page(h, s) for s in STAGES}
    pages = {c: kept[c[1]] for c in cases}   # one page at each stage, put back after each change
    could = {}
    for who, was, to in cases:
        ref = pages[who, was, to]
        try:
            h.update_record(h.member(who), ref, {**stored(h, ref), "stage": to})
            could[who, was, to] = True
            h.update_record(h.member("priya"), ref, {**stored(h, ref), "stage": was})
        except (Denied, Invalid):
            could[who, was, to] = False
    assert any(could.values()) and not all(could.values())

    upgrade(h, tmp_path, now)

    rt = h.record_type("SolicitationPage")
    assert rt.field("stage") is None and not any(rt.is_terminal(s) for s in STAGES)   # as before: no stage is finished work
    for (who, was, to), ref in pages.items():
        rec = stored(h, ref)
        assert schema.first(rec, "status") == was and "stage" not in rec, (who, was, to)
    can = {}
    for who, was, to in cases:
        ref = pages[who, was, to]
        try:
            h.move_record(h.member(who), ref, to)   # nothing asked, nothing signed
            can[who, was, to] = True
            assert stored(h, ref)["status"] == to
            h.move_record(h.member("priya"), ref, was)
        except (Denied, Invalid):
            can[who, was, to] = False
        assert stored(h, ref)["status"] == was
    assert can == could


def test_whoever_approves_the_upgrade_is_told_where_move_and_edit_differ(tmp_path, monkeypatch):
    h, now = old_firm(tmp_path, monkeypatch)
    module_files(tmp_path / "modules" / "sbir", now / "sbir")
    shutil.copy(now / "sbir" / "workflows" / "sbir-solicitation-page.json", tmp_path / "modules" / "sbir" / "workflows")

    def told() -> list:
        said = h.upgrade_impact(h.module_looked_at("sbir"), ["type SolicitationPage"])["type SolicitationPage"]
        return [x for x in said if "by Move" in x]

    assert told() == []   # as shipped, the two lists are one
    real = permission_lines.in_force

    def apart(hub, ref):
        return [{**x, "edit": ["sbir-lead"], "move": ["sbir-manager"]} if "SolicitationPage" in x["types"] else x for x in real(hub, ref)]

    monkeypatch.setattr(permission_lines, "in_force", apart)
    (said,) = told()
    lead, manager = h.role_name(["sbir-lead"]), h.role_name(["sbir-manager"])
    assert f"Gains it: {manager}." in said and f"Loses it: {lead}." in said, said


def profile(h, number: str) -> str:
    att = h.add_file(h.member("priya"), "SbirSolicitation", b"Solicitation text. Section I Identification and Significance.", "solicitation.txt",
                     "text/plain")
    rec = h.create_record(h.member("priya"), "SbirSolicitation", {"solicitation_number": number, "keeper": "priya", "file": att})
    return f"SbirSolicitation/{rec['id']}"


def approve(h, ref) -> None:
    run = run_of(h, ref, "sbir-solicitation", status="running")
    h.engine.decide(h.member("priya"), item_for(h, run, "check"), "approve", "Checked.")


def looks(h, refs) -> tuple:
    """What each profile's state is and means, the ways a person is offered that are theirs to take, and the states nobody may write."""
    seen = table(h, refs, PEOPLE)
    hand = {k: (said, gated, [w for w in ways if w[2] != "workflow"]) for k, (said, gated, ways) in seen.items()}
    closed = {(ref, who): refused(h, who, ref, ("drafting", "in-force", "superseded")) for ref in refs for who in PEOPLE}
    return hand, closed, stored_states(h, refs)


def test_each_profile_keeps_its_state_and_nova_alone_moves_it_on(tmp_path, monkeypatch):
    h, now = old_firm(tmp_path, monkeypatch)
    h.db.members.set(AGENT, {"profile": {"model": "standin", "max_risk": "low", "skills": ["sbir-solicitation"]}})
    drafting = profile(h, "DEMO-1")
    old = profile(h, "DEMO-2")
    checking = profile(h, "DEMO-3")
    run_all_local(h, log=quiet)
    approve(h, old)
    in_force = profile(h, "DEMO-4")
    run_all_local(h, log=quiet)
    approve(h, in_force)
    newer = profile(h, "DEMO-2")
    run_all_local(h, log=quiet)
    approve(h, newer)
    waiting = profile(h, "DEMO-5")   # not yet drafted
    refs = [waiting, checking, in_force, old]
    assert [stored(h, r)["status"] for r in refs] == ["drafting", "drafting", "in-force", "superseded"]
    was = looks(h, refs)

    upgrade(h, tmp_path, now)

    rt = h.record_type("SbirSolicitation")
    assert rt.written is not None and rt.states() == ["drafting", "in-force", "superseded"]
    assert looks(h, refs) == was
    assert run_of(h, checking, "sbir-solicitation", status="running")["at"] == "checking"
    approve(h, checking)
    assert stored(h, checking)["status"] == "in-force"
    later = profile(h, "DEMO-4")
    run_all_local(h, log=quiet)
    approve(h, later)
    assert stored(h, in_force)["status"] == "superseded"


def test_the_firm_s_own_views_and_filters_follow_the_stage_to_its_new_name_and_it_is_told_of_the_rest(tmp_path, monkeypatch):
    h, now = old_firm(tmp_path, monkeypatch)
    for stage in (*STAGES, "rfi"):
        page(h, stage)
    owners = [m["id"] for m in h.members("person") if h.is_policy_owner(m)]
    one, other = owners[0], owners[-1]
    widgets = {"table": {"kind": "table", "columns": ["title", "stage"], "sort": "stage"}, "board": {"kind": "board", "group_by": "stage"},
               "drafts": {"kind": "count", "where": "record.stage == 'draft-rfp'"},
               "quoted": {"kind": "count", "where": "record.title != 'record.stage'"}}
    for name, w in widgets.items():
        h.save_view(h.member(one), json.dumps({"id": f"own-{name}", "title": name,
                                               "widget": [{"source": "records", "type": "SolicitationPage", **w}]}))
    listing.save(h, h.member(one), "Drafts", "SolicitationPage", {"f.stage": "draft-rfp"})
    listing.save(h, h.member(one), "By stage", "SolicitationPage", {"sort": "-stage"})
    version = h.propose("gate", h.member(one), json.dumps({"id": "still-a-draft", "title": "Still a draft", "about": "record",
                                                           "types": ["SolicitationPage"], "must": "record.stage == 'draft-rfp'",
                                                           "message": "It is no draft now."}))["version"]
    h.approve(h.member(other), "gate", "still-a-draft", version)

    def shown() -> dict:
        out = {}
        for name in widgets:
            (d,) = views.compute(h, h.member(one), h.view(f"own-{name}"))
            out[name] = (d.get("counts"), [r["title"] for r in d.get("rows") or []], d.get("total"))
        for row in listing.saved(h, one):
            rt = h.record_type("SolicitationPage")
            lst = listing.parse(h, h.member(one), rt, dict(parse_qsl(row["query"])))
            out[row["name"]] = ([r["title"] for r in h.search_records(h.member(one), rt.id, match=lst.match, order=lst.order, limit=None)],
                                lst.problems)
        return out

    was = shown()
    upgrade(h, tmp_path, now)
    assert shown() == was
    table_view = h.records.read(h.view_type(), "own-table")
    assert "stage" not in json.dumps(table_view["widgets"])
    assert "record.stage" in h.records.read(h.view_type(), "own-quoted")["widgets"][0]["where"]   # (in quoted words it is no name)
    assert [r.get("comment") for r in h.db.record_versions.find({"type": h.view_type(), "id": "own-table"}, sort=[("version", 1)])][-1] \
        == "The sbir module 45 made a solicitation page's stage its state"
    told = [i for m in owners for i in h.db.items.find({"kind": "notice", "assignee": m, "output.where": "/define/gate/still-a-draft"})]
    assert told and "record.status where it says record.stage" in json.dumps(told[0], default=str)


def test_a_view_that_cannot_be_rewritten_is_left_and_named_only_to_who_may_open_it(tmp_path, monkeypatch):
    h, _ = old_firm(tmp_path, monkeypatch)
    owners = [m["id"] for m in h.members("person") if h.is_policy_owner(m)]
    h.save_view(h.member(owners[0]), json.dumps({"id": "own-board", "title": "Where the topics are",
                                                 "widget": [{"source": "records", "type": "SolicitationPage", "kind": "board", "group_by": "stage"}]}))
    before = h.records.read(h.view_type(), "own-board")

    def told() -> dict:
        return {m: json.dumps(list(h.db.items.find({"kind": "notice", "assignee": m})), default=str) for m in owners}

    monkeypatch.setattr(h, "view_kept_from", lambda member, ref: member["id"] != owners[0])
    # (the page has no ``status`` yet, so the view rewritten would not read)
    assert h.rename_field_in_own(h.member(owners[0]), "SolicitationPage", "stage", "status", why="Renamed") == \
        {"views": 0, "filters": 0, "told": 1}
    assert h.records.read(h.view_type(), "own-board") == before
    said = told()
    assert "Where the topics are" in said[owners[0]] and all("Where the topics are" not in said[m] for m in owners[1:])

    monkeypatch.setattr(h, "view_kept_from", lambda member, ref: True)
    h.rename_field_in_own(h.member(owners[0]), "SolicitationPage", "stage", "status", why="Renamed")
    new = {m: words.replace(said[m][1:-1], "") for m, words in told().items()}
    assert any("A view still names" in w for w in new.values()) and not any("own-board" in w or "the topics" in w for w in new.values())
