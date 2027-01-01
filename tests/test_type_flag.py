"""A type whose flag was only its state names none (#783): a kind under it may still name it, and a trace still says it."""
import json

import pytest

from conftest import M, say_access
from nova import export, schema

BASE = {"id": "Loan", "label": "Loan", "scheme": "documents", "field": [{"name": "title", "type": "string"}]}


def test_a_kind_may_still_name_the_state_as_its_flag_and_no_other():
    parent = schema.parse(json.dumps(BASE))
    kind = {"id": "Kind", "extends": "Loan", "label": "Kind"}
    assert schema.parse(json.dumps({**kind, "flag": "status"}), parent=parent)
    with pytest.raises(schema.DefinitionError) as bad:
        schema.parse(json.dumps({**kind, "flag": "title"}), parent=parent)
    assert "flag is Loan's" in " ".join(bad.value.problems)


def test_a_trace_says_the_state_of_a_type_that_names_no_flag(hub):
    kit = {"id": "Kit", "label": "Kit", "plural": "Kits", "scheme": "workshop-service", "title": "{name}",
           "field": [{"name": "name", "type": "string"}, {"name": "status", "type": "choice", "choices": ["open", "shut"]},
                     {"name": "part", "type": "reference", "target": ["Kit"], "rel": "made-of", "graph": {"down": "Has", "up": "In"}}],
           "lifecycle": {"field": "status", "states": ["open", "shut"], "initial": "open"}}
    got = hub.propose("type", M(hub, "rana"), json.dumps(kit))
    hub.approve(M(hub, "amara"), "type", "Kit", got["version"])
    say_access(hub, "workshop-service", {a: ["everyone"] for a in ("view", "create", "edit", "move")})
    rana = M(hub, "rana")
    leg = hub.create_record(rana, "Kit", {"name": "Leg", "status": "open"})
    top = hub.create_record(rana, "Kit", {"name": "Table", "status": "open", "part": {"reference": f"Kit/{leg['id']}"}})
    rows = export.trace(hub, rana, f"Kit/{top['id']}", "part", "down").body.decode("utf-8-sig").splitlines()
    assert rows[1].split(",")[2:4] == ["Leg", "open"]
