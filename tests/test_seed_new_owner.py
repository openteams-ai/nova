"""The owner of a Nova loaded from a seed as a member of their own (``nova seed load --new-owner``, ``nova/seed_owner.py``):
they are new and run the organization under their own member; the seed's people are switched off and keep their history; their
open work and the records they keep go to the owner; whoever came in by themselves stays; a seed that has the owner already is
loaded as it is. Everything is invented and built in code."""

import json
import secrets
from pathlib import Path

import pytest
from bson import json_util

from builders import dms as dms_data
from builders import workshop as workshop_data
from conftest import M, TEST_URI, item_for, private, private_to, quiet, workshop_overlay
from dmstree import decide, doc, ref, status
from nova import remarks, schema, seed_owner
from nova import seed as seedmod
from nova.agents.runner import AgentRunner, LocalClient
from nova.hub import Hub, Invalid
from nova.integrations import tapas
from nova.models import ModelGateway
from nova.store import client_for
from nova.web.server import App
from test_dms_control import real_pdf
from test_module_workflows import open_run
from test_seed import SECRET_ONE, _load_into, _run
from test_tapas_auth import Viewer, tapas_env, tapas_id  # noqa: F401

OWNER = tapas_id("ana-ng", "sub-ana-ng")            # whoever runs the new Nova: in the seed the name was linked to Rana
MID = OWNER                                         # and the id of the member made for them
JO = tapas_id("jo", "sub-jo")
GRACE = tapas_id("grace-roy", "sub-grace-roy")      # joined by themselves, where the seed was saved
READ = "I have read and understood this document"
SEEDS = ["amara", "jo", "liam", "noor", "rana", "sam"]
ERRAND_TYPE = {
    "id": "Errand", "label": "Errand", "plural": "Errands", "scheme": "documents", "title": "{name}",
    "workflow": {"id": "errand"},
    "summary": "Something its maker does themselves.", "field": [
        {"name": "name", "type": "string", "required": True},
        {"name": "status", "type": "choice", "choices": ["todo", "done"]}],
    "lifecycle": {"field": "status", "initial": "todo", "abandoned": {"todo": "todo"}, "transition": []}}
ERRAND = {
    "id": "errand", "title": "Run an errand", "summary": "One person's own work: whoever made the errand does it.",
    "record": "Errand", "start": {"to": "todo", "label": "Asked"},
    "state": [{"id": "todo", "label": "To do", "work": [
                  {"id": "do", "title": "Run the errand", "kind": "task", "assign_to": "{{run.started_by}}",
                   "fields": [{"name": "note", "label": "Note", "type": "text"}]}]},
              {"id": "done", "label": "Done", "tone": "done", "terminal": True}],
    "edge": [{"id": "finish", "label": "Finish", "from": "todo", "to": "done"}]}
CREW = {"id": "Crew", "label": "Crew", "plural": "Crews", "scheme": "documents", "title": "{name}", "members": {"field": "people", "restricted": "private"},
        "summary": "Who works together: a private one is for its own people.", "field": [
            {"name": "name", "type": "string", "required": True}, {"name": "people", "type": "member", "list": True}, {"name": "private", "type": "boolean"}]}
_BUILT: dict = {}


def _overlay(dest: Path) -> str:
    """The workshop with document control, a setting that names a person, a group for agents alone and a workflow whose work is
    one person's own."""
    d = Path(workshop_overlay(dest, requires=("dms",)))
    data = remarks.raw((d / "pack.json").read_text())
    data["settings"] = [{"key": "desk", "label": "Front desk", "description": "Who runs it.", "fields": [
        {"name": "lead", "label": "Lead", "kind": "person"}, {"name": "phone", "label": "Phone", "kind": "text"}]}]
    data["organization"]["desk"] = {"lead": "jo", "phone": "902 555 0100"}
    next(g for g in data["groups"] if g["id"] == "workshop-meter-interface")["agents_only"] = True
    data["access"]["workflows"]["errand"] = {"start": ["everyone"], "exits": {"finish": ["everyone"]}}
    for doc in (ERRAND_TYPE, CREW):
        (d / "types" / f"{doc['id']}.json").write_text(json.dumps(doc))
    (d / "pack.json").write_text(remarks.dumps(data))
    (d / "workflows" / "errand.json").write_text(json.dumps(ERRAND))
    return str(d)


