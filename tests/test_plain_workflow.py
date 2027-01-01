"""A record type that says no states follows Nova's own ``plain`` workflow (#768, ``nova/plain.py``): by a line of the workflow
specification Standard, with who may move taken from who may edit, and nobody doing more or less than before."""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from conftest import M, snapshot_hub, workshop_overlay
from nova import pack as packmod
from nova.contract import CORE_CONTRACT
from nova import approved, permission_lines as pl, plain, query, specifications
from nova.hub import Denied
from builders import workshop
from specs import approve, change
from test_check_together import in_force
from test_leave_out import write
from test_web import call, server, token  # noqa: F401 - a fixture

PACKS = Path(__file__).parent / "packs"
STANDARD = "WorkflowSpecification/standard"
ARCHIVED = "archived"


def lines(hub) -> dict:
    return {r["type"]: r["workflow"] for r in specifications.says(hub, STANDARD).get("workflows") or []}


def allowed(hub) -> dict:
    """Who may do what, by specification and type: everything a person's or an agent's groups are asked of."""
    out = {}
    for ref in [pl.STANDARD, *pl.said(hub)]:
        by = pl.by_type_of(pl.in_force(hub, ref))
        for t, rt in hub.record_types().items():
            out[ref, t] = {a: pl.on(by(rt), a, pl.limited_by_editors(hub, t)) for a in pl.ACTS}
    return out


def build(hub_):
    workshop.build(hub_, workshop_overlay())


def before(monkeypatch, key="plain-before"):
    """The workshop as a Nova from before left it: no type was given a workflow."""
    monkeypatch.setattr(plain, "keep", lambda *a, **k: None)
    h = snapshot_hub(key, workshop_overlay(), build)
    monkeypatch.undo()
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    return h


def desk(hub) -> dict:
    """Somebody on the lists of customers."""
    return next(m for m in hub.members("person") if "workshop-front-desk" in (m.get("roles") or []))


def versions(hub, rec) -> int:
    return len(list(hub.db.record_versions.find({"type": rec["resourceType"], "id": rec["id"]}, fields=["_id"])))


def test_a_type_with_no_states_is_said_to_follow_plain_in_standard(hub):
    said = lines(hub)
    assert said["Customer"] == said["Fault"] == "plain"
    assert "Task" not in said and "Space" not in said   # states of its own; a space
    assert "Coverage" not in said   # it has a field of its own named status
    told = [e["data"] for e in hub.db.events.find({"action": "organization.types_given_a_workflow"})]
    assert any("Coverage: it has a field of its own named status" in x["left"] for x in told)


def test_a_new_record_is_active_and_is_archived_and_brought_back_by_hand(hub):
    rec = hub.records.search("Customer", limit=1)[0]
    ref = f"Customer/{rec['id']}"
    rt = hub.type_for(hub.record_type("Customer"), rec)
    assert rt.states_by == "plain" and rt.state_of(rec) == "active"
    for to in ("draft", "active", ARCHIVED, "active"):
        rec = hub.move_record(desk(hub), ref, to, comment="why")
        assert rt.state_of(rec) == to
    rec = hub.move_record(desk(hub), ref, ARCHIVED)
    assert not hub.is_gone(rec)   # done with, not deleted
    assert ref in [f"Customer/{r['id']}" for r in hub.records.search("Customer", limit=None)]


def test_a_record_that_was_there_is_active_and_nothing_is_written_to_it(monkeypatch):
    hub = before(monkeypatch)
    rec = hub.records.search("Customer", limit=1)[0]
    ref = f"Customer/{rec['id']}"
    had = versions(hub, rec)
    events = len(list(hub.db.events.find({"subject": ref}, fields=["seq"])))
    plain.keep(hub)
    now = hub.records.read("Customer", rec["id"])
    assert now["meta"]["versionId"] == rec["meta"]["versionId"] and "status" not in now
    assert versions(hub, now) == had and len(list(hub.db.events.find({"subject": ref}, fields=["seq"]))) == events
    assert hub.type_for(hub.record_type("Customer"), now).state_of(now) == "active"
    assert len(query.run(hub, desk(hub), "type = Customer and state = active").rows) == len(hub.records.search("Customer", limit=None))
    once = lines(hub)
    plain.keep(hub)
    assert lines(hub) == once


