"""An organization's overlay hands definitions of its own over to a module (``hand_over`` in its pack.json, ``nova/handover.py``): the
upgrade installs the module, renames what it renames in every place the organization works with, and leaves its records, keys,
history, signatures and work under way as they were. Refused in words, with nothing written, where that cannot be done.

Neutral fixtures: Northside (the overlay ``north``) keeps tickets by itself in version 1: a type, a workflow, a skill, a view and a script,
and a replacement of the ``rooms`` module's Room type. In version 2 the ``desk`` module has all of it, under ids of its own."""

import json
import secrets

import pytest

import defs
from conftest import TEST_URI, M, private_to, set_access
from nova import cli, module_store, remarks
from nova import pack as packmod
from nova.handover import text_swap, value_swap
from nova.hub import Denied, Hub, Invalid, NotFound
from nova.store import client_for
from oldhub import lose_copies, pinned

EVERYONE = ["view", "create", "edit", "delete", "move"]
ROOM = {"id": "Room", "label": "Room", "plural": "Rooms", "key": "RM", "scheme": "rooms", "extends": "Record", "title": "{name}",
        "field": [{"name": "name", "label": "Name", "type": "string", "required": True}]}
QUIET = {"name": "quiet", "label": "Quiet", "type": "boolean"}
TICKET = {"id": "Ticket", "label": "Ticket", "plural": "Tickets", "key": "TK", "scheme": "tickets", "extends": "Record", "title": "{what}",
          "workflow": {"id": "{d}ticket"},
          "field": [{"name": "what", "label": "What", "type": "string", "required": True},
                    {"name": "room", "label": "Room", "type": "reference", "target": ["Room"], "rel": "about"},
                    {"name": "count", "label": "Count", "type": "number"},
                    {"name": "stage", "label": "Stage", "type": "choice", "choices": ["reading", "answering", "done"], "required": True}],
          "lifecycle": {"field": "stage", "initial": "reading", "abandoned": {"reading": "done", "answering": "done"}}}
FLOW = {"id": "{d}ticket", "title": "A ticket", "summary": "Read by the agent, answered by a person.", "record": "Ticket",
        "start": {"to": "reading"},
        "state": [{"id": "reading", "label": "Reading", "tone": "active", "work": [
                      {"id": "read", "title": "Read it", "kind": "task", "skill": "{d}read", "risk": "low", "context": ["record:tickets"]}]},
                  {"id": "answering", "label": "Answering", "tone": "active", "work": [
                      {"id": "answer", "title": "Answer it", "kind": "task", "persons_only": True,
                       "fields": [{"name": "note", "type": "text"}]}]},
                  {"id": "done", "label": "Done", "tone": "done", "terminal": True}],
        "edge": [{"id": "read-it", "from": "reading", "to": "answering", "do": [
                      {"id": "count", "title": "Count it", "action": "{c}count", "params": {"by": 1}}]},
                 {"id": "answered", "from": "answering", "to": "done", "do": [
                      {"id": "count-again", "title": "Count it again", "action": "{c}count", "params": {"by": 1}}]}]}
SKILL = {"id": "{d}read", "title": "Read a ticket", "instructions": "Say what it asks for.",
         "output": [{"name": "summary", "type": "text", "required": True}]}
VIEW = {"id": "{d}board", "title": "Tickets", "summary": "Tickets by stage.", "nav": True,
        "widget": [{"kind": "count", "title": "Open", "type": "Ticket", "where": "record.stage != 'done'"}]}
CODE = '''
CALLED = []


def act_count(engine, run, step, params, actor):
    rec = engine.hub.records.read(*run["record"].split("/", 1))
    engine.hub.update_record(actor, run["record"], {**rec, "count": (rec.get("count") or 0) + int(params.get("by") or 1)}, run_id=run["id"])
    return {"summary": "Counted"}


def upgrade_start(hub, actor):
    CALLED.append(hub.db.name)
    return {"tickets": 0}


def guard_read(ctx, answer):
    return [] if answer.get("summary") != "nothing" else ["say what it asks for"]


ACTIONS = {"{c}count": act_count}
ACTION_PARAMS = {"{c}count": [{"name": "by", "label": "By", "type": "number"}]}
GUARDS = {"{d}read": guard_read}
TICKS = {"{c}clock": {"every": 60, "run": lambda hub, now: None, "name": "The desk's clock"}}
UPGRADES = {"{u}start": upgrade_start}
'''
# the organization's own, which stays: it starts the ticket workflow by name
AGAIN = {"id": "north-weekly", "title": "Every week", "summary": "Looks at the desk.", "record": "Room",
         "start": {"to": "looking", "label": "Look"},
         "state": [{"id": "looking", "label": "Looking", "tone": "active", "work": [
                       {"id": "look", "title": "Look at the desk", "kind": "task", "skill": "{d}read", "risk": "low"}]},
                   {"id": "looked", "label": "Looked at", "tone": "done", "terminal": True}],
         "edge": [{"id": "looked-at", "from": "looking", "to": "looked"}]}
OLD, NEW = {"d": "north-desk-", "c": "north.desk-", "u": "north-1-desk-"}, {"d": "desk-", "c": "desk.", "u": "desk-1-"}
HAND_OVER = [{"to": "rooms", "types": ["Room"]},
             {"to": "desk", "types": ["Ticket"], "schemes": ["tickets"],
              "names": {"north-desk-": "desk-", "north.desk-": "desk.", "north-1-desk-": "desk-1-"}}]


def said(text, names):
    for k, v in names.items():
        text = text.replace("{" + k + "}", v)
    return text


def put(folder, kind, data, names):
    data = json.loads(said(json.dumps(data), names))
    (folder / kind).mkdir(parents=True, exist_ok=True)
    (folder / kind / f"{data['id']}.json").write_text(remarks.dumps(data))
    return data["id"]


