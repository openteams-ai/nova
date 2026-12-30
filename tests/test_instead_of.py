"""A kind's own workflow in place of its parent's (``instead_of``, core 1.94): an event of a type is also one of the types it
extends, so a kind that brings a workflow of its own for the same event says which workflow of its parent's it runs in place
of. Two invented modules: ``notice`` brings a Notice that starts "A notice changed" when its text changes, and ``bylaw``,
which builds on it, a By-law with a stage and a workflow of its own for the same event."""
import json
from dataclasses import replace

import pytest

from conftest import M, give_workflow_to, set_access
from nova import pack as packmod
from nova import schema
from nova.hub import Hub, Invalid
from nova.web.server import App
from test_module_workflows import install, runs

NOVA = {"id": "hub", "kind": "automation", "name": "Nova", "status": "active"}
FIELDS = [{"name": "title", "required": True, "max_length": 100}, {"name": "text", "type": "text"},
          {"name": "keeper", "type": "member", "required": True}]
NOTICE = {"id": "Notice", "key": "NOTICE", "label": "Notice", "plural": "Notices", "scheme": "notices", "title": "{title}",
          "field": FIELDS}
BYLAW = {"id": "Bylaw", "extends": "Notice", "key": "BYLAW", "label": "By-law", "plural": "By-laws",
         "instead_of": {"notice-changed": "bylaw-changed"}, "field": [{"name": "stage"}]}


def flow(wid, about, trigger, title, **more) -> dict:
    """A workflow that gives the record's keeper one task and ends when they say it was seen."""
    return {"id": wid, "title": title, "record": about, "trigger": trigger,
            "start": {"to": "look", "label": "Look at it"},
            "state": [{"id": "look", "label": "To look at", "work": [
                {"id": "look", "title": title, "assign_to": "{{record.keeper}}", "context": ["record:notices"],
                "fields": [{"name": "seen", "label": "Seen", "type": "text", "required": True}]}]},
                {"id": "seen", "label": "Seen", "tone": "done", "terminal": True}],
            "edge": [{"id": "done", "label": "Seen", "from": "look", "to": "seen"}], **more}


CHANGED = "record.text != before.text"
NOTICE_CHANGED = flow("notice-changed", "Notice", {"event": "record.updated:Notice", "when": CHANGED}, "A notice changed")
BYLAW_CHANGED = flow("bylaw-changed", "Bylaw", {"event": "record.updated:Bylaw", "when": CHANGED}, "A by-law changed")
POSTED = flow("notice-posted", "Notice", {"event": "notice.posted"}, "A notice was posted")
BYLAW_POSTED = flow("bylaw-posted", "Bylaw", {"event": "notice.posted"}, "A by-law was posted")


def write(root, mid, types=(), flows=(), requires=(), version="1") -> None:
    d = root / mid
    for sub, docs in (("types", types), ("workflows", flows)):
        (d / sub).mkdir(parents=True, exist_ok=True)
        for doc in docs:
            (d / sub / f"{doc['id']}.json").write_text(json.dumps(doc))
    schemes = [{"id": "notices", "name": "Notices", "description": "What the town posts."}] if mid == "notice" else []
    (d / "module.json").write_text(json.dumps({
        "module": {"requires_core": "1.94", "id": mid, "name": mid.title(), "version": version, "summary": "Invented.",
                   "changes": [f"Version {version}."], "requires": list(requires)}, "schemes": schemes}))


@pytest.fixture
def town(hub, tmp_path, monkeypatch):
    """The test organization with ``notice`` installed; everyone may work with its records. ``town.root``: the modules."""
    root = tmp_path / "modules"
    monkeypatch.setattr(packmod, "MODULES_DIR", root)
    write(root, "notice", [NOTICE], [NOTICE_CHANGED, POSTED])
    install(hub, "notice")
    row = hub.propose_access(M(hub, "rana"), ("scheme", "notices"),
                             {a: ["everyone"] for a in ("view", "create", "edit", "delete", "move")})
    hub.approve_policy(M(hub, "amara"), "access", "scheme:notices", row["version"])
    hub.root = root
    return hub


