"""Setup: the one space that holds how the organization works. It is always there and never emptied, only Nova says what is kept in it, and
nothing the organization automates runs on that or changes it (nova/setup_space.py)."""
import json
import re

import pytest

from conftest import M, scheme_write
from nova import approved, importer, mcp, remarks, schema, specifications
from nova.definition_records import KEPT_IN, type_source
from nova.groups import HUB
from nova.hub import Denied, Hub, Invalid
from nova.setup_space import SAYS, SETUP_BASE, SETUP_REF, SETUP_SEEN, SETUP_TYPE, setup_type_source
from nova.specifications import KINDS, RECORDS, REPLACED, STANDARD
from nova.web.server import App
from panel_yard import marked, spaces_in
from test_core_is_neutral import yard  # noqa: F401  (the boatyard: una and finn own policy; bo and mel do not)
from test_definition_records import JOB, flow, refused

CODE = "def run(input):\n    return {'set': {}, 'comment': None}\n"
# a kind of definition that is itself a record people write, as Nova would put one into force: kept in Setup, and all of this holds for it
RULE_TYPE = {"id": "HouseRule", "label": "House rule", "extends": "Record", "scheme": "access-setup", "owner": [SETUP_TYPE], "title": "{name}",
             "field": [{"name": "name", "type": "string", "label": "Name", "required": True}]}
RULE = {"id": "tides", "name": "Tides", KEPT_IN: SETUP_REF}


@pytest.fixture
def ruled(yard):  # noqa: F811
    """The yard, where Nova keeps one more kind of definition in Setup, which policy owners write themselves."""
    hub, _ = yard
    with hub._definitions_change():
        hub._install_put(HUB, "", None, "type", "HouseRule", remarks.dumps(RULE_TYPE), "HouseRule")
        hub._defs_reset()
    scheme_write(hub, [(SETUP_SEEN[0], r, "group:yard-lead#member") for r in ("editor", "creator", "mover", "deleter")])
    return hub


# ------------------------------------------------------------------------------------------ its type (no database)
def test_the_type_is_a_space_and_the_definitions_are_kept_in_it():
    rt = schema.parse(setup_type_source("SETUP"))
    assert rt.space and rt.owner is None and rt.is_a(SETUP_BASE)
    d = schema.parse(type_source("workflow", "DEFW"))
    assert d.owner["target"] == [SETUP_TYPE] and d.field(KEPT_IN)["required"]
    assert schema.parse(type_source("workflow", "DEFW", in_setup=False)).owner is None


# ------------------------------------------------------------------------------------------ always there
def test_there_is_one_and_it_holds_every_definition(yard):  # noqa: F811
    hub, _ = yard
    mel = M(hub, "mel")
    assert [r["id"] for r in hub.search_records(mel, SETUP_TYPE)] == ["setup"]
    held = set(hub.owned_directly(SETUP_REF))
    for tid in hub.definition_types():
        assert {f"{tid}/{r['id']}" for r in hub.search_records(mel, tid, limit=500)} <= held, tid
    assert JOB in held and "TypeDefinition/Haulout" in held and "TypeDefinition/Setup" not in held
    n = hub.propose_workflow(M(hub, "una"), flow())["version"]   # and one made later
    assert n == 1 and "WorkflowDefinition/tidy" in hub.owned_directly(SETUP_REF)
    assert hub.sync_definition_records() == {"made": [], "changed": []} and hub.verify()["ok"]


def test_nobody_makes_changes_hides_or_deletes_it(yard):  # noqa: F811
    hub, _ = yard
    scheme_write(hub, [(SETUP_SEEN[0], r, "group:yard-lead#member") for r in ("editor", "creator", "mover", "deleter")])   # whatever the lists say
    before = hub.read_record(M(hub, "mel"), SETUP_REF)
    for who in (M(hub, "una"), HUB):
        for call in (lambda: hub.create_record(who, SETUP_TYPE, {"name": "Another"}),
                     lambda: hub.update_record(who, SETUP_REF, {**SAYS, "name": "Other"}),
                     lambda: hub.delete_record(who, SETUP_REF, "not wanted"),
                     lambda: hub.convert_record(who, SETUP_REF, "Vessel", {"name": "Boat"}),
                     lambda: hub.convert_record(who, "Vessel/x", SETUP_TYPE, {"name": "Boat"})):
            with pytest.raises(Denied, match="it is always there"):
                call()
    una = M(hub, "una")
    assert not (hub.may_write(una, SETUP_TYPE) or hub.may_create(una, SETUP_TYPE) or hub.may_delete(una, SETUP_TYPE))
    refused(lambda: importer.parse_mapping(hub, {"type": SETUP_TYPE, "columns": {}}), "it is always there")
    assert hub.read_record(M(hub, "mel"), SETUP_REF) == before