def module(root, mid, head, **definitions):
    d = root / mid
    (d).mkdir(parents=True, exist_ok=True)
    (d / "module.json").write_text(remarks.dumps({"module": {"requires_core": "1", "id": mid, "name": mid.title(), "version": "1",
                                                             "summary": "A module of these tests.", **head.pop("module", {})}, **head}))
    for kind, defs in definitions.items():
        for x in defs:
            put(d, kind, x, NEW)
    return d


def the_desk(root, ticket=TICKET, flow=FLOW, code=CODE, **words):
    d = module(root, "desk", {"module": {"requires": ["rooms"], "needs_groups": [
        {"id": "desk", "name": "Desk", "description": "Answers tickets."},
        {"id": "readers", "name": "Reading agents", "description": "Read tickets.", "agents_only": True}], **words},
        "schemes": [{"id": "tickets", "name": "Tickets", "record_types": ["Ticket"]}]},
        types=[ticket], workflows=[flow], skills=[SKILL], views=[VIEW])
    (d / "pack.py").write_text(said(code, NEW))
    (d / "extends" / "types").mkdir(parents=True, exist_ok=True)
    (d / "extends" / "types" / "Room.json").write_text(remarks.dumps({"field": [QUIET]}))
    return d


def overlay(tmp_path, version, names, requires, **words):
    """Northside's files: version 1 has the desk itself, version 2 hands it over."""
    d = tmp_path / "overlays" / "north"
    if d.exists():
        import shutil
        shutil.rmtree(d)
    d.mkdir(parents=True)
    pack = {"base": "base", "version": str(version), "requires": requires,
            "organization": {"requires_core": "1", "id": "northside", "kind": "office", "name": "Northside", "timezone": "America/Halifax"},
            "groups": [{"id": "desk", "name": "Desk", "description": "Answers tickets."},
                       {"id": "readers", "name": "Reading agents", "description": "Read tickets.", "agents_only": True}],
            "schemes": [{"id": "tickets", "name": "Tickets", "record_types": ["Ticket"]}],
            "members": [{"id": "lee", "name": "Lee Fraser", "groups": ["desk"], "owner": True},
                        {"id": "kai", "name": "Kai Murray", "groups": ["desk"], "owner": True},
                        {"id": "reader", "kind": "agent", "name": "Reading agent", "sponsor": "lee", "groups": ["readers"],
                         "profile": {"model": "standin", "max_risk": "low", "skills": [names["d"] + "read"]}}],
            "access": {"organization": {"policy_owner": ["desk"], "member_admin": ["desk"]},
                       "schemes": {s: {a: ["desk"] + (["readers"] if a in ("view", "move") else []) for a in EVERYONE} for s in ("rooms", "tickets")},
                       "workflows": {names["d"] + "ticket": {"exits": {"read-it": ["readers"], "answered": ["desk"]}},
                                     "north-weekly": {"start": ["desk"], "exits": {"looked-at": ["readers"]}}}}, **words}
    if pack.get("hand_over"):
        pack.pop("schemes")
    (d / "pack.json").write_text(remarks.dumps(pack))
    put(d, "workflows", AGAIN, names)
    if not pack.get("hand_over"):
        put(d, "types", {**ROOM, "field": [*ROOM["field"], QUIET]}, names)
        for kind, x in (("types", TICKET), ("workflows", FLOW), ("skills", SKILL), ("views", VIEW)):
            put(d, kind, x, names)
        (d / "scripts").mkdir()
        (d / "scripts" / "desk.py").write_text(said(CODE, names))
    return d


OLDER_NAMES = {"WorkflowDefinition/north-desk-ticket", "SkillDefinition/north-desk-read"}   # the records of what was renamed as it was handed over


@pytest.fixture
def modules_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    d = tmp_path / "modules"
    d.mkdir()
    monkeypatch.setattr(packmod, "MODULES_DIR", d)
    module(d, "rooms", {"schemes": [{"id": "rooms", "name": "Rooms", "record_types": ["Room"]}]}, types=[ROOM])
    return d


@pytest.fixture
def state(tmp_path, modules_dir):
    d = overlay(tmp_path, 1, OLD, ["rooms"])
    h = Hub(tmp_path / "state", pack=str(d))
    h.install(str(d))
    return tmp_path / "state"


def start(h, what="Too warm"):
    """A ticket whose agent has read it: its workflow waits at the person's step."""
    t = h.create_record(M(h, "lee"), "Ticket", {"what": what})
    run = h.db.runs.find_one({"record": f"Ticket/{t['id']}"})
    do(h, run, "read", "reader", {"summary": what})
    return t, run["id"]


def do(h, run, step, who, answer):
    item = h.db.items.find_one({"run_id": run["id"] if isinstance(run, dict) else run, "step_id": step, "status": {"$in": ["open", "claimed"]}})
    if item["status"] == "open":
        h.engine.claim(M(h, who), item["id"])
    h.engine.complete(M(h, who), item["id"], answer)


def hand_over(tmp_path, modules_dir, state, *, desk=None, review=True, **words):
    if desk is None:
        the_desk(modules_dir)
    d = overlay(tmp_path, 2, NEW, ["rooms", "desk"], hand_over=HAND_OVER, **words)
    h = Hub(state)
    if review:
        h.approve_module_code(M(h, "kai"), "desk")
        h.review_pack(M(h, "kai"), str(d))
    return h, h.upgrade_pack(M(h, "lee"))


def everything(h):
    """All the database holds, to see that a refusal wrote nothing (the reviews before it aside)."""
    return {c: sorted((json.dumps(x, sort_keys=True, default=str) for x in h.db[c].find({}))) for c in
            ("events", "runs", "items", "members", "tuples", "type_versions", "workflow_versions", "skill_versions", "view_versions",
             "agent_profile_versions", "data_classes", "settings", "records")}