def with_bylaws(hub, bylaw=BYLAW, flows=(BYLAW_CHANGED,)):
    write(hub.root, "bylaw", [bylaw], flows, requires=["notice"])
    install(hub, "bylaw")
    return hub


def make(hub, tid, title="Parking") -> str:
    rec = hub.create_record(M(hub, "sam"), tid, {"title": title, "text": "As posted.", "keeper": "sam"})
    return f"{tid}/{rec['id']}"


def change(hub, ref, text="As amended.") -> None:
    hub.update_record(M(hub, "sam"), ref, {"text": text})


def started(hub, ref) -> list[str]:
    return sorted(r["workflow_id"] for r in hub.db.runs.find({"record": ref}))


def problems_of(fn) -> str:
    with pytest.raises(Invalid) as refused:
        fn()
    return " | ".join([str(refused.value), *refused.value.problems])


# ------------------------------------------------------------------------------------------------------------- what starts
def test_a_type_that_does_not_say_it_starts_both_as_before(town):
    with_bylaws(town, {k: v for k, v in BYLAW.items() if k != "instead_of"})
    ref = make(town, "Bylaw")
    change(town, ref)
    assert started(town, ref) == ["bylaw-changed", "notice-changed"]


def test_a_kind_s_own_workflow_runs_in_place_of_its_parent_s_and_the_parent_s_records_keep_theirs(town):
    with_bylaws(town)
    bylaw, notice = make(town, "Bylaw"), make(town, "Notice")
    for ref in (bylaw, notice):
        change(town, ref)
    assert started(town, bylaw) == ["bylaw-changed"] and started(town, notice) == ["notice-changed"]
    (item,) = town.db.items.find({"run_id": runs(town, "bylaw-changed", bylaw)[0]["id"], "kind": "task"})
    assert item["title"] == "A by-law changed" and item["assignee"] == "sam"


def test_a_kind_under_it_keeps_it_and_may_put_its_own_in_that_one_s_place(town):
    with_bylaws(town)
    rana, amara = M(town, "rana"), M(town, "amara")

    def declare(*docs):
        kinds = [{"kind": "workflow" if "state" in d else "type", "id": d["id"], "source": json.dumps(d)} for d in docs]
        if len(docs) == 1:
            row = town.propose("type", rana, json.dumps(docs[0]), "a kind of its own")
            return town.approve(amara, "type", docs[0]["id"], row["version"])
        got = town.propose_together(rana, kinds, "a kind of its own")
        town.approve_together(amara, got["together"])
    plain = {"id": "NoiseBylaw", "extends": "Bylaw", "key": "NOISE", "label": "Noise by-law", "plural": "Noise by-laws"}
    declare(plain)
    ref = make(town, "NoiseBylaw")
    change(town, ref)
    assert started(town, ref) == ["bylaw-changed"]
    own = flow("fire-changed", "FireBylaw", {"event": "record.updated:FireBylaw", "when": CHANGED}, "A fire by-law changed")
    # it names the workflow at the top: what ran in its place for the kind above gives way too
    declare({**plain, "id": "FireBylaw", "key": "FIRE", "label": "Fire by-law", "plural": "Fire by-laws",
             "instead_of": {"notice-changed": "fire-changed"}}, own)
    assert town.record_type("FireBylaw").instead_of == {"notice-changed": "fire-changed", "bylaw-changed": "fire-changed"}
    fire, bylaw = make(town, "FireBylaw"), make(town, "Bylaw")
    for r in (fire, bylaw):
        change(town, r)
    assert started(town, fire) == ["fire-changed"] and started(town, bylaw) == ["bylaw-changed"]


