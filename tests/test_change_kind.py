"""Change a record's kind within its family: by a person (hub and web) and by an outside agent over MCP."""
import html

import pytest

from conftest import M, tree_org
from nova import mcp
from nova.hub import Denied, Invalid
from specs import WORKFLOWS, approve, draft, follows, space
from test_check_together import in_force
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


def post_kind(server, tok, hub, ref: str, to: str, **more):
    tid, rid = ref.split("/", 1)
    version = hub.records.read(tid, rid)["meta"]["versionId"]
    return call(server, "POST", f"/records/{ref}/kind", tok, form={"to": to, "_version": version, **more})


def at(hub, rtype: str, rid: str) -> tuple:
    rec = hub.records.read(rtype, rid)
    return rec and (rec["meta"].get("workflow"), rec.get("status"))


@pytest.mark.parametrize("state", ["draft", "archived"])
def test_a_plain_record_changes_kind_and_keeps_its_state(hub, server, family, state):
    """An archived record is finished and not locked: its kind may be changed, and it stays archived."""
    hub, amara, rec = family
    hub.move_record(amara, f"Tale/{rec['id']}", state, comment="why")
    code, page = post_kind(server, token(hub, "amara"), hub, f"Tale/{rec['id']}", "Glitch", severity="high")
    assert at(hub, "Glitch", rec["id"]) == ("plain", state), page


def flow(fid: str, record: str, *states: str, **more) -> dict:
    return {"id": fid, "title": fid.capitalize(), "record": record, "start": {"to": states[0]},
            "state": [{"id": x, "label": x.capitalize(), "terminal": x == states[-1]} for x in states],
            "edge": [{"id": f"to-{b}", "label": f"To {b}", "from": a, "to": b} for a, b in zip(states, states[1:])], **more}


def test_a_plain_record_does_not_change_to_a_kind_with_its_own_workflow_nor_back(hub, server, family):
    hub, amara, rec = family
    _in_force(hub, 'id = "Chore"\nextends = "Thing"\n')
    in_force(hub, ("workflow", flow("chores", "Chore", "free", "taken", usual=True)))
    tok = token(hub, "amara")
    code, page = post_kind(server, tok, hub, f"Tale/{rec['id']}", "Chore")
    assert code == 422 and "go through different stages (Draft, Active, Archived and Free, Taken)" in html.unescape(page)
    assert at(hub, "Tale", rec["id"]) == ("plain", "active")
    chore = hub.create_record(amara, "Chore", {"name": "Sweep"})
    code, page = post_kind(server, tok, hub, f"Chore/{chore['id']}", "Tale")
    assert code == 422 and "Sweep has no other type to change to" in page
    with pytest.raises(Invalid, match="go through different stages \\(Free, Taken and Draft, Active, Archived\\)"):
        hub.change_kind(amara, f"Chore/{chore['id']}", "Tale")
    assert [k["id"] for k in hub.kinds_for_change(amara, f"Tale/{rec['id']}")] == ["Glitch"]


def test_the_states_a_space_gives_a_type_are_asked_of_both_kinds(hub, server):
    """Types with no states of their own: what a space's specification gives each is what is compared and carried."""
    tree_org(hub)   # (first: it lays a ready organization over the hub, and what was made before is gone)
    amara = M(hub, "amara")
    _in_force(hub, ISSUE)
    for tid in ("Yarn", "Bite"):
        _in_force(hub, f'id = "{tid}"\nextends = "Thing"\nowner = ["Space"]\n')
    in_force(hub, ("workflow", flow("threads", "Thing", "spun", "wound")))
    both = space(hub, "Both", workflow_specification=approve(hub, draft(hub, WORKFLOWS, workflows=follows(Yarn="threads", Bite="threads"))))
    one = space(hub, "One", workflow_specification=approve(hub, draft(hub, WORKFLOWS, workflows=follows(Yarn="threads"))))
    made = lambda where: hub.create_record(amara, "Yarn", {"name": "Wool", "owned_by": {"reference": where}})  # noqa: E731
    tok = token(hub, "amara")
    yarn = made(both)
    hub.move_record(amara, f"Yarn/{yarn['id']}", "wound")
    code, page = post_kind(server, tok, hub, f"Yarn/{yarn['id']}", "Bite")
    assert at(hub, "Bite", yarn["id"]) == ("threads", "wound"), page
    yarn = made(one)
    code, page = post_kind(server, tok, hub, f"Yarn/{yarn['id']}", "Bite")
    assert code == 422 and "Wool has no other type to change to" in page
    with pytest.raises(Invalid, match="go through different stages \\(Spun, Wound and Draft, Active, Archived\\)"):
        hub.change_kind(amara, f"Yarn/{yarn['id']}", "Bite")
    assert at(hub, "Yarn", yarn["id"]) == ("threads", "spun")
