"""Small core rules from the 2026-12-10 workflow panel: duplicates on a type with no base, titles that say references
and people in words, decimals that keep their places, a model that falls back to Nova's default, and the lifecycle
(not English words) saying a source is retired."""
import json
from decimal import Decimal
from types import SimpleNamespace

from nova import decimals, models, sources
from nova.models import ModelGateway
from tests.conftest import M, give_workflow_to, notices_told
from test_core_is_neutral import yard  # noqa: F401  (the boatyard, the test-only neutral organization, built once)

AGENCY = '''id = "Agency"
scheme = "workshop-service"
[[field]]
name = "label"
match = true
[[field]]
name = "city"
match = true
'''
INSTRUMENT = '''id = "Instrument"
key = "XQI"
scheme = "workshop-service"
title = "{name}"
[[field]]
name = "name"
'''
CALIBRATION = '''id = "Calibration"
scheme = "workshop-service"
title = "Calibrate {instrument} for {checker}"
[[field]]
name = "instrument"
type = "reference"
target = ["Instrument"]
[[field]]
name = "checker"
type = "member"
'''


def _type(hub, src, tid):
    hub.approve(M(hub, "amara"), "type", tid, hub.propose("type", M(hub, "rana"), src)["version"])


def test_duplicates_are_found_for_a_type_with_no_base_by_its_match_fields(hub):
    _type(hub, AGENCY, "Agency")
    amara = M(hub, "amara")
    first = hub.create_record(amara, "Agency", {"label": "Côté Surveys", "city": "Ottawa"})
    same = {"resourceType": "Agency", "label": "cote surveys", "city": "OTTAWA"}
    assert [d["id"] for d in hub.duplicates("Agency", same)] == [first["id"]]
    assert hub.duplicates("Agency", {**same, "city": "Calgary"}) == []
    assert hub.duplicates("Agency", {"resourceType": "Agency"}) == []


def test_a_title_says_a_reference_by_its_title_and_a_member_by_name(hub):
    _type(hub, INSTRUMENT, "Instrument")
    _type(hub, CALIBRATION, "Calibration")
    amara = M(hub, "amara")
    inst = hub.create_record(amara, "Instrument", {"name": "Scale 4"})
    cal = hub.create_record(amara, "Calibration", {"instrument": {"reference": f"Instrument/{inst['id']}"},
                                                   "checker": "amara"})
    title = hub.title(hub.records.read("Calibration", cal["id"]))
    assert title == f"Calibrate Scale 4 for {hub.member('amara')['name']}"
    assert "Instrument/" not in title


def test_a_decimal_keeps_its_places_in_words(hub):
    assert decimals.words(Decimal("0.040")) == "0.040"
    assert decimals.words(Decimal("12.30")) == "12.30"
    assert decimals.words(Decimal("2.50"), "kg") == "2.5"  # a measure at two places drops padding zeros
    assert decimals.words(Decimal("2.50"), "CAD") == "2.50"


def test_an_agent_with_no_model_answers_with_nova_default_and_a_scripted_gateway_with_the_standin(monkeypatch):
    monkeypatch.delenv("NOVA_DEFAULT_MODEL", raising=False)
    bare = {"id": "a", "profile": {}}
    assert ModelGateway(None).spec_of(bare) == models.default_model() != "standin"
    assert ModelGateway(None, scripted=True).spec_of(bare) == "standin"
    assert ModelGateway(None).spec_of({"profile": {"model": "standin"}}) == "standin"


def test_a_source_is_retired_by_its_lifecycle_not_by_an_english_state_name():
    from nova.schema import RecordType
    kind = SimpleNamespace(lifecycle={"field": "status", "in_use": "live", "gone": ["set-aside"], "terminal": ["live", "closed"],
                                      "obsolete": {"states": ["replaced"]}, "tones": {"draft": "done", "asked": "ended"}})
    kind.is_terminal = lambda st: RecordType.is_terminal(kind, st)
    rec = lambda st: {"status": st}  # noqa: E731
    assert [sources._retired(kind, rec(s)) for s in ("live", "set-aside", "closed", "replaced")] == [False, True, True, True]
    assert not sources._retired(kind, rec("draft")) and not sources._retired(kind, rec("asked"))   # a colour ends nothing (#602)
    assert sources._retired(kind, rec("archived")) is False  # an English word means nothing without the lifecycle


def test_a_field_is_read_through_the_base_not_by_its_name():
    from nova import schema
    rt = schema.parse('''id = "Note"
extends = "Page"
scheme = "workshop-service"
[base]
title = "heading"
keeper = "writer"
[[field]]
name = "heading"
required = true
[[field]]
name = "writer"
type = "member"
''')
    assert rt.base_field("title")["name"] == "heading" and rt.base_field("keeper")["name"] == "writer"
    assert rt.base_field("nothing") is None


