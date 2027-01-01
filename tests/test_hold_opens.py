"""An agent's held high-risk work is decided by somebody who may open the record it is about: the sponsor it was given to, else another
who may sponsor the agent and may open it; with nobody, those who may sponsor see that it waits and the policy owners which agent's work."""
import html
import json

import pytest

from conftest import M, off_the_list, say_line
from nova import holds
from nova.web.server import App
from test_by_space import all_of
from test_mcp import call, enable
from test_rules import _high_risk_reorder

OTHERS = "workshop-billing"           # Sam's and the billing agent's: Amara (the agent's sponsor) is not in it
AGENT = "workshop-service-assistant"  # the agent's own, which goes on reading what it works on
CLOSED = ("sponsor", "everywhere")    # the record is closed by the View list, or kept where it is from the sponsor alone


@pytest.fixture
def held(hub):
    enable(hub, "core")
    run, hold = _high_risk_reorder(hub)
    return hub, run, hold


def _second_sponsor(hub) -> None:
    """Liam, a technician as Amara is, may answer for agents too, and does billing."""
    hub.authz.write([(f"group:{g}", "member", "member:liam") for g in ("agent-sponsor", OTHERS)])
    hub._request_forgets()


def _close(hub, monkeypatch, how: str, *stand_in: str) -> None:
    """Amara may open the parts order no longer; ``stand_in``: the groups that may, besides the agent's."""
    if how == "everywhere":
        say_line(hub, "PartsOrder", **all_of([AGENT, *stand_in]))
    else:
        off_the_list(hub, monkeypatch, ["PartsOrder"], "amara", *(() if stand_in else ("liam",)))
    hub._request_forgets()


def _words(hub, hold: str) -> str:
    """What the agent wants to write."""
    output = hub.engine.item(hub.engine.item(hold)["output"]["holds"])["output"]
    return max((v for v in output.values() if isinstance(v, str)), key=len)


def _page(hub, who: str, item: str) -> tuple[int, str]:
    code, _, body = App(hub, dev=True).handle("GET", f"/items/{item}", {"cookie": f"nova_as={who}", "sec-fetch-site": "same-origin"}, b"")
    return code, html.unescape(body.decode())


def _api(hub, who: str, path: str, body: dict | None = None) -> tuple[int, str]:
    head = {"cookie": f"nova_as={who}", "sec-fetch-site": "same-origin", "content-type": "application/json"}
    code, _, out = App(hub, dev=True).handle("POST" if body else "GET", path, head, json.dumps(body).encode() if body else b"")
    return code, out.decode()


def _row(hub, who: str, hold: str) -> dict | None:
    return next((i for i in hub.engine.inbox(M(hub, who), include_ineligible=True) if i["id"] == hold), None)


def _chat(hub, who: str) -> str:
    return json.dumps(call(hub, "core", who, "list_inbox", {}), default=str)


def test_the_sponsor_who_may_open_it_is_asked_as_before(held):
    hub, run, hold = held
    _second_sponsor(hub)   # who may open it too, and is asked nothing while the agent's own may
    assert holds.asked(hub, hub.engine.item(hold), hub.engine.run(run["id"])) == ["amara"]
    assert _row(hub, "amara", hold)["eligible"] and not (_row(hub, "liam", hold) or {}).get("eligible") and hold in _chat(hub, "amara")
    assert hub.engine.eligibility(M(hub, "liam"), hub.engine.item(hold)) == (False, "this approval is for the agent's sponsor")
    assert not holds.waiting(hub)