def test_the_upgrade_moves_the_definitions_and_the_work_goes_on(tmp_path, modules_dir, state):
    h = Hub(state)
    lee = M(h, "lee")
    first, run = start(h)
    finished, run2 = start(h, "Too loud")
    do(h, run2, "answer", "lee", {"note": "Moved"})
    room = h.create_record(lee, "Room", {"name": "Blue", "quiet": True})
    # all but the records Nova keeps of the definitions and the modules, and the view, which has another id afterwards and so is made again under it
    ours = lambda rows: {r["_id"]: r for r in rows if r["type"] not in {*h.fixed_types(), "View"}}  # noqa: E731
    records = ours(h.db.records.find({}))
    for t in (first, finished):   # which workflow a ticket follows is all that is written of it: the same one, by the name it has now
        r = records[f"Ticket/{t['id']}"]
        assert r["workflow"] == r["data"]["meta"]["workflow"] == "north-desk-ticket"
        r["workflow"] = r["data"]["meta"]["workflow"] = "desk-ticket"
    versions = ours(h.db.record_versions.find({}))
    tickets = {"record": {"$regex": "^Ticket/"}}
    runs = h.db.runs.count(tickets)
    h, out = hand_over(tmp_path, modules_dir, state)
    assert out["handed_over"]["modules"] == {
        "desk": {"took": ["skill desk-read", "type Ticket", "view desk-board", "workflow desk-ticket"], "back": []},
        "rooms": {"took": [], "back": ["type Room"]}}
    assert out["handed_over"]["runs"] == 2 and out["handed_over"]["agents"] == 1 and out["proposed"] == [] and out["added"] == []
    for h in (h, Hub(state)):   # in the process that upgraded, and once Nova is started again
        assert h.pack_problem is None and h.module_problems == {} and h.names_not_given() == []
        assert h.installed_modules() == ["spaces", "rooms", "desk"]
        assert ours(h.db.records.find({})) == records   # nothing else, and no new version
        assert ours(h.db.record_versions.find({})) == versions
        # the records of the definitions say whose they are now, and those under an older name are retired (#623)
        named = {"TypeDefinition/Ticket": ("in-force", "desk"), "WorkflowDefinition/desk-ticket": ("in-force", "desk"),
                 "SkillDefinition/desk-read": ("in-force", "desk"), "TypeDefinition/Room": ("in-force", "rooms"),
                 "WorkflowDefinition/north-weekly": ("in-force", None), **dict.fromkeys(OLDER_NAMES, ("retired", None))}
        assert {r["_id"]: (r["data"]["status"], r["data"].get("module")) for r in h.db.records.find({"_id": {"$in": list(named)}})} == named
        assert [v.id for v in h.views_for(M(h, "lee")) if not v.generated] == ["desk-board"]
        assert h.db.runs.count(tickets) == runs == 2   # and nothing started again on a finished one
        assert h.verify()["problems"] == []
    [installed] = h.db.events.find({"action": "module.installed", "subject": "module:desk"})   # with its files kept, as any
    assert module_store.contents(h.db, "desk", installed["data"]["files"]) == module_store.read_folder(modules_dir / "desk", "desk")
    # the ticket under way finishes on the version it started with, whose action is the module's
    now = h.db.runs.get(run)
    assert (now["workflow_id"], now["version"], now["status"]) == ("desk-ticket", 1, "running")
    do(h, run, "answer", "lee", {"note": "Opened a window"})
    assert h.db.runs.get(run)["status"] == "completed"
    rec = h.records.read("Ticket", first["id"])
    assert rec["stage"] == "done" and rec["count"] == 2   # once by the overlay's code, once by the module's
    # and a new one goes the whole way on the module's own
    _, third = start(h, "Too cold")
    do(h, third, "answer", "lee", {"note": "Closed it"})
    assert h.db.runs.get(third)["status"] == "completed"
    assert h.records.read("Room", room["id"])["quiet"] is True


def test_a_shared_screen_goes_with_the_type_that_names_it(tmp_path, modules_dir):
    intake = {"id": "{d}intake", "title": "Ticket intake", "tab": [{"fields": ["what", "room"]}]}
    ticket = {**TICKET, "screens": {"create": "{d}intake"}}
    d = overlay(tmp_path, 1, OLD, ["rooms"])
    put(d, "types", ticket, OLD)
    put(d, "screens", intake, OLD)
    h = Hub(tmp_path / "state", pack=str(d))
    h.install(str(d))
    put(the_desk(modules_dir, ticket=ticket), "screens", intake, NEW)
    h, out = hand_over(tmp_path, modules_dir, tmp_path / "state", desk=True)
    assert out["handed_over"]["modules"]["desk"]["took"][0] == "screen desk-intake" and out["proposed"] == [] and out["added"] == []
    assert h.record_type("Ticket").shared_screens == {"create": "desk-intake"} and h._owner_of("screen", "desk-intake") == "desk"
    assert h.screen_for(h.record_type("Ticket"), "create").fields == ["what", "room"] and h.verify()["problems"] == []


def test_what_was_handed_over_is_the_module_s_from_then_on(tmp_path, modules_dir, state):
    h, _ = hand_over(tmp_path, modules_dir, state)
    assert {k: h._owner_of(*k) for k in (("type", "Ticket"), ("workflow", "desk-ticket"), ("skill", "desk-read"), ("view", "desk-board"),
                                         ("type", "Room"), ("workflow", "north-weekly"))} == {
        ("type", "Ticket"): "desk", ("workflow", "desk-ticket"): "desk", ("skill", "desk-read"): "desk", ("view", "desk-board"): "desk",
        ("type", "Room"): "rooms", ("workflow", "north-weekly"): ""}
    assert h.db.data_classes.get("tickets")["module"] == "desk"
    assert h.overlay_overrides() == []   # Room is the rooms module's again, with what the desk module adds to it
    fields = {f["name"]: f.get("added_by") for f in remarks.loads(h._active_row("type", "Room")["source"])["field"]}
    assert set(fields) == {"name", "quiet"}
    # the module's next version is an upgrade like any: nothing clashes, and what it changes comes into force with it
    ticket = {**TICKET, "summary": "What somebody asked the desk."}
    the_desk(modules_dir, ticket=ticket, version="2")
    plan = h.module_plan("desk")
    assert plan["clashes"] == [] and plan["changed"] == ["type Ticket"] and plan["kept"] == []