def test_a_superseded_withdrawn_or_discarded_controlled_document_is_no_source_and_in_use_may_be_a_list(hub):
    """dms says it in its workflows (the states marked ``terminal``) and ``gone``: the core has no word list."""
    from conftest import tree_org
    tree_org(hub)
    for kind, ended in (("Document", "superseded"), ("Document", "discarded"), ("Template", "withdrawn"),
                        ("DocumentPackage", "withdrawn")):
        assert sources._retired(hub.record_type(kind), {"status": ended}) is True, (kind, ended)
    for kind, kept in (("Document", "released"), ("Document", "draft"), ("Template", "released")):
        assert sources._retired(hub.record_type(kind), {"status": kept}) is False, (kind, kept)
    several = type("Kind", (), {"lifecycle": {"field": "status", "in_use": ["live", "approved"], "tones": {"approved": "done"}}})
    assert sources._retired(several, {"status": "approved"}) is False  # a list of states in use: none of them is retired
    assert sources._in_force(several, {"status": "approved"}) is True


def test_a_hosted_default_model_is_off_the_premises_and_keeps_files_from_an_agent_with_no_model(yard, monkeypatch):  # noqa: F811
    hub, _ = yard
    monkeypatch.setattr(hub.models, "scripted", False)
    monkeypatch.setenv("NOVA_DEFAULT_MODEL", "anthropic/claude-opus-5-5")
    agent = {"id": "yard-agent", "kind": "agent", "profile": {}}
    assert hub.answers_off_premises(agent) is True
    assert hub.kept_from_files(agent) is True
    monkeypatch.setenv("NOVA_DEFAULT_MODEL", "ollama/qwen3.5:4b")
    hub._off_premises = {}
    assert hub.answers_off_premises(agent) is False and hub.kept_from_files(agent) is False


BERTHING = json.dumps({
    "id": "Berthing", "label": "Berthing", "scheme": "berths", "title": "{name}",
    "members": {"field": "people", "restricted": "private"},
    "field": [{"name": "name", "type": "string", "required": True},
              {"name": "people", "label": "People", "type": "member", "list": True},
              {"name": "private", "type": "boolean"}]})
PLAN = json.dumps({
    "id": "Plan", "label": "Plan", "scheme": "berths", "title": "{what}", "access": {"scope": "berthing"},
    "field": [{"name": "what", "type": "string", "required": True},
              {"name": "berthing", "type": "reference", "target": ["Berthing"], "required": True}]})
VISIT = json.dumps({
    "id": "Visit", "label": "Visit", "scheme": "berths", "title": "Visit about {plan}", "access": {"scope": "berthing"},
    "field": [{"name": "plan", "type": "reference", "target": ["Plan"]},
              {"name": "berthing", "type": "reference", "target": ["Berthing"], "required": True}]})
SECRET = "Sell the Marguerite quietly"


def _spaces(hub, inside=("una",)):
    """A private berthing (Una alone, or ``inside``) holding a plan, and an open one holding a visit that names that plan."""
    una, finn = hub.member("una"), hub.member("finn")
    for src, tid in ((BERTHING, "Berthing"), (PLAN, "Plan"), (VISIT, "Visit")):
        hub.approve(finn, "type", tid, hub.propose("type", una, src)["version"])
    office = hub.create_record(una, "Berthing", {"name": "Yard office", "people": list(inside), "private": True})
    dock = hub.create_record(una, "Berthing", {"name": "Dock", "people": ["una"], "private": False})
    plan = hub.create_record(una, "Plan", {"what": SECRET, "berthing": {"reference": f"Berthing/{office['id']}"}})
    visit = hub.create_record(una, "Visit", {"plan": {"reference": f"Plan/{plan['id']}"},
                                             "berthing": {"reference": f"Berthing/{dock['id']}"}})
    return plan, visit


def test_a_title_names_a_record_it_refers_to_only_to_a_reader_who_may_read_that_record(yard):  # noqa: F811
    hub, _ = yard
    plan, visit = _spaces(hub)
    una, bo = hub.member("una"), hub.member("bo")
    rec = hub.records.read("Visit", visit["id"])
    with hub.reading_as(una):
        assert hub.title(rec) == f"Visit about {SECRET}"  # in the private space: its title is theirs to be told
    with hub.reading_as(bo):
        assert hub.title(rec) == "Visit about a record you may not read"  # out of it: nothing of the plan
        assert hub.labelled(rec).endswith("Visit about a record you may not read")
    assert SECRET not in hub.title(rec)  # no reader known: what is open to every reader only
    from nova.web.server import App
    app = App(hub, dev=True)
    page = lambda who: app.handle("GET", app.record_href(f"Visit/{visit['id']}"),  # noqa: E731
                                  {"cookie": f"nova_as={who}", "sec-fetch-site": "same-origin"}, b"")[2].decode()
    assert SECRET in page("una")
    assert "Visit" in page("bo") and SECRET not in page("bo") and plan["id"] not in page("bo") and "you may not read" not in page("bo")   # nor that there is one


