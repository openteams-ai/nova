"""Definitions are records: one of the core's ``Definition`` base type for each workflow, record type, screen, skill, block, action and
gate the organization runs by, which says what the definition's versions say and holds its assignee, comments and followers
(nova/definition_records.py)."""
import json
import re
from types import SimpleNamespace

import pytest

from conftest import M
from nova import defaults, importer, mcp, query, remarks, schema, views_access
from nova.definition_records import (BASE, SETUP_SEEN, DefinitionRecordsMixin, called, keys, standing, type_of, type_source)
from nova.groups import HUB
from nova.hub import Denied, Hub, Invalid
from nova.people import member_type_source
from nova.workflows import DefinitionError
from test_core_is_neutral import yard  # noqa: F401  (the boatyard: una and finn own policy; bo and mel do not)

JOB = "WorkflowDefinition/yard-job"


def v(version, status, module=""):
    return {"version": version, "status": status, "module": module}


# ------------------------------------------------------------------------------------------ what a record says (no database)
@pytest.mark.parametrize("versions, status, in_force, waits, shown", [
    ([v(1, "active")], "in-force", 1, None, 1),
    ([v(1, "active"), v(2, "proposed")], "review", 1, 2, 1),          # the one in force counts, and names it, until then
    ([v(1, "proposed")], "review", None, 1, 1),
    ([v(1, "retired"), v(2, "active"), v(3, "withdrawn")], "in-force", 2, None, 2),
    ([v(1, "retired"), v(2, "withdrawn")], "retired", None, None, 2),
    ([v(1, "withdrawn")], "draft", None, None, 1),                    # nothing ever came into force
])
def test_where_a_definition_stands_is_read_from_its_versions(versions, status, in_force, waits, shown):
    for order in (versions, versions[::-1]):
        assert standing(order) == {"status": status, "version": in_force, "proposed": waits, "module": "", "shown": shown}


def test_it_comes_with_the_module_that_brought_it_whoever_added_to_it_later():
    assert standing([v(1, "retired", "stock"), v(2, "active", "sales")])["module"] == "stock"


def test_a_definition_is_named_by_what_its_text_calls_itself():
    assert called("type", "Haulout", '{"id": "Haulout", "label": "Haul-out", "title": "{vessel}"}')["name"] == "Haul-out"
    assert called("workflow", "yard-job", '{"id": "yard-job", "title": "Yard job", "summary": " A job. "}') == {"name": "Yard job", "about": "A job."}
    assert called("type", "BoatPart", "{")["name"] == "Boat part" and called("skill", "estimate", "{")["name"] == "estimate"


@pytest.mark.parametrize("kind", [*(k for k in Hub.KINDS if k != "view"), "policy"])   # (a kind nobody has thought of yet is no more work)
def test_each_kind_of_definition_has_a_type_of_novas_own(kind):
    rt = schema.parse(type_source(kind, keys(kind)[0]))
    assert rt.id == type_of(kind) and rt.is_a(BASE) and rt.label and rt.plural != rt.label
    assert rt.lifecycle["states"] == ["draft", "review", "in-force", "retired"] and rt.lifecycle["terminal"] == ["retired"]
    assert {t["by"] for t in rt.lifecycle["transition"]} == {"workflow"}   # no page offers a person one of its moves
    assert DefinitionRecordsMixin.definition_type_problems(desk(kind), rt) == []


def test_a_type_takes_a_key_of_its_own():
    assert len(set(keys("skill"))) == len(keys("skill")) > 5 and all(schema.parse(type_source("skill", k)).key == k for k in keys("skill"))


def desk(*kinds):
    """What the rules on the types ask of a hub: the kinds of definition, and no version of theirs in force."""
    return SimpleNamespace(_kinds_kept=lambda: list(kinds), _active_row=lambda *_: None)


@pytest.mark.parametrize("more, word", [
    ({"field": [{"name": "colour", "type": "string"}]}, "nobody changes it"), ({"scheme": "work"}, "nobody changes it"),
    ({"id": "DeskDefinition"}, "no other type is under")])
def test_nobody_changes_a_type_of_novas_or_puts_another_beside_it(more, word):
    rt = schema.parse(json.dumps({**json.loads(type_source("workflow", "DEFW")), **more}))
    assert word in " ".join(DefinitionRecordsMixin.definition_type_problems(desk("workflow"), rt))
    assert DefinitionRecordsMixin.definition_type_problems(desk("workflow"), schema.parse(member_type_source())) == []


