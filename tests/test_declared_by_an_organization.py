"""What an organization's own definitions and code may declare that no shipped module does, on invented ones: a kind of
record only one workflow makes (``made_by``), a kind offered in some places only (``offered_in``), a decision checked by
its skill's guard, work due a while before a date, a table of records and its columns in the type form and a dashboard, a
step's own action and its context note, text strangers wrote, an overlay named at ``init``, and a schedule of the month."""

import re
import shutil
from datetime import datetime

import pytest

import station
from conftest import M, give_workflow_to, item_for, snapshot_hub
from nova import cli, overlay_scripts, schema
from nova import pack as packmod
from nova.hub import Denied, Invalid
from nova.web.record_work import RecordWork
from nova.web.server import App, schedule_text
from station import firm  # noqa: F401 - a fixture
from test_type_form_roundtrip import _saved_unchanged

COUNT = '''id = "Count"
scheme = "workshop-visits"
title = "{title}"
made_by = { workflow = "count-flow", says = "the monthly count makes each count" }
[[field]]
name = "title"
required = true
'''

COUNT_FLOW = '''id = "{wid}"
title = "{wid}"
[[input]]
name = "title"
type = "string"
required = true
[start]
label = "Go"
[[start.do]]
id = "make"
title = "Make the count"
action = "record.create"
[start.do.params]
type = "Count"
data = { title = "{{input.title}}" }
'''


def _declare(hub, kind, name, text, why="declared for a test"):
    rana, amara = M(hub, "rana"), M(hub, "amara")
    if kind == "type":
        hub.approve(amara, "type", name, hub.propose("type", rana, text, why)["version"])
    else:
        hub.approve_workflow(amara, name, hub.propose_workflow(rana, text, why)["version"])


# ---------------------------------------------------------------------------------------------------------------- made_by
def _counts(hub) -> list[str]:
    return [r["title"] for r in hub.records.search("Count", limit=None)]


def test_a_kind_only_one_workflow_makes_is_made_by_no_person_and_no_other_workflow(hub):
    _declare(hub, "type", "Count", COUNT)
    for wid in ("count-flow", "other-flow"):
        _declare(hub, "workflow", wid, COUNT_FLOW.replace("{wid}", wid))
        give_workflow_to(hub, wid, "workshop-technician")
    amara = M(hub, "amara")
    with pytest.raises(Denied) as refused:
        hub.create_record(amara, "Count", {"title": "By hand"})
    assert "the monthly count makes each count" in str(refused.value)
    assert schema.made_only_by_workflow(hub.record_type("Count")) == "the monthly count makes each count"
    try:
        hub.engine.start(amara, "other-flow", inputs={"title": "By another workflow"})
    except Invalid:
        pass
    assert _counts(hub) == []
    run = hub.engine.start(amara, "count-flow", inputs={"title": "By its own workflow"})
    assert _counts(hub) == ["By its own workflow"]
    (count,) = hub.records.search("Count", limit=None)   # who started it goes on to the one record it made
    assert App(hub, dev=False)._opened_href(amara, hub.workflow("count-flow")[0], run) == f"/records/Count/{count['id']}"
    hub.create_record({"id": "hub", "kind": "automation", "name": "Nova", "status": "active"}, "Count", {"title": "Imported"})
    assert sorted(_counts(hub)) == ["By its own workflow", "Imported"]


def test_made_by_says_the_workflow_and_the_words(hub):
    with pytest.raises(Invalid) as refused:
        hub.propose("type", M(hub, "rana"), COUNT.replace(', says = "the monthly count makes each count"', ""), "half said")
    assert "made_by: the workflow that makes it and what to tell a person" in str(refused.value.problems)


# ------------------------------------------------------------------------------------------------------------- offered_in
SHEET = ('{"id": "MapSheet", "extends": "Document", "owner": ["Space", "DocumentFolder"], "key": "MAP",'
         ' "label": "Map sheet", "plural": "Map sheets", "offered_in": "record.name == \'Station records\'"}')