def test_every_place_the_organization_works_with_says_the_new_names(tmp_path, modules_dir, state):
    h = Hub(state)
    start(h)
    h.db.members.set("lee", {"prefs": {"shortcuts": ["start:north-desk-ticket"], "words": "ask about north-desk-ticket"}})
    h, _ = hand_over(tmp_path, modules_dir, state)
    assert h.member("reader")["profile"]["skills"] == ["desk-read"]
    row = h.agent_profile_versions("reader")[0]
    assert row["status"] == "active" and row["profile"]["skills"] == ["desk-read"] and row["version"] == 2
    assert {x["id"]: x["groups"] for x in h.workflow_lists("desk-ticket")["exits"]} == {"read-it": ["readers"], "answered": ["desk"]}
    said = h.db.events.find_one({"action": "organization.upgraded"}, sort=[("seq", -1)])["data"]
    assert said["grants_added"] == [] and said["grants_revoked"] == []   # nobody's access changed: the lists have new names
    assert {t[0] for t in h.authz.read() if t[0].startswith("exit:")} == {
        "exit:desk-ticket/read-it", "exit:desk-ticket/answered", "exit:north-weekly/looked-at"}
    prefs = h.db.members.get("lee")["prefs"]
    assert prefs == {"shortcuts": ["start:desk-ticket"], "words": "ask about north-desk-ticket"}   # words a person wrote stay
    # the organization's own workflow names the module's skill now, and is not waiting for anyone
    weekly = h.workflow("north-weekly")
    assert weekly[0].step("look").skill == "desk-read" and weekly[1]["status"] == "active"
    assert weekly[1]["was"]["source"] != weekly[1]["source"]
    # nothing is left but history: the track, what each version was before, and the retired records of the older names, kept in Setup (#623)
    left = {(c, str(r["_id"])) for c in h.db.collections() for r in h.db[c].find({}) if "north-desk-" in json.dumps(
        {k: v for k, v in r.items() if k not in ("was", "prefs")}, default=str)}
    assert {c for c, _ in left} <= {"events", "overlay_files", "agent_profile_versions", "settings", "record_versions", "records", "links", "shipped_records"}
    assert {i for c, i in left if c in ("records", "links", "shipped_records")} == {
        *OLDER_NAMES, *(f"{r}|owned_by|Setup/setup" for r in OLDER_NAMES), "View/north-desk-board"}   # and the view put aside, which has its new id now
    assert not Hub(state).db.shipped_records.exists({"_id": "View/north-desk-board"})   # nor is it the overlay's once that has started again
    assert {i for c, i in left if c in ("settings", "agent_profile_versions")} == {"definition_renames", "reader@1"}


def test_an_older_name_still_finds_what_it_named(tmp_path, modules_dir, state):
    h, _ = hand_over(tmp_path, modules_dir, state)
    assert h.workflow("north-desk-ticket")[0].id == "desk-ticket" and h.workflow("north-desk-ticket", 1)[1]["version"] == 1
    assert h.skill("north-desk-read").id == "desk-read" and h.view("north-desk-board").id == "desk-board"
    with pytest.raises(NotFound):
        h.workflow("north-desk-other")


def test_an_upgrade_the_overlay_already_ran_is_not_run_again_by_the_module(tmp_path, modules_dir, state):
    h = Hub(state)
    assert h.db.get_setting("pack_upgrades_done") == ["north-1-desk-start"]
    h, _ = hand_over(tmp_path, modules_dir, state)
    assert h.db.get_setting("pack_upgrades_done") == ["desk-1-start"]
    applied = [e["data"]["upgrade"] for e in h.db.events.find({"action": "organization.upgrade_applied"})]
    assert applied == []   # (a new organization has nothing to upgrade: its installation says it is done)
    assert "north.desk-clock" not in h.pack.ticks and "desk.clock" in h.pack.ticks   # and the clock's work is not done twice


def test_a_definition_the_organization_changed_stays_in_force_and_the_module_s_is_proposed(tmp_path, modules_dir, state):
    h = Hub(state)
    src = remarks.loads(h._active_row("workflow", "north-desk-ticket")["source"])
    src["state"][1]["label"] = "With the desk"
    v = h.propose_workflow(M(h, "lee"), remarks.dumps(src), "Our word for it")["version"]
    h.approve_workflow(M(h, "kai"), "north-desk-ticket", v)
    h, out = hand_over(tmp_path, modules_dir, state)
    assert [(p["kind"], p["id"], p["version"]) for p in out["proposed"]] == [("workflow", "desk-ticket", 3)]
    row = h.workflow("desk-ticket")[1]
    assert row["version"] == 2 and remarks.loads(row["source"])["state"][1]["label"] == "With the desk"
    assert "the organization had changed this" in h.db.workflow_versions.get("desk-ticket@3")["note"]


