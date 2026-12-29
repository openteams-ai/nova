"""A state whose work is done in order (``in_order``): people's work and scripts side by side in one state, each in its turn. A script that has to
run before or after someone's work needs no state of its own, so the states say where the record is and nothing else."""

import pytest
from conftest import M, item_for, set_access
from test_subtasks import HEAD, LEFT, SAVED, answer, begin, edge, moves, open_work, state, status, task

from nova.hub import Invalid

RAN: list = []


def script(wid, more=""):
    return f'[[state.work]]\nid = "{wid}"\ntitle = "Run {wid}"\nkind = "automation"\naction = "test.ran"\nparams = {{ who = "{wid}" }}\n{more}'


def ordered(sid, *work):
    return state(sid, *work).replace(f'id = "{sid}"\n', f'id = "{sid}"\nin_order = true\n', 1)


FLOW = (HEAD + ordered("draft", script("open"), task("piece"), task("extra", script=False), script("shut")) + state("review")
        + edge("written", "draft", "review")).replace('title = "Do extra"\n', 'title = "Do extra"\nwhen = "open.extra == true"\n')


def act_ran(engine, run, step, params, actor):
    RAN.append((params["who"], len(SAVED)))
    return {"extra": "extra" in LEFT_OUT}


LEFT_OUT: set = set()


@pytest.fixture
def go(hub):
    def start(flow=FLOW, left=("Aims", "Method"), extra=True):
        RAN.clear()
        LEFT_OUT.clear()
        LEFT_OUT.update({"extra"} if extra else ())
        hub.pack.actions["test.ran"] = act_ran
        return begin(hub, flow, left)
    return start


def steps(hub, run, *ids):
    st = hub.engine.run(run["id"])["steps"]
    return [st[i]["state"] for i in ids]


def test_each_piece_waits_for_the_one_before_it_and_the_record_moves_once(hub, go):
    ref, run, who = go()
    before = moves(hub, ref)
    assert RAN == [("open", 0)] and open_work(hub, run) == ["piece"]                 # the script first, then the first sub-task alone
    answer(hub, run, who, "a")
    assert open_work(hub, run) == ["piece"] and steps(hub, run, "extra", "shut") == ["pending", "pending"]
    answer(hub, run, who, "b")
    assert open_work(hub, run) == ["extra"] and [n for _, n in SAVED] == ["a", "b"]    # every one of them kept before it
    assert status(hub, ref) == "draft" and moves(hub, ref) == before and len(RAN) == 1
    answer(hub, run, who, "x", "extra")
    assert RAN == [("open", 0), ("shut", 2)] and status(hub, ref) == "review" and moves(hub, ref) == before + 1
    assert hub.engine.run(run["id"])["status"] == "completed"


def test_a_piece_that_is_not_needed_is_passed_over_and_the_next_has_its_turn(hub, go):
    ref, run, who = go(left=(), extra=False)
    assert steps(hub, run, "piece", "keep-piece", "extra", "shut") == ["done", "skipped", "skipped", "done"]
    assert RAN == [("open", 0), ("shut", 0)] and status(hub, ref) == "review"
    lines = [ln for st in hub.record_journey(who, ref)["stages"] for ln in st["lines"]]               # nobody did either, so its History does not say so
    assert not [ln["title"] for ln in lines if ln["kind"] == "work" and ln["title"] in ("Do piece", "Do extra")]
    assert {t for ln in lines if ln.get("what") == "not-needed" for t in ln["titles"]} >= {"Do piece", "Do extra"}


LOOP = (FLOW.replace(state("review"), state("mending", task("mend", script=False)) + state("review"))
        + edge("back", "mending", "draft") + edge("on", "mending", "review")).replace('action = "test.keep"\n', 'action = "test.keep"\non_fail = "mending"\n')


def test_a_save_that_fails_leaves_what_comes_after_it_and_going_back_starts_with_the_first_piece(hub, go):
    ref, run, who = go(LOOP)
    answer(hub, run, who, "bad")
    assert open_work(hub, run) == ["mend"] and hub.engine.run(run["id"])["at"] == "mending" and len(RAN) == 1
    hub.engine.complete(who, item_for(hub, run, "mend"), {"note": "x", "outcome": "back"})
    assert RAN == [("open", 0), ("open", 0)] and open_work(hub, run) == ["piece"]     # not the pieces after it, though the record is there
    assert steps(hub, run, "extra", "shut") == ["pending", "pending"]
    for note in "ab":
        answer(hub, run, who, note)
    answer(hub, run, who, "x", "extra")
    assert len(RAN) == 3 and status(hub, ref) == "review"


