"""A screen an automation shows, and one a condition chooses (issue #592, phase 4): after a task is finished a job's lessons are asked,
of whoever finished it when they are there, else as one piece of work of one named person; it is filled in as an edit of theirs.

Walked on the invented boatyard of ``gates_yard``, as ``test_screens_on_moves.py`` is."""
import json
import re

import pytest

from conftest import M, notices_told
from gates_yard import a_yard, job_type
from nova import screens, shown, workflows
from nova.hub import Denied, Invalid
from nova.workflows import DefinitionError
from test_gates_asked import do as gates_do
from test_gates_asked import stored, the_item, use, version
from test_screens_on_moves import BIG, BIG_OFF, SIGN_OFF, dialog, flow, job, names, opened, parsed, refused, the_yard, to_checking, view
from test_web import call, follow, server, token  # noqa: F401 - server is a fixture

LESSONS = {"id": "yard-lessons", "title": "Lessons", "tab": [{"label": "Time", "fields": ["hours", "slip_note"]}, {"label": "Boat", "fields": ["paint", "rate"]}]}
BIG_LESSONS = {"id": "yard-big-lessons", "title": "Big lessons", "tab": [{"fields": ["helpers"]}]}
HOURS = [{"when": "record.hours > 8", "screen": "long"}, {"screen": "sign-off"}]


def asks(aid="ask", screen="lessons", **more):
    params = {"screen": screen, **{k: more.pop(k) for k in ("to", "say", "ref", "skill") if k in more}}
    return {"id": aid, "title": "Ask what was learned", "action": "screen.show", "params": params, **more}


def showing(*does, on="finish", **over):
    """The yard's job, whose way out ``on`` shows a screen once it is taken."""
    doc = flow(passes="", **over)
    next(e for e in doc["edge"] if e["id"] == on)["do"] = list(does or [asks(to="mel", say="For the next one.")])
    return doc


def shared(**over):
    return job(**over) | {"screens": {"sign-off": "yard-sign-off", "lessons": "yard-lessons"},
                          "screen": [{"id": "findings", "tab": [{"fields": ["insured"]}]}, {"id": "long", "tab": [{"fields": ["due", "helpers"]}]},
                                     {"id": "money", "tab": [{"fields": ["rate"]}]}]}


@pytest.fixture
def hub(tmp_path_factory, monkeypatch):
    big = {**BIG, "screens": {"sign-off": "yard-big-off", "lessons": "yard-big-lessons"}}
    return a_yard(tmp_path_factory.getbasetemp() / "shown-screens", monkeypatch, key="shown-screens", job=shared(), flow=showing(), edit=the_yard,
                  files={"types/BigJob.json": big, "screens/yard-sign-off.json": SIGN_OFF, "screens/yard-big-off.json": BIG_OFF,
                         "screens/yard-lessons.json": LESSONS, "screens/yard-big-lessons.json": BIG_LESSONS})


def do(hub, who, ref, outcome=None, **output):
    """The open piece of the job's own work, done: a screen that was shown is work beside it."""
    step = {"asked": "ask-for", "checking": "check", "working": "work"}[stored(hub, ref)["stage"]]
    return gates_do(hub, who, ref, outcome, step, **output)


def to_working(hub, rtype="Job", **data):
    ref = to_checking(hub, rtype, **{"due": "2027-03-01", **data})
    do(hub, "bo", ref, "pass")
    assert stored(hub, ref)["stage"] == "working"
    return ref


def asked(hub, ref=None) -> list[dict]:
    """The work of the screens shown, still open, as (who has it, which screen)."""
    runs = {r["id"]: r for r in hub.db.runs.find({"workflow_id": shown.SCREEN_WORKFLOW, **({"record": ref} if ref else {})})}
    return [{**i, "screen": shown.said(runs[i["run_id"]])["screen"]} for i in hub.db.items.find(
        {"run_id": {"$in": list(runs)}, "kind": "task", "status": {"$in": ["open", "claimed"]}}, sort="n")]


def notices(hub, who) -> list[str]:
    """What they were told of a screen that waits for them."""
    runs = [r["id"] for r in hub.db.runs.find({"workflow_id": shown.SCREEN_WORKFLOW})]
    return [i["title"] for i in notices_told(hub, {"run_id": {"$in": runs}, "kind": "notice", "assignee": who})]


def told(hub, ref) -> list[tuple]:
    return [(i["assignee"], i["screen"]) for i in asked(hub, ref)]


def finish(hub, who, ref, there=False):
    if not there:
        do(hub, who, ref, "finish")
        return []
    with hub.engine.someone_there(M(hub, who)) as opens:
        do(hub, who, ref, "finish")
    return opens


