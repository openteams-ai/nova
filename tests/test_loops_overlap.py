"""Loops that overlap, all inside one status of the record: one inside another, two that meet in one automated state, and walks through a workflow
with a loop from every state. Whenever the record arrives at a state its work starts once, and nothing else starts."""

import random

import pytest
from conftest import M, give_workflow_to, item_for, run_on
from test_going_round import WRITEUP

from nova.hub import Invalid

TYPE = WRITEUP.replace("writeup-flow", "loops-flow")


def state(sid, kind, wid):
    act = 'action = "record.update"\n[state.work.params]\nset = { title = "{{record.title}}" }\n' if kind == "automation" else '[[state.work.fields]]\nname = "note"\ntype = "text"\n'
    return f'[[state]]\nid = "{sid}"\nlabel = "At {sid}"\n[[state.work]]\nid = "{wid}"\ntitle = "Do {wid}"\nkind = "{kind}"\n{act}'


def edge(eid, a, b, when=""):
    return f'[[edge]]\nid = "{eid}"\nlabel = "Go {eid}"\nfrom = "{a}"\nto = "{b}"\n' + (f"when = \"{when}\"\n" if when else "")


HEAD = 'id = "loops-flow"\ntitle = "Loops"\nrecord = "Writeup"\n[start]\nto = "draft"\n'
END = '[[state]]\nid = "review"\nlabel = "In review"\nterminal = true\n'

# one loop: scoring > next > scoring. again=True adds a second, from finishing back to checking, before scoring
def nested(again):
    return (HEAD + state("draft", "task", "write") + state("checking", "automation", "begin") + state("scoring", "task", "score")
            + state("next", "automation", "more") + state("finishing", "task", "finish") + END
            + edge("written", "draft", "checking") + edge("begun", "checking", "scoring") + edge("scored", "scoring", "next")
            + edge("another", "next", "scoring", "score.note == 'more'") + edge("all", "next", "finishing")
            + edge("send", "finishing", "review") + (edge("score-again", "finishing", "checking") if again else ""))


# two loops that meet in one automated state: scoring > next > scoring, and verifying > next > verifying
MEET = (HEAD + state("draft", "task", "write") + state("scoring", "task", "score") + state("next", "automation", "more")
        + state("verifying", "task", "verify") + state("finishing", "task", "finish") + END
        + edge("written", "draft", "scoring") + edge("scored", "scoring", "next") + edge("another", "next", "scoring", "score.note == 'more'")
        + edge("to-verify", "next", "verifying", "verify.note != 'last'") + edge("all", "next", "finishing")
        + edge("verified", "verifying", "next") + edge("send", "finishing", "review"))


def begin(hub, flow, rtype=TYPE):
    rana, amara = M(hub, "rana"), M(hub, "amara")
    hub.approve(amara, "type", "Writeup", hub.propose("type", rana, rtype, "a loop")["version"])
    try:
        version = hub.propose_workflow(rana, flow, "a loop")["version"]
    except Invalid as exc:
        raise AssertionError(exc.problems) from None
    hub.approve_workflow(amara, "loops-flow", version)
    give_workflow_to(hub, "loops-flow", "workshop-technician")
    ref = f"Writeup/{hub.create_record(amara, 'Writeup', {'title': 'Hoist report'})['id']}"
    return ref, run_on(hub, ref, "loops-flow"), amara


def do(hub, run, who, step, note):
    hub.engine.complete(who, item_for(hub, run, step), {"note": note})


def ran(hub, run, step):
    return sum(1 for e in hub.track.list(run_id=run["id"], limit=1000) if e["action"] == "action.ran" and e["subject"] == f"step:{step}")


def tell(hub, run):
    r = hub.engine.run(run["id"])
    open_ = sorted(i["step_id"] for i in hub.db.items.find({"run_id": run["id"], "status": {"$in": ["open", "claimed"]}}))
    return r.get("at"), open_


def test_one_loop(hub):
    ref, run, who = begin(hub, nested(False))
    do(hub, run, who, "write", "x")
    do(hub, run, who, "score", "more")
    assert (tell(hub, run), ran(hub, run, "begin")) == (("scoring", ["score"]), 1)
    do(hub, run, who, "score", "done")
    assert (tell(hub, run), ran(hub, run, "begin")) == (("finishing", ["finish"]), 1)