def test_who_may_move_is_taken_from_who_may_edit_and_nobody_does_more_or_less(monkeypatch):
    """A Move list that differs from the Edit list, as an organization may have written it while it asked nothing."""
    hub = before(monkeypatch, "plain-moved")

    def say(lines_):
        out = [dict(x) for x in lines_]
        n = next(n for n, x in enumerate(out) if "Customer" in x["types"])
        out[n] = {**out[n], "move": ["workshop-manager"]}
        return out
    approved.put_again(hub, pl.STANDARD, {"lines": say(pl.in_force(hub, pl.STANDARD))}, "said")
    with hub._definitions_change():
        pass
    was = allowed(hub)
    assert was[pl.STANDARD, "Customer"]["move"] == {"workshop-manager"}
    plain.keep(hub)
    now, followed = allowed(hub), lines(hub)
    assert followed["Customer"] == "plain"
    for at, acts in was.items():
        for act in ("view", "create", "edit", "comment", "delete", "limit"):
            assert now[at][act] == acts[act], (at, act)   # whoever was on Move alone still views
        assert now[at]["move"] == (acts["edit"] if at[1] in followed else acts["move"]), at
    assert "workshop-manager" in now[pl.STANDARD, "Customer"]["view"]
    told = [e["data"]["move_replaced"] for e in hub.db.events.find({"action": "organization.types_given_a_workflow"})]
    assert any(f"{pl.STANDARD}, Customer: Move was " in x for x in told)


def test_a_line_that_had_no_effect_is_left_without_it_and_named(monkeypatch):
    """A type kept in no space, said to follow a workflow of its own before a save refused that: nothing begins on it."""
    hub = before(monkeypatch, "plain-idle")
    said = specifications.says(hub, STANDARD)
    approved.put_again(hub, STANDARD, {"workflows": [*(said.get("workflows") or []),
                                                     {"type": "Customer", "workflow": "workshop-customer-follow-up"}]}, "said")
    hub._defs_reset()
    plain.keep(hub)
    rec = hub.records.search("Customer", limit=1)[0]
    assert not hub.type_for(hub.record_type("Customer"), rec).lifecycle
    told = [e["data"]["without_effect"] for e in hub.db.events.find({"action": "organization.types_given_a_workflow"})]
    assert any("Customer: workshop-customer-follow-up" in x for x in told)


def installed(name: str):
    """The organization installed as a real one is, and document control with it: its spaces are what the specifications are for, and an
    organization with none has no line to say this in."""
    def build_(hub) -> None:
        hub.install(str(PACKS / name))
        for module in ("spaces", "dms"):
            hub.sync_modules()
            if module not in hub.installed_modules():
                hub.install_module({"id": "installer", "kind": "installer", "name": "Installer"}, module)
    return build_


# (the others of tests/packs are for what a module's own folder is like, and have no spaces)
@pytest.mark.parametrize("name", ["dunmarrow", "flows", "neutral", "office", "sailing-school", "station"])
def test_no_organization_of_the_tests_does_more_or_less_by_it(monkeypatch, name):
    monkeypatch.setattr(plain, "keep", lambda *a, **k: None)
    hub = snapshot_hub(f"plain-{name}", str(PACKS / name), installed(name), 
                       modules=[] if "dms" in (PACKS / name / "pack.json").read_text() else ["spaces", "dms"])
    monkeypatch.undo()
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    was, under = allowed(hub), work_under(hub)
    plain.keep(hub)
    assert work_under(hub) == under
    now, followed = allowed(hub), lines(hub)
    assert followed or hub.db.events.find_one({"action": "organization.types_given_a_workflow"}), "nothing to compare"
    print(name, sorted(followed), {at[1]: sorted(a["move"] - now[at]["move"]) for at, a in was.items() if a["move"] != now[at]["move"]})
    assert set(now) == set(was)
    for at, acts in was.items():
        for act in ("view", "create", "edit", "comment", "delete", "limit"):
            assert now[at][act] == acts[act], (at, act)
        assert now[at]["move"] == (acts["edit"] if at[1] in followed else acts["move"]), at


