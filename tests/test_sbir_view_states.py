"""The conditions of the module's own views name states that its records can have (#790)."""
import json

from conftest import M, snapshot_hub
from nova import web_access
from nova.pack import MODULES_DIR
from sbir_people import ORG, install_with_people


def test_every_view_of_the_module_compares_states_its_records_can_have(monkeypatch):
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    monkeypatch.setenv(web_access.ENV, "1")
    web_access.forget_tools()
    hub = snapshot_hub("sbir:popup", str(ORG), install_with_people)
    shipped = [json.loads(p.read_text()) for p in sorted(MODULES_DIR.glob("sbir/views/*.json"))]
    assert "sbir-submissions" in {v["id"] for v in shipped}
    for m in hub.db.members.find():
        assert not [(v["id"], p) for v in shipped for p in hub.state_word_problems(M(hub, m["_id"]), v.get("widget"))]