# ------------------------------------------------------------------------------------------ the store's part of it
def test_what_is_kept_in_step_is_written_before_the_commit_or_neither_is(store):
    store.cache("settings")
    seen, fail = [], []

    def step(written):
        seen.append(written)
        store.members.insert({"_id": f"kept-{len(seen)}"})
        if fail:
            raise fail[0]
    store.before_commit.append(step)
    with store:
        with store:   # an inner block commits nothing
            store.settings.insert({"_id": "a"})
        assert seen == []
    assert seen == [{"settings"}] and store.members.get("kept-1") and store.settings.get("a")
    with store:
        store.members.insert({"_id": "m"})   # no cached collection was written
    with pytest.raises(KeyError), store:
        store.settings.insert({"_id": "b"})
        raise KeyError("the block's own")
    assert len(seen) == 1
    fail.append(RuntimeError("no"))
    with pytest.raises(RuntimeError, match="no"), store:
        store.settings.insert({"_id": "c"})
    assert store.settings.get("c") is None and store.members.get("kept-2") is None and store.settings.get("b") is None
    fail.clear()
    with store:   # and the store goes on
        store.settings.insert({"_id": "d"})
    assert store.settings.get("d") and store.members.get("kept-3")


# ------------------------------------------------------------------------------------------ in an organization
def job(hub, **more):
    """The yard's workflow, with something else said in it."""
    return remarks.dumps({**remarks.loads(hub.workflow("yard-job")[1]["source"]), **more})


def flow(action="notice.send", params=None, **more):
    """A workflow of the yard's own that only does one thing."""
    act = {"id": "look", "title": "Look", "action": action, "params": params or {"to": "una", "text": "Look"}}
    return remarks.dumps({"id": "tidy", "title": "Tidy", "summary": "Puts the yard in order.", "start": {"label": "Begun", "do": [act]}, **more})


def rec(hub, ref=JOB):
    return hub.read_record(M(hub, "mel"), ref)


def says(hub, ref=JOB):
    r = rec(hub, ref)
    return r["status"], r.get("version"), r.get("proposed"), r["name"]


def test_every_definition_in_force_has_a_record_with_its_id(yard):  # noqa: F811
    hub, _ = yard
    for kind, (table, col) in hub.KINDS.items():
        ids = {r[col] for r in hub.db[table].find({})}
        tid = type_of(kind)
        if kind == "view":
            assert hub.record_type(tid) is None and ids
            continue
        have = {r["id"] for r in hub.search_records(M(hub, "mel"), tid, limit=500)}
        assert have == ids - set(hub.definition_types()), kind
    assert says(hub) == ("in-force", 1, None, "Yard job") and says(hub, "TypeDefinition/Haulout")[0] == "in-force"
    assert rec(hub)["about"] == remarks.loads(hub.workflow("yard-job")[1]["source"])["summary"]
    assert hub.sync_definition_records() == {"made": [], "changed": []}   # and nothing more to do
    assert hub.verify()["ok"]


def test_the_record_moves_with_the_definitions_versions(yard):  # noqa: F811
    hub, _ = yard
    una, finn, name = M(hub, "una"), M(hub, "finn"), says(hub)[3]
    n = hub.propose_workflow(una, job(hub, title="Job in the yard"), "clearer")["version"]
    assert says(hub) == ("review", 1, n, name)
    hub.withdraw_workflow(una, "yard-job", n, "not yet")
    assert says(hub) == ("in-force", 1, None, name)
    n = hub.propose_workflow(una, job(hub, title="Job in the yard"), "clearer")["version"]
    hub.approve_workflow(finn, "yard-job", n)
    assert says(hub) == ("in-force", n, None, "Job in the yard")
    # one that is new, and declined
    hub.propose_workflow(una, job(hub, id="yard-survey", title="Yard survey"))
    assert says(hub, "WorkflowDefinition/yard-survey") == ("review", None, 1, "Yard survey")
    hub.withdraw_workflow(finn, "yard-survey", 1, "no need")
    assert says(hub, "WorkflowDefinition/yard-survey") == ("draft", None, None, "Yard survey")
    assert [rec(hub, "WorkflowDefinition/yard-survey")["meta"][k] for k in ("assignee", "reporter")] == ["una", "una"]   # who wrote it looks after it


