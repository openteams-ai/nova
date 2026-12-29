"""A state with several pieces of work: the record moves on only when all of it is done, the work side by side shows on
the record's page with who holds each piece and its button, History names the people a task done once per person is
with, and the holder of the state's first task picks the people for the work that follows."""

from conftest import item_for, set_access

from test_core_is_neutral import yard  # noqa: F401  (the boatyard, built once)

SIDE = '''id = "side"
title = "Side by side"
record = "Holder"
[[input]]
name = "who"
type = "list"
[start]
to = "look"
[[state]]
id = "look"
[[state.work]]
id = "survey"
title = "Survey the boat"
kind = "task"
[[state.work.fields]]
name = "done"
type = "boolean"
[[state.work]]
id = "quote"
title = "Quote the work"
kind = "task"
[[state.work.fields]]
name = "done"
type = "boolean"
[[edge]]
id = "on"
from = "look"
to = "agree"
[[state]]
id = "agree"
[[state.work]]
id = "sign"
title = "Sign it off"
kind = "task"
[[state.work.fields]]
name = "done"
type = "boolean"
[[edge]]
id = "fin"
from = "agree"
to = "done"
[[state]]
id = "done"
terminal = true
'''


def _start(hub, source=SIDE, who=None, taken_by=None):
    """The workflow ``source`` is approved, the dock office may start it, and the yard leads take the exits of the states
    whose work they held (``taken_by``: a state's groups, instead), and it is started on a boat's holder."""
    una, finn, mel = hub.member("una"), hub.member("finn"), hub.member("mel")
    wid = source.split('"')[1]
    p = hub.propose_workflow(una, source, "side by side")
    hub.approve_workflow(finn, wid, p["version"])
    taken_by = {"look": "yard-lead", "agree": "yard-lead"} if taken_by is None else taken_by
    edges = (hub.workflow(wid)[0].shape or {}).get("edges", [])
    exits = {e["id"]: ([taken_by[e["from"]]] if isinstance(taken_by[e["from"]], str) else taken_by[e["from"]])
             for e in edges if e.get("from") in taken_by}
    set_access(hub, wid, start=["dock-office"], exits=exits, by="una", approved_by="finn")
    holder = hub.records.search("Holder", limit=1)[0]["id"]
    run = hub.engine.start(mel, wid, record=f"Holder/{holder}", inputs={"who": who or []})
    return run, holder


def test_the_first_of_two_tasks_finished_leaves_the_record_where_it_is(yard):  # noqa: F811
    hub, _ = yard
    una, finn = hub.member("una"), hub.member("finn")
    run, _holder = _start(hub)
    first, second = item_for(hub, run, "survey"), item_for(hub, run, "quote")
    assert hub.engine.run(run["id"])["at"] == "look"
    hub.engine.complete(una, first, {"done": True})
    assert hub.engine.run(run["id"])["at"] == "look"   # the quote is still to do
    assert not hub.db.items.find_one({"run_id": run["id"], "step_id": "sign"})
    hub.engine.complete(finn, second, {"done": True})
    assert hub.engine.run(run["id"])["at"] == "agree" and item_for(hub, run, "sign")


def test_the_record_page_lists_each_piece_of_work_side_by_side_with_its_holder_and_button(yard):  # noqa: F811
    from nova.web.server import App
    hub, ids = yard
    una = hub.member("una")
    run, holder = _start(hub)
    quote = item_for(hub, run, "quote")
    app = App(hub, dev=True)
    page = app.handle("GET", f"/records/Holder/{holder}", {"cookie": "nova_as=una", "sec-fetch-site": "same-origin"}, b"")[2].decode()
    assert "Work going on side by side" in page and "Survey the boat" in page and "Quote the work" in page
    assert page.count('class="rw-kid"') == 2 and "to do" in page
    assert f"/items/{item_for(hub, run, 'survey')}/answer" in page and f"/items/{quote}/answer" in page
    hub.engine.complete(una, quote, {"done": True})
    page = app.handle("GET", f"/records/Holder/{holder}", {"cookie": "nova_as=una", "sec-fetch-site": "same-origin"}, b"")[2].decode()
    assert "done" in page.split("Work going on side by side")[1]


def test_waiting_on_counts_only_the_work_of_the_state_the_record_is_in(yard):  # noqa: F811
    hub, _ = yard
    una, finn = hub.member("una"), hub.member("finn")
    run, _holder = _start(hub)
    top = hub.engine.run(run["id"])["item"]
    assert hub.engine.item(top)["waiting"] == "waiting on 2 of 2"
    hub.engine.complete(una, item_for(hub, run, "survey"), {"done": True})
    assert hub.engine.item(top)["waiting"] == "waiting on 1 of 2"
    hub.engine.complete(finn, item_for(hub, run, "quote"), {"done": True})
    assert hub.engine.item(top)["wave"] == []   # the finished pair is no part of the next state's wave