def test_an_export_after_it_gives_the_same_organization_back(tmp_path, modules_dir, state, monkeypatch):
    h = Hub(state)
    ticket, run = start(h)
    h, _ = hand_over(tmp_path, modules_dir, state)
    monkeypatch.delenv("NOVA_ANCHORS", raising=False)
    cli.main(["--state", str(state), "seed", "save", str(tmp_path / "seed")])
    other = f"nova_test_seed_{secrets.token_hex(4)}"
    monkeypatch.setenv("NOVA_SECRET", "another-secret")
    try:
        cli.main(["--state", str(tmp_path / "state-two"), "seed", "load", str(tmp_path / "seed"), "--database", other, *pinned(tmp_path / "seed")])
        monkeypatch.setenv("NOVA_DATABASE_NAME", other)
        two = Hub(tmp_path / "state-two")
        assert two.db.name == other and two.verify()["ok"]
        assert {m.id: two.module_status(m.id)["state"] for m in two.pack.modules} == {"spaces": "running", "rooms": "running", "desk": "running"}
        assert two._owner_of("workflow", "desk-ticket") == "desk" and two.workflow("north-desk-ticket")[0].id == "desk-ticket"
        for c in ("records", "record_versions", "runs", "items", "workflow_versions", "skill_versions", "view_versions", "tuples"):
            assert {r["_id"]: r for r in two.db[c].find({})} == {r["_id"]: r for r in h.db[c].find({})}, c
        do(two, run, "answer", "lee", {"note": "Moved"})
        assert two.records.read("Ticket", ticket["id"])["stage"] == "done"
    finally:
        client_for(TEST_URI).drop_database(other)


def test_what_the_organization_retired_or_deleted_stays_so(tmp_path, modules_dir):
    spare = {**SKILL, "id": "{d}spare", "title": "Another one"}
    d = overlay(tmp_path, 1, OLD, ["rooms"])
    put(d, "skills", spare, OLD)
    h = Hub(tmp_path / "state", pack=str(d))
    h.install(str(d))
    h.retire(M(h, "lee"), "skill", "north-desk-spare", "Nobody uses it")
    h.approve_retirement(M(h, "kai"), "skill", "north-desk-spare")
    h.delete_record(M(h, "lee"), h.view_ref("north-desk-board"), "Nobody looks at it")
    put(the_desk(modules_dir), "skills", spare, NEW)
    h, out = hand_over(tmp_path, modules_dir, tmp_path / "state", desk=True)
    assert sorted(out["handed_over"]["retired"]) == ["skill desk-spare", "view desk-board"] and out["proposed"] == []
    assert h._active_row("skill", "desk-spare") is None and h.sealed_active("skill", "desk-spare") is None
    assert h.db.skill_versions.count({"skill_id": "desk-spare"}) == 1
    assert h._owner_of("skill", "desk-spare") == h._owner_of("view", "desk-board") == "desk"
    for h in (h, Hub(tmp_path / "state")):
        assert h.view("desk-board") is None and h.view("north-desk-board") is None
    # and one retired version switched on in the database is in force for nobody
    h.db.skill_versions.set("desk-spare@1", {"status": "active"})
    h._defs_reset()
    assert any("desk-spare version 1" in p for p in h.verify()["problems"])


def test_a_view_the_organization_changed_or_that_names_an_old_name_says_the_new_one(tmp_path, modules_dir, state):
    h = Hub(state)
    lee = M(h, "lee")
    src = remarks.loads(h._active_row("view", "north-desk-board")["source"])
    h.save_view(lee, remarks.dumps({**src, "title": "What was asked"}), "our word for it")
    links = {"id": "ways-in", "title": "Ways in", "widget": [
        {"kind": "table", "title": "Under way", "source": "items", "workflow": "north-desk-ticket"}]}
    h.save_view(lee, remarks.dumps(links))
    h, _ = hand_over(tmp_path, modules_dir, state)
    assert h.view("desk-board").title == h.view("north-desk-board").title == "What was asked"   # by its older name too
    assert h.view("ways-in").widgets[0]["workflow"] == "desk-ticket" and h.shipped_offer(h.view_ref("desk-board")) is None
    assert h.is_gone(h.records.read("View", "north-desk-board")) and h.db.record_versions.exists({"type": "View", "id": "north-desk-board"})


@pytest.mark.usefixtures("at_a_page")
def test_a_view_that_was_limited_is_limited_to_the_same_people_under_its_new_name(tmp_path, modules_dir, state):
    h = Hub(state)
    h.set_limit(M(h, "lee"), "View/north-desk-board", "see", people=["lee"])
    h, _ = hand_over(tmp_path, modules_dir, state)
    assert h.view("desk-board").ref == "View/desk-board" and h._limited_to("View/desk-board") == (("lee",), ())
    assert [h.view_refusal(M(h, who), h.view("desk-board")) for who in ("lee", "kai")] == [None, "there is no such view"]
    assert h.verify()["ok"], h.verify()["problems"]


def test_a_record_that_says_which_workflow_it_follows_says_the_new_name(tmp_path, modules_dir, state):
    h = Hub(state)
    ticket, _ = start(h)
    h.records.pin("Ticket", ticket["id"], "north-desk-ticket")
    was = h.db.records.get(f"Ticket/{ticket['id']}")
    h, _ = hand_over(tmp_path, modules_dir, state)
    now = h.db.records.get(f"Ticket/{ticket['id']}")
    assert now["workflow"] == now["data"]["meta"]["workflow"] == "desk-ticket" and now["version"] == was["version"]


def test_a_module_that_is_to_take_its_own_back_must_be_running(tmp_path, modules_dir, state):
    rooms = modules_dir / "rooms" / "pack.py"
    rooms.write_text("ACTIONS = {}\n")   # changed on disk since it was put into force, and no copy of it is left: not run
    lose_copies(Hub(state), "rooms")
    with pytest.raises(Invalid, match="hands definitions to the rooms module, which is installed but not running here"):
        hand_over(tmp_path, modules_dir, state)