def test_a_page_reads_each_record_its_titles_name_once(yard, monkeypatch):  # noqa: F811
    hub, _ = yard
    plan, visit = _spaces(hub)
    una = hub.member("una")
    rec = hub.records.read("Visit", visit["id"])
    read, real = [], hub.records.read
    monkeypatch.setattr(hub.records, "read", lambda t, rid: (read.append((t, rid)), real(t, rid))[1])
    with hub.definitions_read_once(), hub.reading_as(una):
        titles = {hub.title(rec) for _ in range(6)} | {hub.short_title(rec) for _ in range(6)}
    assert titles == {f"Visit about {SECRET}"}
    assert read.count(("Plan", plan["id"])) == 1  # not once for each time a row names its title


def _mentioned(hub, who: str, visit) -> dict:
    """The notice ``who`` is given when Una mentions them on the visit, made here with no web request at all."""
    from nova.mentions import mentions_of
    doc = mentions_of(hub)._send(hub.member("una"), f"Visit/{visit['id']}", hub.member(who), text="please look", anchor="",
                                 quote="", field="", cause=None)
    return hub.engine.item_told(hub.member(who), hub.db.items.get(doc["item"]))


def test_a_notice_made_outside_a_request_names_a_record_to_the_member_who_may_read_it_and_hides_it_from_one_who_may_not(yard):  # noqa: F811
    hub, _ = yard
    plan, visit = _spaces(hub, inside=("una", "finn"))
    for who, said in (("finn", f"Visit about {SECRET}"), ("bo", "Visit about a record you may not read")):
        title = _mentioned(hub, who, visit)["title"]
        assert title.endswith(f"“{said}”"), (who, title)
    assert SECRET not in _mentioned(hub, "bo", visit)["title"]
    with hub.reading_as(None):  # what many read and keeps (the track's words) names nothing of the private plan
        assert SECRET not in hub.title_for_the_record(hub.records.read("Visit", visit["id"]))


def test_what_an_agent_is_given_to_do_names_a_record_in_a_closed_space_when_the_agent_may_read_it(yard):  # noqa: F811
    hub, _ = yard
    plan, visit = _spaces(hub, inside=("una", "yard-agent"))
    agent = hub.member("yard-agent")
    item = _mentioned(hub, "yard-agent", visit)
    ctx = hub.engine.context(agent, item["id"])  # in this process: no request says who the titles are for
    assert ctx["run"]["title"].endswith(f"Visit about {SECRET}"), ctx["run"]["title"]
    assert {i["run_title"] for i in hub.engine.inbox(agent)} == {ctx["run"]["title"]}
    # the same work, for a person outside the space, is named without it
    bo = hub.member("bo")
    outside = _mentioned(hub, "bo", visit)
    assert SECRET not in hub.run_title(bo, hub.engine.run(outside["run_id"]))
    assert "a record you may not read" in hub.run_title(bo, hub.engine.run(outside["run_id"]))
    assert SECRET in hub.run_title(agent, hub.engine.run(item["run_id"]))


def test_the_title_index_keeps_the_whole_title_whoever_is_reading_when_it_is_written(yard):  # noqa: F811
    hub, _ = yard
    plan, visit = _spaces(hub, inside=("una",))
    ref, rt, rec = f"Visit/{visit['id']}", hub.record_type("Visit"), hub.records.read("Visit", visit["id"])
    for who in (hub.member("bo"), None, hub.member("una")):  # saved with Bo reading, with no one, with Una
        hub.db.titles.delete({"_id": ref})
        with hub.reading_as(who):
            hub._retitle(rt, rec)
        assert hub.db.titles.get(ref)["key"].endswith(SECRET.lower()), who  # a key to match by, never shown


ERRAND = json.dumps({
    "id": "Errand", "label": "Errand", "scheme": "berths", "title": "Errand about {plan}", "access": {"scope": "berthing"},
    "workflow": {"id": "errand", "when": "record.stage == 'open'"},
    "field": [{"name": "plan", "type": "reference", "target": ["Plan"]},
              {"name": "berthing", "type": "reference", "target": ["Berthing"], "required": True},
              {"name": "stage", "type": "choice", "choices": ["open", "done"], "required": True}],
    "lifecycle": {"field": "stage", "initial": "open", "abandoned": {"open": "done"}}})