def test_the_holder_of_the_first_task_picks_the_people_for_the_work_that_follows(yard):  # noqa: F811
    hub, _ = yard
    una, finn = hub.member("una"), hub.member("finn")
    run, _holder = _start(hub)
    survey, quote = item_for(hub, run, "survey"), item_for(hub, run, "quote")
    eng = hub.engine
    run_now = eng.run(run["id"])
    asked = lambda sid, iid: [n["key"] for n in eng.assignments_needed(run_now, eng.step_of(eng.item(iid))[2], "", una)]  # noqa: E731
    assert asked("survey", survey) == ["side/sign"]    # the first task asks, though the quote is still open
    assert asked("quote", quote) == []                 # no other piece of the state's work asks anyone
    eng.complete(una, survey, {"done": True}, assign={"side/sign": "finn"})
    eng.complete(finn, quote, {"done": True})                      # the last one finished asks nobody
    assert eng.item(item_for(hub, run, "sign"))["assignee"] == "finn"


def test_history_names_the_people_a_task_done_once_per_person_is_with(yard):  # noqa: F811
    hub, _ = yard
    source = SIDE.replace('[[state.work]]\nid = "quote"', '[[state.work]]\nid = "quote"\nfor_each = "{{input.who}}"')
    source = source.replace('id = "side"', 'id = "side-each"')
    run, holder = _start(hub, source, who=["una", "finn"])
    lines = [ln for st in hub.record_journey(hub.member("una"), f"Holder/{holder}")["stages"] for ln in st["lines"]
             if ln["kind"] == "work" and ln["title"] == "Quote the work"]
    assert [[p["name"] for p in ln["people"]] for ln in lines] == [["Una Falk", "Finn Corkum"]]
    assert (lines[0]["still"], lines[0]["of"]) == (2, 2) and lines[0]["status"] == "open"
    from nova.web.server import App
    said = App(hub, dev=True)._work_html(lines[0])
    assert "for Una Falk and Finn Corkum (2 of 2 still to do)" in said and "no one has taken it" not in said


def test_the_first_task_a_person_holds_asks_when_the_first_is_withdrawn_and_the_last_when_an_agent_may_take_the_work(yard):  # noqa: F811
    """Where the state's first task does not apply (its condition does not hold), the holder of the first piece a person
    holds picks the people for the work that follows: it does not fall to the role. Where an agent may take the state's
    work too, no piece is a person's alone, and the one that finishes the state's work asks."""
    hub, _ = yard
    eng, una = hub.engine, hub.member("una")
    withdrawn = SIDE.replace('id = "side"', 'id = "side-rush"').replace(
        '[[input]]\nname = "who"', '[[input]]\nname = "rush"\ntype = "boolean"\n[[input]]\nname = "who"').replace(
        'id = "survey"\ntitle = "Survey the boat"\nkind = "task"', 'id = "survey"\ntitle = "Survey the boat"\nkind = "task"\nwhen = "input.rush == true"')
    una_run, _holder = _start(hub, withdrawn)
    run_now = eng.run(una_run["id"])
    assert run_now["steps"]["survey"]["state"] == "skipped"
    quote = item_for(hub, una_run, "quote")
    assert [n["key"] for n in eng.assignments_needed(run_now, eng.step_of(eng.item(quote))[2], "", una)] == ["side-rush/sign"]
    by_agent = SIDE.replace('id = "side"', 'id = "side-agent"').replace(
        'id = "survey"\ntitle = "Survey the boat"\nkind = "task"',
        'id = "survey"\ntitle = "Survey the boat"\nkind = "task"\nskill = "job-estimate"\nrisk = "low"')
    # Who takes work is now the groups that take the exits out of its state, the same for every piece of it: the shipwrights
    # (an agent among them) take the exit with the yard leads, so a piece of the state's work is no person's alone.
    run, _holder = _start(hub, by_agent, taken_by={"look": ["yard-lead", "shipwright"], "agree": "yard-lead"})
    survey_step = hub.workflow("side-agent")[0].step("survey")
    assert {m["kind"] for m in hub.step_holders(survey_step)} == {"person", "agent"}
    run_now, survey, quote = eng.run(run["id"]), item_for(hub, run, "survey"), item_for(hub, run, "quote")
    quote_step = eng.step_of(eng.item(quote))[2]
    assert eng.assignments_needed(run_now, quote_step, "", una) == []       # no piece is a person's: none asks while the other is open
    eng.complete(una, survey, {"done": True})
    run_now = eng.run(run["id"])
    assert [n["key"] for n in eng.assignments_needed(run_now, quote_step, "", una)] == ["side-agent/sign"]   # the last piece asks