def test_a_module_installed_by_itself_comes_with_the_groups_it_names(tmp_path, modules_dir):
    d = overlay(tmp_path, 1, NEW, ["rooms"], hand_over=[{"to": "rooms"}], access={"organization": {"policy_owner": ["desk"]}},
                groups=[{"id": "desk", "name": "Desk", "description": "Answers tickets."}],
                members=[{"id": "lee", "name": "Lee Fraser", "groups": ["desk"], "owner": True},
                         {"id": "kai", "name": "Kai Murray", "groups": ["desk"], "owner": True}])
    (d / "workflows" / "north-weekly.json").unlink()
    h = Hub(tmp_path / "state", pack=str(d))
    h.install(str(d))
    the_desk(modules_dir)
    h.approve_module_code(M(h, "kai"), "desk")
    h.install_module(M(h, "lee"), "desk")
    made = h.db.roles.get("readers")
    assert (made["name"], made["module"], made["made_by"]) == ("Reading agents", "", "lee")   # the organization's own from then on


def test_a_version_changed_outside_change_control_gets_no_new_seal(tmp_path, modules_dir, state):
    h = Hub(state)
    row = h._active_row("skill", "north-desk-read")
    h.db.skill_versions.set(row["_id"], {"source": row["source"].replace("asks for", "wants")})
    with pytest.raises(Invalid, match="not as it was approved"):
        hand_over(tmp_path, modules_dir, state)
    assert not Hub(state).db.skill_versions.exists({"skill_id": "desk-read"})


def test_the_retired_versions_of_a_renamed_definition_are_not_in_force(tmp_path, modules_dir, state):
    h = Hub(state)
    src = remarks.loads(h._active_row("skill", "north-desk-read")["source"])
    v = h.propose("skill", M(h, "lee"), remarks.dumps({**src, "instructions": "Say what it asks for, briefly."}))["version"]
    h.approve(M(h, "kai"), "skill", "north-desk-read", v)
    h, _ = hand_over(tmp_path, modules_dir, state)
    assert h.sealed_active("skill", "desk-read") == 2 and h.verify()["problems"] == []
    h.db.skill_versions.set("desk-read@2", {"status": "retired"})
    h.db.skill_versions.set("desk-read@1", {"status": "active"})
    h._defs_reset()
    assert any("desk-read version 1" in p for p in h.verify()["problems"])   # switched on by nobody


@pytest.mark.parametrize("waits, says", [
    ("workflow", "version 2 of the workflow north-desk-ticket waits for approval"),
    ("retire", "retiring the skill north-desk-read waits for approval"),
    ("profile", "a change to Reading agent's profile waits for approval"),
    ("access", "waits for approval: approve or decline it first")])
def test_a_change_that_waits_under_an_old_name_is_settled_first(tmp_path, modules_dir, state, waits, says):
    h = Hub(state)
    lee = M(h, "lee")
    if waits == "workflow":
        h.propose_workflow(lee, h._active_row("workflow", "north-desk-ticket")["source"].replace("Answer it", "Answer them"), "Words")
    elif waits == "retire":
        h.db.set_setting("retire_request:skill:north-desk-read", {"by": "lee", "reason": "Not used"})
    elif waits == "profile":
        h.propose_agent_profile(lee, "reader", {"max_risk": "medium"})
    else:
        h.propose_access(lee, ("workflow", "north-desk-ticket"), {"exits": {"answered": []}})
    the_desk(modules_dir)
    d = overlay(tmp_path, 2, NEW, ["rooms", "desk"], hand_over=HAND_OVER)
    h = Hub(state)
    h.approve_module_code(M(h, "kai"), "desk")
    h.review_pack(M(h, "kai"), str(d))
    before = everything(h)
    with pytest.raises(Invalid) as exc:
        h.upgrade_pack(M(h, "lee"))
    assert any(says in p for p in exc.value.problems)
    assert everything(h) == before and "north.desk-count" in h.pack.actions


def started(tmp_path, room=None):
    """Northside on version 1 of its overlay, whose own text of the Room type is ``room`` (None: it replaces none)."""
    d = overlay(tmp_path, 1, OLD, ["rooms"])
    (d / "types" / "Room.json").unlink()
    if room is not None:
        put(d, "types", room, OLD)
    h = Hub(tmp_path / "own", pack=str(d))
    h.install(str(d))
    return Hub(tmp_path / "own")


def test_a_replacement_nobody_approved_is_settled_first(tmp_path, modules_dir):
    """The overlay named it as a replacement, but that text was only ever proposed: the module's is in force, nothing is
    given back, and the proposal would wait for ever."""
    h = started(tmp_path)
    h.propose("type", M(h, "lee"), remarks.dumps({**ROOM, "label": "Office"}))
    assert h.overlay_overrides() == []
    with pytest.raises(Invalid) as exc:
        hand_over(tmp_path, modules_dir, tmp_path / "own")
    assert exc.value.problems == ["version 2 of the type Room waits for approval: approve or decline it first"]
    h.withdraw(M(h, "lee"), "type", "Room", 2, "Not needed")
    _, out = hand_over(tmp_path, modules_dir, tmp_path / "own")
    assert out["handed_over"]["modules"]["desk"]["took"]


PRIVATE = {**ROOM, "members": {"field": "people", "restricted": "private"}, "field": [
    *ROOM["field"], {"name": "private", "label": "Private", "type": "boolean"},
    {"name": "people", "label": "Open to", "type": "member", "list": True}]}


@pytest.mark.parametrize("same", [False, True])
def test_a_private_record_is_never_opened_by_giving_its_type_back(tmp_path, modules_dir, same):
    """Whether the module's type says in its fields who sees a record too, or (as one does now, #682) leaves that to the record's limit."""
    if same:   # the module has private rooms too
        put(modules_dir / "rooms", "types", PRIVATE, NEW)
    h = started(tmp_path, {**PRIVATE, "summary": "A room of ours."})
    room = h.create_record(M(h, "lee"), "Room", {"name": "Blue", "private": True, "people": ["lee"]})
    ref = f"Room/{room['id']}"
    with pytest.raises((Denied, NotFound)):
        h.read_record(M(h, "kai"), ref)
    before = h.db.records.get(ref)
    h, _ = hand_over(tmp_path, modules_dir, tmp_path / "own")
    assert h.overlay_overrides() == [] and h.verify()["problems"] == []
    now = h.db.records.get(ref)
    assert private_to(h, ref) == (["lee"], []) and before["limit"] == now["limit"]
    assert now["limits"]["see"]["why"] == (before["limits"]["see"]["why"] if same else "It was a private room.")
    if same:
        assert now == before
    with pytest.raises((Denied, NotFound)):
        h.read_record(M(h, "kai"), ref)
    assert h.read_record(M(h, "lee"), ref)["name"] == "Blue"