def test_a_definition_that_is_retired_keeps_its_record(yard):  # noqa: F811
    hub, _ = yard
    una, finn, ref = M(hub, "una"), M(hub, "finn"), "WorkflowDefinition/tidy"
    hub.propose_workflow(una, flow())
    hub.approve_workflow(finn, "tidy", 1)
    assert says(hub, ref) == ("in-force", 1, None, "Tidy")
    hub.retire(una, "workflow", "tidy", "nobody uses it")
    hub.approve_retirement(finn, "workflow", "tidy")
    assert says(hub, ref) == ("retired", None, None, "Tidy")


def test_the_definition_and_its_record_change_together_or_neither_does(yard, monkeypatch):  # noqa: F811
    hub, _ = yard
    n = hub.propose_workflow(M(hub, "una"), job(hub, title="Job in the yard"))["version"]

    def broken(*_, **__):
        raise RuntimeError("the record cannot be written")
    monkeypatch.setattr(hub, "_write_version", broken)
    with pytest.raises(RuntimeError):
        hub.approve_workflow(M(hub, "finn"), "yard-job", n)
    monkeypatch.undo()
    assert hub.workflow("yard-job")[1]["version"] == 1 and says(hub)[:3] == ("review", 1, n)


def test_nobody_writes_a_definitions_record_by_hand(yard):  # noqa: F811
    hub, _ = yard
    before = rec(hub)
    for who in (M(hub, "una"), M(hub, "mel"), HUB):   # a policy owner, somebody else, an automation
        with pytest.raises(Denied):
            hub.create_record(who, "WorkflowDefinition", {"id": "mine", "name": "Mine", "status": "in-force"})
        with pytest.raises(Denied):
            hub.update_record(who, JOB, {"status": "retired"})
        with pytest.raises(Denied, match="Nova keeps it"):
            hub.delete_record(who, JOB, "not wanted")
        with pytest.raises(Denied, match="Nova keeps it"):
            hub.convert_record(who, JOB, "Vessel", {"name": "Boat"})
        with pytest.raises(Denied, match="Nova keeps it"):
            hub.convert_record(who, "Vessel/x", "WorkflowDefinition", {"name": "Boat"})
    with pytest.raises(Denied, match="Nova keeps it"):   # not for want of a list: whatever the lists say (and the next test)
        hub.update_record(HUB, JOB, {"status": "retired"})
    una = M(hub, "una")
    assert not (hub.may_create(una, "WorkflowDefinition") or hub.may_move(una, "WorkflowDefinition") or hub.may_delete(una, "WorkflowDefinition"))
    assert rec(hub) == before


def test_nobody_proposes_a_change_to_the_types_of_the_records(yard):  # noqa: F811
    hub, _ = yard
    una, src = M(hub, "una"), remarks.loads(hub._active_row("type", "WorkflowDefinition")["source"])
    refused(lambda: hub.propose("type", una, remarks.dumps({**src, "label": "Way of working"})), "nobody changes it")
    refused(lambda: hub.propose("type", una, remarks.dumps({**src, "id": "DeskDefinition", "key": "DD"})), "no other type is under")


def test_a_group_on_the_edit_list_still_writes_none_of_it(yard):  # noqa: F811
    hub, _ = yard
    hub.authz.write([(SETUP_SEEN[0], r, "group:dock-office#member") for r in ("editor", "creator", "mover", "deleter")])
    mel = M(hub, "mel")
    assert hub.allowed(mel, "edit", ("type", "WorkflowDefinition"))
    assert not (hub.may_write(mel, "WorkflowDefinition") or hub.may_create(mel, "WorkflowDefinition")
                or hub.may_move(mel, "WorkflowDefinition") or hub.may_delete(mel, "WorkflowDefinition"))
    with pytest.raises(Denied, match="Nova keeps it"):
        hub.update_record(mel, JOB, {"name": "Mine"})
    hub.assign(mel, JOB, "bo")   # but who looks after it is theirs to say
    assert rec(hub)["meta"]["assignee"] == "bo"


