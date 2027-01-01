"""A workflow says which records only it makes (#783, ``only_makes``), on invented ones: nobody makes one by hand, as when the
record type said it itself (``made_by``)."""
import pytest

from conftest import M, give_workflow_to
from nova import schema
from nova.hub import Denied, Invalid
from nova.web.server import App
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


def _proposed(hub, text: str, wid="count-flow"):
    return hub.propose_workflow(M(hub, "rana"), text, "a change")["version"]


def _told(hub, version: int) -> list[str]:
    return [x for x in hub.agent_impact("count-flow", version) if "by hand" in x]


def test_whoever_approves_it_reads_what_it_does_to_people(hub):
    kind = 'id = "Tally"\nextends = "Count"\nlabel = "Tally"\nplural = "Tallies"\n'
    _org(hub, FLOW)
    _declare(hub, "type", "Tally", kind)
    added = _proposed(hub, SAYING)
    assert _told(hub, added) == [f"Nobody makes {p} by hand any more: only this workflow does." for p in ("counts", "tallies")]
    page = App(hub, dev=True).handle("GET", "/workflows/count-flow", {"cookie": "nova_as=amara", "sec-fetch-site": "same-origin"}, b"")[2].decode()
    people = page[page.index("What changes for people"):page.index("What changes for agents")]
    assert "Nobody makes counts by hand any more" in people and page.count("Nobody makes counts by hand") == 1
    hub.approve_workflow(M(hub, "amara"), "count-flow", added)
    again = _proposed(hub, SAYING.replace("the monthly count", "each monthly count"))
    assert _told(hub, again) == []
    gone = _proposed(hub, FLOW)
    assert _told(hub, gone) == [f"People may make {p} by hand again." for p in ("counts", "tallies")]


def test_of_two_drafts_that_say_it_only_one_is_approved(hub):
    _org(hub, FLOW)
    other = FLOW.replace("count-flow", "other-flow")
    _declare(hub, "workflow", "other-flow", other)
    first, second = _proposed(hub, SAYING), _proposed(hub, SAYING.replace("count-flow", "other-flow"))
    hub.approve_workflow(M(hub, "amara"), "count-flow", first)
    with pytest.raises(Invalid) as refused:
        hub.approve_workflow(M(hub, "amara"), "other-flow", second)
    assert "the count-flow workflow already says" in " ".join(refused.value.problems)


def test_a_set_that_moves_the_line_to_another_workflow_says_nothing_of_people(hub):
    _org(hub, SAYING)
    other = FLOW.replace("count-flow", "other-flow")
    _declare(hub, "workflow", "other-flow", other)
    told = hub.check_together([{"kind": "workflow", "id": "count-flow", "source": FLOW},
                               {"kind": "workflow", "id": "other-flow", "source": SAYING.replace("count-flow", "other-flow")}])
    assert [x["problems"] for x in told] == [[], []]
    assert [line for x in told for line in x["impact"] if "by hand" in line and "Who may start" not in line] == []


def test_a_set_that_newly_says_it_is_read_against_what_was_in_force(hub):
    _org(hub, FLOW)
    told = hub.check_together([{"kind": "workflow", "id": "count-flow", "source": SAYING}])
    assert [line for x in told for line in x["impact"] if "by hand" in line] == [
        "Nobody makes counts by hand any more: only this workflow does."]
