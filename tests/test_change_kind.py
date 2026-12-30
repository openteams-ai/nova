"""Change a record's kind within its family: by a person (hub and web) and by an outside agent over MCP."""
import pytest

from conftest import M
from nova import mcp
from nova.hub import Denied, Invalid
from test_mcp import call as mcall, enable
from test_rules import _in_force
from test_web import call, server, token  # noqa: F401 - server is a fixture

ISSUE = ('id = "Thing"\nabstract = true\nscheme = "workshop-service"\nkey = "THG"\ntitle = "{name}"\n'
         '[[field]]\nname = "name"\nrequired = true\n[[field]]\nname = "extra"\n')
STORY = 'id = "Tale"\nextends = "Thing"\n[[field]]\nname = "points"\n'
BUG = 'id = "Glitch"\nextends = "Thing"\n[[field]]\nname = "severity"\nrequired = true\n'
LONE = 'id = "Lone"\nscheme = "workshop-service"\n[[field]]\nname = "name"\n'


@pytest.fixture
def family(hub):
    for src in (ISSUE, STORY, BUG, LONE):
        _in_force(hub, src)
    amara = M(hub, "amara")
    rec = hub.create_record(amara, "Tale", {"name": "Fix login", "extra": "e", "points": "3"})
    return hub, amara, rec


def test_change_kind_keeps_key_and_links_and_demands_new_required_fields(family):
    hub, amara, rec = family
    ref = f"Tale/{rec['id']}"
    with pytest.raises(Invalid):  # the new kind's required field is not given: nothing changes
        hub.change_kind(amara, ref, "Glitch")
    assert hub.records.read("Tale", rec["id"])
    with pytest.raises(Invalid, match="abstract"):
        hub.change_kind(amara, ref, "Thing", {})
    with pytest.raises(Invalid, match="another"):
        hub.change_kind(amara, ref, "Lone", {})
    with pytest.raises(Invalid, match="already"):
        hub.change_kind(amara, ref, "Tale", {})
    made = hub.change_kind(amara, ref, "Glitch", {"severity": "high"}, comment="really a bug")
    assert (made["resourceType"], made["id"], made["meta"]["key"]) == ("Glitch", rec["id"], rec["meta"]["key"])
    assert hub.records.read("Tale", rec["id"]) is None and made["severity"] == "high"
    ev = hub.db.events.find_one({"action": "record.converted", "subject": f"Glitch/{rec['id']}"})
    assert ev["data"]["dropped"] == {"points": "3"} and ev["data"]["comment"] == "really a bug"
    assert [k["id"] for k in hub.kinds_for_change(amara, f"Glitch/{rec['id']}")] == ["Tale"]


def test_change_kind_needs_write_access(family):
    hub, amara, rec = family
    ref = f"Tale/{rec['id']}"
    with pytest.raises(Denied):
        hub.change_kind({"id": "nobody", "kind": "person", "name": "Nobody", "roles": []}, ref, "Glitch",
                        {"severity": "low"})
    assert hub.records.read("Tale", rec["id"])


def test_an_outside_agent_changes_kind_over_mcp(family):
    hub, amara, rec = family
    enable(hub, "organization")
    jo = M(hub, "amara")
    names = {t["name"] for t in mcp.tools(hub, "organization", jo)}
    assert {"change_kind_tale", "change_kind_glitch"} <= names
    ver = rec["meta"]["versionId"]
    out = mcall(hub, "organization", "amara", "change_kind_tale", {"id": rec["id"], "version": ver, "to": "Glitch"})
    assert out["isError"]  # severity is required
    out = mcall(hub, "organization", "amara", "change_kind_tale",
                {"id": rec["id"], "version": ver, "to": "Glitch", "fields": {"severity": "low"}})
    assert not out["isError"], out
    assert hub.records.read("Glitch", rec["id"])["severity"] == "low"


def test_change_kind_from_the_record_page(hub, server, family):
    hub, amara, rec = family
    tok = token(hub, "amara")
    code, page = call(server, "GET", f"/records/Tale/{rec['id']}", tok)
    assert code == 200 and f"/records/Tale/{rec['id']}/kind" in page
    code, dialog = call(server, "GET", f"/records/Tale/{rec['id']}/kind", tok)
    dialog = dialog[dialog.index('<main id="main"'):]   # what the page is about: the left panel names whatever they may read
    assert code == 200 and "Glitch" in dialog and 'name="severity"' in dialog and "/records/Lone" not in dialog and ">Lone<" not in dialog and 'value="Lone"' not in dialog
    code, _ = call(server, "POST", f"/records/Tale/{rec['id']}/kind", tok, form={"to": "Glitch"})
    assert code == 422 and hub.records.read("Tale", rec["id"])
    code, _ = call(server, "POST", f"/records/Tale/{rec['id']}/kind", tok, form={"to": "Glitch", "severity": "high"})
    assert code in (200, 303) and hub.records.read("Glitch", rec["id"])["severity"] == "high"
