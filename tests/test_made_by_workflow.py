"""A workflow says which records only it makes (#783, ``only_makes``), on invented ones: nobody makes one by hand, as when the
record type said it itself (``made_by``)."""
import pytest

from conftest import M, give_workflow_to
from nova import schema
from nova.hub import Denied, Invalid
from test_declared_by_an_organization import COUNT, COUNT_FLOW, _counts, _declare

TYPE = COUNT.replace('made_by = { workflow = "count-flow", says = "the monthly count makes each count" }\n', "")
SAYS = 'only_makes = { Count = "the monthly count makes each count" }\n'
FLOW = COUNT_FLOW.replace("{wid}", "count-flow")
SAYING = FLOW.replace("[[input]]", SAYS + "[[input]]")


def _by_hand(hub) -> str:
    """What a person who makes a count by hand is told; "" when they make it."""
    try:
        hub.create_record(M(hub, "amara"), "Count", {"title": "By hand"})
    except Denied as exc:
        return str(exc)
    return ""


def _org(hub, flow: str):
    _declare(hub, "type", "Count", TYPE)
    _declare(hub, "workflow", "count-flow", flow)
    give_workflow_to(hub, "count-flow", "workshop-technician")


def test_only_the_workflow_that_says_so_makes_one(hub):
    _org(hub, SAYING)
    assert "the monthly count makes each count" in _by_hand(hub) and _counts(hub) == []
    rt = hub.record_type("Count")
    assert rt.made_by == {"workflow": "count-flow", "says": "the monthly count makes each count"}
    assert schema.made_only_by_workflow(rt) == "the monthly count makes each count"
    hub.engine.start(M(hub, "amara"), "count-flow", inputs={"title": "By its own workflow"})
    assert _counts(hub) == ["By its own workflow"]


def test_a_later_version_may_take_it_back_and_retiring_the_workflow_does_not(hub):
    _org(hub, SAYING)
    hub.retire(M(hub, "rana"), "workflow", "count-flow", "Counting stops")
    hub.approve_retirement(M(hub, "amara"), "workflow", "count-flow")
    assert hub._active_workflow("count-flow") is None
    assert "the monthly count makes each count" in _by_hand(hub)
    _declare(hub, "workflow", "count-flow", FLOW, "anyone may")
    assert _by_hand(hub) == ""


def test_one_workflow_says_it_of_a_type_and_of_one_that_is_there(hub):
    _org(hub, SAYING)
    for text, why in ((SAYING.replace("count-flow", "other-flow"), "the count-flow workflow already says"),
                      (SAYING.replace("{ Count =", "{ Tally ="), "there is no record type 'Tally'"),
                      (FLOW.replace("[[input]]", 'only_makes = ["Count"]\n[[input]]'), "only_makes: the record types")):
        with pytest.raises(Invalid) as refused:
            hub.propose_workflow(M(hub, "rana"), text, "a second")
        assert why in " ".join(refused.value.problems), refused.value.problems