def _work(hub, d: str, step: str, workflow: str = "dms-document") -> dict:
    return hub.db.items.get(item_for(hub, open_run(hub, workflow, d), step))


def _build(tmp: Path) -> dict:
    """The organization the seed is of, saved as one. Returns the seed and what is in it by name."""
    state, seed = tmp / "state", tmp / "seed"
    _run("--state", str(state), "init", "--overlay", _overlay(tmp / "overlay"))
    hub = Hub(state)
    dms_data.build(hub)
    rana = M(hub, "rana")
    for mid, more in (("sam", ["document-author"]), ("jo", ["document-author"]), ("noor", ["document-author"]),
                      ("liam", ["document-author", "document-controller"])):
        hub.set_roles(rana, mid, [*M(hub, mid)["roles"], *more])
    installer = {"id": "test", "kind": "installer"}
    hub._create_member(installer, {"id": GRACE, "kind": "person", "name": "Grace Roy", "external_id": GRACE,
                                   "roles": ["document-author", "document-controller", "agent-sponsor"]})
    hub.track.append(M(hub, GRACE), "member.joined", f"member:{GRACE}", data={"tapas_id": GRACE})
    hub._create_member(installer, {"id": "grace-agent", "kind": "agent", "name": "Grace's agent", "sponsor": GRACE})
    hub.db.members.set("jo", {"external_id": JO, "tapas_hash": "b" * 64})
    # an earlier load linked the owner's name to one of the seed's people
    hub.db.members.set("rana", {"external_id": OWNER})
    hub.track.append(installer, "member.linked_at_seed", "member:rana", data={"tapas_id": OWNER})
    policies = hub.create_record(rana, "Space", {**hub.space_defaults("Space"), "name": "Policies"})
    shut = private(hub, hub.create_record(rana, "Space", {**hub.space_defaults("Space"), "name": "Private"}), ["jo", "rana"])

    def make(who, title, where=policies, **more):
        return ref(doc(hub, who, title, where, ("Doc.pdf", real_pdf()), **more))
    out = {"space": ref(policies), "private": ref(shut)}
    out["crew"] = ref(hub.create_record(rana, "Crew", {"name": "Night crew", "private": True, "people": ["jo", "rana"]}))
    out["draft"] = make("jo", "Ladder checks")
    out["hidden"] = make("jo", "Pay review", shut)
    out["review"] = make("sam", "Spill kit", keeper="sam")
    hub.move_record(M(hub, "sam"), out["review"], "review", {}, assign={"dms-document/approve": "liam"})
    out["released"] = make("sam", "Hand wash", keeper="sam", trainees=["noor"])
    hub.update_record(M(hub, "sam"), out["released"], {"status": "review"})
    decide(hub, out["released"], "approve", "amara", workflow="dms-document")
    out["dropped"] = make("sam", "Old rota", keeper="sam")
    hub.move_record(M(hub, "sam"), out["dropped"], "discarded", {"discarded_because": "Not needed"})
    out["graces"] = make(GRACE, "Key safe")
    out["training"] = ref(next(r for r in hub.records.search("TrainingRecord", limit=None) if r["trainee"] == "noor"))
    out["errand"] = ref(hub.create_record(M(hub, "noor"), "Errand", {"name": "Post the forms"}))
    out["graces_errand"] = ref(hub.create_record(M(hub, GRACE), "Errand", {"name": "Buy stamps"}))
    customer = hub.create_record(M(hub, "jo"), "Customer", workshop_data._customer_rec("Ellen", "Smith", "1980-02-03", "female"))
    out["question"] = hub.engine.start(M(hub, "jo"), "workshop-customer-question", record=ref(customer),
                                       inputs={"question": "Could I have a copy of my receipt?"})["id"]
    hub.db.members.set("noor", {"status": "disabled"})   # switched off where it was saved, with their own work still on them
    out["token"] = hub.issue_token(M(hub, "jo"), "jo", "cli")
    hub.track.anchor()
    assert hub.verify()["ok"]
    _run("--state", str(state), "seed", "save", str(seed))
    return {**out, "seed": seed}