def test_nested_inner_loop_leaves_the_outer_alone(hub):
    ref, run, who = begin(hub, nested(True))
    do(hub, run, who, "write", "x")
    do(hub, run, who, "score", "more")
    assert (tell(hub, run), ran(hub, run, "begin")) == (("scoring", ["score"]), 1)


def test_nested_the_outer_loop_goes_round_whole(hub):
    ref, run, who = begin(hub, nested(True))
    do(hub, run, who, "write", "x")
    for lap in (1, 2, 3):
        for note in ("more", "more", "done"):
            do(hub, run, who, "score", note)
        assert tell(hub, run) == ("finishing", ["finish"])
        gate = item_for(hub, run, "finish")
        hub.engine.complete(who, gate, {"note": "again", "outcome": "score-again" if lap < 3 else "send"})
        if lap < 3:
            assert tell(hub, run) == ("scoring", ["score"])
    r = hub.engine.run(run["id"])
    assert hub.records.read(*ref.split("/"))["status"] == "review" and r["status"] == "completed", r["steps"]
    assert ran(hub, run, "begin") == 3


def test_meet(hub):
    ref, run, who = begin(hub, MEET)
    do(hub, run, who, "write", "x")
    do(hub, run, who, "score", "more")
    do(hub, run, who, "score", "done")
    assert tell(hub, run) == ("verifying", ["verify"])
    do(hub, run, who, "verify", "one of two")
    assert tell(hub, run) == ("verifying", ["verify"])
    do(hub, run, who, "verify", "last")
    assert tell(hub, run) == ("finishing", ["finish"])
    do(hub, run, who, "finish", "x")
    r = hub.engine.run(run["id"])
    assert hub.records.read(*ref.split("/"))["status"] == "review" and r["status"] == "completed", r["steps"]


EDGES = {"draft": ["one"], "one": ["ask"], "ask": ["two", "one", "draft2"], "draft2": ["one"], "two": ["check"],
         "check": ["one", "two", "ask", "draft2", "three"], "three": ["last"], "last": ["two", "three", "check", "one", "review"]}
AUTO = {"one", "two", "three"}


def flow():
    out = HEAD + "".join(state(s, "automation" if s in AUTO else "task", f"w-{s}") for s in EDGES) + '[[state]]\nid = "review"\nlabel = "In review"\nterminal = true\n'
    return out + "".join(edge(f"{a}-{b}", a, b) for a, bs in EDGES.items() for b in bs)


@pytest.mark.parametrize("seed", range(6))
def test_walk(hub, seed):
    rnd = random.Random(seed)
    ref, run, who = begin(hub, flow())
    at, came, path = "draft", {s: 0 for s in EDGES}, ["draft"]
    for _ in range(14):
        to = rnd.choice([b for b in EDGES[at] if b != "review"])
        note = {"note": "x", **({"outcome": f"{at}-{to}"} if len(EDGES[at]) > 1 else {})}
        hub.engine.complete(who, item_for(hub, run, f"w-{at}"), note)
        path.append(to)
        while to in AUTO:
            came[to] += 1
            to = EDGES[to][0]
            path.append(to)
        at = to
        assert tell(hub, run)[1] == [f"w-{at}"], path
        assert {s: ran(hub, run, f"w-{s}") for s in AUTO} == {s: came[s] for s in AUTO}, path


# ------------------------------------------------------------------------------------------------ back to the status the stop is inside
def test_back_from_a_stop_to_the_status_it_is_inside_opens_the_work_there_again(hub):
    """The record's status does not change, so no new pass follows: the same run goes round, however often. It used to end there, with the
    record in its status and nobody's work on it."""
    from conftest import item_for
    from test_subtasks import HEAD as PIECES, answer, begin, edge as way, open_work, state as stop, status, task
    ref, run, who = begin(hub, PIECES + stop("draft", task("piece", script=False)) + stop("mending", task("mend", script=False)) + stop("filed")
                          + way("hm", "draft", "mending") + way("back", "mending", "draft") + way("on", "mending", "filed"))
    for lap in range(3):
        answer(hub, run, who, f"try {lap}")
        assert open_work(hub, run) == ["mend"]
        hub.engine.complete(who, item_for(hub, run, "mend"), {"note": "x", "outcome": "back" if lap < 2 else "on"})
        assert open_work(hub, run) == (["piece"] if lap < 2 else [])
    assert status(hub, ref) == "draft" and hub.engine.run(run["id"])["status"] == "completed"
    assert len(hub.engine.runs(record=ref)) == 1


