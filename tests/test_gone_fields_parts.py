"""A value under a field that left with a connector or a module is read as the field was (all invented)."""
import json

import pytest

from conftest import M, remove_module
from nova import approved, specifications
from nova import permission_lines as lines
from test_connector_install import _installed, _organization, _widget, relay  # noqa: F401 - relay is a fixture
from test_module_added import keys, trusting  # noqa: F401 - keys is a fixture
from test_module_kept import _pump, _put_in, mods  # noqa: F401 - mods is a fixture


@pytest.fixture(autouse=True)
def secrets_here(monkeypatch):
    monkeypatch.setenv("NOVA_SECRET", "test-secret")


@pytest.fixture
def signed(keys, tmp_path, monkeypatch):  # noqa: F811
    """What a signed package needs: its publisher trusted here."""
    trusting(keys, tmp_path, monkeypatch)


def _limit(h, rtype: str, name: str, groups: list[str]) -> None:
    """Standard says that only ``groups`` read and change the field ``name`` of ``rtype``."""
    said = [dict(x) for x in specifications.says(h, lines.STANDARD)["lines"]]
    line = next(x for x in said if rtype in x["types"])
    line["fields"] = {rtype: {name: {"view": groups, "change": groups}}}
    approved.put_again(h, lines.STANDARD, {"lines": said}, "a field is limited")
    with h._definitions_change():
        pass


def _told(h, ref: str, name: str) -> dict:
    return {who: h.read_record(M(h, who), ref).get(name) for who in ("lee", "dale")}


def test_a_limited_field_that_left_with_a_connector_is_read_as_it_was(tmp_path, signed, mods, relay):  # noqa: F811
    _, hub = _organization(tmp_path, mods)
    _installed(hub, relay())
    ref = _widget(hub)
    _limit(hub, "Widget", "relay_note", ["kit-lead"])
    hub.update_record(M(hub, "lee"), ref, {"relay_note": "Seen at the wharf"})
    assert _told(hub, ref, "relay_note") == {"lee": "Seen at the wharf", "dale": None}
    remove_module(hub, M(hub, "lee"), "relay")
    assert "relay_note" not in {f["name"] for f in hub.record_type("Widget").fields}
    assert _told(hub, ref, "relay_note") == {"lee": "Seen at the wharf", "dale": None}
    hub.update_record(M(hub, "dale"), ref, {"name": "Red kite"})   # who isn't shown it doesn't take it out by saving
    assert _told(hub, ref, "relay_note") == {"lee": "Seen at the wharf", "dale": None}


def test_a_limited_field_that_left_with_a_module_is_read_as_it_was(tmp_path, signed, mods):  # noqa: F811
    _, hub = _organization(tmp_path, mods)
    d = _pump(mods, mid="gauge", label="Gauge", requires=["kit"])
    (d / "extends" / "types").mkdir(parents=True)
    (d / "extends" / "types" / "Widget.json").write_text(json.dumps(
        {"field": [{"name": "reading", "label": "Reading", "type": "string"}]}))
    _put_in(hub, "gauge")
    ref = _widget(hub)
    _limit(hub, "Widget", "reading", ["kit-lead"])
    hub.update_record(M(hub, "lee"), ref, {"reading": "12 kPa"})
    before = _told(hub, ref, "reading")
    assert before == {"lee": "12 kPa", "dale": None}
    remove_module(hub, M(hub, "lee"), "gauge")
    assert "reading" not in {f["name"] for f in hub.record_type("Widget").fields}
    assert _told(hub, ref, "reading") == before
