"""A definition that a module brought and the organization changed: it stays as they changed it, and goes back to the module's by an approval
(nova/back_to_default.py)."""
import json

from conftest import M
from nova import remarks
from nova.hub import Hub
from test_back_to_default import change, in_force
from test_module_kept import _organization, mods  # noqa: F401  (the pump module, brought by lee and kai)


def test_a_definition_of_a_modules_goes_back_and_follows_the_module_again(tmp_path, mods):  # noqa: F811
    _, hub = _organization(tmp_path, mods)
    shipped = change(hub, "lee", "kai", "type", "Pump", label="Bilge pump")
    assert hub.default_differs("type", "Pump") == "the pump module"
    n = hub.propose_default(M(hub, "lee"), "type", "Pump")["version"]
    hub.approve(M(hub, "kai"), "type", "Pump", n)
    assert remarks.same_meaning(in_force(hub, "type", "Pump"), shipped)
    newer = json.dumps({**json.loads(shipped), "summary": "What lifts water."})
    assert hub._upgrade_says("type", "Pump", newer, "pump", hub._text_last_shipped("type", "Pump", "pump")) == "changed"   # and not "kept"


def test_what_an_organization_changed_stays_when_nova_starts_again(tmp_path, mods):  # noqa: F811
    state, hub = _organization(tmp_path, mods)
    change(hub, "lee", "kai", "type", "Pump", label="Bilge pump")
    ours = in_force(hub, "type", "Pump")
    again = Hub(state)
    again.keep_groups()
    assert in_force(again, "type", "Pump") == ours