def test_a_script_that_fails_sends_it_back_there_too(hub):
    from conftest import item_for
    from test_subtasks import HEAD as PIECES, begin, edge as way, open_work, state as stop, task

    def broken(*a):
        raise ValueError("it cannot be sent")
    hub.pack.actions["test.send"] = broken
    ref, run, who = begin(hub, PIECES + stop("draft", task("piece", script=False)) + stop("mending", task("mend", script=False)) + stop("review")
                          + way("hm", "draft", "mending")
                          + way("on", "mending", "review", '[[edge.do]]\nid = "send"\naction = "test.send"\non_fail = "draft"\n'))
    for _ in range(2):
        hub.engine.complete(who, item_for(hub, run, "piece"), {"note": "x"})
        hub.engine.complete(who, item_for(hub, run, "mend"), {"note": "x"})
        assert open_work(hub, run) == ["piece"] and hub.engine.run(run["id"])["status"] == "running"


def test_a_record_sent_back_can_go_on_back_to_a_state_its_new_run_was_never_in(hub):
    """Sent back from review, the record is taken up by a new run in the state it was sent to. A loop from there to an earlier state sets that state's
    work going, though nothing in this run ever led into it."""
    flow = (HEAD.replace('to = "draft"', 'to = "filling"') + state("filling", "task", "fill") + state("scoring", "task", "score") + state("draft", "task", "finish")
            + state("review", "task", "read") + '[[state]]\nid = "filed"\nlabel = "Filed"\nterminal = true\n'
            + edge("filled", "filling", "scoring") + edge("scored", "scoring", "draft") + edge("send", "draft", "review") + edge("again", "draft", "scoring")
            + edge("back", "review", "draft") + edge("file", "review", "filed"))
    ref, run, who = begin(hub, flow, TYPE.split("[[lifecycle.transition]]")[0])   # its moves are the workflow's edges

    def now():
        return next(r for r in hub.engine.runs(record=ref, status="running"))

    def choose(step, outcome):
        hub.engine.complete(who, item_for(hub, now(), step), {"note": "x", "outcome": outcome})
    do(hub, run, who, "fill", "x")
    do(hub, run, who, "score", "x")
    choose("finish", "send")
    choose("read", "back")
    assert now()["id"] != run["id"] and tell(hub, now())[1] == ["finish"]
    for _ in range(2):
        choose("finish", "again")
        assert tell(hub, now()) == ("scoring", ["score"])
        do(hub, now(), who, "score", "x")
        assert tell(hub, now()) == (None, ["finish"])
    choose("finish", "send")
    choose("read", "file")
    assert not list(hub.engine.runs(record=ref, status="running"))


def test_the_history_does_not_say_work_was_not_needed_where_the_record_did_not_come_again(hub):
    """Work whose own ``when`` did not hold is told as not needed in the round the record was there, and not again in a round it did not come."""
    extra = '[[state.work]]\nid = "extra"\ntitle = "Do extra"\nkind = "task"\nwhen = "false"\n[[state.work.fields]]\nname = "note"\ntype = "text"\n'
    flow = (HEAD + state("draft", "task", "write") + state("sorting", "task", "sort") + state("both", "task", "blend") + state("mixing", "task", "mix") + extra
            + '[[state]]\nid = "filed"\nlabel = "Filed"\nterminal = true\n' + edge("to-sort", "draft", "sorting") + edge("to-mix", "draft", "mixing") + edge("blend", "sorting", "both")
            + edge("file", "sorting", "filed") + edge("blended", "both", "mixing") + edge("again", "mixing", "sorting"))
    ref, run, who = begin(hub, flow)
    hub.engine.complete(who, item_for(hub, run, "write"), {"note": "x", "outcome": "to-mix"})
    do(hub, run, who, "mix", "x")
    hub.engine.complete(who, item_for(hub, run, "sort"), {"note": "x", "outcome": "file"})
    assert hub.engine.run(run["id"])["status"] == "completed"
    told = [t for st in hub.record_journey(who, ref)["stages"] for ln in st["lines"] if ln.get("what") == "not-needed" for t in ln["titles"]]
    assert told == ["Do extra"], told