# ---------------------------------------------------------------------------------------- which one, by a condition
@pytest.mark.parametrize("said, says", [
    ([{"screen": "findings"}, {"when": "record.hours > 8", "screen": "sign-off"}], "screen 1: only the last may go without a when"),
    ([{"when": "record.hours > 8"}], "screen 1: a choice takes screen"),
    ([{"when": "record.hours >", "screen": "findings"}], "screen 1: when:"),
    ([{"when": "check.note == 'so'", "screen": "findings"}], "not check.note"),
])
def test_a_choice_that_cannot_be_made_is_refused(said, says):
    with pytest.raises(DefinitionError) as err:
        parsed(flow(passes=said))
    assert any(says in p for p in err.value.problems), err.value.problems


def test_the_first_whose_condition_holds_is_asked_and_the_last_may_be_the_otherwise():
    wf = parsed(flow(passes=HOURS))
    check = wf.step("check")
    assert screens.asked_by(wf, check, "pass", lambda c: True) == ["long"]
    assert screens.asked_by(wf, check, "pass", lambda c: False) == ["sign-off"]
    assert screens.asked_by(wf, check, "pass") == ["long", "sign-off"]   # every one it may be, for what is checked beforehand
    assert screens.chosen(HOURS[:1], lambda c: False) == []
    assert screens.in_turn(["findings", HOURS[:1]]) == [["findings", "long"], ["findings"]]


def test_a_move_over_a_set_amount_asks_more_than_one_under_it(hub, server):  # noqa: F811
    use(hub, flow(passes=HOURS))
    small, large = to_checking(hub, hours=3), to_checking(hub, hours=12)
    assert view(hub, "bo", small) == [("Work", ["hours"]), ("Slip", ["due", "slip_note"]), ("Boat", ["paint"])]
    assert view(hub, "bo", large) == [("", ["due", "helpers"])]
    by_hand = {ref: next(t for t in hub.type_for(hub.record_type("Job"), stored(hub, ref)).lifecycle["transition"] if t.get("edge") == "pass")["asks"]
               for ref in (small, large)}
    assert by_hand[large] == ["due", "helpers"] and "paint" in by_hand[small]
    assert "record:helpers" in names(dialog(hub, server, "bo", large)) and "record:helpers" not in names(dialog(hub, server, "bo", small))
    with pytest.raises(Invalid) as err:
        do(hub, "bo", large, "pass", record={"due": "2027-03-01", "paint": "red"})
    assert any("not paint" in str(p) for p in [err.value, *err.value.problems])
    do(hub, "bo", large, "pass", record={"due": "2027-03-01"})
    assert stored(hub, large)["stage"] == "working"


def test_each_screen_a_condition_may_choose_asks_what_the_move_needs(hub):
    said = refused(hub, "workflow", flow(passes=[{"when": "record.hours > 8", "screen": "findings"}, {"screen": "sign-off"}]))
    assert any("Yard job needs due" in p.replace("Due", "due") and "the findings screen" in p for p in said), said
    said = refused(hub, "workflow", flow(passes=[{"when": "record.weight > 8", "screen": "long"}, {"screen": "sign-off"}]))
    assert any("when reads record.weight, and Yard job has no such field" in p for p in said), said


# ---------------------------------------------------------------------------------------- shown after something happened
def test_it_opens_for_the_person_who_acted(hub):
    ref = to_working(hub)
    opens = finish(hub, "bo", ref, there=True)
    assert told(hub, ref) == [("bo", "lessons")] and opens == [asked(hub, ref)[0]["id"]]
    assert notices(hub, "bo") == []   # it is in front of them
    assert stored(hub, ref)["stage"] == "done"   # the record went on


def test_with_nobody_there_it_is_one_piece_of_work_of_one_named_person(hub):
    ref = to_working(hub)
    assert finish(hub, "bo", ref) == []
    assert told(hub, ref) == [("mel", "lessons")] and stored(hub, ref)["stage"] == "done"
    item = asked(hub, ref)[0]
    assert notices(hub, "mel") == ["\u201cFill in Lessons\u201d is yours to do."]
    assert item["title"] == "Fill in Lessons" and item["id"] in [i["id"] for i in hub.engine.inbox(M(hub, "mel"))]
    for who in ("bo", "una"):
        assert item["id"] not in [i["id"] for i in hub.engine.inbox(M(hub, who))]
        with pytest.raises(Denied):
            hub.engine.complete(M(hub, who), item["id"], {"record": {"hours": 3}})