def test_standard_says_it_on_its_page_and_still_saves_with_the_lines_for_types_in_no_space(hub, server):
    owner = next(m for m in hub.members("person") if hub.is_listed(m, "policy_owner", "organization:main"))
    change(hub, STANDARD, owner["id"], about="Said again.")
    assert lines(hub)["Customer"] == "plain"
    for ref in ("WorkflowSpecification/standard", f"Customer/{hub.records.search('Customer', limit=1)[0]['id']}"):
        code, page = call(server, "GET", f"/records/{ref}", token(hub, owner["id"]))
        assert code == 200, (ref, code)
        assert ("Draft, active, archived" if "Specification" in ref else "Archive") in page
        assert "Not a type of record a space may hold" not in page


def test_its_page_offers_the_moves_and_a_list_says_where_it_is(hub, server):
    who = desk(hub)
    rec = hub.records.search("Customer", limit=1)[0]
    ref = f"Customer/{rec['id']}"
    offered = lambda: [m["label"] for m in hub.transition_screen(who, ref)["may"]]   # noqa: E731
    assert offered() == ["Back to draft", "Archive"]
    cred = token(hub, who["id"])
    assert 'name="to" value="archived"' in call(server, "GET", f"/records/{ref}", cred)[1]
    assert "Archive" in call(server, "GET", f"/records/{ref}/moves", cred)[1]
    hub.move_record(who, ref, ARCHIVED)
    assert offered() == ["Bring back"]
    assert hub.stage_of(who, [hub.records.read("Customer", rec["id"])]) == {ref: "Archived"}
    assert ">Archived<" in call(server, "GET", "/records/Customer", cred)[1]


def test_the_access_pages_say_who_takes_its_ways_by_the_move_lists_of_the_types_that_follow_it(hub):
    mover, other = desk(hub), next(m for m in hub.members("person") if "workshop-front-desk" not in (m.get("roles") or []))
    for who in (mover, other):
        (flow,) = [f for f in hub.access_of_member(who)["workflows"] if f["id"] == "plain"]
        assert {x["can"] for x in flow["exits"]} == {hub.may_take_exit(who, "plain", "archive")}
    assert hub.may_take_exit(mover, "plain", "archive")
    (group,) = [f for f in hub.access_of_group("workshop-front-desk")["workflows"] if f["id"] == "plain"]
    assert all(x["can"] and x["via_work"] for x in group["exits"])


def work_under(hub) -> dict:
    """What every record with something under it says of it: what is open there (the gate ``under-finished`` asks this), and how far the
    work is, on its page's list and bar."""
    people = list(hub.members("person"))
    who = next((m for m in people if hub.is_listed(m, "policy_owner", "organization:main")), next(iter(people), None))
    out = {}
    for row in hub.db.records.find({}, fields=["_id"]):
        ref = row["_id"]
        if hub.record_type(ref.partition("/")[0]) is None or ref == "Setup/setup":   # (where Nova's plain workflow is put)
            continue
        left = sorted(f"{r['resourceType']}/{r['id']}" for r in hub.open_under(ref))
        under = hub.under(who, ref) if who else None   # (an organization with nobody in it has no page of anybody's)
        if left or under is not None and under.refs:
            out[ref] = (left, under and under.progress, under and sorted(under.refs))
    return out


def test_what_is_under_a_record_is_counted_as_before(monkeypatch):
    hub = before(monkeypatch, "plain-under")
    was = work_under(hub)
    assert any(ref.startswith("Customer/") and left for ref, (left, _, _) in was.items()), was
    plain.keep(hub)
    assert lines(hub) and work_under(hub) == was


def test_a_plain_record_is_not_work_of_whoever_has_it(hub):
    who, owner = desk(hub), next(m for m in hub.members("person") if hub.is_listed(m, "policy_owner", "organization:main"))
    rec = hub.records.search("Customer", limit=1)[0]
    ref = f"Customer/{rec['id']}"
    assert not hub.given.has_work(hub.type_for(hub.record_type("Customer"), rec))
    hub.assign(who, ref, owner["id"])
    assert not [e for e in hub.db.events.find({"subject": ref, "action": "given.told"}, fields=["seq"])]


def test_no_button_of_a_plain_record_is_filled(hub, server):
    who = desk(hub)
    rec = hub.records.search("Customer", limit=1)[0]
    ref = f"Customer/{rec['id']}"
    cred = token(hub, who["id"])
    filled = re.compile(r'(?:name="to" value="[\w-]+">(?:<input[^>]*>)*<button class="primary"|class="btn primary" href="[^"]*/move\?to=)')
    for state in ("active", "draft", ARCHIVED):
        if state != "active":
            hub.move_record(who, ref, state)
        for address in (f"/records/{ref}", f"/records/{ref}/moves"):
            page = call(server, "GET", address, cred)[1]
            assert 'value="' in page and not filled.search(page), (state, address)
        if state != ARCHIVED:
            assert not [m for m in hub.transition_screen(who, ref)["may"] if m["forward"]], state


