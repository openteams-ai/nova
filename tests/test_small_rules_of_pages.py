"""Small rules of pages, lists and work that no shipped definition reaches, on the workshop and the field station."""

import pytest

import station
from conftest import M, give_workflow_to
from nova import views as viewmod
from nova import web_access
from nova.hub import Invalid
from nova.web.journey_pages import span_words
from nova.web.server import App
from station import firm  # noqa: F401 - a fixture
from test_web import _multipart, raw, server, token  # noqa: F401 - server is a fixture


def test_every_kind_is_a_flag_for_a_list_of_records_of_a_tree_of_kinds(hub):
    widget = lambda **w: viewmod.widget({"kind": "table", "type": "Visit", **w}, 0)
    assert any("every_kind is true or false" in p for p in widget(every_kind="yes")[1])
    text = viewmod.to_text({"id": "x", "title": "X", "widget": [{"kind": "table", "type": "Visit", "every_kind": True}]})
    with pytest.raises(Exception) as refused:
        hub.check_definition("view", text)
    assert any("is in no tree of kinds" in p for p in refused.value.problems)


def test_a_status_and_a_time_taken_with_nothing_to_say_say_nothing(hub):
    app = App(hub, dev=False)
    assert app._state_loz(None) == ""
    assert app._sent_to_the_record({"record": None, "subject": None}, M(hub, "amara")) == ""
    assert span_words(150) == "2 min" and span_words(None) == ""


def test_a_file_is_attached_only_to_a_field_that_holds_one(hub, server):
    body, ctype = _multipart({"field": "name"}, ("note.txt", "text/plain", b"words"))
    cust = next(iter(hub.records.search("Customer", limit=1)))
    code, _, page = raw(server, "POST", f"/records/Customer/{cust['id']}/attach", token(hub, "amara"), body,
                        {"Content-Type": ctype})
    said = page.decode()
    assert code == 422 and "ick the field to attach the file to" in said, said[said.find("<main"):][:900]


TASK = '''id = "Errand"
scheme = "workshop-visits"
title = "{title}"
[[field]]
name = "title"
required = true
'''

ERRAND = '''id = "errand-flow"
title = "Run an errand"
record = "Errand"
[[state]]
id = "open"
label = "Open"
[[state.work]]
id = "do"
title = "Do it"
kind = "task"
[[state.work.fields]]
name = "note"
type = "text"
default = "{{record.title}}"
[[edge]]
id = "did"
from = "open"
to = "done"
[[state]]
id = "done"
label = "Done"
tone = "done"
terminal = true
[start]
to = "open"
'''


def test_an_answer_may_start_from_what_the_record_holds(hub):
    rana, amara = M(hub, "rana"), M(hub, "amara")
    hub.approve(amara, "type", "Errand", hub.propose("type", rana, TASK, "errands")["version"])
    hub.approve_workflow(amara, "errand-flow", hub.propose_workflow(rana, ERRAND, "errands")["version"])
    give_workflow_to(hub, "errand-flow", "workshop-technician")
    errand = hub.create_record(amara, "Errand", {"title": "Collect the gaskets"})
    run = hub.engine.start(amara, "errand-flow", record=f"Errand/{errand['id']}")
    run = hub.engine.run(run["id"] if isinstance(run, dict) else run)
    step = hub.workflow("errand-flow")[0].step("do")
    (note,) = [f for f in hub.engine.fields_for(step, run) if f["name"] == "note"]
    assert note["default"] == "Collect the gaskets"


SHIPMENT = '''id = "Shipment"
scheme = "workshop-visits"
title = "{title}"
workflow = { id = "shipment-flow" }
[[field]]
name = "title"
required = true
[[field]]
name = "status"
type = "choice"
choices = ["packed", "held", "sent"]
[lifecycle]
field = "status"
initial = "packed"
abandoned = { "packed" = "packed" }
'''

SHIPMENT_FLOW = '''id = "{wid}"
title = "{wid}"
record = "{rtype}"
[start]
to = "packed"
[[state]]
id = "packed"
label = "Packed"
[[state.work]]
id = "do"
title = "Do it"
kind = "task"
[[state.work.fields]]
name = "note"
type = "text"
[[edge]]
id = "on"
from = "packed"
to = "{to}"
[[state]]
id = "{to}"
label = "{to}"
tone = "done"
terminal = true
'''


def test_a_list_can_show_the_states_of_a_kind_that_walks_a_workflow_of_its_own(hub):
    rana, amara = M(hub, "rana"), M(hub, "amara")

    def kind(tid, text):
        hub.approve(amara, "type", tid, hub.propose("type", rana, text, "kinds")["version"])

    def flow(wid, rtype, to):
        text = SHIPMENT_FLOW.replace("{wid}", wid).replace("{rtype}", rtype).replace("{to}", to)
        hub.approve_workflow(amara, wid, hub.propose_workflow(rana, text, "kinds")["version"])

    kind("Shipment", SHIPMENT)
    flow("shipment-flow", "Shipment", "sent")
    assert viewmod.list_states(hub, hub.record_type("Shipment"), amara) == ["packed", "sent"]
    kind("CustomsShipment",
         'id = "CustomsShipment"\nextends = "Shipment"\nlabel = "Customs shipment"\nworkflow = { id = "customs-flow" }\n')
    flow("customs-flow", "CustomsShipment", "held")
    assert viewmod.list_states(hub, hub.record_type("Shipment"), amara) == ["packed", "held", "sent"]


def test_an_agent_no_longer_listed_for_the_web_is_told_why_it_may_not_take_work_on_outside_words(firm, monkeypatch):  # noqa: F811
    hub = firm
    _, item = station.brief_item(hub)
    monkeypatch.setattr(web_access, "is_web_agent", lambda pack, member: False)   # the list it was given its group under
    with pytest.raises(Exception) as refused:
        hub.engine.claim(hub.member(station.AGENT), item)
    assert "only one with internet access" in str(refused.value)