def test_what_a_schedule_starts_goes_to_a_named_person_or_whoever_has_the_record(hub):
    nudge = {"id": "nudge", "title": "Ask about old jobs", "record": "Job", "start": {"do": [asks(to="una"), asks("again", "sign-off")]}}
    use(hub, nudge)
    ref = to_working(hub)
    hub.engine.start({"id": "clock", "kind": "automation"}, "nudge", record=ref, via_automation=True)
    assert told(hub, ref) == [("una", "lessons"), (hub.assignee_of(stored(hub, ref)), "sign-off")]


def test_only_someone_who_may_fill_it_in_is_asked(hub):
    use(hub, showing(asks(to="mel"), on="drop"))
    ref = to_working(hub)
    hub.db.members.set("mel", {"status": "disabled"})
    do(hub, "bo", ref, "drop")
    assert told(hub, ref) == [("bo", "lessons")]   # who has the record: the named person is away


def test_one_who_may_change_nothing_on_it_is_passed_over(hub):
    use(hub, showing(asks(screen="money", to="mel")))
    ref = to_working(hub)
    finish(hub, "bo", ref)
    assert [(who in ("una", "finn"), screen) for who, screen in told(hub, ref)] == [(True, "money")]   # only the yard lead changes the rate


def test_a_condition_says_whether_it_is_shown(hub):
    use(hub, showing(asks(to="mel", when="record.hours > 8")))
    short, long = to_working(hub, hours=2), to_working(hub, hours=9)
    finish(hub, "bo", short)
    finish(hub, "bo", long)
    assert told(hub, short) == [] and told(hub, long) == [("mel", "lessons")]


def test_one_automation_opens_each_types_own_screen(hub):
    small, big = to_working(hub), to_working(hub, "BigJob")
    finish(hub, "bo", small)
    finish(hub, "bo", big)
    fields = {}
    for ref in (small, big):
        run, _, step = hub.engine.step_of(asked(hub, ref)[0])
        fields[ref] = [f["name"] for t in hub.engine.screen_view(M(hub, "mel"), run, step)["tabs"] for f in t["fields"]]
    assert fields == {small: ["hours", "paint"], big: ["helpers"]}   # (not what only a move gives, nor the rate that is not mel's to read)


def test_filling_it_in_is_an_edit_of_theirs_and_the_work_is_done(hub):
    ref = to_working(hub)
    finish(hub, "bo", ref)
    item = asked(hub, ref)[0]
    with pytest.raises(Invalid) as err:   # nothing only a move gives, and nothing they may not read
        hub.engine.complete(M(hub, "mel"), item["id"], {"record": {"slip_note": "x"}})
    assert "not slip_note" in str(err.value)
    hub.engine.complete(M(hub, "mel"), item["id"], {"record": {"hours": 6, "paint": "blue"}})
    rec = stored(hub, ref)
    assert (rec["hours"], rec["paint"], rec["stage"]) == (6, "blue", "done") and told(hub, ref) == []
    last = hub.db.events.find({"action": "record.updated", "subject": ref}, sort=[("seq", -1)], limit=1)[0]
    assert last["actor"] == "mel"
    assert hub.db.runs.find_one({"workflow_id": shown.SCREEN_WORKFLOW, "record": ref})["status"] == "completed"


def test_a_record_closed_to_editing_stays_closed(hub):
    use(hub, showing(asks(to="mel"), on="back"))
    ref = to_checking(hub)
    do(hub, "bo", ref, "back")
    item = asked(hub, ref)[0]
    do(hub, "bo", ref)   # asked again, so it is being checked: nobody edits it
    before = stored(hub, ref)
    with pytest.raises(Invalid) as err:
        hub.engine.complete(M(hub, "mel"), item["id"], {"record": {"hours": 6}})
    assert "not edited while it is checking" in str(err.value) and stored(hub, ref) == before
    assert told(hub, ref) == [("mel", "lessons")]   # still theirs, for when it is open again


def test_the_same_screen_is_not_asked_of_the_same_person_twice(hub):
    use(hub, showing(asks(to="mel"), on="back"))
    ref = to_checking(hub)
    for _ in range(2):
        do(hub, "bo", ref, "back")
        do(hub, "bo", ref)
    assert told(hub, ref) == [("mel", "lessons")]


def test_a_screen_the_record_lost_holds_nothing_up(hub):
    ref = to_working(hub)
    kept = hub.screen_for
    hub.screen_for = lambda rt, name, rec=None: None if name == "lessons" else kept(rt, name, rec)
    finish(hub, "bo", ref)
    assert stored(hub, ref)["stage"] == "done" and told(hub, ref) == []
    assert any("was not shown: the record has no screen 'lessons'" in str(n) for n in notices_told(hub, {"kind": "notice"}))