def test_nobody_takes_a_definition_out_of_it(yard):  # noqa: F811
    hub, _ = yard
    una = M(hub, "una")
    scheme_write(hub, [(SETUP_SEEN[0], r, "group:yard-lead#member") for r in ("editor", "creator", "mover", "deleter")])
    now = {k: v for k, v in hub.read_record(una, JOB).items() if k not in ("meta", "resourceType")}
    with pytest.raises(Denied, match="Nova keeps it"):
        hub.update_record(una, JOB, {**now, KEPT_IN: "Vessel/x"})
    with pytest.raises(Denied, match="Nova keeps it"):
        hub.delete_record(una, JOB, "not wanted")
    refused(lambda: importer.parse_mapping(hub, {"type": "WorkflowDefinition", "columns": {}}), "is not made by hand")
    assert JOB in hub.owned_directly(SETUP_REF)


def test_the_chat_has_no_tool_that_touches_it_or_a_definition(yard):  # noqa: F811
    hub, _ = yard
    una = M(hub, "una")
    names = {t["name"] for t in mcp.tools(hub, mcp.ORGANIZATION, una)}
    assert "delete_vessel" in names or "search_vessel" in names   # it has some, for the organization's records
    ours = {mcp.slug(t) for t in (SETUP_TYPE, *hub.definition_types())}   # (a specification is written like any record: what counts is its approval)
    assert not {n for n in names if n.partition("_")[2] in ours}


def test_one_that_somebody_took_away_around_nova_is_found_and_put_back(yard):  # noqa: F811
    hub, _ = yard
    hub.db.records.delete({"_id": SETUP_REF})
    assert any(SETUP_REF in p for p in hub.verify()["problems"])
    hub.sync_definition_records()
    assert hub.records.read(SETUP_TYPE, "setup")["name"] == "Setup" and hub.verify()["ok"]
    hub.records.set_deleted(SETUP_TYPE, "setup", {"at": "2026-01-01", "by": "una", "why": "x"})
    assert not hub.verify()["ok"]
    hub.sync_definition_records()
    assert not hub.is_gone(hub.records.read(SETUP_TYPE, "setup")) and hub.verify()["ok"]


def test_it_is_none_of_the_spaces_people_work_in(yard):  # noqa: F811
    hub, _ = yard
    assert SETUP_TYPE not in hub.space_types() and not set(hub.kept_in_spaces()) & hub.types_not_automated()


# ------------------------------------------------------------------------------------------ an organization from before
def _without(hub, monkeypatch):
    """The organization as it was before there was the space: the definitions' records, kept in nothing."""
    monkeypatch.setattr(Hub, "setup_type", lambda self: None)
    hub._defs_reset()
    hub.sync_definition_records()
    hub.db.records.delete({"type": SETUP_TYPE})
    hub.db.record_versions.delete({"type": SETUP_TYPE})
    table, col = hub.KINDS["type"]
    hub.db[table].delete({col: SETUP_TYPE})
    monkeypatch.undo()
    hub._defs_reset()
    assert KEPT_IN not in hub.records.read(*JOB.split("/")) and hub.setup_type() is None


def test_an_organization_from_before_there_was_one_gets_it(yard, monkeypatch):  # noqa: F811
    hub, _ = yard
    _without(hub, monkeypatch)
    hub.assign(M(hub, "una"), JOB, "bo")
    before = hub.records.read(*JOB.split("/"))
    assert JOB in hub.sync_definition_records()["changed"]
    now = hub.records.read(*JOB.split("/"))
    assert now[KEPT_IN] == SETUP_REF and now["meta"]["assignee"] == "bo" and now["meta"]["key"] == before["meta"]["key"]
    assert {**{k: v for k, v in now.items() if k not in ("meta", KEPT_IN)}} == {k: v for k, v in before.items() if k != "meta"}
    assert hub.workflow("yard-job")[1]["version"] == 1 and hub.verify()["ok"]


def test_an_organization_with_a_type_of_its_own_by_that_name_keeps_it(yard, monkeypatch):  # noqa: F811
    hub, _ = yard
    _without(hub, monkeypatch)
    own = {"id": SETUP_TYPE, "label": "Rig setup", "extends": "Record", "scheme": "berths", "title": "{name}",
           "field": [{"name": "name", "type": "string", "label": "Name"}]}
    hub._install_put(M(hub, "una"), "", None, "type", SETUP_TYPE, remarks.dumps(own), SETUP_TYPE)
    hub._defs_reset()
    hub.sync_definition_records()
    assert hub.record_type(SETUP_TYPE).label == "Rig setup" and hub.setup_type() is None
    assert hub.records.read(*JOB.split("/"))["status"] == "in-force"   # the definitions have their records, kept in nothing
    assert "Nova keeps" not in json.dumps(hub.check_type(hub.record_type(SETUP_TYPE)))