def test_a_kind_is_offered_only_in_the_places_its_condition_holds_for(monkeypatch, tmp_path):
    """``offered_in`` holds for the record at the top of the place: a space, and every folder in it. Elsewhere the "+" does
    not offer the kind."""
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    overlay = tmp_path / "station"
    shutil.copytree(station.OVERLAY, overlay)
    (overlay / "types" / "MapSheet.json").write_text(SHEET)
    hub = snapshot_hub("station:map-sheets", str(overlay), lambda h: station.install_with_people(h, str(overlay)))
    station.spaces(hub)
    priya = hub.member("priya")
    records, company = station.space(hub, station.SECRET), station.space(hub, station.COMPANY)
    folders = {}
    for where in (records, company):
        f = hub.create_record(priya, "DocumentFolder", {"title": "Maps", "owned_by": {"reference": where}})
        folders[where] = f"DocumentFolder/{f['id']}"

    app = App(hub, dev=False)
    rt = hub.record_type("MapSheet")
    node = lambda ref: hub.records.read(*ref.split("/", 1))
    assert app.offered_in(rt, node(records)) and app.offered_in(rt, node(folders[records]))
    assert not app.offered_in(rt, node(company)) and not app.offered_in(rt, node(folders[company]))
    from nova.web import outline
    adds = outline.adder(app, priya, ["MapSheet", "Document"])
    words = lambda ref: [w for w, _ in adds({"ref": ref, "rec": node(ref)})]
    assert words(records) == ["New map sheet", "New controlled document"] == words(folders[records])
    assert words(company) == ["New controlled document"] == words(folders[company])


def test_offered_in_is_a_condition_over_the_record_at_the_top(hub):
    bad = COUNT.replace("made_by", "offered_in = \"member.id == 'amara'\"\nmade_by")
    with pytest.raises(Invalid) as refused:
        hub.propose("type", M(hub, "rana"), bad, "not over the record")
    assert "offered_in: a condition over the record at the top of the place" in str(refused.value.problems)


# ------------------------------------------------------------------------------------------- a decision and its guard
def test_a_checked_decision_is_refused_by_its_skill_s_guard_before_anything_is_signed(monkeypatch, firm):  # noqa: F811
    hub = firm
    run, item = station.brief_item(hub)
    scout = hub.member(station.AGENT)
    priya = hub.member("priya")
    hub.engine.complete(scout, item, {"title": "Survey", "body": "What the documents say."})
    hub.engine.complete(priya, item_for(hub, run, "look"), {"outcome": "keep"})
    close = item_for(hub, run, "close")
    seen = []

    def guard(values, ctx):
        seen.append((values["outcome"], ctx["by"]["id"]))
        return [] if values["comment"] else ["say which copy was filed"]
    monkeypatch.setitem(hub.pack.guards, "station-brief", guard)
    step = hub.workflow("station-brief")[0].step("close")
    step.checked, step.skill = True, "station-brief"
    hub.engine.claim(priya, close)
    with pytest.raises(Invalid) as refused:
        hub.engine.decide(priya, close, "close")
    assert refused.value.problems == ["say which copy was filed"] and seen == [("close", "priya")]
    assert hub.db.items.get(close)["status"] == "claimed" and not hub.db.signatures.count({"item_id": close})
    hub.engine.decide(priya, close, "close", "The blue binder")
    assert hub.db.items.get(close)["status"] != "claimed"


# ------------------------------------------------------------------------------------------------ work due from a date
CHECKUP = '''id = "Checkup"
scheme = "workshop-visits"
title = "{title}"
[[field]]
name = "title"
required = true
[[field]]
name = "inspect_on"
label = "Inspection day"
type = "date"
[[field]]
name = "status"
type = "choice"
choices = ["open", "done"]
[lifecycle]
terminal = ["done"]
field = "status"
initial = "open"
abandoned = { "open" = "open" }
'''

CHECKUP_FLOW = '''id = "checkup-flow"
title = "Checkup"
record = "Checkup"
[start]
to = "open"
[[state]]
id = "open"
label = "Open"
[[state.work]]
id = "prepare"
title = "Prepare the checkup"
kind = "task"
due = "{{record.inspect_on}} - 2d"
escalate_to = "workshop-technician"
[[state.work.fields]]
name = "note"
type = "text"
[[edge]]
id = "prepared"
from = "open"
to = "done"
[[state]]
id = "done"
label = "Done"
tone = "done"
terminal = true
'''