def test_it_ends_with_a_record_nobody_edits_any_more_and_does_not_keep_one_from_being_deleted(hub):
    locked = shared() | {"lifecycle": {**job()["lifecycle"], "locked": ["checking", "dropped"]}}
    hub.approve(M(hub, "finn"), "type", "Job", hub.propose("type", M(hub, "una"), json.dumps(locked))["version"])
    use(hub, showing(asks(to="mel"), on="pass"))
    ref = to_working(hub)
    assert told(hub, ref) == [("mel", "lessons")]
    do(hub, "bo", ref, "drop")
    assert told(hub, ref) == []
    other = to_working(hub)
    finish(hub, "bo", other)
    use(hub, showing())
    left = to_working(hub)
    finish(hub, "bo", left)
    assert told(hub, left) == [("mel", "lessons")]
    hub.delete_record(M(hub, "una"), left, "made twice")
    assert told(hub, left) == []


@pytest.mark.parametrize("does, on, says", [
    ({**asks(), "params": {}}, "finish", "screen says which"),
    (asks(to="nobody-here"), "finish", "to names 'nobody-here', and this organization has no such person"),
    (asks(), "ask", "a yard job is not edited while it is checking, where this way out leads"),
])
def test_a_screen_that_could_not_be_shown_is_refused_at_approval(hub, does, on, says):
    said = refused(hub, "workflow", showing(does, on=on))
    assert any(says in p for p in said), said


def missing(hub) -> list[str]:
    return [w for row in hub.workflows() for w in hub.screens_missing(row["workflow"])]


def test_a_screen_an_automation_shows_that_no_type_has_is_said_to_the_approver_and_refuses_nothing(hub):
    use(hub, showing(asks(screen="learned", to="mel")))
    assert any("the screen “learned” is missing for yard job" in w for w in missing(hub))
    ref = to_working(hub)
    finish(hub, "bo", ref)
    assert stored(hub, ref)["stage"] == "done" and told(hub, ref) == []


def test_a_type_may_drop_a_screen_an_automation_shows(hub):
    hub.approve(M(hub, "finn"), "type", "Job", hub.propose("type", M(hub, "una"), json.dumps(shared() | {"screens": {"sign-off": "yard-sign-off"}}))["version"])
    assert any("the screen “lessons” is missing" in w for w in missing(hub))


def test_a_screen_with_nothing_to_change_left_on_it_is_still_refused(hub):
    said = refused(hub, "screen", {**LESSONS, "tab": [{"fields": ["slip_note"]}]})   # and a screen with nothing left on it to change
    assert any("nothing on it is a person's to change on Yard job by an edit" in p for p in said), said


# ---------------------------------------------------------------------------------------- what was typed, kept
def test_what_was_typed_is_kept_for_them_alone_until_they_save(hub):
    ref = to_working(hub)
    finish(hub, "bo", ref)
    iid, mel = asked(hub, ref)[0]["id"], M(hub, "mel")
    shown.keep(hub, mel, iid, {"record:hours": "6"})
    assert shown.kept(hub, mel, iid) == {"record:hours": "6"} and shown.kept(hub, M(hub, "una"), iid) == {}
    assert "typed_aside" not in hub.engine.item(iid) and all("typed_aside" not in i for i in [*hub.engine.inbox(mel), *hub.engine._open_items()])
    with pytest.raises(Denied):
        shown.keep(hub, M(hub, "una"), iid, {"record:hours": "7"})
    with pytest.raises(Invalid):   # any other work keeps no draft this way
        shown.keep(hub, M(hub, "bo"), the_item(hub, to_working(hub), "work")["id"], {"record:hours": "7"})
    hub.engine.complete(mel, iid, {"record": {"hours": 6}})
    assert not hub.db.items.get(iid).get("typed_aside")


# ---------------------------------------------------------------------------------------- on the pages
def web_finish(hub, server, ref, path="", **more):  # noqa: F811
    it = the_item(hub, ref, "work")
    return call(server, "POST", f"/items/{it['id']}/complete", token(hub, "bo"), form={"outcome": "finish", "_back": f"/records/{ref}", **more})


