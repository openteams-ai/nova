"""The one mark of work an agent has (#86): an icon and always words, the same on every page (``web/holder.py``,
``agent_work_mark``), and the state it shows (``agent_workers.work_state``, ``Hub.agent_work_state``)."""

import html
import re

import pytest

from conftest import M, item_for
from nova.agent_workers import work_state
from nova.web import assets
from nova.web.holder import agent_work_mark, live_attrs, work_words
from nova.web.server import App
from test_journey import _visit
from test_web import _contrast, _theme_tokens

SPIN = 'class="jr-spin"'
STATES = {"queued": "Queued for the Parts agent", "running": "The Parts agent is working on it", "done": "Done by the Parts agent",
          "passed": "Passed to people: no part fits", "failed": "The Parts agent could not do it: no part fits",
          "no-worker": "Waiting: no agent worker is running"}


def words(fragment: str) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", fragment)).split())


# ------------------------------------------------------------------------------------------------ the mark, in plain words
@pytest.mark.parametrize("state", STATES)
def test_every_state_is_an_icon_and_words_and_only_work_going_on_turns(state):
    why = "no part fits." if state in ("passed", "failed") else ""
    got = agent_work_mark(state, "Parts agent", why=why)
    assert words(got) == STATES[state] and f'class="aw-mark aw-{state}"' in got
    assert got.count('aria-hidden="true"') == 1                                    # the icon is no one's only sign of it
    assert (SPIN in got) == (state in ("queued", "running")) and ("<svg" in got) != (SPIN in got)
    small = agent_work_mark(state, "Parts agent", why=why, compact=True)
    assert f'title="{html.escape(STATES[state])}"' in small and f'<span class="visually-hidden">{html.escape(STATES[state])}</span>' in small


def test_an_agent_whose_name_does_not_say_what_it_is_is_named_alone_and_a_long_reason_is_cut():
    assert work_words("running", "Iris") == "Iris is working on it" and work_words("queued") == "Queued"
    assert work_words("no-worker", "Parts agent", "it cannot work now") == "Waiting: the Parts agent cannot work now"
    long = work_words("passed", "Parts agent", "the shelf is empty and " * 20)
    assert long.endswith("…") and len(long) < 200
    assert "&lt;b&gt;" in agent_work_mark("failed", "Parts agent", why="<b>no</b>")


def test_a_part_of_a_page_asks_again_only_while_a_mark_in_it_may_change():
    url = "/records/Visit/v1/strip?at=1&x=2"
    said = {s: live_attrs(agent_work_mark(s, "Parts agent"), url) for s in STATES}
    assert said["queued"] == said["running"] == ' data-live="/records/Visit/v1/strip?at=1&amp;x=2" data-busy'
    assert said["no-worker"] == ' data-live="/records/Visit/v1/strip?at=1&amp;x=2"'
    assert said["done"] == said["passed"] == said["failed"] == ""


def test_nothing_turns_for_a_reader_who_asked_for_less_motion():
    assert re.search(r"@media \(prefers-reduced-motion:reduce\)\{\.jr-spin\{animation:none\}\}", assets.CSS)


def test_the_mark_in_history_reads_on_its_ground_in_both_themes_and_wraps_where_there_is_little_room():
    rule = re.search(r"\.hist-now \.aw-mark\{([^}]*)\}", assets.CSS)[1]
    colour, going = re.search(r"color:var\(--([\w-]+)\)", rule)[1], re.search(r"\.jr-think\.going>summary\{color:var\(--([\w-]+)\)", assets.CSS)[1]
    assert "white-space:normal" in rule
    assert all(_contrast(tokens, c, "sunken") >= 4.5 for tokens in _theme_tokens().values() for c in (colour, going))