def test_a_run_already_under_way_goes_on(town):
    with_bylaws(town, {k: v for k, v in BYLAW.items() if k != "instead_of"})
    ref = make(town, "Bylaw")
    change(town, ref)
    (old,) = runs(town, "notice-changed", ref)
    text = json.dumps(BYLAW)
    row = town.propose("type", M(town, "rana"), text, "its own workflow alone")
    assert "The notice-changed workflow does not start for its records: bylaw-changed runs in its place. Work already under way " \
           "goes on." in town.impact("type", "Bylaw", row["version"])
    town.approve(M(town, "amara"), "type", "Bylaw", row["version"])
    assert town.engine.run(old["id"])["status"] == "running"
    (item,) = town.db.items.find({"run_id": old["id"], "kind": "task"})
    town.engine.claim(M(town, "sam"), item["id"])
    town.engine.complete(M(town, "sam"), item["id"], {"seen": "Yes."})
    assert town.engine.run(old["id"])["status"] == "completed"
    change(town, ref, "Amended again.")
    assert len(runs(town, "notice-changed", ref)) == 1 and len(runs(town, "bylaw-changed", ref)) == 2


def test_an_event_from_outside_starts_the_kind_s_own_for_its_records_and_the_parent_s_for_the_rest(town):
    with_bylaws(town, {**BYLAW, "instead_of": {**BYLAW["instead_of"], "notice-posted": "bylaw-posted"}},
                (BYLAW_CHANGED, BYLAW_POSTED))
    for wid in ("notice-posted", "bylaw-posted", "notice-changed", "bylaw-changed"):
        set_access(town, wid, start=["workshop-manager"])
    rana, bylaw, notice = M(town, "rana"), make(town, "Bylaw"), make(town, "Notice")
    town.engine.emit(rana, "notice.posted", record=bylaw)
    town.engine.emit(rana, "notice.posted", record=notice)
    assert started(town, bylaw) == ["bylaw-posted"] and started(town, notice) == ["notice-posted"]
    # the record's own event, sent from outside for the type above
    town.engine.emit(rana, "record.updated:Notice", record=make(town, "Notice", "Dogs"))
    dogs = make(town, "Bylaw", "Dogs on the beach")
    change(town, dogs)
    town.engine.emit(rana, "record.updated:Notice", record=make(town, "Bylaw", "Boats"), data={})
    assert {r["workflow_id"] for r in town.db.runs.find({}) if str(r["record"]).startswith("Bylaw/")} == {"bylaw-posted", "bylaw-changed"}


def test_the_record_s_page_and_a_start_by_hand_offer_the_kind_s_own_alone(town):
    with_bylaws(town)
    for wid in ("notice-changed", "bylaw-changed"):
        give_workflow_to(town, wid, "workshop-manager")
    rana, bylaw, notice = M(town, "rana"), make(town, "Bylaw"), make(town, "Notice")
    app = App(town, dev=False)
    page = app.start_buttons(rana, "Bylaw", bylaw)
    assert "A by-law changed" in page and "A notice changed" not in page
    page = app.start_buttons(rana, "Notice", notice)
    assert "A notice changed" in page and "A by-law changed" not in page
    flows = {w["workflow"].id: w["workflow"] for w in town.workflows()}
    assert town.engine.start_on(flows["notice-changed"]) == ["Notice"] and town.engine.start_on(flows["bylaw-changed"]) == ["Bylaw"]
    assert "A notice changed is not for a by-law: A by-law changed runs in its place" in problems_of(
        lambda: town.engine.start(rana, "notice-changed", record=bylaw))
    town.engine.start(rana, "notice-changed", record=notice)
    town.engine.start(rana, "bylaw-changed", record=bylaw)
    assert started(town, bylaw) == ["bylaw-changed"] and started(town, notice) == ["notice-changed"]


def test_a_schedule_s_records_and_a_step_that_starts_it_give_the_kind_s_own(town):
    """The workflow that gives way also has a schedule (each notice, daily) and is started by another workflow's step."""
    both = {**NOTICE_CHANGED, "trigger": {**NOTICE_CHANGED["trigger"], "schedule": "daily 09:00", "for_each": "Notice"}}
    again = {"id": "look-again", "title": "Look again", "record": "Notice", "trigger": {"event": "notice.again"}, "start": {
        "label": "Again", "do": [{"id": "go", "title": "Look at it again", "action": "workflow.start",
                                  "params": {"workflow": "notice-changed"}}]}}
    for doc in (both, again):
        row = town.propose_workflow(M(town, "rana"), json.dumps(doc), "for a test")
        town.approve_workflow(M(town, "amara"), doc["id"], row["version"])
    with_bylaws(town)
    set_access(town, "look-again", start=["workshop-manager"])
    bylaw, notice = make(town, "Bylaw"), make(town, "Notice")
    for ref in (bylaw, notice):
        town.engine.emit(M(town, "rana"), "notice.again", record=ref)
    assert started(town, bylaw) == ["bylaw-changed", "look-again"] and started(town, notice) == ["look-again", "notice-changed"]
    from datetime import datetime, timezone
    town.engine.tick(datetime(2026, 12, 9, 13, 30, tzinfo=timezone.utc))
    assert started(town, bylaw) == ["bylaw-changed", "look-again"]
    assert started(town, notice) == ["look-again", "notice-changed", "notice-changed"]