# ------------------------------------------------------------------------------------------ what is kept in it
def test_only_nova_says_what_is_kept_in_it_and_what_it_is(yard):  # noqa: F811
    hub, _ = yard
    una, src = M(hub, "una"), json.loads(hub._active_row("type", SETUP_TYPE)["source"])
    refused(lambda: hub.propose("type", una, json.dumps({**src, "label": "Office"})), "nobody changes it")
    refused(lambda: hub.propose("type", una, json.dumps({**src, "id": "Annex", "key": "ANX"})), "no other type is under")
    refused(lambda: hub.propose("type", una, json.dumps({**RULE_TYPE, "key": "HR"})), "owner: only the definitions")
    with pytest.raises(Invalid, match="Nova keeps its records"):
        hub.retire(una, "type", SETUP_TYPE, "not needed")


def test_a_kind_nova_keeps_in_it_may_be_changed_by_the_organization(ruled):
    hub, una = ruled, M(ruled, "una")
    more = {**RULE_TYPE, "field": [*RULE_TYPE["field"], {"name": "why", "type": "text", "label": "Why"}]}
    assert hub.propose("type", una, json.dumps({**more, "key": hub.record_type("HouseRule").key}))["version"] == 2


def test_nothing_the_organization_automates_runs_on_what_it_holds(ruled):
    hub, una = ruled, M(ruled, "una")
    assert "HouseRule" in hub.types_ruled_by_setup()
    for t in ("HouseRule", SETUP_TYPE, "TypeDefinition"):
        refused(lambda: hub.check_workflow(flow(record=t)), "record: no workflow is about definitions")   # noqa: B023
        refused(lambda: hub.check_workflow(flow(trigger={"event": f"record.updated:{t}"})), "trigger.event")   # noqa: B023
        refused(lambda: hub.check_workflow(flow(trigger={"schedule": "daily 08:00", "for_each": t})), "trigger.for_each")   # noqa: B023
        refused(lambda: hub.check_action(json.dumps({"id": "own", "title": "Own", "record": t, "code": CODE})), "no action works on definitions")   # noqa: B023
    hub.create_record(una, "HouseRule", RULE)
    for ref in ("HouseRule/tides", SETUP_REF):
        with pytest.raises(Invalid, match="does not run on a definition"):
            hub.engine.start(una, "yard-job", record=ref)


def test_an_automation_of_another_space_is_refused_when_it_reaches_for_one(ruled):
    hub, una = ruled, M(ruled, "una")
    refused(lambda: hub.check_workflow(flow("record.update", {"ref": "HouseRule/tides", "set": {"name": "Mine"}})), "works on no definition")
    refused(lambda: hub.check_workflow(flow("record.create", {"type": "HouseRule", "set": {"name": "Mine"}})), "works on no definition")
    hub.create_record(una, "HouseRule", RULE)   # a person writes one
    for who, run_id in ((HUB, None), (una, "run-1")):   # a step whose text did not say what it would reach: Nova's actor, or a run's
        with pytest.raises(Denied, match="nothing that is automated writes"):
            hub.create_record(who, "HouseRule", {**RULE, "id": "other"}, run_id=run_id)
        with pytest.raises(Denied, match="nothing that is automated writes"):
            hub.update_record(who, "HouseRule/tides", {**RULE, "name": "Mine"}, run_id=run_id)
    with pytest.raises(Denied):
        hub.delete_record(HUB, "HouseRule/tides", "not wanted")
    with pytest.raises(Denied, match="nothing that is automated writes"):   # also where the type's Delete list would let it
        hub._check_deletable(HUB, hub.record_type("HouseRule"), "HouseRule/tides", hub.records.read("HouseRule", "tides"))
    hub.update_record(una, "HouseRule/tides", {**RULE, "name": "Tides and winds"})   # and the person changes it
    assert hub.read_record(una, "HouseRule/tides")["name"] == "Tides and winds"