ERRAND_WORKFLOW = json.dumps({
    "id": "errand", "title": "Errand", "record": "Errand", "start": {"to": "open"},
    "state": [{"id": "open", "label": "Open", "tone": "active",
               "work": [{"id": "look", "title": "Look at it", "kind": "task",
                         "fields": [{"name": "note", "type": "text"}]}]},
              {"id": "done", "label": "Done", "tone": "done", "terminal": True}],
    "edge": [{"id": "looked", "from": "open", "to": "done",
              "do": [{"id": "say", "title": "Say what it was", "action": "yard.say",
                      "params": {"by": "una", "who": "finn"}}]}]})


def _say_what_it_was(engine, run, step, params, actor):
    """A shop's action (the kind an overlay writes): it stores the record's title in a comment, in the track's summary
    and mentions the person who did the step."""
    from nova.live import live_of
    hub, ref = engine.hub, run["record"]
    words = hub.title(hub.records.read(*ref.split("/", 1)))
    live_of(hub).comment(hub.member(params["by"]), ref, f"Looked at: {words} @{params['who']}")
    return {"summary": f"Looked at {words}"}


def test_what_an_action_stores_for_others_names_a_closed_record_to_no_one_but_a_notice_to_one_person_still_does(yard, monkeypatch):  # noqa: F811
    hub, _ = yard
    plan, visit = _spaces(hub, inside=("una", "finn"))
    una, finn = hub.member("una"), hub.member("finn")
    monkeypatch.setitem(hub.pack.actions, "yard.say", _say_what_it_was)
    hub.approve(finn, "type", "Errand", hub.propose("type", una, ERRAND)["version"])
    hub.approve_workflow(finn, "errand", hub.propose_workflow(una, ERRAND_WORKFLOW)["version"])
    give_workflow_to(hub, "errand", "yard-lead", start=False, by="una", approved_by="finn")   # the yard lead takes its one exit (what its step's role said)
    dock = hub.records.read("Visit", visit["id"])["berthing"]
    errand = hub.create_record(una, "Errand", {"plan": {"reference": f"Plan/{plan['id']}"}, "berthing": dock, "stage": "open"})
    ref = f"Errand/{errand['id']}"
    item = hub.db.items.find_one({"run_id": hub.db.runs.find_one({"record": ref})["id"], "kind": "task"})
    with hub.reading_as(finn):
        assert hub.title(hub.records.read("Errand", errand["id"])) == f"Errand about {SECRET}"  # Finn may read the plan
    hub.engine.complete(finn, item["id"], {})  # Finn's move runs the automation that stores the words
    said = [c["body"] for c in hub.db.live_comments.find({"ref": ref})]
    assert said and all("Errand about a record you may not read" in b and SECRET not in b for b in said), said
    ran = [e for e in hub.db.events.find({"action": "action.ran"}) if (e.get("data") or {}).get("action") == "yard.say"]
    assert [e["data"]["output"]["summary"] for e in ran] == ["Looked at Errand about a record you may not read"]
    told = notices_told(hub, {"assignee": "finn", "kind": "notice"}, who="finn")
    mentioned = [i["title"] for i in told if "mentioned" in i["title"]]
    assert mentioned and all(t.endswith(f"“Errand about {SECRET}”") for t in mentioned), mentioned  # for Finn, in his words


def test_a_plural_in_ies_or_es_is_the_same_word_as_its_singular_to_search():
    """``sources.stem`` only has to agree with itself: a document's words and a question's meet."""
    assert sources.stem("studies") == sources.stem("study") == "study"
    assert sources.stem("boxes") == sources.stem("box") == "box" and sources.stem("searches") == "search"


def test_a_link_from_a_part_of_a_word_file_to_the_web_is_no_part_of_the_file():
    """``office_flip.rels``: the relationships of a part that lead to another part of the package."""
    import io
    import zipfile
    from pathlib import Path

    from nova import pack as packmod
    flip = packmod._load_module(Path(__file__).resolve().parents[1] / "modules" / "dms", "dms").lib.office_flip
    ns = "http://schemas.openxmlformats.org/package/2006/relationships"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("word/_rels/document.xml.rels",
                    f'<Relationships xmlns="{ns}"><Relationship Id="r1" Type="image" Target="media/a.png"/>'
                    f'<Relationship Id="r2" Type="hyperlink" Target="https://example.org/" TargetMode="External"/></Relationships>')
    with zipfile.ZipFile(buf) as zf:
        assert flip.rels(zf, "word/document.xml") == {"r1": ("image", "word/media/a.png")}