def test_the_pages_of_the_workflows_and_of_the_type_say_which_runs(town):
    from nova.web.flow_details import _Ctx
    with_bylaws(town)
    app = App(town, dev=False)

    def starts(wid):
        wf = town.workflow(wid)[0]
        return json.dumps(app._start_panel(_Ctx(app, wf), {}), ensure_ascii=False)
    assert "By-laws: “A by-law changed” runs in its place" in starts("notice-changed")
    assert "“A notice changed”, which does not start for by-laws" in starts("bylaw-changed")
    assert "“A by-law changed” runs for its records in place of “A notice changed”." in app._type_summary(M(town, "rana"), "Bylaw", 1)
    assert "in place of" not in app._type_summary(M(town, "rana"), "Notice", 1)
    # who signs off the work on a type names no decision of a workflow that does not start for it
    decided = json.loads(json.dumps(NOTICE_CHANGED))
    decided["state"][0]["work"] = [{"id": "look", "title": "Keep the notice up", "kind": "gate",
                                    "signer": "person", "meaning": "The notice stays up"}]
    decided["state"].append({"id": "down", "label": "Taken down", "tone": "done", "terminal": True})
    decided["edge"].append({"id": "take-down", "label": "Take it down", "from": "look", "to": "down"})
    row = town.propose_workflow(M(town, "rana"), json.dumps(decided), "a manager decides")
    town.approve_workflow(M(town, "amara"), "notice-changed", row["version"])
    give_workflow_to(town, "notice-changed", "workshop-manager")
    assert "Keep the notice up (A notice changed)" in str(app._who_decides("Notice")) and app._who_decides("Bylaw") == []


# ---------------------------------------------------------------------------------------------- what is refused, in words
SHAPES = [
    (["notice-changed"], "instead_of: a workflow that starts on the events of a type this one extends"),
    ({}, "instead_of: a workflow that starts on the events of a type this one extends"),
    ({"notice-changed": None}, "instead_of: a workflow that starts on the events of a type this one extends"),
    ({"notice-changed": "notice-changed"}, "'notice-changed' cannot run in place of itself"),
]


@pytest.mark.parametrize("said, want", SHAPES)
def test_its_shape_is_said(said, want):
    from nova.workflows import DefinitionError
    parent = schema.parse(json.dumps(NOTICE))
    with pytest.raises(DefinitionError) as refused:
        schema.parse(json.dumps({**BYLAW, "instead_of": said}), parent=parent)
    assert any(want in p for p in refused.value.problems)


def test_a_type_that_extends_none_has_nothing_to_say_it_of():
    from nova.workflows import DefinitionError
    with pytest.raises(DefinitionError) as refused:
        schema.parse(json.dumps({**NOTICE, "instead_of": {"a": "b"}}))
    assert any("this type extends none" in p for p in refused.value.problems)


