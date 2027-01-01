"""The stage of its workflow that a list action, and a widget's ``when``, are told of the record they are on (#770): what the page's own strip says
that person, and no more. The write-up of ``test_going_round.py`` has a stop its status has no word for."""
import json

import pytest

import test_going_round as loop
from conftest import M
from dmstree import decide, doc, ref, revise_document, space
from nova import list_actions, screen_widgets
from nova.visibility import Viewer
from test_dms_required_fields import dms  # noqa: F401 - a fixture
from test_dms_templates import docx, para, sdt
from test_module_added_pages import _get
from test_own_actions import approved
from test_record_workflow import _to_the_note

CODE = "def run(input, nova):\n    return {'rows': [{'what': repr((input['record'] or {}).get('stage'))}]}\n"


def asking(hub, record: str, author="rana", approver="amara", **over) -> None:
    approved(hub, json.dumps({"id": "where", "title": "Where it is", "record": record, "gives": "list", "reads": ["title"], "asks": {},
                              "output": [{"name": "what", "type": "string", "label": "What"}], "code": CODE, **over}), author, approver)


def told(hub, who: str, at: str) -> str:
    return list_actions.worked_out(hub, M(hub, who), "own.where", at)["rows"][0]["cells"][0]


def holds(hub, who: str, at: str, when: str) -> bool:
    rec, member = hub.records.read(*at.split("/")), M(hub, who)
    return screen_widgets.stands(hub, member, {"when": when}, hub.record_type(at.split("/")[0]), hub.face_of(member, rec))


def test_an_inner_stop_is_the_stage_as_the_strip_says_it(hub):
    """Undo: give the record's state, not the stop its work keeps it at."""
    at, _ = loop._sent_back(hub)
    asking(hub, "Writeup")
    assert hub.records.read(*at.split("/"))["status"] == "draft" and told(hub, "amara", at) == "'polishing'"
    assert "Being polished" in _get(hub, "amara", f"/records/{at}/strip")
    assert holds(hub, "amara", at, "record.stage == 'polishing'") and not holds(hub, "amara", at, "record.stage == 'draft'")
    assert "stage of its workflow" in _get(hub, "amara", "/actions/where")


def test_a_field_of_the_type_named_stage_is_the_field(hub, monkeypatch):
    """Undo: give the workflow's stage to a type that has a field of that name."""
    monkeypatch.setattr(loop, "WRITEUP", loop.WRITEUP.replace('[[field]]\nname = "status"', '[[field]]\nname = "stage"\n[[field]]\nname = "status"'))
    at, _ = loop._sent_back(hub)
    asking(hub, "Writeup")
    hub.records.update(*at.split("/"), {**hub.records.read(*at.split("/")), "stage": "mine"})
    assert told(hub, "amara", at) == "None"
    assert holds(hub, "amara", at, "record.stage == 'mine'") and not holds(hub, "amara", at, "record.stage == 'polishing'")


def test_a_person_shown_the_version_in_force_is_told_nothing_of_the_draft_beside_it(dms):  # noqa: F811
    """Undo: work the stage out from the record as it is kept, not from the revision the person is shown."""
    mine = ref(doc(dms, "sam", "Brief", space(dms, "Work"), ("Brief.docx", docx(para("Client: ", sdt(1, "client", "Client"))))))
    asking(dms, "Document")
    dms.update_record(M(dms, "sam"), mine, {"status": "review"})
    decide(dms, mine, "approve", "amara", workflow="dms-document")
    released = told(dms, "liam", mine)
    assert released == told(dms, "sam", mine)
    revise_document(dms, mine)
    assert told(dms, "liam", mine) == released and told(dms, "sam", mine) != released


def test_a_person_shown_no_step_is_told_the_stage_their_strip_says(hub):
    """The chart says the visit's state to whoever may not see the step it is at (``test_record_workflow.py``), so this is no more. Undo: leave
    the stage out for them, or give it by a name the page does not say."""
    run, at = _to_the_note(hub, M(hub, "amara"))
    asking(hub, "Visit", "jo", "rana", reads=[])
    rec, jo = hub.records.read(*at.split("/")), M(hub, "jo")
    stage = hub.shown_stage(jo, hub.face_of(jo, rec))
    wf = hub.workflow_of(hub.engine.run(run["id"]))[0]
    assert not Viewer(hub, jo).step_visible(wf, "edit")[0]
    label = next(x.get("label") or x["id"] for x in wf.shape["states"] if x["id"] == stage)
    assert label in _get(hub, "jo", f"/records/{at}/strip")
    assert told(hub, "jo", at) == repr(stage)
