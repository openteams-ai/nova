"""An agent's page shows its work queue, kept current, and the list of members how much each agent has (#87)."""

import re

import pytest

from chrome_helper import chrome_tab
from conftest import M, item_for
from test_agent_queue import AGENT, asked, questions  # noqa: F401 - fixtures
from test_agent_work_pages import UNTIL, get, part, served  # noqa: F401 - a fixture
from test_journey import _visit
from test_record_head import ask, words
from test_web import token


def section(hub, who="amara", agent=AGENT):
    return part(ask(hub, "GET", f"/team/{agent}", who=who)[2], "queue")


def test_the_page_says_whether_its_worker_runs_then_what_it_is_at_what_waits_and_what_it_passed_on(asked):  # noqa: F811
    hub, (first, second, third), ref = asked
    idle = words(section(hub))
    assert "Its work does not move. No worker has ever been seen" in idle and "Working on now 0 Nothing." in idle
    agent = M(hub, AGENT)
    hub.note_worker(AGENT)
    hub.engine.claim(agent, first)
    hub.engine.claim(agent, second)
    hub.engine.release(agent, second, "no slot fits what was asked", escalate=True)
    got = section(hub)
    said = words(got)
    assert "Its worker is running (in this server)." in said
    at = [said.index(w) for w in ("Working on now 1", "Waiting 1", "Passed to people 1", "no slot fits what was asked")]
    assert at == sorted(at) and got.count('class="jr-spin"') == 2 and " data-busy" in got.split(">", 1)[0]
    assert f"tab=work#work-{first}" in got and "Propose a slot" in said


def test_what_it_could_not_do_is_apart_from_what_it_passed_on(asked):  # noqa: F811
    hub, (first, second, _), _ = asked
    agent = M(hub, AGENT)
    for iid, why, failed in ((first, "the model gave no answer", True), (second, "no slot fits what was asked", False)):
        hub.engine.claim(agent, iid)
        hub.engine.release(agent, iid, why, escalate=True, failed=failed)
    said = words(section(hub))
    at = [said.index(w) for w in ("Failed 1", "the model gave no answer", "Passed to people 1", "no slot fits what was asked")]
    assert at == sorted(at)
    assert "1 waiting, 1 failed, 1 passed to people</a>" in ask(hub, "GET", "/team")[2]


def test_what_a_reader_may_not_see_is_a_number_and_names_nothing(hub):
    run, ref = _visit(hub, upto="in-progress")
    hub.engine.complete(M(hub, "amara"), item_for(hub, run, "end"), {"transcript": "x" * 50, "visit_type": "minor", "minutes": 10})
    title = hub.engine.step_of(hub.engine.item(item_for(hub, run, "draft")))[2].title
    assert title in section(hub, agent="scribe-agent")
    theirs = section(hub, "jo", "scribe-agent")
    n = hub.agent_queue(M(hub, "jo"), "scribe-agent")["hidden"]
    assert n and f"{n} more you may not see." in words(theirs) and title not in theirs and ref not in theirs


def test_a_question_links_to_its_thread(questions):  # noqa: F811
    hub, at, (one, _) = questions
    got = section(hub, "rana", "scribe-agent")
    assert words(got).count(f"A question from {M(hub, 'rana')['name']}") == 2 and f'#{one["anchor"]}"' in got and "Visitors" in got


def test_the_section_alone_is_the_page_s_own_and_a_304_until_there_is_news(asked):  # noqa: F811
    hub, (first, *_), _ = asked
    key = token(hub, "amara")
    code, tag, alone = get(hub, f"/team/{AGENT}/queue", key=key)
    assert code == 200 and alone == section(hub)
    assert get(hub, f"/team/{AGENT}/queue", key=key, **{"if-none-match": get(hub, f"/team/{AGENT}/queue", key=key)[1]})[0] == 304
    hub.engine.claim(M(hub, AGENT), first)
    assert get(hub, f"/team/{AGENT}/queue", key=key, **{"if-none-match": tag})[0] == 200
    assert get(hub, "/team/amara/queue")[0] == 404


def test_a_question_being_answered_is_news(questions):  # noqa: F811
    hub, _, (one, _) = questions
    key = token(hub, "rana")
    tag = get(hub, "/team/scribe-agent/queue", key=key)[1]
    hub._live.mentions.context(M(hub, "scribe-agent"), one["id"])
    assert get(hub, "/team/scribe-agent/queue", key=key, **{"if-none-match": tag})[0] == 200


def test_an_agent_with_no_skills_has_no_empty_place_for_them(hub):
    hub.db.members.set(AGENT, {"profile": {**M(hub, AGENT)["profile"], "skills": []}})
    row = next(x for x in re.findall(r"<tr>.*?</tr>", ask(hub, "GET", "/team")[2], re.S) if f"Member/{AGENT}" in x)
    assert "max risk" in row and "· </td>" not in row and " · ·" not in row


def test_the_list_of_members_says_how_much_each_agent_has_and_leads_to_it(asked):  # noqa: F811
    hub, (first, second, _), _ = asked
    agent = M(hub, AGENT)
    hub.engine.claim(agent, first)
    hub.engine.claim(agent, second)
    hub.engine.release(agent, second, "no slot fits what was asked", escalate=True)
    team = ask(hub, "GET", "/team")[2]
    assert f'<a href="/records/Member/{AGENT}#queue">1 running, 1 waiting, 1 passed to people</a>' in team
    assert "#queue" not in re.search(r"<h2>People</h2>.*?</table>", team, re.S)[0]


@pytest.mark.integration   # a browser
def test_new_work_shows_in_an_open_page(hub, served):  # noqa: F811
    with chrome_tab(f"{served(hub)}/team/{AGENT}", cookie=("nova_as", "amara"), window=(1280, 900)) as (_, _, run):
        assert "Waiting 0" in run("document.querySelector('#queue').textContent.replace(/\\s+/g, ' ')")
        _visit(hub, upto="requested")
        said = run(UNTIL % ("document.querySelector('#queue .aq-rows')", "#queue"))
        assert "Waiting 1" in said and "Propose a slot" in said


@pytest.mark.parametrize("who", ["amara", "jo"])
def test_anyone_who_may_open_the_agent_s_page_sees_its_queue(asked, who):  # noqa: F811
    page = ask(asked[0], "GET", f"/team/{AGENT}", who=who)[2]
    assert part(page, "queue") and 'class="member-work"' not in page   # in place of the list every other member has
    assert 'id="queue"' not in ask(asked[0], "GET", "/team/noor", who=who)[2]