@pytest.fixture
def org(monkeypatch, tmp_path, tmp_path_factory):
    """The saved seed (built once a process), and a name for each database it is loaded into, dropped afterwards."""
    for name in ("NOVA_ANCHORS", "NOVA_OVERLAY", "NOVA_SEED_SHA256", "NOVA_TAPAS_OWNER"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("NOVA_SECRET", SECRET_ONE)
    if not _BUILT:
        _BUILT.update(_build(tmp_path_factory.mktemp("seed-new-owner")))
    targets = []

    def target() -> str:
        targets.append(f"nova_test_seed_{secrets.token_hex(4)}")
        return targets[-1]

    def load(*extra, seed=None, owner=OWNER):
        monkeypatch.setenv("NOVA_TAPAS_OWNER", owner)
        return Hub(_load_into(_BUILT, monkeypatch, tmp_path, target(), seed=seed, extra=extra or ("--new-owner",)))
    yield {**_BUILT, "target": target, "load": load}
    for name in targets:
        client_for(TEST_URI).drop_database(name)


@pytest.fixture(scope="module")
def kept():
    """What ``loaded`` keeps for the tests of this file, dropped after the last."""
    got: dict = {}
    yield got
    if got:
        client_for(TEST_URI).drop_database(got["hub"].db.name)


@pytest.fixture
def loaded(org, kept, monkeypatch, tmp_path_factory):
    """The seed loaded once with a new owner, for the tests that only read it."""
    if not kept:
        monkeypatch.setenv("NOVA_TAPAS_OWNER", OWNER)
        name = f"nova_test_seed_{secrets.token_hex(4)}"
        kept["hub"] = Hub(_load_into(org, monkeypatch, tmp_path_factory.mktemp("kept"), name, extra=("--new-owner",)))
    return kept["hub"]


def _rows(seed: Path, name: str) -> list[dict]:
    return [json_util.loads(line) for line in (seed / f"{name}.jsonl").read_text().splitlines()]


def _event(hub) -> dict:
    (ev,) = hub.db.events.find({"action": seed_owner.EVENT})
    return ev


def _held_by(hub, people) -> list[dict]:
    return hub.db.items.find({"status": {"$in": ["open", "claimed", "held"]},
                              "$or": [{"assignee": {"$in": list(people)}}, {"claimed_by": {"$in": list(people)}}]})


def _status_of(hub) -> dict:
    return {m["id"]: m["status"] for m in hub.members("person")}


# ------------------------------------------------------------------------------------------------ the owner
def test_the_owner_is_a_member_of_their_own_who_runs_the_organization(org, tapas_env, capsys):  # noqa: F811
    hub = org["load"]()
    said = capsys.readouterr().out
    assert f"made Ana Ng (member {MID}) the owner, by the Tapas name {OWNER}" in said, said
    assert "switched off the seed's people (5)" in said, said
    me = M(hub, MID)
    assert me["name"] == "Ana Ng" and hub.is_policy_owner(me) and hub.can(me, "member_admin", "organization:main")
    assert [m["id"] for m in hub.organization_owners()] == [MID]
    # in every group a person may be in: nobody could give them one later
    assert set(me["roles"]) == {r["id"] for r in hub.roles()} - {"workshop-meter-interface"}
    ev = _event(hub)
    assert ev["subject"] == f"member:{MID}" and ev["actor"] == "hub" and ev["actor_kind"] == "installer"
    assert ev["data"]["owner_from"] == ["rana"] and {c["member"] for c in ev["data"]["cleared"]} == {"jo", "rana"}
    assert hub.verify()["ok"] and not hub.db.events.exists({"action": "member.linked_at_seed", "subject": f"member:{MID}"})
    # signed in through Tapas, they are that member, and act alone on what the organization's own rules let an owner decide alone
    app = App(hub)
    ana = Viewer(app, who=OWNER, **{"x-tapas-name": "Ana Maria Ng", "x-tapas-email": "ana.ng@example.org"})
    code, page, _ = ana.get("/api/me")
    assert code == 200 and MID in page
    assert ana.get("/team")[0] == 200
    now = M(hub, MID)   # the first visit gave their own name, and took nothing
    assert (now["name"], now["email"], now["roles"]) == ("Ana Maria Ng", "ana.ng@example.org", me["roles"])
    told = ana.get(f"/team/{MID}")[1].split("Made the owner as this Nova was loaded", 1)[1].split("</tr>", 1)[0]
    first = ev["data"]["groups"][0]
    assert f"Groups:</span> {hub.role(first)['name']}" in told and first not in told   # in words, not by id
    # whoever had a name the seed knew is somebody new here: never the member it was, nor their groups
    again = json.loads(Viewer(app, who=JO, **{"x-tapas-name": "Jo Roy"}).get("/api/me")[1])
    assert again["id"] != "jo" and again["roles"] == [] and hub.member("jo")["status"] == "disabled"
    hub.add_member(me, {"id": "ben", "kind": "person", "name": "Ben Clark", "roles": []})
    hub.set_roles(me, "ben", ["document-author"])
    row = hub.propose_setting(me, "desk", {"lead": "ben", "phone": "902 555 0111"})
    hub.approve_policy(me, "setting", "desk", row["version"], alone="I run it alone")
    assert hub.organization["desk"]["lead"] == "ben"


def test_a_name_with_no_part_to_read_and_an_id_the_seeds_history_has_are_not_taken(org):
    bare = "0a1b2c3d4e5f"
    hub = org["load"]("--new-owner", "--tapas-name", bare)
    made = hub.member_by_tapas(bare)
    assert made["name"] == "Owner" and made["id"] == f"owner-{bare}"
    # the hub's own work goes by "hub": a person of that name is never it, and nor is anyone who was here before
    assert seed_owner._free_id(hub, "hub-1a2b3c4d") == "hub-1a2b3c4d"
    hub.track.append({"id": "lee-1a2b3c4d", "kind": "person"}, "test.seen", "test")
    assert seed_owner._free_id(hub, "lee-1a2b3c4d") == "lee-1a2b3c4d-2"


# ------------------------------------------------------------------------------------------------ the seed's people
def test_the_seeds_people_are_off_sign_in_nowhere_and_their_history_reads_as_before(org, loaded, tapas_env):  # noqa: F811
    before, versions = _rows(org["seed"], "events"), _rows(org["seed"], "record_versions")
    hub = loaded
    assert _status_of(hub) == {**dict.fromkeys(SEEDS, "disabled"), GRACE: "active", MID: "active"}
    app = App(hub)
    assert hub.member_by_tapas(JO) is None
    assert Viewer(app, who=None).get("/api/me", headers={"authorization": f"Bearer {org['token']}"})[0] == 401
    assert _event(hub)["data"]["ended"]["tokens"] == 1 and not hub.db.members.get("jo").get("tapas_hash")
    # nothing written or signed is changed, and the names are theirs
    for e in before:
        now = hub.db.events.get(e["_id"])
        assert {k: now[k] for k in ("actor", "action", "subject", "at", "data")} == {
            k: e[k] for k in ("actor", "action", "subject", "at", "data")}
    for v in versions:
        assert hub.db.record_versions.get(v["_id"]) == v
    rec = hub.records.read(*org["released"].split("/", 1))
    (signed,) = [s for s in hub._signatures_of(org["released"], rec) if s["meaning"] != READ]
    assert signed["by"] == "amara" and signed["name"] == "Amara Okafor" and signed["current"] and signed["valid"]
    assert hub.member("jo")["roles"] == ["agent-sponsor", "document-author", "workshop-front-desk", "workshop-intake-coordinator",
                                         "workshop-scheduler"]


def test_agents_stay_on_with_the_owner_as_their_sponsor_and_go_on_working(org):
    hub = org["load"]()
    agents = [m for m in hub.members() if m["kind"] != "person"]
    assert {m["id"]: (m["sponsor"], m["status"]) for m in agents} == {
        m["id"]: (GRACE if m["id"] == "grace-agent" else MID, "active") for m in agents}
    assert hub.sponsors_out_of_reach() == [] and _event(hub)["data"]["agents_switched_off"] == []
    # the work one had been offered where the seed was saved, it does here; and its sponsor gives it a token
    waiting = hub.db.items.find_one({"run_id": org["question"], "status": "open", "kind": "task"})
    AgentRunner(LocalClient(hub, "service-admin-agent"), ModelGateway(hub), quiet).work_once()
    assert (waiting["step_id"], hub.db.items.get(waiting["_id"])["step_id"]) == ("draft", "review")   # its draft waits to be read
    assert hub.db.events.exists({"action": "item.completed", "subject": f"item:{waiting['_id']}", "actor": "service-admin-agent"})
    token = hub.issue_token(M(hub, MID), "service-admin-agent", "remote")
    assert hub.authenticate(token)["id"] == "service-admin-agent"


def test_an_agent_that_reaches_what_the_owner_does_not_is_switched_off_and_named(org, monkeypatch, capsys):
    monkeypatch.setattr(Hub, "reach_beyond", lambda self, sponsor, mid, roles=None: ["a file"] * (mid == "billing-agent"))
    hub = org["load"]()
    assert "switched off, because they reach what the owner does not: billing-agent" in capsys.readouterr().out
    assert hub.member("billing-agent")["status"] == "disabled" and hub.member("scribe-agent")["status"] == "active"
    assert _event(hub)["data"]["agents_switched_off"] == ["billing-agent"]


# ------------------------------------------------------------------------------------------------ what was theirs to do
def test_no_open_work_is_left_with_nobody_or_with_someone_switched_off(org):
    hub = org["load"]()
    assert not _held_by(hub, SEEDS)
    # what only told one of them something is closed, not passed on to the owner
    closed = hub.db.events.find({"action": "notice.closed", "actor": "hub"})
    told = [hub.db.items.get(e["subject"].removeprefix("item:")) for e in closed]
    assert told and len(told) == _event(hub)["data"]["notices_closed"] and {n["status"] for n in told} == {"done"}
    given = {"draft": _work(hub, org["draft"], "revise"), "review": _work(hub, org["review"], "approve"),
             "errand": _work(hub, org["errand"], "do", "errand"), "in the private space": _work(hub, org["hidden"], "revise")}
    assert {k: i["assignee"] for k, i in given.items()} == dict.fromkeys(given, MID)
    assert given["draft"]["note"] == "the seed's people were switched off when this Nova was loaded"
    assert set(_event(hub)["data"]["work"]["given"]) >= {i["_id"] for i in given.values()}
    # every other open piece is for a group someone switched on is in, or for one of them
    on = {MID, GRACE}
    for row in hub.db.items.find({"status": {"$in": ["open", "claimed"]}, "kind": {"$in": ["task", "gate"]}}):
        item = hub.engine.item(row["_id"])
        assert item.get("assignee") in on or any(hub.engine.eligibility(M(hub, m), item)[0] for m in on), item
    # one person's own errand is done by the owner now
    hub.engine.claim(M(hub, MID), given["errand"]["_id"])
    hub.engine.complete(M(hub, MID), given["errand"]["_id"], {})
    assert status(hub, org["errand"]) == "done"


def test_work_only_the_person_it_is_about_could_do_is_ended_on_the_track(org, loaded):
    hub = loaded
    (ended,) = _event(hub)["data"]["work"]["ended"]
    run = hub.engine.run(hub.db.items.get(ended)["run_id"])
    assert run["record"] == org["training"] and run["status"] == "cancelled"
    ev = hub.db.events.find_one({"action": "run.cancelled", "run_id": run["id"]})
    assert ev["actor"] == "hub" and "Noor" in ev["data"]["reason"] and "when this Nova was loaded" in ev["data"]["reason"]
    # the reading stays Noor's on record: nobody signed for them
    rec = hub.records.read(*org["training"].split("/", 1))
    assert rec["trainee"] == "noor" and rec["status"] == "assigned"


def test_the_records_they_keep_are_the_owners_and_each_change_is_a_version_that_says_why(org, loaded):
    hub = loaded
    keeper = lambda d: hub.records.read(*d.split("/", 1)).get("keeper")  # noqa: E731
    assert keeper(org["draft"]) == keeper(org["review"]) == keeper(org["hidden"]) == MID
    last = hub.db.record_versions.find({"type": "Document", "id": org["draft"].split("/")[1]}, sort=[("version", -1)])[0]
    assert last["actor"] == "hub" and "switched off" in last["comment"] and last["data"]["keeper"] == MID
    ev = hub.db.events.find_one({"action": "record.updated", "subject": org["draft"]}, sort=[("seq", -1)])
    assert ev["actor"] == "hub" and ev["data"]["changed"] == ["keeper"]
    assert hub.db.events.get(ev["cause"])["action"] == "member.added"
    assert MID not in hub.revision_authors(org["draft"])   # they keep it and wrote none of it
    said = _event(hub)["data"]["records"]
    assert org["draft"] in said["changed"] and said["changed_after_signing"] == []
    # signed as it is, or put aside: as it was
    assert keeper(org["released"]) == keeper(org["dropped"]) == "sam" and org["released"] in said["kept_as_signed"]
    assert org["dropped"] not in said["kept_as_signed"]
    # and the setting that named one of them
    assert hub.organization["desk"] == {"lead": MID, "phone": "902 555 0100"}


def test_a_signed_record_nobody_else_could_go_on_with_is_the_owners_all_the_same(org, monkeypatch):
    monkeypatch.setattr(seed_owner, "_signed", lambda hub: {org["crew"], org["draft"]})
    hub = org["load"]()
    said = _event(hub)["data"]["records"]
    assert said["changed_after_signing"] == [org["crew"]] and said["kept_as_signed"] == [org["draft"]]
    assert hub.records.read(*org["crew"].split("/", 1))["people"] == [MID] and private_to(hub, org["crew"]) == ([MID], [])
    assert hub.records.read(*org["draft"].split("/", 1))["keeper"] == "jo"


def test_a_private_space_only_they_were_in_opens_to_the_owner(org, loaded):
    """By its limit, which is no version of the space; and so does a record whose own fields say who may see it, by these."""
    hub = loaded
    me = M(hub, MID)
    assert _event(hub)["data"]["limits"] == 1
    assert hub.db.record_versions.count({"type": "Space", "id": org["private"].split("/")[1]}) == 1
    assert private_to(hub, org["crew"]) == ([MID], []) and hub.read_record(me, org["crew"])["name"] == "Night crew"
    assert private_to(hub, org["private"]) == ([MID], [])
    assert hub.read_record(me, org["hidden"])["title"] == "Pay review" and not hub.reach(me).keeps_from(org["hidden"])
    assert hub.reach(M(hub, GRACE)).keeps_from(org["hidden"])


def test_the_owner_releases_what_a_switched_off_person_kept_and_not_what_they_wrote_themselves(org):
    hub = org["load"]()
    me = M(hub, MID)
    # what Sam wrote and sent: approved and signed under the owner's own member, alone
    decide(hub, org["review"], "approve", MID, workflow="dms-document")
    assert status(hub, org["review"]) == "released"
    signed = hub._signatures_of(org["review"], hub.records.read(*org["review"].split("/", 1)))[0]
    assert signed["by"] == MID and signed["current"] and signed["valid"]
    # what Jo had begun: the owner edits it and sends it, and does not approve their own work; a second person does
    hub.update_record(me, org["draft"], {"title": "Ladder checks, monthly"})
    hub.move_record(me, org["draft"], "review", {"change_summary": "Monthly"})
    item = _work(hub, org["draft"], "approve")
    ok, why = hub.engine.eligibility(me, hub.engine.item(item["_id"]))
    assert not ok and "whoever" in why
    decide(hub, org["draft"], "approve", GRACE, workflow="dms-document")
    assert status(hub, org["draft"]) == "released"
    # and what was released before is revised through its workflow
    hub.move_record(me, org["released"], "draft", {"revision_reason": "New soap"})
    assert _work(hub, org["released"], "revise")["assignee"] == MID
    assert hub.verify()["ok"]


# ------------------------------------------------------------------------------------------------ which fields
def test_the_fields_that_give_a_right_or_work_are_found_by_what_the_types_say(org, loaded):
    hub = loaded
    wfs = seed_owner._workflows(hub)

    def of(tid):
        fields, barred = seed_owner.fields_of(hub, hub.record_type(tid), wfs)
        return {f["name"] for f in fields}, barred
    assert of("Document") == ({"keeper"}, set())   # not who revised it or proposed superseding it
    assert of("Crew")[0] == {"people"} and of("Space")[0] == set()   # (who may see a space is its limit: ``_hand_limits``)
    assert of("TrainingRecord")[0] == set()        # it is about the trainee
    assert of("WatchedPage")[0] == {"watcher"}
    plain = _type(field=[{"name": "name", "type": "string"}, {"name": "responsible", "type": "member"},
                         {"name": "seen_by", "type": "member"}])
    assert [f["name"] for f in seed_owner.fields_of(hub, plain, wfs)[0]] == ["responsible"]   # the core's word for it


def _type(**more) -> schema.RecordType:
    doc_ = {"id": "Thing", "label": "Thing", "scheme": "documents", "title": "{name}", "field": [
        {"name": "name", "type": "string"}, {"name": "writer", "type": "member"}, {"name": "lead", "type": "member"},
        {"name": "status", "type": "choice", "choices": ["draft", "sent"]}], **more}
    return schema.parse(json.dumps(doc_))


def test_a_field_that_keeps_someone_from_approving_is_left_unless_it_is_all_that_lets_anyone_go_on(org, loaded):
    hub = loaded
    lc = {"field": "status", "initial": "draft", "transition": [
        {"from": ["draft"], "to": "sent", "label": "Send", "only_by": {"fields": ["writer"], "roles": ["document-author"]}},
        {"from": ["sent"], "to": "draft", "label": "Take back", "only_by": {"fields": ["writer"]}}]}
    rt = _type(lifecycle=lc, signature=[{"meaning": "Approve", "not_by": ["record.writer"]}])
    fields, barred = seed_owner.fields_of(hub, rt, [])
    assert [f["name"] for f in fields] == ["writer"] and barred == {"writer"}
    assert seed_owner._alone(hub, rt, "draft", fields) == set() and seed_owner._alone(hub, rt, "sent", fields) == {"writer"}


# ------------------------------------------------------------------------------------------------ who came in by themselves
def test_whoever_came_in_by_themselves_stays_as_they_were(org, tapas_env):  # noqa: F811
    hub = org["load"]()
    grace = M(hub, GRACE)
    assert grace["status"] == "active" and set(grace["roles"]) == {"agent-sponsor", "document-author", "document-controller"}
    assert _event(hub)["data"]["stayed"] == [GRACE] and GRACE not in _event(hub)["data"]["switched_off"]
    assert Viewer(App(hub), who=GRACE).get("/api/me")[0] == 200
    assert hub.records.read(*org["graces"].split("/", 1))["keeper"] == GRACE
    assert _work(hub, org["graces"], "revise")["assignee"] == GRACE
    assert _work(hub, org["graces_errand"], "do", "errand")["assignee"] == GRACE
    # each way of coming in is one, with a Tapas name; one a load linked to somebody is not, whatever else is said of them
    who = {"id": "test", "kind": "installer"}
    for n, action in enumerate(("member.joined", "access.admitted", "member.owner_first", "member.owner_at_seed")):
        hub._create_member(who, {"id": f"p{n}", "kind": "person", "name": f"Person {n}", "external_id": f"p{n}-0a1b2c3d"})
        assert f"p{n}" not in seed_owner.came_in(hub)
        hub.track.append(who, action, f"member:p{n}")
        assert f"p{n}" in seed_owner.came_in(hub)
    hub.track.append(who, "member.linked_at_seed", "member:p0")
    hub.db.members.update({"_id": "p1"}, {"$unset": {"external_id": ""}})
    assert seed_owner.came_in(hub) == {GRACE, MID, "p2", "p3"}


# ------------------------------------------------------------------------------------------------ left on
def _whole(hub) -> dict:
    """Everything the database holds but what a load itself writes: its event, its settings, and the files put in again (whose
    names are their digests: ``nova verify`` reads them), the overlay's and the modules' among them."""
    left = {"events", "settings", "counters", "cache_gens", "locks", "overlay_files", "module_files", "anchors", "files.files",
            "files.chunks"}
    return {c: sorted((json.dumps(d, default=str, sort_keys=True) for d in hub.db.db[c].find()))
            for c in hub.db.db.list_collection_names() if c not in left and not c.startswith("system.")}


def test_an_export_of_the_same_nova_loaded_with_the_same_setting_changes_nothing(org, tmp_path, capsys):
    hub = org["load"]()
    hub.follow_sign_in(M(hub, MID), tapas.Viewer(id=OWNER, user="ana-ng", name="Ana Nguyen", email=""))   # their first visit names them
    hub.track.anchor()
    held, events = _whole(hub), hub.track.head()["seq"]
    seed = tmp_path / "export"
    _run("--state", str(hub.state_dir), "seed", "save", str(seed))
    capsys.readouterr()
    again = org["load"]("--new-owner", seed=seed)
    said = capsys.readouterr().out
    assert f"as a member of their own already, Ana Nguyen (member {MID})" in said, said
    assert again.db.file_ids() == hub.db.file_ids()
    now = _whole(again)
    assert {c for c in {*held, *now} if held.get(c) != now.get(c)} == set()
    kept = [sorted(d["_id"] for d in h.db.module_files.find()) for h in (hub, again)]
    assert kept[0] == kept[1] != []   # each named by its digest
    assert [e["action"] for e in again.db.events.find({"seq": {"$gt": events}}, sort="seq")] == ["seed.loaded"]
    assert again.verify()["ok"]


def test_the_owner_who_is_in_the_seed_and_could_not_run_the_organization_is_refused(org, monkeypatch, tmp_path):
    """Grace joined where the seed was saved: named the owner, they are in it already, and hold neither power."""
    monkeypatch.setenv("NOVA_TAPAS_OWNER", GRACE)
    name = org["target"]()
    with pytest.raises(SystemExit, match="Grace Roy .* is not a policy owner or a member admin, so cannot be the owner"):
        _load_into(org, monkeypatch, tmp_path, name, extra=("--new-owner",))
    assert _empty(name)


def test_a_restart_that_loads_the_same_seed_again_does_the_same_again(org):
    one, two = org["load"](), org["load"]()

    def shown(h):
        return sorted((m["id"], m["name"], m["status"], m["sponsor"], m["roles"]) for m in h.members()), _event(h)["data"]
    assert shown(one) == shown(two)


# ------------------------------------------------------------------------------------------------ refused, or failed
def _empty(name: str) -> bool:
    db = client_for(TEST_URI)[name]
    return set(db.list_collection_names()) <= {"locks"} and not db["locks"].find_one({"_id": "seed-load"})


@pytest.mark.parametrize("owner_name,extra,words", [
    (OWNER, ("--new-owner", "--owner", "rana"), "--owner and --new-owner do not go together"),
    ("", ("--new-owner",), "no Tapas name to know them by: set NOVA_TAPAS_OWNER"),
    ("Not A Name", ("--new-owner",), "is not a Tapas name")])
def test_settings_that_make_no_sense_are_refused_before_anything_is_written(
        org, monkeypatch, tmp_path, owner_name, extra, words):
    monkeypatch.setenv("NOVA_TAPAS_OWNER", owner_name)
    name = org["target"]()
    with pytest.raises(SystemExit) as why:
        _load_into(org, monkeypatch, tmp_path, name, extra=extra)
    assert words in str(why.value), why.value
    assert name not in client_for(TEST_URI).list_database_names()


def _stops(*_):
    raise Invalid("stopped here")


@pytest.mark.parametrize("where,does,words", [
    ("_hand_records", _stops, "stopped here"),
    ("_hand_work", _stops, "stopped here"),
    ("_hand_work", lambda *_: ([], []), "open work are still with someone who was switched off")])   # nobody's work is lost
def test_a_load_that_fails_part_way_leaves_the_database_empty(org, monkeypatch, tmp_path, where, does, words):
    monkeypatch.setenv("NOVA_TAPAS_OWNER", OWNER)
    monkeypatch.setattr(seed_owner, where, does)
    name = org["target"]()
    with pytest.raises(SystemExit, match=words):
        _load_into(org, monkeypatch, tmp_path, name, extra=("--new-owner",))
    assert _empty(name)


def test_the_owner_is_made_while_the_database_is_marked_as_loading(org, monkeypatch, tmp_path):
    monkeypatch.setenv("NOVA_TAPAS_OWNER", OWNER)
    real, marks = seed_owner.make_owner, []

    def look(hub, *args):
        marks.append(hub.db.load_mark())
        return real(hub, *args)
    monkeypatch.setattr(seed_owner, "make_owner", look)
    name = org["target"]()
    _load_into(org, monkeypatch, tmp_path, name, extra=("--new-owner",))
    assert len(marks) == 1 and marks[0] and not client_for(TEST_URI)[name]["locks"].find_one({"_id": "seed-load"})
