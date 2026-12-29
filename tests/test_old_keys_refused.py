"""The keys the groups-and-access work replaced are no longer read. A definition that still says one is refused where it is
read, in plain words, with the key to say instead (docs/plans/groups-and-access.md, phase 5):

``roles``, ``data_classes``, ``grants``, ``role_words`` and a member's ``roles`` (an overlay's or a module's), a type's and a
field's ``data_class``, a workflow's ``trigger.starters`` and a work's ``role``.
"""
import json
import shutil

import pytest

from nova import pack as packmod
from nova import schema, workflows
from nova.workflows import DefinitionError
from test_core_is_neutral import NEUTRAL


def overlay(tmp_path, edit):
    """The boatyard, copied, with ``edit(doc)`` applied to its pack.json."""
    path = tmp_path / "yard"
    shutil.copytree(NEUTRAL, path)
    doc = json.loads((path / "pack.json").read_text())
    edit(doc)
    (path / "pack.json").write_text(json.dumps(doc, indent=1))
    return path


@pytest.mark.parametrize("key, value, say", [
    ("roles", [{"id": "crew", "name": "Crew"}], r"`roles` is no longer read: groups are written as `groups`"),
    ("data_classes", [{"id": "logs", "name": "Logs"}], r"`data_classes` is no longer read: access classes are `schemes` now"),
    ("grants", {"crew": {"read": ["logs"]}}, r"`grants` is no longer read: who may do what is written as lists of groups in "
                                             r"the overlay's `access`"),
    ("role_words", {"shipwright": {"name": "Joiner"}}, r"`role_words` is no longer read: a module names no groups"),
])
def test_an_overlay_that_says_a_removed_key_is_refused_with_the_key_to_say(tmp_path, key, value, say):
    path = overlay(tmp_path, lambda doc: doc.__setitem__(key, value))
    with pytest.raises(ValueError, match=say):
        packmod.load(str(path))


def test_a_member_who_says_roles_is_refused_with_groups_and_one_who_says_groups_is_read(tmp_path):
    def edit(doc):
        for m in doc["members"][:2]:
            m["roles"] = m.pop("groups")
    with pytest.raises(ValueError, match=r"members una, finn: `roles` is no longer read: a member's groups are `groups`"):
        packmod.load(str(overlay(tmp_path, edit)))
    pack = packmod.load(str(overlay(tmp_path / "ok", lambda doc: None)))
    assert next(m for m in pack.members if m["id"] == "una")["roles"] == ["yard-lead"]   # a member's groups, as Nova holds them
    assert {g["id"] for g in pack.roles} >= {"yard-lead", "shipwright"} and pack.access["schemes"]


def test_a_module_that_says_a_removed_key_is_refused(tmp_path):
    mod = tmp_path / "tiny"
    (mod / "types").mkdir(parents=True)
    (mod / "module.json").write_text(json.dumps({
        "module": {"requires_core": "1.1", "id": "tiny", "name": "Tiny", "version": "1", "changes": ["One."], "summary": "x"},
        "roles": [{"id": "tiny-lead", "name": "Lead"}], "grants": {"tiny-lead": {"write": ["tiny"]}},
        "data_classes": [{"id": "tiny", "name": "Tiny"}]}))
    with pytest.raises(ValueError) as exc:
        packmod.load_module(str(mod))
    said = str(exc.value)
    assert "`roles` is no longer read" in said and "`grants` is no longer read" in said and "`data_classes` is no longer read" in said


def test_the_base_organization_may_not_say_them_either(tmp_path, monkeypatch):
    base = tmp_path / "base"
    shutil.copytree(packmod.BASE_DIR, base)
    doc = json.loads((base / "base.json").read_text())
    doc["roles"] = [{"id": "x", "name": "X"}]
    (base / "base.json").write_text(json.dumps(doc))
    with pytest.raises(ValueError, match="base.json: `roles` is no longer read"):
        packmod.check_base_dir(base)


TYPE = {"id": "Entry", "label": "Entry", "plural": "Entries", "scheme": "logs", "field": [{"name": "note", "label": "Note"}]}


def test_a_type_that_says_data_class_is_refused_and_told_to_say_scheme():
    ok = schema.parse(json.dumps(TYPE))
    assert ok.data_class == "logs"   # the scheme a type names is what its records are in
    old = {k: v for k, v in TYPE.items() if k != "scheme"} | {"data_class": "logs"}
    with pytest.raises(schema.DefinitionError, match=r'"data_class" is no longer read: say "scheme", the access scheme its records belong to'):
        schema.parse(json.dumps(old))
    field = {**TYPE, "field": [{"name": "note", "label": "Note", "data_class": "secret"}]}
    with pytest.raises(schema.DefinitionError, match=r'"data_class" is no longer read: say "scheme", the access scheme a field of its own'):
        schema.parse(json.dumps(field))
    both = {**TYPE, "data_class": "logs"}
    with pytest.raises(schema.DefinitionError, match='"data_class" is no longer read'):
        schema.parse(json.dumps(both))


FLOW = {"id": "check", "title": "Check", "record": "Entry", "summary": "x", "start": {"to": "checking"},
        "state": [{"id": "checking", "label": "Checking",
                   "work": [{"id": "look", "title": "Look", "kind": "task", "fields": [{"name": "ok", "type": "boolean"}]}]},
                  {"id": "done", "label": "Done", "terminal": True}],
        "edge": [{"id": "seen", "from": "checking", "to": "done", "label": "Seen"}]}


def test_a_workflow_that_says_starters_or_a_works_role_is_refused_and_told_where_it_is_said_now():
    assert workflows.parse(json.dumps(FLOW)).steps   # the plain one reads
    starters = {**FLOW, "trigger": {"starters": ["crew"]}}
    with pytest.raises(DefinitionError, match=r'"starters" is no longer read: who may start a workflow by hand is its Start list: '
                                              r'access.workflows.<workflow id>.start'):
        workflows.parse(json.dumps(starters))
    role = json.loads(json.dumps(FLOW))
    role["state"][0]["work"][0]["role"] = "crew"
    with pytest.raises(DefinitionError, match=r'"role" is no longer read: who takes a state\'s work is the groups that may take '
                                              r'the exits out of it: access.workflows.<workflow id>.exits.<edge id>'):
        workflows.parse(json.dumps(role))


def test_a_field_of_a_type_under_another_keeps_its_parents_scheme_and_a_kind_may_name_its_own():
    """A kind may name its own scheme for its records (docs/plans/groups-and-access.md), but a field it narrows keeps the
    scheme its parent's field has: the scheme says who sees that field."""
    parent_doc = {**TYPE, "id": "Parent", "field": [{"name": "note", "label": "Note", "scheme": "secret"}]}
    parent = schema.parse(json.dumps(parent_doc))
    kind = {"id": "Kid", "extends": "Parent", "label": "Kid", "plural": "Kids"}
    assert schema.parse(json.dumps({**kind, "scheme": "other"}), parent=parent).data_class == "other"
    same = schema.parse(json.dumps({**kind, "field": [{"name": "note", "scheme": "secret"}]}), parent=parent)
    assert same.field("note")["data_class"] == "secret"
    assert schema.parse(json.dumps({**kind, "field": [{"name": "note"}]}), parent=parent).field("note")["data_class"] == "secret"   # inherited
    with pytest.raises(schema.DefinitionError, match="field note: its scheme is Parent's: a type under it narrows a field, never changes it"):
        schema.parse(json.dumps({**kind, "field": [{"name": "note", "scheme": "other"}]}), parent=parent)
