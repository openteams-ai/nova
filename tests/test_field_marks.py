"""A field says itself that it names who has a record, or when the record is due (#783): ``"assignee": true``, ``"due": true``,
as a type's ``assignee`` and ``due`` keys said before."""
import json

import pytest

from nova import schema
from nova.web import definitions_pages

FIELDS = [{"name": "title", "type": "string"}, {"name": "keeper", "type": "member", "assignee": True},
          {"name": "ends", "type": "date", "due": True}]
BASE = {"id": "Loan", "label": "Loan", "scheme": "documents", "field": FIELDS}
OTHER = [{"name": "helper", "type": "member"}, {"name": "checked", "type": "datetime"}]


def parsed(doc, parent=None):
    rt = schema.parse(json.dumps(doc), parent=parent)
    return rt.assignee, rt.due


def refused(doc, parent=None) -> str:
    with pytest.raises(schema.DefinitionError) as bad:
        schema.parse(json.dumps(doc), parent=parent)
    return " ".join(bad.value.problems)


def test_the_marks_say_what_the_keys_said():
    assert parsed(BASE) == ("keeper", "ends")
    keyed = {**BASE, "assignee": "keeper", "due": "ends", "field": [{k: v for k, v in f.items() if k not in ("assignee", "due")}
                                                                   for f in FIELDS]}
    assert parsed(keyed) == ("keeper", "ends")


def test_one_field_says_each_and_only_a_field_that_can():
    two = [*FIELDS, {"name": "helper", "type": "member", "assignee": True}, {"name": "checked", "type": "datetime", "due": True}]
    said = refused({**BASE, "field": two})
    assert "assignee: one field of a type says it, and keeper and helper do" in said
    assert "due: one field of a type says it, and ends and checked do" in said
    assert "one field of a type says it" in refused({**BASE, "field": [*FIELDS, *OTHER], "assignee": "helper"})
    assert "one field of a type says it" in refused({**BASE, "field": [*FIELDS, *OTHER], "due": "checked"})
    for field, why in (({"type": "string", "assignee": True}, "a member field that names one person"),
                       ({"type": "member", "list": True, "assignee": True}, "a member field that names one person"),
                       ({"type": "string", "due": True}, "a date or a date and time"),
                       ({"type": "date", "list": True, "due": True}, "a date or a date and time")):
        assert why in refused({**BASE, "field": [FIELDS[0], {"name": "x", **field}]})


def test_a_kind_takes_the_mark_from_above_and_its_own_text_holds_over_it():
    parent = schema.parse(json.dumps(BASE))
    kind = {"id": "Kind", "extends": "Loan", "label": "Kind", "field": OTHER}
    assert parsed(kind, parent) == ("keeper", "ends")
    assert parsed({**kind, "assignee": "helper", "due": "checked"}, parent) == ("helper", "checked")
    # a key from a type above holds over no mark the kind makes of its own, and over a mark from above
    keyed = schema.parse(json.dumps({**BASE, "field": [*FIELDS, *OTHER], "assignee": "keeper"}))
    assert parsed({"id": "Kind", "extends": "Loan", "label": "Kind"}, keyed) == ("keeper", "ends")


def test_the_form_has_a_box_for_each_and_keeps_a_key_until_its_box_is_changed():
    form = {"t.id": "Loan", "t.label": "Loan", "t.keep": json.dumps({"assignee": "keeper"}), "f.n": "2",
            "f.0.name": "keeper", "f.0.type": "member", "f.1.name": "ends", "f.1.type": "date", "f.1.due": "1"}
    kept = definitions_pages.doc_from_form({**form, "f.0.assignee": "1", "f.0.assignee_keyed": "1"})
    assert kept["assignee"] == "keeper" and "assignee" not in kept["field"][0] and kept["field"][1]["due"] is True
    unticked = definitions_pages.doc_from_form({**form, "f.0.assignee_keyed": "1"})
    assert "assignee" not in unticked and "assignee" not in unticked["field"][0]
    renamed = definitions_pages.doc_from_form({**form, "f.0.name": "holder", "f.0.assignee": "1", "f.0.assignee_keyed": "1"})
    assert renamed["assignee"] == "holder"