def test_a_policy_owner_says_who_looks_after_it(yard):  # noqa: F811
    hub, _ = yard
    with pytest.raises(Denied):
        hub.assign(M(hub, "mel"), JOB, "mel")
    hub.assign(M(hub, "una"), JOB, "bo")
    hub.assign(M(hub, "bo"), JOB, "mel")   # whoever has it gives it on
    assert rec(hub)["meta"]["assignee"] == "mel" and says(hub)[:3] == ("in-force", 1, None)
    assert JOB not in [g["ref"] for g in hub.given.of(M(hub, "mel"))] and not hub.db.items.exists({"given": JOB})   # it is no work of theirs
    n = hub.propose_workflow(M(hub, "una"), job(hub, title="Job in the yard"))["version"]
    assert rec(hub)["meta"]["assignee"] == "mel" and says(hub)[2] == n   # a proposal takes it from nobody


def test_whoever_follows_it_is_told_and_not_the_one_whose_act_it_was(yard):  # noqa: F811
    hub, _ = yard
    una, finn, mel = M(hub, "una"), M(hub, "finn"), M(hub, "mel")
    for m in (una, finn, mel):
        hub.following.follow(m, JOB)
    told = lambda: [r["data"]["told"] for r in hub.db.events.find({"action": "follow.told", "subject": JOB}, sort="seq")]  # noqa: E731
    n = hub.propose_workflow(una, job(hub, title="Job in the yard"))["version"]
    assert told() == [["finn", "mel"]]
    hub.approve_workflow(finn, "yard-job", n)
    assert told() == [["finn", "mel"], ["mel", "una"]]
    assert hub.db.items.find_one({"kind": "notice", "assignee": "mel", "output.follows": JOB})["title"] == "Workflow yard-job: 2 changes"


def test_its_history_is_the_definitions_own(yard):  # noqa: F811
    hub, _ = yard
    una, finn = M(hub, "una"), M(hub, "finn")
    n = hub.propose_workflow(una, job(hub, title="Job in the yard"), "clearer")["version"]
    hub.approve_workflow(finn, "yard-job", n)
    rows = [(r["change"], r["after"], r["actor"]["id"], r["kind"]) for r in hub.history_rows(M(hub, "mel"), JOB)]
    assert rows[-2:] == [("Proposed", f"version {n}", "una", "move"), ("Approved", f"version {n}", "finn", "signature")]
    assert rows[0][0] == "Installed" and len(rows) == 3   # and no line for Nova's own writing of the record
    assert hub.db.events.count({"subject": JOB, "action": {"$ne": "record.viewed"}}) == 0


def test_a_search_of_everything_leaves_them_out_and_one_by_type_finds_them(yard):  # noqa: F811
    hub, _ = yard
    una = M(hub, "una")
    kinds = lambda rows: {r["resourceType"] for r in rows}  # noqa: E731
    assert not kinds(hub.search_records(una, None, text="yard", limit=200)) & set(hub.definition_types())
    assert not kinds(query.run(hub, una, 'text ~ "yard"').rows) & set(hub.definition_types())
    assert [r["id"] for r in hub.search_records(una, "WorkflowDefinition", text="yard")] == ["yard-job"]
    assert [r["id"] for r in query.run(hub, una, "type = WorkflowDefinition AND status = in-force").rows] == ["yard-job"]
    anything = views_access.seen_by(hub, una, {"kind": "table", "type": schema.ROOT}).kinds   # a list of records of any type, on a view
    assert "Job" in anything and not set(anything) & set(hub.definition_types())
    listed = {rt.id for rt in mcp._types(hub, mcp.ORGANIZATION)}
    assert "Job" in listed and not listed & set(hub.definition_types())
    assert not [x.id for x in defaults.generate(hub).values() if any(w.get("type") in hub.definition_types() for w in x.widgets)]   # nor in the sidebar


def refused(call, *words):
    with pytest.raises((DefinitionError, Invalid)) as exc:
        call()
    said = " ".join(exc.value.problems)
    assert all(w in said for w in words), said