def test_work_once_per_person_names_only_the_holders_the_reader_may_see(yard, monkeypatch):  # noqa: F811
    """What the record's page lists side by side counts a piece the reader may not see; History and "Waiting now" on the
    page of the record the work is about count it too, and name nobody for it."""
    from nova import visibility
    from nova.web.server import App
    hub, _ = yard
    source = SIDE.replace('[[state.work]]\nid = "quote"', '[[state.work]]\nid = "quote"\nfor_each = "{{input.who}}"')
    source = source.replace('id = "side"', 'id = "side-seen"')
    run, holder = _start(hub, source, who=["una", "finn"])
    monkeypatch.setattr(visibility, "may_see_item",
                        lambda hub, me, item, run, reach=None: item.get("assignee") != "finn")
    app = App(hub, dev=True)
    lines = [ln for st in hub.record_journey(hub.member("una"), f"Holder/{holder}")["stages"] for ln in st["lines"]
             if ln["kind"] == "work" and ln["title"] == "Quote the work"]
    assert [[p["name"] for p in ln["people"]] for ln in lines] == [["Una Falk"]] and lines[0]["unseen"] == 1
    said = app._work_html(lines[0])
    assert "Una Falk and 1 piece of work you may not see (2 of 2 still to do)" in said and "Finn" not in said
    monkeypatch.setattr(app, "open_runs", lambda me, ref: [(hub.engine.run(run["id"]), hub.workflow("side-seen")[0])])
    card = app.waiting_now(hub.member("una"), "Holder/another")   # the page of the record it is about
    assert "2 of 2 still to do" in card and "1 piece of work you may not see" in card and "Finn Corkum" not in card


def test_a_wait_stopped_with_its_work_says_so_in_history(yard):  # noqa: F811
    from nova.web.server import App
    hub, _ = yard
    app = App(hub, dev=True)
    ln = {"status": "cancelled", "what": "wait", "title": "Hold for the haul-out", "by": None}
    assert "stopped with its work" in app._work_html(ln) and "not done" not in app._work_html(ln)
    assert "not done: its work was stopped" in app._work_html({**ln, "what": "task"})


GOES_ROUND = '''id = "goes-round-yard"
title = "Goes round"
record = "Holder"
[start]
to = "drafting"
[[state]]
id = "drafting"
[[state.work]]
id = "write"
kind = "task"
[[state.work.fields]]
name = "done"
type = "boolean"
[[edge]]
id = "written"
from = "drafting"
to = "checking"
[[state]]
id = "checking"
[[state.work]]
id = "check"
kind = "task"
[[state.work.fields]]
name = "done"
type = "boolean"
[[edge]]
id = "checked"
from = "checking"
to = "review"
[[state]]
id = "review"
[[state.work]]
id = "decide"
kind = "gate"
meaning = "I decided"
[[edge]]
id = "approve"
from = "review"
to = "done"
[[edge]]
id = "send-back"
from = "review"
to = "checking"
[[state]]
id = "done"
terminal = true
'''


def test_a_pick_held_for_work_is_dropped_when_the_run_goes_round(yard):  # noqa: F811
    """A pick made early stays on the run until its work starts. A run that goes round again sets that work going
    afresh: the person who sent it back chooses again, the old pick is not used."""
    hub, _ = yard
    una = hub.member("una")
    run, _holder = _start(hub, GOES_ROUND, taken_by={s: "yard-lead" for s in ("drafting", "checking", "review")})
    eng = hub.engine
    eng.complete(una, item_for(hub, run, "write"), {"done": True})
    hub.db.runs.set(run["id"], {"picks": {"goes-round-yard/check": "finn"}})   # held from an earlier pass
    eng.complete(una, item_for(hub, run, "check"), {"done": True})
    eng.decide(una, item_for(hub, run, "decide"), "send-back", "")
    again = eng.run(run["id"])
    assert again["at"] == "checking" and len(again["laps"]) == 1
    assert not (again.get("picks") or {}).get("goes-round-yard/check")
    assert not eng.item(item_for(hub, run, "check")).get("assignee")   # not finn: nobody has chosen this time