# ------------------------------------------------------------------------------------------------ the state
def test_the_state_of_a_piece_of_work_is_the_first_that_holds():
    def state(status, **kw):
        got = work_state(status, **kw)
        return got and (got["state"], got["agent"], got["why"])
    runs, none, off = lambda a: None, lambda a: "", lambda a: "it cannot work now"
    assert state("open", queue=["a"], halted=runs) == ("queued", "a", "")
    assert state("claimed", taken="a", halted=runs) == ("running", "a", "")
    assert state("done", taken="a", halted=none) == ("done", "a", "")
    assert state("open", queue=["a"], halted=none) == state("claimed", taken="a", halted=none) == ("no-worker", "a", "")
    assert state("open", queue=["a"], halted=off) == ("no-worker", "a", "it cannot work now")
    assert state("open", queue=["a", "b"], halted=lambda a: None if a == "b" else "") == ("queued", "b", "")   # one that runs will do
    assert state("open", passed=("a", "no part fits"), halted=none) == ("passed", "a", "no part fits")
    assert state("open", passed=("a", "no part fits"), broke=True) == ("failed", "a", "no part fits")
    assert [state(s, queue=["a"]) for s in ("cancelled", "held", "waiting")] == [None, None, None]
    assert state("open") is state("done") is None                                                              # people's


@pytest.fixture
def asked(hub):
    run, ref = _visit(hub, upto="requested")
    return hub, ref, item_for(hub, run, "propose")


def test_the_state_is_read_from_the_item_its_queue_and_its_agent_s_worker(asked):
    hub, _, iid = asked
    now = lambda: (hub.agent_work_state(hub.db.items.get(iid)) or {}).get("state")   # noqa: E731
    agent = M(hub, "scheduling-agent")
    assert now() == "no-worker"
    hub.note_worker(agent["id"])
    assert now() == "queued"
    hub.engine.claim(agent, iid)
    assert now() == "running"


@pytest.mark.parametrize("end, state", [("failed", "failed"), ("looped", "failed"), ("escalated", "passed")])
def test_work_an_agent_gave_to_people_says_whether_it_could_not_or_would_not_and_why(asked, end, state):
    hub, _, iid = asked
    agent = M(hub, "scheduling-agent")
    hub.engine.claim(agent, iid)
    hub.engine.think(agent, iid, 1, "No slot fits.", end=end, model="ollama/thinker")
    hub.engine.release(agent, iid, "no slot fits what was asked", escalate=True)
    assert hub.agent_work_state(hub.db.items.get(iid)) == {"state": state, "agent": "scheduling-agent", "why": "no slot fits what was asked"}
    hub.engine.ask_agent_again(M(hub, "jo"), iid, "Try the week after")   # asked again by a person, the agent has it again
    hub.note_worker("scheduling-agent")
    assert hub.agent_work_state(hub.db.items.get(iid))["state"] == "queued"


def test_the_card_of_work_whose_model_gave_no_answer_says_that_the_agent_could_not_do_it(asked):
    hub, _, iid = asked
    agent = M(hub, "scheduling-agent")
    for failed, said in ((False, "passed this to people"), (True, "could not do this")):
        hub.engine.claim(agent, iid)
        hub.engine.release(agent, iid, "why", escalate=True, failed=failed)
        assert f"The {agent['name']} {said}: why" in re.sub(r"<[^>]+>", "", App(hub)._passed_up_html(M(hub, "jo"), hub.db.items.get(iid)))
        hub.engine.ask_agent_again(M(hub, "jo"), iid, "Try once more")


def test_work_that_waits_for_a_person_has_no_mark(hub):
    run, _ = _visit(hub, upto="reading")
    item = hub.db.items.get(item_for(hub, run, "triage"))
    assert hub.agent_work_state(item) is None and App(hub).work_mark(item) == ""
    hub.engine.claim(M(hub, "noor"), item["id"])
    assert hub.agent_work_state(hub.db.items.get(item["id"])) is None


@pytest.mark.parametrize("name, said", [("Helper agents", "the Helper agents"), ("Review agent", "the Review agent"), ("Reviewers", "the Reviewers agent")])
def test_a_wait_for_a_group_of_agents_says_agent_once(hub, monkeypatch, name, said):
    app = App(hub)
    monkeypatch.setattr(app, "_agent_holders", lambda role: [{"kind": "agent"}])
    monkeypatch.setattr(app, "_holder_role", lambda role: name)
    assert app._agent_of_role("helper-agent") == said