HAZARD_CHECK = {"id": "hazard-check", "title": "Hazard check", "record": "Hazard", "start": {"to": "open"},
                "state": [{"id": "open", "label": "Open", "work": [{"id": "check", "title": "Check it", "kind": "task", "persons_only": True}]},
                          {"id": "checked", "label": "Checked", "terminal": True}],
                "edge": [{"id": "ok", "label": "Checked", "from": "open", "to": "checked", "gates": [{"gate": "a-person"}]}]}


def test_a_type_a_workflow_is_about_already_keeps_its_move_list_and_is_given_none(monkeypatch):
    """The work of an exit with no list of its own is taken by the Move list of the type: Move is not made the Edit list there."""
    hub = before(monkeypatch, "plain-about")
    in_force(hub, ("workflow", HAZARD_CHECK))

    def say(lines_):
        out = [dict(x) for x in lines_]
        n = next(n for n, x in enumerate(out) if "Hazard" in x["types"])
        out[n] = {**out[n], "move": ["workshop-manager"], "edit": ["workshop-front-desk"]}
        return out
    approved.put_again(hub, pl.STANDARD, {"lines": say(pl.in_force(hub, pl.STANDARD))}, "said")
    with hub._definitions_change():
        pass
    mover = next(m for m in hub.members("person") if "workshop-manager" in (m.get("roles") or []) and "workshop-front-desk" not in m["roles"])
    editor = next(m for m in hub.members("person") if "workshop-front-desk" in (m.get("roles") or []) and "workshop-manager" not in m["roles"])
    takes = lambda m: hub.may_take_exit(m, "hazard-check", "ok")   # noqa: E731
    assert takes(mover) and not takes(editor)
    plain.keep(hub)
    assert takes(mover) and not takes(editor)
    assert "Hazard" not in lines(hub) and lines(hub)["Customer"] == "plain"
    told = [e["data"]["left"] for e in hub.db.events.find({"action": "organization.types_given_a_workflow"})]
    assert any("Hazard: a workflow is about it already (Hazard check)" in x for x in told)


def a_bay(version: str, **more) -> dict:
    return {"id": "Bay", "key": "BAY", "label": "Bay", "plural": "Bays", "scheme": "bay-data", "title": "{name}",
            "field": [{"name": "name", "required": True}], **more}


BAY_USE = {"id": "bays-use", "title": "Bay use", "record": "Bay", "start": {"to": "free"},
           "state": [{"id": "free", "label": "Free"}, {"id": "taken", "label": "Taken"}],
           "edge": [{"id": "take", "label": "Take", "from": "free", "to": "taken"}, {"id": "give-back", "label": "Give back", "from": "taken", "to": "free"}]}