def test_work_is_due_a_while_before_or_after_the_date_its_step_names(hub, server_of):
    _declare(hub, "type", "Checkup", CHECKUP)
    try:
        _declare(hub, "workflow", "checkup-flow", CHECKUP_FLOW)
    except Invalid as exc:
        raise AssertionError(exc.problems) from None
    give_workflow_to(hub, "checkup-flow", "workshop-technician")
    run = hub.engine.start(M(hub, "amara"), "checkup-flow", record=f"Checkup/{_checkup(hub)}")
    run = hub.engine.run(run["id"] if isinstance(run, dict) else run)
    due = hub.db.items.get(item_for(hub, run, "prepare"))["due_at"]
    local = datetime.fromisoformat(due.replace("Z", "+00:00")).astimezone(hub.engine.zone())
    assert local.strftime("%Y-%m-%d %H:%M") == "2027-03-08 23:59"   # two days before the end of the tenth
    plus = hub.engine._due_by(run, "{{record.inspect_on}} + 2d")
    assert datetime.fromisoformat(plus.replace("Z", "+00:00")).astimezone(hub.engine.zone()).strftime("%d %H:%M") == "12 23:59"
    said = re.sub(r"<[^>]+>", "", server_of(hub, M(hub, "amara"), "/workflows/checkup-flow"))
    assert "Prepare the checkup · by Technician · due 2 days before the date in Inspection day" in said


def _checkup(hub) -> str:
    return hub.create_record(M(hub, "amara"), "Checkup", {"title": "Hoist", "inspect_on": "2027-03-10"})["id"]


# ------------------------------------------------------------------------------------------------------------- schedules
@pytest.mark.parametrize("schedule, words", [
    ("monthly 5 09:00", "on day 5 of each month at 09:00"),
    ("monthly last 17:30", "on the last day of each month at 17:30"),
])
def test_a_schedule_of_the_month_is_said_in_words(schedule, words):
    assert schedule_text(schedule) == words


# ------------------------------------------------------------------------------------------- a table of records, a column each
RIG = '''id = "Rig"
scheme = "workshop-visits"
title = "{name}"
[[field]]
name = "name"
required = true
[[field]]
name = "serial"
[[field]]
name = "manual"
type = "text"
'''

SURVEY_LIST = '''id = "Lineup"
scheme = "workshop-visits"
title = "{title}"
[[field]]
name = "title"
required = true
[[field]]
name = "rigs"
label = "Rigs"
type = "table"
[[field.column]]
name = "rig"
label = "Rig"
type = "reference"
target = ["Rig"]
[[field.column]]
name = "note"
'''


def test_a_column_that_names_a_record_reaches_its_short_fields_on_a_dashboard(hub):
    _declare(hub, "type", "Rig", RIG)
    _declare(hub, "type", "Lineup", SURVEY_LIST)
    (table,) = App(hub, dev=False)._row_tables(hub.record_type("Lineup"))
    assert [c["name"] for c in table["columns"]] == ["rigs.*.rig", "rigs.*.note"]
    hops = [h["name"] for h in table["hops"]]
    assert "rigs.*.rig.name" in hops and "rigs.*.rig.serial" in hops and "rigs.*.rig.manual" not in hops   # prose is no column


def test_a_column_s_keys_the_type_form_has_no_control_for_are_kept_when_it_is_saved(hub):
    _declare(hub, "type", "Rig", RIG)
    _declare(hub, "type", "Lineup", SURVEY_LIST)
    before, after = _saved_unchanged(hub, "Lineup")
    from nova import remarks
    assert remarks.same_meaning(before, after), (before, after)
    app = App(hub, dev=True)
    body, _, _ = app._builder_form("Lineup", remarks.raw(schema.own_text(app._in_force("type", "Lineup"))))
    assert "Also in its text" in body and "target" in body


# --------------------------------------------------------------------------------------------- a step's action and its note
SERVICE_FLOW = '''id = "rig-service"
title = "Service a rig"
record = "Rig"
[[state]]
id = "bench"
label = "On the bench"
[[state.work]]
id = "look"
title = "Look it over"
kind = "task"
[[state.work.fields]]
name = "finding"
type = "text"
[[edge]]
id = "looked"
from = "bench"
to = "signing"
[[state]]
id = "signing"
label = "Being signed off"
[[state.work]]
id = "sign-off"
title = "Sign it off"
kind = "task"
context = ["look.finding"]
context_note = "What was found is in the service log."
[[state.work.fields]]
name = "note"
type = "text"
[[edge]]
id = "done"
from = "signing"
to = "back"
[[edge.do]]
id = "tidy"
title = "Tidy up"
action = "workshop.tidy-bench"
[[state]]
id = "back"
label = "Back in service"
tone = "done"
terminal = true
[start]
to = "bench"
'''