def test_a_new_run_that_goes_back_to_it_does_all_of_its_work(hub, go):
    """Sent back from review, the record has a new run, in which no way in was ever taken: every sub-task is still done, and a script that failed is tried again."""
    flow = (FLOW.replace(state("review"), state("mending", task("mend", script=False)) + state("review", task("read", script=False)) + '[[state]]\nid = "done"\nlabel = "Done"\nterminal = true\n')
            .replace('to = "draft"\n', 'to = "piling"\n', 1).replace('id = "draft"\n', 'id = "piling"\n', 1).replace('from = "draft"\nto = "review"', 'from = "piling"\nto = "draft"')
            .replace('id = "mending"\n', 'id = "draft"\n', 1)
            + edge("back", "draft", "piling") + edge("on", "draft", "review") + edge("return", "review", "draft") + edge("file", "review", "done"))
    ref, run, who = go(flow, left=("Aims",), extra=False)

    def now():
        return next(r for r in hub.engine.runs(record=ref, status="running"))

    def choose(step, outcome):
        hub.engine.complete(who, item_for(hub, now(), step), {"note": "x", "outcome": outcome})
    answer(hub, run, who, "a")
    choose("mend", "on")
    choose("read", "return")
    assert now()["id"] != run["id"]
    LEFT[:] = ["Aims", "Method", "Risks"]
    good, tries = hub.pack.actions["test.ran"], []

    def once(engine, run, step, params, actor):
        if params["who"] == "open" and not tries:
            tries.append(1)
            raise ValueError("not this time")
        return good(engine, run, step, params, actor)
    hub.pack.actions["test.ran"] = once
    RAN.clear()
    choose("mend", "back")
    assert steps(hub, now(), "open", "piece") == ["failed", "pending"]
    hub.engine.retry(M(hub, "amara"), now()["id"], "open")
    for note in "bcd":
        assert open_work(hub, now()) == ["piece"], note
        answer(hub, now(), who, note)
    assert [n for _, n in SAVED][-3:] == ["b", "c", "d"] and [w for w, _ in RAN] == ["open", "shut"] and open_work(hub, now()) == ["mend"]


def test_work_taken_up_in_that_state_on_a_newer_version_does_nothing_it_did_again(hub, go):
    ref, run, who = go()
    for note in "ab":
        answer(hub, run, who, note)
    assert open_work(hub, run) == ["extra"]
    rana, owner = M(hub, "rana"), next(m for m in hub.members() if m["kind"] == "person" and hub.is_policy_owner(m))
    version = hub.propose_workflow(rana, FLOW.replace("Do extra", "Do the extra"), "words")["version"]
    hub.approve_workflow(M(hub, "amara"), "pieces-flow", version)
    hub.move_run_to_version_in_force(owner, run["id"], "the words changed")
    new = next(r for r in hub.engine.runs(record=ref, status="running"))
    assert new["version"] == version and open_work(hub, new) == ["extra"] and len(RAN) == 1 and len(SAVED) == 2
    answer(hub, new, who, "x", "extra")
    assert status(hub, ref) == "review" and [w for w, _ in RAN] == ["open", "shut"]


def test_each_piece_has_a_list_of_its_own_of_who_does_it(hub, go):
    """The way out is Nova's: with one list for the whole state, whoever does one piece could do every other."""
    go()
    wf = hub.workflow("pieces-flow")[0]
    assert wf.step("piece").exits == ["piece"] and wf.step("extra").exits == ["extra"]
    listed = {x["id"]: x for x in hub.workflow_lists("pieces-flow")["exits"]}
    assert set(listed) == {"piece", "extra", "written"} and listed["written"]["automatic"] and not listed["piece"]["automatic"]
    assert listed["piece"]["said"] == "in Draft: Do piece"
    group = next(g["id"] for g in hub.db.roles.find({}, fields=["id"]) if g["id"] != "workshop-technician")
    set_access(hub, "pieces-flow", exits={"extra": [group]})
    assert hub.work_takers(wf.step("extra")) == [group] and hub.work_takers(wf.step("piece")) == ["workshop-technician"]


@pytest.mark.parametrize("flow, words", [
    (FLOW + edge("other", "draft", "review"), "exactly one way out, with no condition"),
    (FLOW.replace(edge("written", "draft", "review"), edge("written", "draft", "review", 'when = "record.title != null"\n')), "exactly one way out, with no condition"),
    (FLOW.replace("in_order = true\n", ""), "not both at once"),
    (FLOW.replace("in_order = true\n", 'in_order = "yes"\n'), "in_order is true or false"),
    (FLOW.replace('id = "written"', 'id = "extra"'), "its id is an edge's too"),
])
def test_what_it_may_not_say_is_refused_in_words(hub, go, flow, words):
    with pytest.raises(AssertionError) as no:
        go(flow)
    assert words in str(no.value)


@pytest.mark.parametrize("flow, by_someone", [(FLOW, False), (FLOW.replace(script("shut"), ""), True)])
def test_the_move_is_nova_s_own_after_a_script_and_the_doer_s_after_someone_s_work(hub, go, flow, by_someone):
    """With a script last, the record's page says the move followed on by itself; with someone's work last, that they made it."""
    ref, run, who = go(flow)
    for note in "ab":
        answer(hub, run, who, note)
    answer(hub, run, who, "x", "extra")
    last = hub.record_activity(who, ref)[-1]
    assert (last["edge"], last["after_person"]) == ("written", by_someone), last


def test_its_approver_and_its_page_say_the_order(hub, go):
    from nova.web.server import App
    go()
    wf = hub.workflow("pieces-flow")[0]
    said = str(App(hub, dev=True).flow_details(wf)["states"]["draft"])
    assert "one piece after the other, in this order" in said
    assert Invalid   # (a refusal is told by ``begin``)
