"""Work an agent or an automation has now, in the History tab (#86): the same icon and words in both views. The List has a row on
top for each piece of it (``Hub.record_journey``'s ``going``, ``HistoryPages._history_changes``), which goes when the work ends
and is never told to a reader who may not see the work; By stage marks its line."""

import csv
import html
import io
import json
import re

import pytest

from chrome_helper import chrome_json
from conftest import M, item_for, quiet
from nova.agents.runner import run_all_local
from nova.web import assets, history_pages
from nova.web.server import App
from test_journey import _pat, _visit
from test_web import _get_with, call, server, token  # noqa: F401 - the fixture
from workshop_shapes import LAB

SPIN = 'class="jr-spin"'
TITLE = "Propose a slot"   # the scheduling agent's work on a visit


def tab(server, hub, ref, who="amara", query=""):  # noqa: F811
    code, page = call(server, "GET", f"/records/{ref}?tab=history{query}", token(hub, who))
    assert code == 200
    return page


def changes(page: str) -> str:
    return re.search(r'<section id="changes".*?</section>', page, re.S)[0]


def bodies(page: str) -> list[str]:
    """The bodies of the list's table, in the order the page gives them: a row of work going on, or a write."""
    return re.findall(r'<tbody class="(?:.*?)</tbody>', changes(page), re.S)


def going(page: str) -> list[str]:
    """The words of each row of work going on now."""
    return [words(b) for b in bodies(page) if "hist-now" in b]


def words(fragment: str) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", re.sub(r'^<tbody class="[^>]*>', "", fragment))).split())


def line(server, hub, ref, title, who="amara"):  # noqa: F811
    """The line of a piece of work in By stage, as HTML."""
    page = tab(server, hub, ref, who, "&hv=stages")
    return next(x.split("</li>", 1)[0] for x in page.split('<li class="jr-line jr-work')[1:] if title in x.split("</li>", 1)[0])


@pytest.fixture
def asked(hub):
    """A visit whose next work is the scheduling agent's: (hub, its record, the open item)."""
    run, ref = _visit(hub, upto="requested")
    hub.note_worker("scheduling-agent")
    return hub, ref, item_for(hub, run, "propose")


# ------------------------------------------------------------------------------------------------ queued, running
def test_work_in_an_agents_queue_is_a_row_on_top_with_the_icon_the_agent_and_since_when(asked, server):  # noqa: F811
    hub, ref, item = asked
    page = tab(server, hub, ref)
    (row,) = going(page)
    since = App(hub, dev=False)._at(hub.db.items.get(item)["created_at"])
    assert row.startswith(f"Since {since} ") and "Scheduling agent" in row and row.endswith(f"Queued {TITLE}")
    assert "hist-now" in bodies(page)[0] and bodies(page)[0].count(SPIN) == 1
    assert changes(page).count(SPIN) == 1 and f'data-live="/records/{ref}/changes"' in page and ">Refresh</a>" in changes(page)


def test_by_stage_has_the_icon_for_work_in_an_agents_queue_as_for_work_an_agent_is_at(asked, server):  # noqa: F811
    hub, ref, item = asked
    queued = line(server, hub, ref, TITLE)
    assert SPIN in queued and "in the queue, for Scheduling agent" in words(queued)
    hub.engine.claim(M(hub, "scheduling-agent"), item)
    taken = line(server, hub, ref, TITLE)
    assert SPIN in taken and "aw-running" in taken and "being worked on" in taken and "in the queue" not in taken


def test_work_an_agent_has_taken_says_it_is_working_on_it(asked, server):  # noqa: F811
    hub, ref, item = asked
    hub.engine.claim(M(hub, "scheduling-agent"), item)
    taken = hub.db.events.find_one({"action": "item.claimed", "data.step": "propose", "subject": f"item:{item}"})["at"]
    (got,) = hub.record_journey(M(hub, "amara"), ref)["going"]
    assert got == {"title": TITLE, "state": "running", "since": taken,
                   "by": [{"id": "scheduling-agent", "name": "Scheduling agent", "kind": "agent"}]}
    (row,) = going(tab(server, hub, ref))
    assert "Scheduling agent" in row and row.endswith(f"Working on it {TITLE}")