def test_a_type_the_module_keeps_under_another_scheme_is_not_handed_over(tmp_path, modules_dir, state):
    the_desk(modules_dir, ticket={**TICKET, "scheme": "rooms"})
    with pytest.raises(Invalid) as exc:
        hand_over(tmp_path, modules_dir, state, desk=True)
    assert any("the desk module's type Ticket does not say the same" in p and "(its scheme)" in p for p in exc.value.problems)


def test_a_module_nobody_reviewed_is_not_brought_in_by_the_overlay(tmp_path, modules_dir, state):
    the_desk(modules_dir)
    d = overlay(tmp_path, 2, NEW, ["rooms", "desk"], hand_over=HAND_OVER)
    h = Hub(state)
    h.review_pack(M(h, "kai"), str(d))
    before = everything(h)
    with pytest.raises(Denied, match="the desk module as it is on disk has not been reviewed"):
        h.upgrade_pack(M(h, "lee"))
    assert everything(h) == before


def test_a_failure_part_way_leaves_the_organization_and_this_process_as_they_were(tmp_path, modules_dir, state, monkeypatch):
    the_desk(modules_dir)
    d = overlay(tmp_path, 2, NEW, ["rooms", "desk"], hand_over=HAND_OVER)
    h = Hub(state)
    _, run = start(h)
    h.approve_module_code(M(h, "kai"), "desk")
    h.review_pack(M(h, "kai"), str(d))
    before, code = everything(h), {t: dict(getattr(h.pack, t)) for t in (*packmod.CODE_TABLES, *packmod.READ_TABLES)}
    assert "north-1-desk-start" in code["upgrades"]
    monkeypatch.setattr(h, "_install_extensions", lambda *a, **k: (_ for _ in ()).throw(Invalid("stopped here")))
    with pytest.raises(Invalid, match="stopped here"):
        h.upgrade_pack(M(h, "lee"))
    assert everything(h) == before
    assert [m.id for m in h.pack.modules] == ["spaces", "rooms"] and "north.desk-count" in h.pack.actions
    assert {t: dict(getattr(h.pack, t)) for t in code} == code
    do(h, run, "answer", "lee", {"note": "Still works"})
    assert h.db.runs.get(run)["status"] == "completed"


def test_a_replaced_definition_the_organization_changed_on_top_is_put_back_first(tmp_path, modules_dir, state):
    h = Hub(state)
    src = remarks.loads(h._active_row("type", "Room")["source"])
    v = h.propose("type", M(h, "lee"), remarks.dumps({**src, "label": "Office"}))["version"]
    h.approve(M(h, "kai"), "type", "Room", v)
    with pytest.raises(Invalid) as exc:
        hand_over(tmp_path, modules_dir, state)
    assert any("type Room, and the organization changed it since" in p for p in exc.value.problems)


def test_a_workflow_under_way_that_names_what_the_module_lacks_is_said(tmp_path, modules_dir, state):
    start(Hub(state))
    flow = json.loads(json.dumps(FLOW).replace("{c}count", "{c}tally"))
    the_desk(modules_dir, flow=flow, code=CODE.replace("{c}count", "{c}tally"))
    with pytest.raises(Invalid) as exc:
        hand_over(tmp_path, modules_dir, state, desk=True)
    assert any("workflow north-desk-ticket names north.desk-count, which the module does not have" in p for p in exc.value.problems)


def test_a_workflow_the_module_does_another_way_now_is_taken_and_retired_as_its_own_upgrade_would(tmp_path, modules_dir):
    """The overlay had a workflow of its own that the module had too once and has replaced since: the hand-over is not refused for naming it, its runs are
    stopped, and who the organization let start it is there for the module to carry over."""
    old = overlay(tmp_path, 1, OLD, ["rooms"])
    tidy = {"id": "looked-at", "from": "looking", "to": "looked", "do": [{"id": "tidy", "title": "Tidy up", "action": "{c}tidy"}]}   # code the module has no more either
    put(old, "workflows", {**AGAIN, "id": "{d}weekly", "title": "Every week, the old way", "edge": [tidy]}, OLD)
    (old / "scripts" / "desk.py").write_text(said(CODE.replace('ACTIONS = {', 'ACTIONS = {"{c}tidy": act_count, '), OLD))
    defs.edit(old / "pack", lambda p: p["access"]["workflows"].update({"north-desk-weekly": {"start": ["readers"], "exits": {"looked-at": ["readers"]}}}))
    h = Hub(tmp_path / "state", pack=str(old))
    h.install(str(old))
    set_access(h, "north-desk-weekly", start=["desk"], by="lee", approved_by="kai")   # a list the organization changed: no overlay says it
    _, ticket = start(h)
    room = h.create_record(M(h, "lee"), "Room", {"name": "Blue"})
    weekly = h.engine.start(M(h, "lee"), "north-desk-weekly", record=f"Room/{room['id']}")
    lists = ('def upgrade_lists(hub, actor):\n    hub.db.set_setting("test_started_by", hub._groups_on("workflow:desk-weekly", "starter"))\n    return {}\n\n\n'
             'UPGRADES = {"{u}lists": upgrade_lists, ')
    the_desk(modules_dir, replaces=["desk-weekly"], code=CODE.replace("UPGRADES = {", lists))
    h, out = hand_over(tmp_path, modules_dir, tmp_path / "state", desk=True)
    assert "workflow desk-weekly" in out["handed_over"]["modules"]["desk"]["took"]
    gone = h.db.runs.get(weekly["id"])
    assert (gone["workflow_id"], gone["status"]) == ("desk-weekly", "cancelled")
    assert h._active_row("workflow", "desk-weekly") is None and h._active_row("workflow", "desk-ticket")
    for h in (h, Hub(tmp_path / "state")):
        assert h.pack_problem is None and h.module_problems == {} and h.verify()["problems"] == []
    assert h.db.get_setting("test_started_by") == ["desk"]
    do(h, ticket, "answer", "lee", {"note": "Opened a window"})          # and the rest goes on
    assert h.db.runs.get(ticket)["status"] == "completed"