SERVICED_RIG = RIG + '''[[field]]
name = "status"
type = "choice"
choices = ["bench", "signing", "back"]
[lifecycle]
field = "status"
initial = "bench"
abandoned = { "bench" = "bench", "signing" = "signing" }
[[lifecycle.transition]]
from = ["bench"]
to = "signing"
by = "workflow"
[[lifecycle.transition]]
from = ["signing"]
to = "back"
by = "workflow"
'''


@pytest.fixture
def serviced(hub, monkeypatch):
    """A rig and its service workflow, one step of which runs an action of the code that says nothing of itself."""
    def tidy(engine, run, step, params, actor):
        return {"summary": "Tidied"}
    monkeypatch.setitem(hub.pack.actions, "workshop.tidy-bench", tidy)
    _declare(hub, "type", "Rig", SERVICED_RIG)
    try:
        _declare(hub, "workflow", "rig-service", SERVICE_FLOW)
    except Invalid as exc:
        raise AssertionError(exc.problems) from None
    give_workflow_to(hub, "rig-service", "workshop-technician")
    return hub


def test_an_action_of_the_code_that_says_nothing_of_itself_is_named_as_the_organization_s_own_step(serviced):
    wf = serviced.workflow("rig-service")[0]
    said = str(App(serviced, dev=False).flow_details(wf))
    assert "Runs the organization's own “Tidy bench” step" in said


def test_a_step_with_a_context_note_says_it_in_place_of_the_earlier_answers(serviced, server_of):
    hub = serviced
    amara = M(hub, "amara")
    rig = hub.create_record(amara, "Rig", {"name": "Hoist two"})
    run = hub.engine.start(amara, "rig-service", record=f"Rig/{rig['id']}")
    run = hub.engine.run(run["id"] if isinstance(run, dict) else run)
    hub.engine.complete(amara, item_for(hub, run, "look"), {"finding": "A frayed strap"})
    page = server_of(hub, amara, f"/items/{item_for(hub, run, 'sign-off')}")
    main = re.sub(r"<[^>]+>", " ", page.split("<main", 1)[1])
    assert "What was found is in the service log." in main and "A frayed strap" not in main


@pytest.fixture
def server_of():
    """``get(hub, member, path)``: the page the member is served."""
    from test_web import call, token
    import threading
    from http.server import ThreadingHTTPServer
    from nova.web.server import make_handler
    served = []

    def get(hub, member, path):
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(App(hub, dev=False)))
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        served.append(httpd)
        code, html = call(f"http://127.0.0.1:{httpd.server_port}", "GET", path, token(hub, member["id"]))
        assert code == 200, (code, html[:300])
        return html
    yield get
    for httpd in served:
        httpd.shutdown()
        httpd.server_close()


# ----------------------------------------------------------------------------------------------- an overlay at the command
def test_init_takes_an_overlay_by_its_name_among_the_examples(monkeypatch, tmp_path):
    shutil.copytree(station.OVERLAY, tmp_path / "station")
    monkeypatch.setattr(packmod, "OVERLAYS_DIRS", [tmp_path])
    assert cli._resolve_overlay("station") == str((tmp_path / "station").resolve())
    with pytest.raises(SystemExit, match="no overlay at nowhere"):
        cli._resolve_overlay("nowhere")