def test_a_job_in_the_queue_or_under_way_is_a_row_of_the_automation(hub, server):  # noqa: F811
    hub.jobs_async = True   # as under ``nova serve``: the range check is a job
    run = hub.engine.start(M(hub, "meter-feed"), "workshop-reading-review", record=_pat(hub), inputs=dict(LAB))
    ref = hub.engine.run(run["id"])["record"]
    (row,) = going(tab(server, hub, ref))
    assert "automation" in row and row.endswith("Queued Check the value against its range")
    assert " data-busy" in changes(tab(server, hub, ref)).split(">", 1)[0]
    by_stage = tab(server, hub, ref, query="&hv=stages").split('<section id="journey"', 1)[1].split("</section>", 1)[0]
    step = by_stage.split("Check the value against its range", 1)[1].split("</li>", 1)[0]
    assert SPIN in step and "in the queue" in step
    job = hub.engine.job_start(run["id"], "check")
    (row,) = going(tab(server, hub, ref))
    assert row.endswith("Working on it Check the value against its range")
    hub.engine.job_finish(job, None, RuntimeError("the check could not run"), 0)
    page = tab(server, hub, ref)   # failed: it waits for a person, and nothing turns
    assert going(page) == [] and SPIN not in changes(page) and "data-live" not in changes(page)
    by_stage = tab(server, hub, ref, query="&hv=stages").split('<section id="journey"', 1)[1].split("</section>", 1)[0]
    assert "did not go through" in by_stage and SPIN not in by_stage


def test_with_no_worker_both_views_say_that_it_waits_for_one_and_nothing_turns(asked, server):  # noqa: F811
    hub, ref, item = asked
    token_before = hub.record_journey_token(M(hub, "amara"), ref)
    hub.db.agent_workers.delete({})   # its worker is seen no more
    assert hub.record_journey_token(M(hub, "amara"), ref) != token_before   # an open page is told
    for state in ("queued", "running"):
        page = tab(server, hub, ref)
        (row,) = going(page)
        assert "Scheduling agent" in row and row.endswith(f"Waiting: no agent worker is running {TITLE}"), state
        section = changes(page)
        assert SPIN not in section and 'data-live="' in section and " data-busy" not in section.split(">", 1)[0]
        told = line(server, hub, ref, TITLE)
        assert SPIN not in told and words(told).count("Waiting: no agent worker is running") == 1
        if state == "queued":
            hub.engine.claim(M(hub, "scheduling-agent"), item)


# ------------------------------------------------------------------------------------------------ ended, or a person's
def test_when_the_agent_is_done_its_row_goes_and_the_change_it_made_is_in_the_table(asked, server):  # noqa: F811
    hub, ref, _ = asked
    before = bodies(tab(server, hub, ref))
    run_all_local(hub, log=quiet)
    page = tab(server, hub, ref)
    assert going(page) == [] and SPIN not in changes(page) and "data-live" not in changes(page)
    new = [words(b) for b in bodies(page) if b not in before]
    assert any("Scheduling agent" in b and "Requested Booked" in b for b in new)
    assert SPIN not in line(server, hub, ref, TITLE)


def test_work_an_agent_passed_to_people_has_no_icon_in_either_view(asked, server):  # noqa: F811
    hub, ref, item = asked
    agent = M(hub, "scheduling-agent")
    hub.engine.claim(agent, item)
    hub.engine.think(agent, item, 1, "No slot fits.", end="failed", model="ollama/thinker")   # its model failed: the runner hands the work over
    hub.engine.release(agent, item, "no slot fits what was asked", escalate=True)
    page = tab(server, hub, ref)
    assert going(page) == [] and SPIN not in changes(page) and "data-live" not in changes(page)
    left = line(server, hub, ref, TITLE)
    assert SPIN not in left and "to do, for" in left


def test_work_that_waits_for_a_person_is_not_going_on(hub, server):  # noqa: F811
    run, ref = _visit(hub, upto="reading")   # an assistant reads the request: no agent may
    assert hub.record_journey(M(hub, "amara"), ref)["going"] == []
    assert going(tab(server, hub, ref)) == []
    hub.engine.claim(M(hub, "noor"), item_for(hub, run, "triage"))
    assert going(tab(server, hub, ref)) == []