@pytest.mark.parametrize("how", CLOSED)
def test_a_sponsor_who_loses_the_record_decides_nothing_and_another_is_asked(held, monkeypatch, how):
    hub, run, hold = held
    _second_sponsor(hub)
    words = _words(hub, hold)
    assert words in _page(hub, "amara", hold)[1]
    seen = json.loads(_api(hub, "amara", f"/api/items/{hold}/context")[1])["seen"]
    _close(hub, monkeypatch, how, OTHERS)
    assert hub.engine.eligibility(M(hub, "amara"), hub.engine.item(hold)) == (False, holds.NOT_OPEN)
    with pytest.raises(Exception, match=holds.NOT_OPEN):
        hub.engine.decide(M(hub, "amara"), hold, "approve")
    code, said = _api(hub, "amara", f"/api/items/{hold}/decide", {"outcome": "approve", "seen": seen})
    assert code >= 400 and words not in said and hub.engine.item(hold)["status"] == "open"
    code, page = _page(hub, "amara", hold)
    assert words not in page and (code == 404 or holds.NOT_OPEN in page)
    assert not (row := _row(hub, "amara", hold)) or not row["eligible"] and row["reason"] == holds.NOT_OPEN
    assert hold not in _chat(hub, "amara")
    chat = call(hub, "core", "amara", "complete_item", {"item": hold, "output": {}})   # a chat decides no approval
    assert chat["isError"] and words not in json.dumps(chat)
    assert hub.engine.item(hold)["status"] == "open"
    work = hub.engine.item(hold)["output"]["holds"]   # nor by the held work's own address, where they may hand work on
    for path in (f"/items/{work}", f"/api/items/{work}", f"/api/items/{work}/context"):
        assert words not in html.unescape(_api(hub, "amara", path)[1]), path
    # another who may sponsor the agent, and may open it, has it now: nothing of that is kept on the item
    assert _row(hub, "liam", hold)["eligible"] and hold in _chat(hub, "liam") and hub.engine.item(hold)["assignee"] == "amara"
    assert words in _page(hub, "liam", hold)[1] and not holds.waiting(hub)
    got = json.loads(_api(hub, "liam", f"/api/items/{hold}/context")[1])
    assert _api(hub, "liam", f"/api/items/{hold}/decide", {"outcome": "approve", "seen": got["seen"]})[0] == 200
    assert hub.engine.item(hold)["status"] == "done"


@pytest.mark.parametrize("how", CLOSED)
def test_with_nobody_to_decide_it_the_sponsors_see_that_it_waits_and_the_policy_owners_whose(held, monkeypatch, how):
    hub, run, hold = held
    words = _words(hub, hold)
    _close(hub, monkeypatch, how)
    assert not holds.asked(hub, hub.engine.item(hold), hub.engine.run(run["id"]))
    for who in ("amara", "jo", "sam"):
        row = _row(hub, who, hold)
        assert row and not row["eligible"] and row["reason"] == holds.NOT_OPEN and words not in json.dumps(row, default=str)
        code, page = _page(hub, who, hold)
        assert code == 200 and "waits for a decision" in page and holds.NOT_OPEN in page and words not in page
        assert words not in _api(hub, who, f"/api/items/{hold}")[1]
    assert _row(hub, "liam", hold) is None and _row(hub, "noor", hold) is None   # not in Agent sponsors
    said = "Service admin agent's work on a Parts order waits for somebody who may open it"
    assert [x.casefold() for x in holds.waiting(hub)] == [said.casefold()]
    setup = lambda who: html.unescape(App(hub, dev=True).setup_contents(M(hub, who)))  # noqa: E731
    assert holds.waiting(hub)[0] in setup("rana") and 'id="waiting-holds"' not in setup("jo")


def test_one_who_may_open_it_but_not_answer_for_the_agent_is_not_asked(held, monkeypatch):
    hub, run, hold = held
    _second_sponsor(hub)
    _close(hub, monkeypatch, "everywhere", OTHERS)
    assert holds.asked(hub, hub.engine.item(hold), hub.engine.run(run["id"])) == ["liam"]
    monkeypatch.setattr(type(hub), "reach_beyond", lambda self, actor, mid, roles=None: ["more"])
    assert holds.asked(hub, hub.engine.item(hold), hub.engine.run(run["id"])) == []
    with pytest.raises(Exception, match="for the agent.s sponsor"):
        hub.engine.decide(M(hub, "liam"), hold, "approve")