def test_nothing_the_organization_automates_runs_on_a_definition_or_changes_one(yard):  # noqa: F811
    hub, _ = yard
    una = M(hub, "una")
    hub.check_workflow(flow())
    refused(lambda: hub.check_workflow(flow(record="WorkflowDefinition")), "record: no workflow is about definitions")
    refused(lambda: hub.check_workflow(flow(trigger={"event": "record.updated:WorkflowDefinition"})), "trigger.event")
    refused(lambda: hub.check_workflow(flow(trigger={"schedule": "daily 08:00", "for_each": "WorkflowDefinition"})), "trigger.for_each")
    refused(lambda: hub.check_workflow(flow("record.update", {"ref": JOB, "set": {"name": "Mine"}})), "works on no definition")
    with pytest.raises(Invalid, match="does not run on a definition"):
        hub.engine.start(una, "yard-job", record=JOB)
    code = "def run(input):\n    return {'set': {}, 'comment': None}\n"
    for more in ({"record": "WorkflowDefinition"}, {"record": "Job", "writes": {"create": ["WorkflowDefinition"]}}):
        refused(lambda: hub.check_action(json.dumps({"id": "own", "title": "Own", "code": code, **more})), "no action works on definitions")
    refused(lambda: importer.parse_mapping(hub, {"type": "WorkflowDefinition", "columns": {}}), "is not made by hand")


def test_however_many_are_written_together_they_take_the_round_trips_of_one(yard, monkeypatch):  # noqa: F811
    """As at an install, or when several changes are approved as one: nothing is asked or written once for each of them."""
    from test_store_batch import Trips
    hub, _ = yard
    trips, real, took = Trips(monkeypatch), Hub._keep_definition_records, {}

    def counted(self, kinds):
        r, w = trips.reads(), trips.writes()
        out = real(self, kinds)
        took[len(out["made"])] = (trips.reads() - r, trips.writes() - w)
        return out
    monkeypatch.setattr(Hub, "_keep_definition_records", counted)
    for turn, many in enumerate((1, 1, 7)):   # the first of them also fills what is kept in memory
        with hub.db:
            for i in range(many):
                hub.propose("skill", M(hub, "una"), json.dumps({
                    "id": f"knot-{turn}-{i}", "title": "Tie a knot", "instructions": "Say how it is tied.",
                    "output": [{"name": "how", "type": "text", "required": True}]}))
    assert took[7] == took[1] and all(took[1]), took


def test_a_record_somebody_wrote_around_nova_is_found_and_put_right(yard):  # noqa: F811
    hub, _ = yard
    hub.db.records.update({"_id": JOB}, {"$set": {"data.status": "retired", "data.version": 7}})
    assert any("WorkflowDefinition/yard-job does not say" in p for p in hub.verify()["problems"])
    assert hub.sync_definition_records() == {"made": [], "changed": [JOB]}
    assert says(hub)[:2] == ("in-force", 1) and hub.verify()["ok"]


def test_the_types_themselves_stay_as_nova_wrote_them(yard):  # noqa: F811
    hub, _ = yard
    una, src = M(hub, "una"), json.loads(hub._active_row("type", "WorkflowDefinition")["source"])
    refused(lambda: hub.propose("type", una, json.dumps({**src, "scheme": "yard-work"})), "nobody changes it")
    refused(lambda: hub.propose("type", una, json.dumps({**src, "id": "DeskDefinition", "key": "DD"})), "no other type is under")
    with pytest.raises(Invalid, match="Nova keeps its records"):
        hub.retire(una, "type", "WorkflowDefinition", "not needed")


def test_a_definition_and_its_record_lead_to_each_other(yard):  # noqa: F811
    from nova.web.server import App
    hub, _ = yard
    app = App(hub, dev=True)
    page = lambda path, who: app.handle("GET", path, {"cookie": f"nova_as={who}", "sec-fetch-site": "same-origin"}, b"")  # noqa: E731

    def text(path, who="mel"):
        code, _, body = page(path, who)
        assert code == 200, path
        return body.decode()
    record = text(f"/records/{JOB}")
    assert "In force" in record and re.search(r'href="/workflows/yard-job"[^>]*>Open the workflow<', record)
    assert "Propose a version" not in record and "Put in force" not in record   # what moves it isn't done here
    assert f'href="/records/{JOB}"' in text("/workflows/yard-job") and "Looked after by" in text("/workflows/yard-job")
    assert 'href="/records/TypeDefinition/Haulout"' in text("/define/types/Haulout")
    assert re.search(r'href="/define/types/Haulout"[^>]*>Open the record type<', text("/records/TypeDefinition/Haulout"))
    assert "Yard job" in text("/records/WorkflowDefinition")
    # the types of these records are Nova's, so no list of the organization's own shows them
    for path in ("/define/types", "/define/structure"):
        assert "Haulout" in text(path, "una") and "WorkflowDefinition" not in text(path, "una"), path
    assert "Nova keeps its records of the definitions as it" in text("/define/types/WorkflowDefinition", "una")