# ------------------------------------------------------------------------------------------------ what stays as it was
def test_the_row_stays_on_top_whatever_the_order_the_page_and_the_filters_and_is_never_counted(asked, server, monkeypatch):  # noqa: F811
    hub, ref, _ = asked
    monkeypatch.setattr(history_pages, "PAGE", 2)
    writes = len({r["group"] for r in hub.history_rows(M(hub, "amara"), ref)})
    assert writes > 2
    for query in ("", "&order=oldest", "&hp=2", "&order=oldest&hp=2"):
        page = tab(server, hub, ref, query=query)
        assert ["hist-now" in b for b in bodies(page)][:2] == [True, False], query
        assert len(going(page)) == 1 and f">{writes} entries, page " in changes(page), query
    page = tab(server, hub, ref, query="&kind=signature")
    assert len(bodies(page)) == len(going(page)) == 1 and ">0 entries." in changes(page)
    assert "Nothing in the history matches those filters." in changes(page)
    # fetched alone, it is the page asked for with its filters
    page = tab(server, hub, ref, query="&order=oldest&hp=2")
    address = html.unescape(re.search(r'data-live="([^"]*)"', changes(page))[1])
    assert address == f"/records/{ref}/changes?order=oldest&hp=2"
    assert _get_with(server, address, token(hub, "amara"))[2] == changes(page)


def test_the_export_holds_what_has_happened_and_not_what_is_going_on(asked, server):  # noqa: F811
    hub, ref, _ = asked
    sheet = call(server, "GET", f"/records/{ref}/history.csv", token(hub, "amara"))[1]
    assert len(list(csv.reader(io.StringIO(sheet)))) > 2 and TITLE not in sheet and "Queued" not in sheet


# ------------------------------------------------------------------------------------------------ who may see it
def test_a_reader_who_may_not_see_the_work_gets_no_row_and_nothing_that_tells_of_it(hub, server):  # noqa: F811
    run, ref = _visit(hub, upto="in-progress")
    hub.engine.complete(M(hub, "amara"), item_for(hub, run, "end"), {"transcript": "x" * 50, "visit_type": "minor", "minutes": 10})
    draft = hub.engine.item(item_for(hub, run, "draft"))
    title = hub.engine.step_of(draft)[2].title
    hub.note_worker("scribe-agent")
    assert any("Scribe agent" in g and title in g for g in going(tab(server, hub, ref)))
    for state in ("queued", "running"):
        page = changes(tab(server, hub, ref, "jo"))   # the desk reads the visit, not what is written of it
        assert title not in page and "Scribe agent" not in page and SPIN not in page
        assert "hist-now" not in page and "data-live" not in page and "going on" not in page, state
        assert all(g["title"] != title for g in hub.record_journey(M(hub, "jo"), ref)["going"])
        if state == "queued":
            hub.engine.claim(M(hub, "scribe-agent"), draft["id"])


# ------------------------------------------------------------------------------------------------ kept current
def test_the_list_is_fetched_alone_and_answers_304_until_what_it_tells_changes(asked, server):  # noqa: F811
    hub, ref, item = asked
    tok, agent = token(hub, "amara"), M(hub, "scheduling-agent")
    code, head, frag = _get_with(server, f"/records/{ref}/changes", tok)
    assert code == 200 and frag == changes(tab(server, hub, ref))   # the very section the page carries
    tag = head["ETag"]
    assert _get_with(server, f"/records/{ref}/changes", tok, {"If-None-Match": tag})[0] == 304
    hub.engine.claim(agent, item)
    code, head, frag = _get_with(server, f"/records/{ref}/changes", tok, {"If-None-Match": tag})
    assert code == 200 and head["ETag"] != tag and "Working on it" in frag
    tag, journey = head["ETag"], _get_with(server, f"/records/{ref}/journey", tok)[1]["ETag"]
    hub.engine.think(agent, item, 1, "Tuesday is free. ", model="ollama/thinker")   # the list shows no thinking: nothing new for it
    assert _get_with(server, f"/records/{ref}/changes", tok, {"If-None-Match": tag})[0] == 304
    assert _get_with(server, f"/records/{ref}/journey", tok, {"If-None-Match": journey})[0] == 200
    assert _get_with(server, f"/records/{ref.split('/')[0]}/nothing-here/changes", tok)[0] == 404


