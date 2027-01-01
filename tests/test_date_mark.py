"""A date field says itself that it dates a record, ``"date": true``, as a type's ``date`` key said before (#783)."""
import json
import shutil

import pytest

from conftest import M
from nova import pack as packmod, remarks, schema
from nova.web import definitions_pages

FIELDS = [{"name": "title", "type": "string"}, {"name": "done_on", "type": "date", "date": True}]
BASE = {"id": "Loan", "label": "Loan", "scheme": "documents", "field": FIELDS}
OTHER = [{"name": "seen", "type": "datetime"}]


def dated(doc, parent=None):
    return schema.parse(json.dumps(doc), parent=parent).date


def refused(doc) -> str:
    with pytest.raises(schema.DefinitionError) as bad:
        schema.parse(json.dumps(doc))
    return " ".join(bad.value.problems)


def test_the_mark_says_what_the_key_said_and_one_date_field_says_it():
    assert dated(BASE) == "done_on"
    assert dated({**BASE, "date": "done_on", "field": [FIELDS[0], {"name": "done_on", "type": "date"}]}) == "done_on"
    assert "date: one field of a type says it" in refused({**BASE, "field": [*FIELDS, {**OTHER[0], "date": True}]})
    assert "one field of a type says it" in refused({**BASE, "field": [*FIELDS, *OTHER], "date": "seen"})
    for field in ({"type": "string"}, {"type": "date", "list": True}):
        assert "date (the record is dated by it)" in refused({**BASE, "field": [{"name": "x", "date": True, **field}]})


def test_a_key_may_still_name_a_date_inside_an_object():
    doc = {**BASE, "date": "period.start", "field": [FIELDS[0], {"name": "period", "type": "object"}]}
    assert dated(doc) == "period.start"


def test_a_kind_has_the_date_of_the_type_above_and_may_still_name_it_in_the_old_key():
    parent = schema.parse(json.dumps(BASE))
    kind = {"id": "Kind", "extends": "Loan", "label": "Kind", "field": OTHER}
    assert dated(kind, parent) == "done_on"
    assert dated({**kind, "date": "done_on"}, parent) == "done_on"   # as a type of an organization's own said it before
    with pytest.raises(schema.DefinitionError) as bad:
        dated({**kind, "date": "seen"}, parent)
    assert "date is Loan's" in " ".join(bad.value.problems)


def test_the_form_has_a_box_and_keeps_a_key_until_its_box_is_changed():
    form = {"t.id": "Loan", "t.label": "Loan", "t.keep": json.dumps({"date": "done_on"}), "f.n": "1",
            "f.0.name": "done_on", "f.0.type": "date"}
    ticked = definitions_pages.doc_from_form({**form, "f.0.date": "1", "f.0.date_keyed": "1"})
    assert ticked["date"] == "done_on" and "date" not in ticked["field"][0]
    unticked = definitions_pages.doc_from_form({**form, "f.0.date_keyed": "1"})
    assert "date" not in unticked and "date" not in unticked["field"][0]
    new = definitions_pages.doc_from_form({**form, "t.keep": "{}", "f.0.date": "1"})
    assert new["field"][0]["date"] is True


# ------------------------------------------------------------------------------------------ an upgrade
KEYED = {"Document": "effective", "TrainingRecord": "due_on"}


def test_an_upgrade_keeps_what_an_organization_changed_of_a_type_that_says_the_key(hub, tmp_path, monkeypatch):
    now = packmod.MODULES_DIR
    shutil.copytree(now, tmp_path / "modules", ignore=shutil.ignore_patterns("__pycache__"))
    types = tmp_path / "modules" / "dms" / "types"
    for tid, name in KEYED.items():
        doc = remarks.loads((types / f"{tid}.json").read_text())
        for f in doc["field"]:
            f.pop("date", None)
        (types / f"{tid}.json").write_text(json.dumps({**doc, "date": name}))
    monkeypatch.setattr(packmod, "MODULES_DIR", tmp_path / "modules")
    hub.approve_module_code(M(hub, "amara"), "dms")
    hub.install_module(M(hub, "rana"), "dms")
    own = remarks.raw(hub._active_row("type", "TrainingRecord")["source"])
    own.pop("date")   # the organization takes it out: its records go by when they last changed
    got = hub.propose("type", M(hub, "rana"), remarks.dumps(own))
    hub.approve(M(hub, "amara"), "type", "TrainingRecord", got["version"])
    assert (hub.record_type("Document").date, hub.record_type("TrainingRecord").date) == ("effective", None)
    for tid in KEYED:
        shutil.copy(now / "dms" / "types" / f"{tid}.json", types / f"{tid}.json")
    said = json.loads((types.parent / "module.json").read_text())
    said["module"]["version"] = str(int(said["module"]["version"]) + 1)
    (types.parent / "module.json").write_text(json.dumps(said))
    hub.approve_module_code(M(hub, "amara"), "dms")
    hub.upgrade_module(M(hub, "rana"), "dms")
    assert "date" not in hub.record_type("Document").doc   # the module's mark is in force
    assert (hub.record_type("Document").date, hub.record_type("TrainingRecord").date) == ("effective", None)