def test_init_says_what_the_code_takes_as_strangers_text_and_scripts_are_read_from_py_files_only(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    overlay = tmp_path / "station"
    shutil.copytree(station.OVERLAY, overlay)
    scripts = overlay / "scripts"
    (scripts / "__pycache__").mkdir(parents=True)
    (scripts / "notes.txt").write_text("a note beside the scripts")
    (scripts / "mail.py").write_text('PROVIDERS = {"station-mail": lambda engine, run, step, member: ""}\n'
                                     'OUTSIDE = {"station-mail": "a letter someone outside wrote"}\n')
    assert sorted(overlay_scripts.files(overlay)) == ["scripts/mail.py"]
    cli.main(["--state", str(tmp_path / "state"), "init", "--overlay", str(overlay)])
    said = capsys.readouterr().out
    assert "names text strangers wrote" in said and "outside: station-mail: a letter someone outside wrote" in said


# ----------------------------------------------------------------------------------------------- how a record came to be
RIG_CHECK = '''id = "rig-check"
title = "Check a new rig"
record = "Rig"
[start]
to = "bench"
[[state]]
id = "bench"
label = "On the bench"
[[state.work]]
id = "look"
title = "Look it over"
kind = "task"
[[state.work.fields]]
name = "finding"
type = "text"
[[edge]]
id = "looked"
from = "bench"
to = "back"
[[state]]
id = "back"
label = "Back in service"
tone = "done"
terminal = true
'''

RIG_FROM_LINEUP = '''id = "lineup-adds"
title = "Add a rig from the lineup"
record = "Lineup"
[start]
label = "Add the rig"
[[start.do]]
id = "make"
title = "Make the rig"
action = "record.create"
[start.do.params]
type = "Rig"
data = { name = "Hoist three" }
'''


def test_a_record_s_journey_says_what_work_it_came_from_and_what_was_said_of_a_change(hub, server_of):
    _declare(hub, "type", "Rig", SERVICED_RIG.replace('title = "{name}"', 'title = "{name}"\nworkflow = { id = "rig-check", when = "record.status == \'bench\'" }'))
    _declare(hub, "type", "Lineup", SURVEY_LIST)
    for wid, text in (("rig-check", RIG_CHECK), ("lineup-adds", RIG_FROM_LINEUP)):
        _declare(hub, "workflow", wid, text)
        give_workflow_to(hub, wid, "workshop-technician")
    amara = M(hub, "amara")
    lineup = hub.create_record(amara, "Lineup", {"title": "Spring lineup"})
    hub.engine.start(amara, "lineup-adds", record=f"Lineup/{lineup['id']}")
    (rig,) = hub.records.search("Rig", limit=None)
    ref = f"Rig/{rig['id']}"
    hub.update_record(amara, ref, {"serial": "HX-3"}, comment="read off the plate")
    page = server_of(hub, amara, f"/records/{ref}/journey")
    said = re.sub(r"<[^>]+>", "", page)
    assert re.search(r"started by Amara \w+ from \S+ ?Spring lineup \(“Add the rig”\)", said), said
    assert "Changed Serial: read off the plate" in said


# ------------------------------------------------------------------------------------- a draft made from outside words
def test_the_person_deciding_on_an_agent_s_outside_draft_is_told_who_wrote_it_and_from_what(firm, server_of):  # noqa: F811
    """The scout holds the web, and the drafting step names no page: what it wrote is of text from outside, said above the
    step that decides on it, in words that offer no sources to open."""
    hub = firm
    run, item = station.brief_item(hub)
    hub.engine.complete(hub.member(station.AGENT), item, {"title": "Survey", "body": "What the documents say."})
    priya = hub.member("priya")
    page = server_of(hub, priya, f"/items/{item_for(hub, run, 'look')}")
    said = re.sub(r"<[^>]+>", "", page)
    assert "GIS scout agent wrote this draft after reading text written outside the organization. No person has checked it." in said
    assert "Read it before you decide." in said
    assert RecordWork.outside_words({"kind": "web"}, "Planner") == (
        "Planner, an agent, wrote this draft after reading the web. No person has checked it. Read it and open its "
        "sources before you decide.")
    assert RecordWork.outside_words({}, said=True) == "Written by an agent after reading text written outside the organization."


# -------------------------------------------------------------------------------------------------- the links of a record
TWINNED_RIG = RIG + '''[[field]]
name = "twin"
label = "Twin"
type = "reference"
target = ["Rig"]
rel = "twin of"
back = "Its twin"
[[field]]
name = "spare_for"
label = "Spare for"
type = "reference"
target = ["Rig"]
rel = "spare for"
'''


def test_a_record_the_page_s_header_names_is_not_listed_again_among_its_links(hub, server_of):
    """``one`` names its twin by a link that reads back, so its header says it; the twin and the spare are both spares for
    ``one``, and only the other spare is listed among the links."""
    _declare(hub, "type", "Rig", TWINNED_RIG)
    amara = M(hub, "amara")
    rig = lambda name, **data: f"Rig/{hub.create_record(amara, 'Rig', {'name': name, **data})['id']}"
    one = rig("Hoist one")
    twin = rig("Hoist twin", twin={"reference": one}, spare_for={"reference": one})
    spare = rig("Hoist spare", spare_for={"reference": one})
    hub.update_record(amara, one, {"twin": {"reference": twin}})
    assert {x["ref"] for x in hub.linked(amara, one)} == {twin, spare}
    page = server_of(hub, amara, f"/records/{one}")
    listed = page.split('id="links"', 1)[1].split('id="work"', 1)[0]
    assert f"/records/{spare}" in listed and f"/records/{twin}\"" not in listed, listed