def test_a_type_that_gets_a_workflow_of_its_own_leaves_plain(hub, tmp_path, monkeypatch):
    modules = tmp_path / "modules"
    monkeypatch.setattr(packmod, "MODULES_DIR", modules)
    module = lambda version: {"module": {"requires_core": CORE_CONTRACT, "id": "bays", "name": "Bays", "version": version, "summary": "Bays."},  # noqa: E731
                              "schemes": [{"id": "bay-data", "name": "Bays", "record_types": ["Bay"]}]}
    write(modules / "bays" / "module.json", module("1"))
    write(modules / "bays" / "types" / "Bay.json", a_bay("1"))
    boss, second = (m["id"] for m in [m for m in hub.members("person") if hub.is_listed(m, "policy_owner", "organization:main")][:2])
    hub.approve_module_code(M(hub, boss), "bays")
    hub.install_module(M(hub, second), "bays")
    assert lines(hub)["Bay"] == "plain"
    desks = {"types": ["Bay"], **dict.fromkeys(("view", "create", "edit", "move", "delete"), ["workshop-front-desk"])}
    others = [{**x, "types": [t for t in x["types"] if t != "Bay"]} for x in pl.in_force(hub, pl.STANDARD)]
    approved.put_again(hub, pl.STANDARD, {"lines": [*(x for x in others if x["types"]), desks]}, "said")
    with hub._definitions_change():
        pass
    new = lambda name: f"Bay/{hub.create_record(desk(hub), 'Bay', {'name': name})['id']}"   # noqa: E731
    idle, back, draft, archived = (new(n) for n in ("Idle", "Back", "Draft", "Archived"))
    for ref, to in ((draft, "draft"), (archived, ARCHIVED), (back, ARCHIVED), (back, "active")):
        hub.move_record(desk(hub), ref, to, comment="why")

    write(modules / "bays" / "module.json", module("2"))
    write(modules / "bays" / "types" / "Bay.json", a_bay("2", workflow={"id": "bays-use"}))
    write(modules / "bays" / "workflows" / "bays-use.json", BAY_USE)
    hub.approve_module_code(M(hub, boss), "bays")
    hub.upgrade_module(M(hub, second), "bays")

    assert "Bay" not in lines(hub) and lines(hub)["Customer"] == "plain"
    def where(ref):
        rec = hub.records.read(*ref.split("/", 1))
        rt = hub.type_for(hub.record_type("Bay"), rec)
        return rec["meta"].get("workflow"), rt.state_of(rec)
    made = new("Made after")
    assert [where(r) for r in (idle, back, made)] == [("bays-use", "free")] * 3
    assert where(draft) == ("plain", "draft") and where(archived) == ("plain", ARCHIVED)
    (gone,) = [e["data"] for e in hub.db.events.find({"action": "organization.types_left_plain"})]
    (told,) = [e["data"] for e in hub.db.events.find({"action": "organization.records_left_plain"})]
    assert gone["types"] == "Bay" and f"{hub.key_of(draft)} (draft)" in told["kept"] and hub.key_of(idle) not in told["kept"]
    hub.move_record(desk(hub), idle, "taken")


def test_a_line_taken_out_of_standard_is_offered_there_again(hub, server):
    """A customer is kept in no space: no other page could say it."""
    owner, second = [m for m in hub.members("person") if hub.is_listed(m, "policy_owner", "organization:main")][:2]
    rows = specifications.says(hub, STANDARD)["workflows"]
    approve(hub, change(hub, STANDARD, owner["id"], workflows=[r for r in rows if r["type"] != "Customer"]), who=second["id"], by=owner["id"])
    assert "Customer" not in lines(hub)
    assert "Customer" in plain.addable(hub)
    hub.move_record(owner, STANDARD, approved.DRAFT)
    code, page = call(server, "GET", f"/records/{STANDARD}?edit=1", token(hub, owner["id"]))
    assert code == 200
    at = re.search(r'name="workflows\.(\d+)\.type" value="Customer"', page)
    assert at and f'name="workflows.{at[1]}.workflow" value="plain"' in page


def test_every_shipped_type_with_a_usual_workflow_keeps_it_and_gets_no_line(monkeypatch):
    """A shipped type names no workflow: the workflow says it is the usual one of it."""
    monkeypatch.setattr(plain, "keep", lambda *a, **k: None)
    hub = snapshot_hub("plain-station", str(PACKS / "station"), installed("station"), modules=[])
    monkeypatch.undo()
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    usual = {t: rt.workflow["id"] for t, rt in hub.record_types().items() if rt.workflow and not hub._def_get("type", t).workflow}
    assert "Document" in usual, "no type's workflow says it is the usual one"
    plain.keep(hub)
    assert not set(usual) & set(lines(hub))
    left = "".join(e["data"]["left"] for e in hub.db.events.find({"action": "organization.types_given_a_workflow"}))
    assert not [t for t in usual if f"{t}:" in left]   # they have a workflow of their own: nothing is said of them
    assert {t: hub.record_types()[t].workflow["id"] for t in usual} == usual


def test_a_usual_workflow_that_comes_later_takes_the_type_over(hub, tmp_path, monkeypatch):
    """The organization's own, with nothing written in the type."""
    modules = tmp_path / "modules"
    monkeypatch.setattr(packmod, "MODULES_DIR", modules)
    write(modules / "bays" / "module.json", {"module": {"requires_core": CORE_CONTRACT, "id": "bays", "name": "Bays", "version": "1",
                                                        "summary": "Bays."},
                                             "schemes": [{"id": "bay-data", "name": "Bays", "record_types": ["Bay"]}]})
    write(modules / "bays" / "types" / "Bay.json", a_bay("1"))
    boss, second = (m["id"] for m in [m for m in hub.members("person") if hub.is_listed(m, "policy_owner", "organization:main")][:2])
    hub.approve_module_code(M(hub, boss), "bays")
    hub.install_module(M(hub, second), "bays")
    assert lines(hub)["Bay"] == "plain"
    in_force(hub, ("workflow", {**BAY_USE, "usual": True}))
    assert "Bay" not in lines(hub)
    assert hub.record_type("Bay").workflow["id"] == "bays-use"


