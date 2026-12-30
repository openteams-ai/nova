"""An entry a record type has no more (``type_keys.GONE``) is refused, never read as if it were not said: in a new or
changed type, when an organization that has one in force is opened, and in a seed."""
import json

import pytest

from nova import schema, type_keys
from nova.hub import Hub, SetupError
from nova.workflows import DefinitionError

ROW = {"_id": "Widget@1", "type_id": "Widget", "version": 1, "status": "active",
       "source": json.dumps({"id": "Widget", "label": "Widget", "old_entry": "x"})}


@pytest.fixture(autouse=True)
def gone(monkeypatch):
    monkeypatch.setattr(type_keys, "GONE", ("old_entry",))


def test_no_entry_that_is_gone_is_still_a_key():
    assert not [k for k in type_keys.GONE if k in schema.KEYS[""]]


@pytest.mark.parametrize("said", [{"old_entry": "x"}, {"also": {"stock": {"old_entry": "x"}}}])
def test_a_type_that_says_one_is_refused_in_one_sentence(said):
    with pytest.raises(DefinitionError) as why:
        schema.parse(json.dumps({"id": "Widget", "label": "Widget", **said}))
    assert why.value.problems == ['old_entry: a record type has none any more; take "old_entry" out of it']


def test_of_each_type_the_version_that_is_read_is_looked_at():
    clean = json.dumps({"id": "Widget"})
    newer = {**ROW, "version": 2, "source": clean}
    assert 'the type Widget says "old_entry"' in type_keys.gone_in_force([ROW])
    assert type_keys.gone_in_force([{**ROW, "status": "retired"}, newer]) is None
    assert type_keys.gone_in_force([{**ROW, "status": "draft"}]) is None
    assert type_keys.gone_in_force([{**ROW, "status": "retired"}])   # out of use: its records are still read by it


def test_an_organization_with_one_in_force_is_not_opened_and_nothing_changes():
    hub = Hub(None)
    hub.db.type_versions.insert(dict(ROW))
    hub.db.set_setting("practice", "as it was")   # a name an opening would move
    before = hub.db.get_setting("practice"), list(hub.db.events.find())
    with pytest.raises(SetupError, match='the type Widget says "old_entry"'):
        Hub(None, database=hub.db)
    assert (hub.db.get_setting("practice"), list(hub.db.events.find())) == before