# ------------------------------------------------------------------------------------------ on the pages
def test_settings_opens_it_and_its_page_says_what_it_holds(yard):  # noqa: F811
    hub, _ = yard
    hub.propose_workflow(M(hub, "una"), flow())
    app = App(hub, dev=True)

    def get(path, who="mel"):
        return app.handle("GET", path, {"cookie": f"nova_as={who}", "sec-fetch-site": "same-origin"}, b"")

    def text(path, who="mel"):
        code, _, body = get(path, who)
        assert code == 200, path
        return body.decode()
    for who in ("una", "mel"):
        assert f'href="/records/{SETUP_REF}"' in text("/settings", who)
    page = text(f"/records/{SETUP_REF}", "una")
    assert re.search(r'<a href="/records/WorkflowDefinition\?f\.status=review"[^>]*>1</a>', page)
    assert marked(page) == [f"/records/{SETUP_REF}"] and spaces_in(page)[0] == "Setup"   # the first of the spaces, and lit
    assert not re.search(rf'href="/records/{SETUP_REF}(\?edit=|/delete|/kind)', page)
    waiting = text("/records/WorkflowDefinition?f.status=review")
    assert "Tidy" in waiting and "Yard job" not in waiting
    one = text(f"/records/{JOB}")
    assert re.search(rf'<nav class="crumbs".*?href="/records/{SETUP_REF}"', one, re.S) and marked(one) == ["/records/WorkflowDefinition"]   # its kind, there
    everything = text("/records").split("<main", 1)[1]
    assert "/records/WorkflowDefinition" not in everything and 'href="/records/Setup"' in everything
    code, headers, _ = get("/records/Setup")
    assert code in (302, 303) and dict(headers)["Location"].endswith(SETUP_REF)


# ------------------------------------------------------------------------------------------ the specifications are kept in it
def _spec(hub, name="Loans", who="mel") -> str:
    return f"{RECORDS}/{hub.create_record(M(hub, who), RECORDS, {'name': name, 'offers': 'every'})['id']}"


def test_a_specification_is_in_it_without_anyone_saying_so(yard):  # noqa: F811
    hub, _ = yard
    ref = _spec(hub)
    assert {ref, f"{RECORDS}/{STANDARD}"} <= set(hub.owned_directly(SETUP_REF)) and set(KINDS) - set(REPLACED) <= set(hub.types_ruled_by_setup())
    assert KEPT_IN not in [f["name"] for f in mcp.editable(hub.record_type(RECORDS))]
    app = App(hub, dev=True)
    text = lambda path: app.handle("GET", path, {"cookie": "nova_as=una", "sec-fetch-site": "same-origin"}, b"")[2].decode()   # noqa: E731
    assert f'name="{KEPT_IN}"' not in text(f"/records/{RECORDS}/new")
    assert re.search(rf'<nav class="crumbs".*?href="/records/{SETUP_REF}".*?href="/records/{RECORDS}"', text(f"/records/{ref}"), re.S)
    hub.records.set_deleted(*_spec(hub, "Not wanted").split("/"), {"at": "2026-01-01", "by": "una", "why": "x"})   # (one put aside is not counted)
    assert re.search(rf'href="/records/{RECORDS}\?f\.status=draft"[^>]*>1</a>', text(f"/records/{SETUP_REF}"))


def test_an_automation_writes_no_specification(yard):  # noqa: F811
    hub, _ = yard
    ref = _spec(hub)
    with pytest.raises(Denied, match="nothing that is automated writes"):
        hub.update_record(HUB, ref, {"name": "Mine"})
    refused(lambda: hub.check_workflow(flow(record=RECORDS)), "record: no workflow is about definitions")


def test_a_specification_from_before_goes_on_as_it_was_signed(yard):  # noqa: F811
    hub, _ = yard
    una, finn = M(hub, "una"), M(hub, "finn")
    waits, stands = _spec(hub, "Waits"), _spec(hub, "Stands")
    for ref in (waits, stands):
        hub.move_record(M(hub, "mel"), ref, approved.REVIEW)
    # as they were written before there was the space: kept in nothing, in every version
    hub.db.records.update({"type": RECORDS}, {"$unset": {f"data.{KEPT_IN}": ""}}, many=True)
    hub.db.record_versions.update({"type": RECORDS}, {"$unset": {f"data.{KEPT_IN}": ""}}, many=True)
    signed = hub.records.read(*stands.split("/"))
    hub.approve_record(finn, stands, approved.IN_FORCE)
    assert KEPT_IN not in signed and specifications.says(hub, stands)["name"] == "Stands"   # what was signed is what was written
    hub.move_record(una, stands, approved.DRAFT)
    hub.update_record(una, stands, {"name": "Stood"})
    hub.move_record(una, stands, approved.REVIEW)
    hub.approve_record(finn, stands, approved.IN_FORCE)
    assert specifications.says(hub, stands)["name"] == "Stood" and hub.records.read(*stands.split("/"))[KEPT_IN]
    hub.move_record(una, waits, approved.DRAFT)   # and one that waited is sent back
    assert waits in hub.owned_directly(SETUP_REF)