def test_the_list_alone_is_refused_as_its_page_is(hub, server):  # noqa: F811
    run = hub.engine.start(M(hub, "meter-feed"), "workshop-reading-review", record=_pat(hub), inputs=dict(LAB))
    ref = hub.engine.run(run["id"])["record"]
    assert _get_with(server, f"/records/{ref}/changes", token(hub, "amara"))[0] == 200
    assert _get_with(server, f"/records/{ref}/changes", token(hub, "jo"))[0] == 403   # jo reads no service records
    had = '"' + hub.record_journey_token(M(hub, "jo"), ref, thinking=False) + '"'   # nor is told that nothing changed
    assert _get_with(server, f"/records/{ref}/changes", token(hub, "jo"), {"If-None-Match": had})[0] == 403


@pytest.mark.integration   # a browser
def test_the_row_goes_and_the_change_comes_without_a_reload(asked, server):  # noqa: F811
    """The page's script, in headless Chrome, over the record's own page: ``fetch`` answers as the server did while the agent
    took the work and when it was done. A difference the reader opened stays open, and only that one."""
    hub, ref, item = asked
    amara, agent, tok = M(hub, "amara"), M(hub, "scheduling-agent"), token(hub, "amara")
    path = f"/records/{ref}/changes"
    long = "The fan is loud when the shop is cold. " * 6
    for said in (long, long.replace("fan", "pump"), long.replace("fan", "belt")):
        hub.update_record(amara, ref, {"reasonCode": [{"text": said}]})
    before = tab(server, hub, ref)
    assert changes(before).count('class="diff hist-diff"') >= 2
    hub.engine.claim(agent, item)
    taken = _get_with(server, path, tok)
    run_all_local(hub, log=quiet)
    done = _get_with(server, path, tok)
    assert "hist-now" in taken[2] and "hist-now" not in done[2] and "Booked" in done[2]
    answers = [[r[1]["ETag"], r[2]] for r in (taken, done)]
    main = re.search(r"<main[^>]*>.*</main>", before, re.S)[0]
    stub = ("const ANSWERS=" + json.dumps(answers).replace("</", "<\\/") + ";window.asked=0;"
            f"window.fetch=(u,o)=>{{if(String(u)!=={json.dumps(path)})return new Promise(()=>{{}});"
            "const [tag,body]=ANSWERS[Math.min(asked++,1)];"
            "return Promise.resolve({status:200,ok:true,headers:new Headers({ETag:tag}),text:()=>Promise.resolve(body)});};")
    look = ("const now=()=>{const t=document.querySelector('.hist-now');return t&&t.textContent;},all=(s)=>[...document.querySelectorAll(s)];"
            "const said=()=>all('[role=status]').map((x)=>x.textContent).join(' ');"
            "all('.hist-diff')[0].open=true;const seen=[now()],heard=[];"
            "const until=(n)=>{if(asked>=n)return Promise.resolve();return new Promise((go)=>setTimeout(()=>until(n).then(go),100));};"
            "const settle=()=>new Promise((go)=>setTimeout(go,50));"
            "(async()=>{for(const n of [1,2]){await until(n);await settle();seen.push(now());heard.push(said());}"
            "await new Promise((go)=>setTimeout(go,60000));"
            "document.getElementById('out').textContent=JSON.stringify({seen,heard,asked,open:all('.hist-diff').map((d)=>d.open),"
            "spin:all('#changes .jr-spin').length,table:document.querySelector('.history-table').textContent});})();")
    got = chrome_json(doc="<!doctype html><meta charset=utf-8><body>" + main + "<pre id=out></pre>"
                      f"<script>{stub}</script><script>{assets.JS}</script>"
                      "<script>window.addEventListener('load',()=>{" + look + "});</script>")
    assert "Queued" in got["seen"][0] and "Working on it" in got["seen"][1] and got["seen"][2] is None
    assert got["spin"] == 0 and "Booked" in got["table"] and got["asked"] == 2   # settled: it stops asking
    assert "Updated: Since" in got["heard"][0] and "Working on it" in got["heard"][0] and "Booked" in got["heard"][1]
    assert "Taken out" not in " ".join(got["heard"])
    assert sum(got["open"]) == 1 and len(got["open"]) >= 2
