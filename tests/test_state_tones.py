"""A workflow state's ``tone`` is one of ``schema.TONES``: another is refused when the workflow is proposed, and one already in force is
drawn neutral."""
import json

import pytest

from builders import agent_writes as world
from conftest import M
from nova import schema
from nova.hub import Invalid
from nova.web.server import App

FLOW = "sheet-flow"


def flow(tone) -> str:
    return json.dumps({"id": FLOW, "title": "Sheet flow", "record": "Sheet", "trigger": {}, "start": {"to": "draft"}, "state": [
        {"id": "draft", "label": "Draft", "tone": tone, "work": [{"id": "write", "title": "Write", "kind": "task", "persons_only": True,
                                                                 "fields": [{"name": "ok", "label": "Ok", "type": "string", "required": False}]}]},
        {"id": "released", "label": "Released", "terminal": True, "in_force": True}],
        "edge": [{"id": "release", "from": "draft", "to": "released"}]})


@pytest.mark.parametrize("tone", ["green", ["done"], 3])
def test_a_wrong_tone_is_refused_when_the_workflow_is_proposed(hub, tone):
    world.build(hub)
    with pytest.raises(Invalid) as e:
        hub.propose_workflow(M(hub, "jo"), flow(tone), "x")
    assert any("tone is" in p and "waiting, active, attention, done, ended" in p for p in e.value.problems), e.value.problems


def test_a_wrong_tone_already_in_force_is_drawn_neutral(hub, monkeypatch):
    refs = world.build(hub)
    with monkeypatch.context() as old:   # a Nova from before the check let it through
        old.setattr(schema, "TONES", (*schema.TONES, "green"))
        world.in_force(hub, flow("green"))
    typed = {**world.SHEET, "workflow": FLOW}
    hub.approve(M(hub, "amara"), "type", "Sheet", hub.propose("type", M(hub, "rana"), json.dumps(typed), "Sheet")["version"])
    ref = world.sheet(hub, refs)
    hub._defs.clear()   # nothing read of the workflow before the check is kept
    hub._defs_reset()
    me = M(hub, "amara")
    app = App(hub)
    rt = hub.type_at(hub.record_type("Sheet"), ref)
    assert app._state_tone("draft", rt) == "default"
    headers = {"cookie": f"nova_as={me['id']}", "sec-fetch-site": "same-origin"}
    for path in (f"/records/{ref}", "/records/Sheet", f"/workflows/{FLOW}"):
        status, got, body = app.handle("GET", path, headers, b"")
        if status == 303:
            status, got, body = app.handle("GET", got["Location"], headers, b"")
        assert status == 200, (path, status, got, body[:400])