REFUSED = [
    ({"notice-chnged": "bylaw-changed"}, BYLAW_CHANGED, "there is no workflow 'notice-chnged'"),
    ({"notice-changed": "bylaw-chnged"}, BYLAW_CHANGED, "no workflow 'bylaw-chnged' is in force to run in place of notice-changed"),
    ({"notice-tidy": "bylaw-changed"}, BYLAW_CHANGED, "notice-tidy does not start on an event of a type Bylaw extends (Notice): "
                                                      "it starts on no event"),
    ({"notice-changed": "bylaw-changed"}, {**BYLAW_CHANGED, "trigger": {"event": "record.created:Bylaw"}},
     "bylaw-changed runs in place of notice-changed, so it starts on record.updated:Bylaw; it starts on record.created:Bylaw"),
    ({"notice-changed": "bylaw-changed"}, {**BYLAW_CHANGED, "trigger": {}}, "it starts on no event"),
    ({"notice-changed": "bylaw-changed"}, {**BYLAW_CHANGED, "record": "Notice"},
     "bylaw-changed is about Notice, not Bylaw: what runs in place of notice-changed is about the type itself"),
]


@pytest.mark.parametrize("said, own, want", REFUSED)
def test_a_module_that_names_what_cannot_be_is_refused_when_it_is_installed(town, said, own, want):
    tidy = flow("notice-tidy", "Notice", {}, "Tidy the notices")
    row = town.propose_workflow(M(town, "rana"), json.dumps(tidy), "for a test")
    town.approve_workflow(M(town, "amara"), "notice-tidy", row["version"])
    assert want in problems_of(lambda: with_bylaws(town, {**BYLAW, "instead_of": said}, (own,)))
    assert "bylaw" not in town.installed_modules() and town.record_type("Bylaw") is None


def test_the_workflow_that_walks_the_type_is_named_with_workflow(town):
    with_bylaws(town)
    walked = replace(town.record_type("Bylaw"), workflow={"id": "notice-changed"})
    assert town._instead_of_problems(walked) == [
        'instead_of: notice-changed is the workflow that walks a by-law: name another with "workflow", not here']
    # and a kind under it that is walked by the one that gave way is still walked: its type starts it
    assert town.record_workflow(walked) == "notice-changed" and town.record_workflow(
        replace(walked, instead_of={}, says_instead_of={})) is None   # it starts itself there


def test_a_change_that_would_leave_nobody_told_is_refused(town):
    """The kind's own workflow goes on starting on the event, and is not retired while the type names it."""
    with_bylaws(town)
    rana = M(town, "rana")
    silent = {**BYLAW_CHANGED, "trigger": {}}
    assert "bylaw-changed runs in place of notice-changed, so it starts on record.updated:Bylaw; it starts on no event" in \
        problems_of(lambda: town.propose_workflow(rana, json.dumps(silent), "by hand only"))
    assert ("it runs in place of notice-changed for the By-law record type: change the type first", "/define/types/Bylaw") in \
        town.retire_blockers("workflow", "bylaw-changed")
    left = packmod.left_out_uses([("type", "Bylaw", json.dumps(BYLAW), "bylaw")], {"workflows": ["bylaw-changed"]})
    assert left == ["the type Bylaw (bylaw) runs the workflow bylaw-changed in place of notice-changed: leave the type out too, "
                    "or keep the workflow"]


def test_a_parent_s_workflow_that_starts_on_another_event_holds_nothing_up(town):
    """There is then nothing to give way: the parent's change is approved, and a new version of the parent's type too."""
    with_bylaws(town)
    rana, amara = M(town, "rana"), M(town, "amara")
    row = town.propose_workflow(rana, json.dumps({**NOTICE_CHANGED, "trigger": {"event": "record.created:Notice"}}), "new ones alone")
    town.approve_workflow(amara, "notice-changed", row["version"])
    wider = {**NOTICE, "field": [*FIELDS, {"name": "ward"}]}
    town.approve(amara, "type", "Notice", town.propose("type", rana, json.dumps(wider), "the ward")["version"])
    ref = make(town, "Bylaw")
    change(town, ref)
    assert started(town, ref) == ["bylaw-changed"]


def test_one_not_used_here_gives_way_already(town):
    rana, amara = M(town, "rana"), M(town, "amara")
    town._retire_now(amara, "workflow", "notice-changed", "not used here")
    with_bylaws(town)
    ref = make(town, "Bylaw")
    change(town, ref)
    assert started(town, ref) == ["bylaw-changed"]