def test_the_next_page_of_whoever_acted_opens_the_first_and_only_until_it_is_opened(hub, server):  # noqa: F811
    use(hub, showing(asks(to="mel"), asks("more", "sign-off", to="mel")))
    ref, bo = to_working(hub), token(hub, "bo")
    code, page = web_finish(hub, server, ref)
    assert code == 303, page
    assert told(hub, ref) == [("bo", "lessons"), ("bo", "sign-off")]
    first = asked(hub, ref)[0]["id"]
    code, page = call(server, "GET", "/", bo)
    assert page.count("data-open-now") == 1 and f'href="/items/{first}/answer" data-modal data-open-now>Fill in Lessons</a>' in page
    assert "data-open-now" not in call(server, "GET", "/", token(hub, "una"))[1]
    code, page = call(server, "GET", f"/items/{first}/answer", bo)
    assert code == 200 and names(page[page.index("<main"):]) == ["record:hours", "record:paint"]
    assert "data-open-now" not in call(server, "GET", "/", bo)[1]


def test_a_call_of_the_api_is_nobody_looking(hub, server):  # noqa: F811
    ref = to_working(hub)
    it = the_item(hub, ref, "work")
    code, got = call(server, "POST", f"/api/items/{it['id']}/complete", token(hub, "bo"), {"output": {"outcome": "finish"}})
    assert code == 200, got
    assert told(hub, ref) == [("mel", "lessons")]


def test_closed_and_opened_again_it_holds_what_was_typed_and_only_that(hub, server):  # noqa: F811
    ref = to_working(hub, hours=2, paint="red")
    finish(hub, "bo", ref)
    iid, mel = asked(hub, ref)[0]["id"], token(hub, "mel")
    code, page = call(server, "GET", f"/items/{iid}/answer", mel)
    assert code == 200 and f'data-keep="/items/{iid}/keep"' in page and "For the next one." in page
    drawn = version(hub, ref)
    hub.update_record(M(hub, "una"), ref, {"paint": "blue"})   # someone else, while it is open
    code, page = call(server, "POST", f"/items/{iid}/keep", mel, form={"record:hours": "6", "record:paint": "red", "_record_version": drawn})
    assert code == 303, page
    assert stored(hub, ref)["hours"] == 2 and shown.kept(hub, M(hub, "mel"), iid) == {"record:hours": "6"}
    code, page = call(server, "GET", f"/items/{iid}/answer", mel)
    assert 'value="6"' in page and names(page[page.index("<main"):]) == ["record:hours", "record:paint"]
    code, page = call(server, "POST", f"/items/{iid}/complete", mel, form={
        "_dialog": "1", "record:hours": "6", "record:paint": "blue", "_record_version": version(hub, ref)})
    assert code == 303, page
    assert (stored(hub, ref)["hours"], stored(hub, ref)["paint"]) == (6, "blue") and told(hub, ref) == []


def test_the_record_says_which_screen_waits_and_its_button_opens_it(hub, server):  # noqa: F811
    ref = to_working(hub)
    finish(hub, "bo", ref)
    iid = asked(hub, ref)[0]["id"]
    code, page = follow(server, f"/records/{ref}", token(hub, "mel"))
    assert code == 200, page
    strip = page.split('class="wf-strip"', 1)[1].split("</section>", 1)[0]
    assert "Yours: Fill in Lessons" in " ".join(re.sub(r"<[^>]+>", "", strip).split()) and f'/items/{iid}/answer' in strip
    assert ">Fill it in…</a>" in strip and ">Save…</a>" not in strip   # it opens the screen: nothing is saved yet
    assert "A screen to fill in" not in strip and "To fill in" not in strip   # no place of the record's


@pytest.mark.integration   # a browser
def test_in_the_browser_it_opens_by_itself_and_closing_it_loses_nothing(hub):
    ref = to_working(hub)
    with opened(hub, f"/items/{the_item(hub, ref, 'work')['id']}/answer?outcome=finish", "bo") as page:
        page.press("main form[action$='/complete'] button.primary")
        page.until("document.querySelector('dialog.form-modal form[data-keep]')")
        assert page.run("document.querySelector('#fm-title').textContent") == "Fill in Lessons"
        page.run("(() => { const i = document.querySelector('dialog [name=\"record:hours\"]'); i.value = '6'; i.dispatchEvent(new Event('input', {bubbles: true})); })()")
        page.click("dialog .fm-close")
        page.until("!document.querySelector('dialog')")
        page.click("a[data-open-now]")
        page.until("(document.querySelector('dialog [name=\"record:hours\"]') || {}).value === '6'")
        page.click("dialog .tab-next")   # (Save shows once the last tab was seen, as on every form)
        page.press("dialog form[data-keep] button.primary")
        page.until("!document.querySelector('dialog') && !document.querySelector('a[data-open-now]')")
    assert stored(hub, ref)["hours"] == 6
