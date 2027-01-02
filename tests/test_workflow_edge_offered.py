"""A person's step in the workflow strip offers each way on whose own move the record allows: a way is left out only
when that edge's move is refused by the record's checks (and the strip says why), never because another move to the same
state is (a move only the workflow makes, which the record's list of what may not be done refuses for a person).

The made-up type is a crate: it is inspected at a stop only its run keeps (the record's status is still open), and leaves
by two edges, ship and scrap, each made by the type's own move that only its workflow makes. Shipping is checked: a held
crate is not shipped.
"""
import pytest

from conftest import M, item_for, set_access
from nova.web.server import App

pytestmark = pytest.mark.usefixtures("checks_from_before")

CRATE = '''id = "Crate"
scheme = "workshop-visits"
{top}
[[field]]
name = "title"
required = true
[[field]]
name = "hold"
[[field]]
name = "status"
type = "choice"
choices = ["open", "shipped", "scrapped", "returned"]
[lifecycle]
field = "status"
initial = "open"
terminal = ["returned"]
abandoned = { "open" = "open" }
[[lifecycle.transition]]
from = ["open"]
to = "shipped"
label = "Ship"
by = "workflow"
[[lifecycle.transition.check]]
must = "record.hold != 'yes'"
message = "it is held: release it first"
[[lifecycle.transition]]
from = ["open"]
to = "scrapped"
label = "Scrap"
by = "workflow"
[[lifecycle.transition]]
from = ["open"]
to = "returned"
label = "Return"
by = "workflow"
'''

CRATE_FLOW = '''id = "crate-flow"
title = "Crate"
record = "Crate"
[start]
to = "inspecting"
[[state]]
id = "inspecting"
label = "Inspecting"
[[state.work]]
id = "look"
title = "Look it over"
kind = "task"
[[state.work.fields]]
name = "note"
type = "text"
[[edge]]
id = "ship"
label = "Ship it"
from = "inspecting"
to = "shipped"
[[edge]]
id = "scrap"
label = "Scrap it"
from = "inspecting"
to = "scrapped"
[[state]]
id = "shipped"
label = "Shipped"
terminal = true
[[state]]
id = "scrapped"
label = "Scrapped"
terminal = true
'''


def _crate(hub, **more):
    rana, amara = M(hub, "rana"), M(hub, "amara")
    hub.approve(amara, "type", "Crate", hub.propose("type", rana, CRATE.replace("{top}", ""), "crates")["version"])
    hub.approve_workflow(amara, "crate-flow", hub.propose_workflow(rana, CRATE_FLOW, "crates")["version"])
    set_access(hub, "crate-flow", start=["workshop-technician"],
               exits={"ship": ["workshop-technician"], "scrap": ["workshop-technician"]})
    flow = 'workflow = { id = "crate-flow", when = "record.status == \'open\'" }'
    hub.approve(amara, "type", "Crate", hub.propose("type", rana, CRATE.replace("{top}", flow), "walked")["version"])
    ref = f"Crate/{hub.create_record(amara, 'Crate', {'title': 'Box', **more})['id']}"
    run = hub.db.runs.find_one({"workflow_id": "crate-flow", "record": ref, "status": "running"})
    return ref, item_for(hub, run, "look")


def _asked(hub, ref):
    return {"me": M(hub, "amara"), "query": {}, "path": f"/records/{ref}"}, *ref.split("/", 1)


def _strip(hub, ref):
    page = str(App(hub, dev=False).page_record(*_asked(hub, ref)))
    return page.split('class="wf-strip"', 1)[1].split("</section>", 1)[0]


def _refused(hub, ref):
    """What the dialog "What I can't do here, and why" lists, from the page's "…" menu."""
    page = str(App(hub, dev=False).page_not_allowed(*_asked(hub, ref)))
    return page.split("data-modal-body", 1)[1].split("</ul>", 1)[0]


def test_a_way_on_is_offered_though_the_record_refuses_another_move_to_the_same_state_for_a_person(hub):
    """The record's own Scrap is only its workflow's. The workflow's Scrap it edge to the same state is its own move, and is
    offered, with no refusal in the strip nor in the list of what may not be done."""
    ref, iid = _crate(hub)
    screen = hub.transition_screen(M(hub, "amara"), ref)
    assert "only its workflow moves it to scrapped" in {m["why"] for m in screen["may_not"]}  # the other move is refused
    strip = _strip(hub, ref)
    for outcome in ("ship", "scrap"):
        assert f'href="/items/{iid}/answer?outcome={outcome}' in strip, outcome
    assert "only its workflow moves it to" not in strip and "release it first" not in strip
    # the list drops a refusal whose state a shown button reaches (Ship, Scrap), and keeps the other (no button reaches Returned)
    refused = _refused(hub, ref)
    assert "only its workflow moves it to returned" in refused and refused.count("only its workflow moves it to") == 1


def test_a_way_on_whose_own_move_the_record_s_checks_refuse_is_left_out_and_the_strip_says_why(hub):
    ref, iid = _crate(hub, hold="yes")
    strip = _strip(hub, ref)
    assert f'href="/items/{iid}/answer?outcome=ship' not in strip   # shipping is refused by its check: not offered
    assert "Ship it: " in strip and "it is held: release it first." in strip   # the strip says why, as the move's checks do
    assert f'href="/items/{iid}/answer?outcome=scrap' in strip      # scrapping is not: still offered
    for said in (strip, _refused(hub, ref)):
        assert "only its workflow moves it to scrapped" not in said and "only its workflow moves it to shipped" not in said
    hub.update_record(M(hub, "amara"), ref, {"hold": ""})
    assert f'href="/items/{iid}/answer?outcome=ship' in _strip(hub, ref)
