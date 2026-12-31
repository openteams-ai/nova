"""A state, an edge, a piece of work or an automation written without its id is refused in words that say which one and what to add."""
import copy
import json

import pytest

from nova import workflows

WAY = {"id": "way", "title": "Way", "record": "Item", "summary": "From open to done.", "start": {"to": "open"},
       "state": [{"id": "open", "label": "Open", "work": [{"id": "do", "title": "Do it", "kind": "task", "fields": [{"name": "note", "type": "text"}]}]},
                 {"id": "done", "label": "Done", "terminal": True}],
       "edge": [{"id": "finish", "label": "Finish", "from": "open", "to": "done"}]}
NOTE = {"title": "Say so", "action": "record.assign"}


def refused(change) -> list[str]:
    way = copy.deepcopy(WAY)
    change(way)
    with pytest.raises(workflows.DefinitionError) as got:
        workflows.parse(json.dumps(way))
    return got.value.problems


@pytest.mark.parametrize("change, told", [
    (lambda w: w["state"][0]["work"][0].pop("id"),
     ['state Open: work "Do it": give it its id (an id is lower-case letters, digits and dashes), such as "id": "do-it"']),
    (lambda w: w["edge"][0].pop("id"),
     ['edge 1 (open to done): give it its id (an id is lower-case letters, digits and dashes), such as "id": "open-done"']),
    (lambda w: w["edge"][0].update(do=[dict(NOTE)]),
     ['edge finish: automation "Say so": give it its id (an id is lower-case letters, digits and dashes), such as "id": "say-so"']),
    (lambda w: w["start"].update(do=[dict(NOTE)]),
     ['start: automation "Say so": give it its id (an id is lower-case letters, digits and dashes), such as "id": "say-so"']),
    (lambda w: w["state"][1].pop("id") and w["edge"][0].update(to="done"),
     ["state Done: give every state its id, the value its record's state field takes, such as \"id\": \"done\""]),
])
def test_what_has_no_id_is_named_with_what_to_add(change, told):
    assert refused(change) == told