def test_a_workflow_replaced_by_a_module_that_is_here_already_is_retired_too(tmp_path, modules_dir):
    defs.edit(modules_dir / "rooms" / "module", lambda m: m["module"].update(replaces=["rooms-weekly"]))
    old = overlay(tmp_path, 1, OLD, ["rooms"])
    put(old, "workflows", {**AGAIN, "id": "north-rooms-weekly"}, OLD)
    defs.edit(old / "pack", lambda p: p["access"]["workflows"].update({"north-rooms-weekly": {"start": ["desk"], "exits": {"looked-at": ["readers"]}}}))
    h = Hub(tmp_path / "state", pack=str(old))
    h.install(str(old))
    room = h.create_record(M(h, "lee"), "Room", {"name": "Blue"})
    weekly = h.engine.start(M(h, "lee"), "north-rooms-weekly", record=f"Room/{room['id']}")
    the_desk(modules_dir)
    d = overlay(tmp_path, 2, NEW, ["rooms", "desk"], hand_over=[{**HAND_OVER[0], "names": {"north-rooms-": "rooms-"}}, HAND_OVER[1]])
    h = Hub(tmp_path / "state")
    h.approve_module_code(M(h, "kai"), "desk")
    h.review_pack(M(h, "kai"), str(d))
    h.upgrade_pack(M(h, "lee"))
    assert (h.db.runs.get(weekly["id"])["workflow_id"], h.db.runs.get(weekly["id"])["status"]) == ("rooms-weekly", "cancelled")
    assert h._active_row("workflow", "rooms-weekly") is None and h._active_row("workflow", "north-rooms-weekly") is None


def test_a_new_organization_on_the_same_overlay_has_nothing_to_hand_over(tmp_path, modules_dir):
    the_desk(modules_dir)
    d = overlay(tmp_path, 2, NEW, ["rooms", "desk"], hand_over=HAND_OVER)
    h = Hub(tmp_path / "fresh", pack=str(d))
    h.install(str(d))
    assert h._owner_of("workflow", "desk-ticket") == "desk" and h._hand_over_ready(M(h, "lee"), h.pack) is None
    d = overlay(tmp_path, 3, NEW, ["rooms", "desk"], hand_over=HAND_OVER, portal={})
    h.review_pack(M(h, "kai"), str(d))
    assert "handed_over" not in h.upgrade_pack(M(h, "lee"))


@pytest.mark.parametrize("change, says", [
    ({"to": "stairs"}, "to = 'stairs' is not a module the overlay requires"),
    ({"names": {"rooms-": "desk-"}}, "ids that begin so are rooms's"),
    ({"names": {"north-desk-": "north-new-"}}, "which is under desk"),
    ({"names": {"north-desk-": "desk-", "north-": "desk-"}}, "two ids never become one"),
    ({"types": ["Chair"]}, "types: the module has no Chair"),
    ({"schemes": ["rooms"]}, "schemes: the module has no rooms"),
    ({"kinds": ["Ticket"]}, "it may say")])
def test_a_hand_over_that_does_not_read_is_refused_in_words(tmp_path, modules_dir, change, says):
    the_desk(modules_dir)
    d = overlay(tmp_path, 2, NEW, ["rooms", "desk"], hand_over=[{**HAND_OVER[1], **change}])
    with pytest.raises(ValueError) as exc:
        packmod.load(str(d))
    assert says in str(exc.value)


def test_a_group_a_module_needs_is_defined_by_the_organization(tmp_path, modules_dir):
    the_desk(modules_dir)
    desk = {"id": "desk", "name": "Desk", "description": "Answers tickets."}
    for groups, says in (([desk], "the desk module needs a group readers (Reading agents: Read tickets)"),
                         ([desk, {"id": "readers", "name": "Reading agents", "description": "Read tickets."}],
                          "needs the group readers to be for agents only")):
        d = overlay(tmp_path, 2, NEW, ["rooms", "desk"], hand_over=HAND_OVER, groups=groups)
        with pytest.raises(ValueError) as exc:
            packmod.load(str(d))
        assert says in str(exc.value)


def test_names_are_swapped_whole_in_a_text_and_exactly_in_data():
    names = {"north-desk-read": "desk-read", "north-desk-ticket": "desk-ticket"}
    word, value = text_swap(names), value_swap(names)
    assert word('"skill": "north-desk-read", "x": "north-desk-reader", "y": "my-north-desk-read", "z": "research:north-desk-read"') == \
        '"skill": "desk-read", "x": "north-desk-reader", "y": "my-north-desk-read", "z": "research:desk-read"'
    assert value({"by": "workflow:north-desk-ticket@v3", "north-desk-read": 2, "says": "see north-desk-ticket", "n": [1, None],
                  "walked": "other@2;north-desk-ticket@4", "exit": "exit:north-desk-ticket/read-it"}) == {
        "by": "workflow:desk-ticket@v3", "desk-read": 2, "says": "see north-desk-ticket", "n": [1, None],
        "walked": "other@2;desk-ticket@4", "exit": "exit:desk-ticket/read-it"}