def test_until_the_kind_s_own_is_in_force_the_parent_s_goes_on(town):
    """A module's upgrade may retire its workflow before the type's new version is approved: somebody is still told."""
    with_bylaws(town)
    town._retire_now(M(town, "amara"), "workflow", "bylaw-changed", "gone with an upgrade", by_module=True)
    ref = make(town, "Bylaw")
    change(town, ref)
    assert started(town, ref) == ["notice-changed"]


def test_an_upgrade_brings_a_kind_and_its_workflow_together(town):
    """The upgrade's new type is checked before its new workflow is in: what the module brings is what it is checked with."""
    write(town.root, "bylaw", [], [], requires=["notice"])
    install(town, "bylaw")
    write(town.root, "bylaw", [BYLAW], [BYLAW_CHANGED], requires=["notice"], version="2")
    town.approve_module_code(M(town, "amara"), "bylaw")
    town.upgrade_module(M(town, "rana"), "bylaw")
    ref = make(town, "Bylaw")
    change(town, ref)
    assert started(town, ref) == ["bylaw-changed"]


def hall(tmp_path, version, types=(), flows=()) -> str:
    """The files of an invented town hall that uses ``notice``: its overlay, in this version."""
    d = tmp_path / "hall"
    for sub, docs in (("types", types), ("workflows", flows)):
        (d / sub).mkdir(parents=True, exist_ok=True)
        for doc in docs:
            (d / sub / f"{doc['id']}.json").write_text(json.dumps(doc))
    everyone = {a: ["everyone"] for a in ("view", "create", "edit", "delete", "move")}
    (d / "pack.json").write_text(json.dumps({
        "base": "base", "version": version, "requires": ["notice"],
        "organization": {"requires_core": "1.94", "id": "hall", "kind": "office", "name": "Town Hall", "timezone": "America/Halifax"},
        "groups": [{"id": "clerks", "name": "Clerks", "description": "Post the town's notices."}],
        "members": [{"id": i, "name": n, "groups": ["clerks"], "owner": True} for i, n in (("sam", "Sam Fraser"), ("kai", "Kai Murray"))],
        "access": {"organization": {"policy_owner": ["clerks"], "member_admin": ["clerks"]}, "schemes": {"notices": everyone}}}))
    return str(d)


@pytest.mark.parametrize("flow_of_it, refused", [
    (BYLAW_CHANGED, None),
    ({**BYLAW_CHANGED, "record": "Notice"}, "bylaw-changed is about Notice, not Bylaw"),
    (None, "no workflow 'bylaw-changed' is in force")])
def test_an_overlay_s_upgrade_brings_a_kind_and_its_workflow_together(tmp_path, monkeypatch, flow_of_it, refused):
    """An overlay's new type is checked before its new workflow is in, as a module's is: with the workflow the overlay brings."""
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    monkeypatch.setattr(packmod, "MODULES_DIR", tmp_path / "modules")
    write(tmp_path / "modules", "notice", [NOTICE], [NOTICE_CHANGED, POSTED])
    d, state = hall(tmp_path, "1"), tmp_path / "state"
    Hub(state, pack=d).install(d)
    hall(tmp_path, "2", [BYLAW], [flow_of_it] if flow_of_it else [])
    hub = Hub(state)
    hub.review_pack(M(hub, "sam"))
    if refused:
        assert refused in problems_of(lambda: hub.upgrade_pack(M(hub, "kai")))
        assert Hub(state).record_type("Bylaw") is None
        return
    hub.upgrade_pack(M(hub, "kai"))
    hub = Hub(state)
    ref = make(hub, "Bylaw")
    change(hub, ref)
    assert started(hub, ref) == ["bylaw-changed"]


def test_an_upgrade_whose_workflow_does_not_fit_is_refused(town):
    write(town.root, "bylaw", [], [], requires=["notice"])
    install(town, "bylaw")
    write(town.root, "bylaw", [BYLAW], [{**BYLAW_CHANGED, "record": "Notice"}], requires=["notice"], version="2")
    town.approve_module_code(M(town, "amara"), "bylaw")
    assert "bylaw-changed is about Notice, not Bylaw" in problems_of(lambda: town.upgrade_module(M(town, "rana"), "bylaw"))
    assert town.record_type("Bylaw") is None