def bays(hub, tmp_path, monkeypatch, names) -> list[str]:
    """A module's type with no states, installed, with a record of each of ``names`` that says "active"."""
    modules = tmp_path / "modules"
    monkeypatch.setattr(packmod, "MODULES_DIR", modules)
    write(modules / "bays" / "module.json", {"module": {"requires_core": CORE_CONTRACT, "id": "bays", "name": "Bays", "version": "1",
                                                        "summary": "Bays."},
                                             "schemes": [{"id": "bay-data", "name": "Bays", "record_types": ["Bay"]}]})
    write(modules / "bays" / "types" / "Bay.json", a_bay("1"))
    boss, second = (m["id"] for m in [m for m in hub.members("person") if hub.is_listed(m, "policy_owner", "organization:main")][:2])
    hub.approve_module_code(M(hub, boss), "bays")
    hub.install_module(M(hub, second), "bays")
    desks = {"types": ["Bay"], **dict.fromkeys(("view", "create", "edit", "move", "delete"), ["workshop-front-desk"])}
    others = [{**x, "types": [t for t in x["types"] if t != "Bay"]} for x in pl.in_force(hub, pl.STANDARD)]
    approved.put_again(hub, pl.STANDARD, {"lines": [*(x for x in others if x["types"]), desks]}, "said")
    with hub._definitions_change():
        pass
    refs = [f"Bay/{hub.create_record(desk(hub), 'Bay', {'name': n})['id']}" for n in names]
    for ref in refs:
        hub.move_record(desk(hub), ref, ARCHIVED, comment="why")
        hub.move_record(desk(hub), ref, "active", comment="why")
    return refs


def followed_by(hub, refs) -> list:
    return [hub.records.read(*r.split("/", 1))["meta"].get("workflow") for r in refs]


def test_what_was_approved_stands_when_leaving_plain_fails_and_the_next_start_finishes(hub, tmp_path, monkeypatch):
    refs = bays(hub, tmp_path, monkeypatch, ["One"])
    with monkeypatch.context() as patch:
        patch.setattr(plain, "let_go", lambda *a: (_ for _ in ()).throw(RuntimeError("the disk is full")))
        in_force(hub, ("workflow", {**BAY_USE, "usual": True}))   # answered, though the type could not leave "plain"
    assert hub.record_type("Bay").workflow["id"] == "bays-use" and lines(hub)["Bay"] == "plain"
    assert "the disk is full" in [e["data"]["error"] for e in hub.db.events.find({"action": "organization.upgrade_failed"})]
    hub.keep_own_types()
    assert "Bay" not in lines(hub) and followed_by(hub, refs) == ["bays-use"]


def test_the_records_leave_plain_a_portion_at_a_time_and_a_later_start_goes_on(hub, tmp_path, monkeypatch):
    refs = bays(hub, tmp_path, monkeypatch, ["One", "Two", "Three"])
    monkeypatch.setattr(plain, "PORTION", 1)
    write_version, said = hub._write_version, []

    def full(rt, rec, *a, **k):
        if k.get("comment") == "Its type has a workflow of its own":
            said.append(rec)
            if len(said) == 2:
                raise RuntimeError("the disk is full")
        return write_version(rt, rec, *a, **k)

    monkeypatch.setattr(hub, "_write_version", full)
    in_force(hub, ("workflow", {**BAY_USE, "usual": True}))
    assert "Bay" not in lines(hub) and sorted(followed_by(hub, refs)) == ["bays-use", "plain", "plain"]
    hub.keep_own_types()
    assert followed_by(hub, refs) == ["bays-use"] * 3
    (told,) = [e["data"] for e in hub.db.events.find({"action": "organization.records_left_plain"})]
    assert (told["type"], told["records"], told["versions"]) == ("Bay", 2, 2)
