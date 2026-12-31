"""A workflow of three states, for the tests that need one to work on: a new workflow in the product starts with none."""

import pytest

from nova.web.server import App

THREE = r'''{
  "id": "my-workflow",
  "title": "My workflow",
  "record": "SUBJECT",
  "summary": "What this workflow is for, in a sentence or two.",
  "input": [
    {
      "name": "reason",
      "type": "string"
    }
  ],
  "start": {
    "to": "doing"
  },
  "state": [
    {
      "id": "doing",
      "label": "Being done",
      "work": [
        {
          "id": "do-it",
          "title": "Do the work",
          "kind": "task",
          "context": ["record:CLASS", "input.reason"],
          "fields": [
            {
              "name": "notes",
              "type": "text",
              "required": true
            }
          ]
        }
      ]
    },
    {
      "id": "approving",
      "label": "Waiting for approval",
      "work": [
        {
          "id": "approve",
          "title": "Approve",
          "kind": "gate",
          "signer": "person",
          "meaning": "I approve this"
        }
      ]
    },
    {
      "id": "closed",
      "label": "Closed",
      "terminal": true
    }
  ],
  "edge": [
    {
      "id": "done",
      "from": "doing",
      "to": "approving",
      "label": "Done"
    },
    {
      "id": "approved",
      "from": "approving",
      "to": "closed",
      "label": "Approve"
    },
    {
      "id": "rejected",
      "from": "approving",
      "to": "doing",
      "label": "Send it back"
    }
  ]
}
'''


def _new_workflow(app, me) -> str:
    rt = app.hub.record_types().get(app.main["type"]) if app.main else None
    source = THREE.replace("SUBJECT", app.main["type"] if app.main else "").replace("CLASS", rt.data_class if rt else "")
    if not app.main:  # about nothing in particular: the workflow names no record type
        source = source.replace('  "record": "",\n', "")
    return source if rt else source.replace('"record:", ', "")


@pytest.fixture(autouse=True)
def three_states(monkeypatch):
    """Where a module imports this, the editor's new workflow opens with the three states."""
    monkeypatch.setattr(App, "_new_workflow", _new_workflow)
