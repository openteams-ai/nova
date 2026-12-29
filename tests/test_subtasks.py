"""Work done as sub-tasks (``subtasks``): a provider lists what is left, and each answer is saved as it is made. The next sub-task opens in the
same state until nothing is left. No edge is taken before that, so the record does not move."""

import re
import threading
import urllib.request
from http.server import ThreadingHTTPServer

import pytest
from conftest import M, give_workflow_to, item_for, run_on
from test_going_round import WRITEUP

from nova import engine as enginemod
from nova.hub import Invalid

TYPE = WRITEUP.replace("writeup-flow", "pieces-flow").split("[[lifecycle.transition]]")[0]   # its moves are the workflow's
HEAD = 'id = "pieces-flow"\ntitle = "Piece by piece"\nrecord = "Writeup"\n[start]\nto = "draft"\n'
LEFT: list = []
SAVED: list = []


def act_keep(engine, run, step, params, actor):
    """Keep one piece, and take it off the list."""
    if params["note"] == "bad":
        raise ValueError("that piece cannot be kept")
    SAVED.append((LEFT.pop(0), params["note"]))


def provide_left(engine, run, step, member):
    return list(LEFT)


def state(sid, *work):
    return f'[[state]]\nid = "{sid}"\nlabel = "{sid.capitalize()}"\n' + ("".join(work) or "terminal = true\n")


def task(wid, script=True, more=""):
    out = f'[[state.work]]\nid = "{wid}"\ntitle = "Do {wid}"\nkind = "task"\n' + ('subtasks = "provider:test-left"\n' if script else "")
    return out + '[[state.work.fields]]\nname = "note"\ntype = "text"\n' + (
        f'[state.work.save]\nid = "keep-{wid}"\naction = "test.keep"\n{more}[state.work.save.params]\nnote = "{{{{{wid}.note}}}}"\n' if script else "")


def edge(eid, frm, to, more=""):
    return f'[[edge]]\nid = "{eid}"\nlabel = "Go {eid}"\nfrom = "{frm}"\nto = "{to}"\n{more}'


FLOW = HEAD + state("draft", task("piece")) + state("review") + edge("written", "draft", "review")


def scripts(hub, *left):
    SAVED.clear()
    LEFT[:] = left
    hub.pack.actions["test.keep"], hub.pack.providers["test-left"] = act_keep, provide_left


def begin(hub, flow=FLOW, left=("Aims", "Method", "Costs")):
    scripts(hub, *left)
    rana, amara = M(hub, "rana"), M(hub, "amara")
    hub.approve(amara, "type", "Writeup", hub.propose("type", rana, TYPE, "pieces")["version"])
    try:
        version = hub.propose_workflow(rana, flow, "pieces")["version"]
    except Invalid as exc:
        raise AssertionError(exc.problems) from None
    hub.approve_workflow(amara, "pieces-flow", version)
    give_workflow_to(hub, "pieces-flow", "workshop-technician")
    ref = f"Writeup/{hub.create_record(amara, 'Writeup', {'title': 'Hoist report'})['id']}"
    return ref, run_on(hub, ref, "pieces-flow"), amara


def status(hub, ref):
    return hub.records.read(*ref.split("/"))["status"]


def open_work(hub, run):
    return sorted(i["step_id"] for i in hub.db.items.find(
        {"run_id": run["id"], "kind": {"$in": ["task", "gate"]}, "status": {"$in": ["open", "claimed"]}}))


def moves(hub, ref):
    return hub.db.events.count({"action": "record.transitioned", "subject": ref})


def answer(hub, run, who, note, step="piece"):
    hub.engine.complete(who, item_for(hub, run, step), {"note": note})


def items(hub, run):
    """Every sub-task made for the run, as ``(its title, its state)``, in the order they were made."""
    return [(i["step_title"], i["status"]) for i in sorted(hub.db.items.find({"run_id": run["id"], "step_id": "piece", "parent_id": {"$ne": None}}),
                                                           key=lambda i: i["step_started_at"])]


def states(hub, run):
    """Each sub-task with where it is."""
    run = hub.engine.run(run["id"])
    step = hub.workflow(run["workflow_id"], run["version"])[0].step("piece")
    return [(s["title"], s["state"]) for s in hub.engine.subtasks(run, step)]


def waiting(hub, run):
    return hub.db.items.get(hub.engine.run(run["id"])["item"])["waiting"]


def test_each_part_is_a_sub_task_of_its_own_and_the_record_moves_when_none_is_left(hub):
    ref, run, who = begin(hub)
    before = moves(hub, ref)
    assert items(hub, run) == [("Do piece: Aims", "open")] and waiting(hub, run) == "Do piece: 0 of 3 done"
    answer(hub, run, who, "a")
    assert SAVED == [("Aims", "a")]                                                 # saved as it is made
    assert items(hub, run) == [("Do piece: Aims", "done"), ("Do piece: Method", "open")]
    assert waiting(hub, run) == "Do piece: 1 of 3 done"
    assert status(hub, ref) == "draft" and moves(hub, ref) == before                # the record has not moved
    assert hub.engine.item(item_for(hub, run, "piece"))["assignee"] == who["id"]    # and the work is still theirs
    answer(hub, run, who, "b")
    answer(hub, run, who, "c")
    assert SAVED == [("Aims", "a"), ("Method", "b"), ("Costs", "c")] and open_work(hub, run) == []
    assert status(hub, ref) == "review" and moves(hub, ref) == before + 1
    assert hub.engine.run(run["id"])["status"] == "completed"


def test_each_sub_task_is_planned_then_in_progress_then_done_or_failed(hub):
    ref, run, who = begin(hub)
    assert states(hub, run) == [("Aims", "planned"), ("Method", "planned"), ("Costs", "planned")]
    hub.engine.claim(who, item_for(hub, run, "piece"))
    assert states(hub, run) == [("Aims", "in-progress"), ("Method", "planned"), ("Costs", "planned")]
    answer(hub, run, who, "a")
    assert states(hub, run) == [("Aims", "done"), ("Method", "planned"), ("Costs", "planned")]
    answer(hub, run, who, "bad")
    assert states(hub, run) == [("Aims", "done"), ("Method", "failed"), ("Costs", "planned")]
    now = hub.engine.run(run["id"])
    failed = hub.engine.subtasks(now, hub.workflow("pieces-flow", now["version"])[0].step("piece"))[1]
    assert "cannot be kept" in failed["error"] and failed["by"] == who["id"]
    hub.pack.actions["test.keep"] = lambda *a: LEFT.pop(0) and None                 # mended, and tried again
    hub.engine.retry(M(hub, "rana") if hub.is_policy_owner(M(hub, "rana")) else who, run["id"], "keep-piece", "mended")
    assert states(hub, run) == [("Aims", "done"), ("Method", "done"), ("Costs", "planned")]
    answer(hub, run, who, "c")
    assert states(hub, run) == [("Aims", "done"), ("Method", "done"), ("Costs", "done")]
    assert hub.engine.run(run["id"])["status"] == "completed"


def test_a_list_that_is_empty_when_the_record_arrives_asks_no_one_and_saves_nothing(hub):
    ref, run, _ = begin(hub, left=())
    assert items(hub, run) == [] and SAVED == [] and status(hub, ref) == "review"
    done = hub.engine.run(run["id"])
    assert done["status"] == "completed" and done["steps"]["keep-piece"]["state"] == "skipped"


def test_what_a_save_adds_to_the_list_is_done_too(hub):
    ref, run, who = begin(hub, left=("Aims",))
    hub.pack.actions["test.keep"] = lambda engine, run, step, params, actor: LEFT.__setitem__(slice(None), ["More"] if params["note"] == "a" else [])
    answer(hub, run, who, "a")
    assert items(hub, run) == [("Do piece: Aims", "done"), ("Do piece: More", "open")] and status(hub, ref) == "draft"
    answer(hub, run, who, "b")
    assert status(hub, ref) == "review"


def test_work_beside_it_is_left_alone_and_the_record_moves_when_all_of_it_is_done(hub):
    ref, run, who = begin(hub, HEAD + state("draft", task("piece"), task("other", script=False)) + state("review") + edge("written", "draft", "review"))
    other = item_for(hub, run, "other")
    answer(hub, run, who, "a")
    assert open_work(hub, run) == ["other", "piece"] and item_for(hub, run, "other") == other
    answer(hub, run, who, "x", "other")
    answer(hub, run, who, "b")
    assert open_work(hub, run) == ["piece"] and status(hub, ref) == "draft"         # the other is done, and stays done
    answer(hub, run, who, "c")
    assert status(hub, ref) == "review"


def test_a_save_that_fails_waits_for_a_policy_owner_and_goes_on_from_there(hub):
    ref, run, who = begin(hub)
    answer(hub, run, who, "bad")
    st = hub.engine.run(run["id"])["steps"]
    assert st["keep-piece"]["state"] == "failed" and "cannot be kept" in st["keep-piece"]["error"]
    assert open_work(hub, run) == [] and status(hub, ref) == "draft" and LEFT == ["Aims", "Method", "Costs"]
    hub.pack.actions["test.keep"] = lambda *a: LEFT.pop(0) and None
    hub.engine.retry(M(hub, "rana") if hub.is_policy_owner(M(hub, "rana")) else who, run["id"], "keep-piece", "mended")
    assert open_work(hub, run) == ["piece"] and items(hub, run)[-1] == ("Do piece: Method", "open")


def test_a_list_that_cannot_be_read_keeps_nothing_of_the_answer(hub):
    """Whether something is left is decided with the save: a list that fails takes the save back, so a second try saves it once."""
    ref, run, who = begin(hub)

    def act_write(engine, run, step, params, actor):
        rtype, rid = run["record"].split("/")
        engine.hub.records.update(rtype, rid, {**engine.hub.records.read(rtype, rid), "title": params["note"]})
    hub.pack.actions["test.keep"] = act_write
    hub.pack.providers["test-left"] = lambda *a: "Aims"
    answer(hub, run, who, "a")
    st = hub.engine.run(run["id"])["steps"]["keep-piece"]
    assert st["state"] == "failed" and "gave no list of titles" in st["error"]
    assert hub.records.read(*ref.split("/"))["title"] == "Hoist report"


def test_a_save_that_fails_sends_the_record_where_it_says(hub):
    ref, run, who = begin(hub, HEAD + state("draft", task("piece", more='on_fail = "mending"\n')) + state("mending", task("mend", script=False))
                          + state("review") + edge("written", "draft", "review") + edge("mended", "mending", "review"))
    answer(hub, run, who, "a")
    answer(hub, run, who, "bad")
    assert open_work(hub, run) == ["mend"] and hub.engine.run(run["id"])["at"] == "mending"
    answer(hub, run, who, "x", "mend")
    assert status(hub, ref) == "review" and hub.engine.run(run["id"])["status"] == "completed"


def test_a_list_that_never_empties_is_stopped(hub, monkeypatch):
    monkeypatch.setattr(enginemod, "MAX_SUBTASKS", 3)
    ref, run, who = begin(hub, left=list("vwxyz"))
    for note in "abcd":
        answer(hub, run, who, note)
    st = hub.engine.run(run["id"])["steps"]["keep-piece"]
    assert [n for _, n in SAVED] == ["a", "b", "c"] and st["state"] == "failed" and "has had 3 sub-tasks" in st["error"]


@pytest.mark.parametrize("flow, words", [
    (HEAD + state("draft", task("piece")) + state("review") + edge("a", "draft", "review") + edge("b", "draft", "review"), "exactly one way out"),
    (HEAD + state("draft", task("piece", more='on_fail = "draft"\n')) + state("review") + edge("a", "draft", "review"), "names the state the work is in"),
    (HEAD + state("draft", task("piece", more='on_fail = "nowhere"\n')) + state("review") + edge("a", "draft", "review"), "'nowhere' is not one of"),
    (FLOW.replace("provider:test-left", "provider:test-none"), "there is no provider 'test-none'"),
    (FLOW.replace("provider:test-left", "test-left"), "subtasks names the provider"),
    (FLOW.replace('action = "test.keep"', 'action = "own.keep"'), "not one of the organization's own"),
    (HEAD + state("draft", task("piece", more='on_fail = "review"\n'), task("other", script=False)) + state("review") + edge("a", "draft", "review"),
     "one piece of work"),
    (FLOW.replace('action = "test.keep"', 'action = "test.nothing"'), "test.nothing"),
    (FLOW.replace('action = "test.keep"\n', ""), "save names its action"),
    (FLOW[:FLOW.index("[state.work.save]")] + state("review") + edge("written", "draft", "review"), "save is the script that keeps its answer to each sub-task"),
    (FLOW.replace('kind = "task"', 'kind = "automation"\naction = "test.keep"'), "subtasks is for a task"),
    (FLOW.replace('action = "test.keep"', 'acton = "test.keep"'), 'unknown key "acton"'),
])
def test_what_it_may_not_say_is_refused_in_words(hub, flow, words):
    scripts(hub, "Aims")
    hub.approve(M(hub, "amara"), "type", "Writeup", hub.propose("type", M(hub, "rana"), TYPE, "p")["version"])
    with pytest.raises(Invalid) as no:
        hub.propose_workflow(M(hub, "rana"), flow, "p")
    assert any(words in p for p in no.value.problems), no.value.problems


def test_a_task_without_a_list_has_its_answer_kept_in_its_state_too(hub):
    """``save`` alone: the script keeps the one answer before the record moves, and one that fails leaves the record where it is."""
    ref, run, who = begin(hub, FLOW.replace('subtasks = "provider:test-left"\n', ""))
    step = hub.workflow("pieces-flow")[0].step("piece")
    assert step.edge_label == "Go written" and not step.on_edge                     # its button says the way on, which the script comes before
    answer(hub, run, who, "bad")
    assert hub.engine.run(run["id"])["steps"]["keep-piece"]["state"] == "failed" and status(hub, ref) == "draft"
    hub.pack.actions["test.keep"] = lambda *a: SAVED.append("kept")
    hub.engine.retry(M(hub, "rana") if hub.is_policy_owner(M(hub, "rana")) else who, run["id"], "keep-piece", "mended")
    assert SAVED == ["kept"] and status(hub, ref) == "review" and hub.engine.run(run["id"])["status"] == "completed"


def test_the_history_tells_each_sub_task(hub):
    ref, run, who = begin(hub)
    for note in "abc":
        answer(hub, run, who, note)
    lines = [ln for st in hub.record_journey(who, ref)["stages"] for ln in st["lines"] if ln["kind"] == "work"]
    assert [ln.get("title") for ln in lines] == ["Do piece: Aims", "Do piece: Method", "Do piece: Costs"]


@pytest.fixture
def page(hub):
    """A page as a member is given it, its markup taken for ``|``."""
    from nova.web.server import App, make_handler
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(App(hub, dev=True)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()

    def get(path, member):
        asked = urllib.request.Request(f"http://127.0.0.1:{httpd.server_port}{path}", headers={"Cookie": f"nova_as={member}"})
        got = re.sub(r"(?s)<(script|style|svg).*?</\1>", "", urllib.request.urlopen(asked, timeout=60).read().decode())
        return re.sub(r"\|[|\s]*", "|", re.sub(r"<[^>]+>", "|", got))
    yield get
    httpd.shutdown()
    httpd.server_close()


def test_the_record_s_page_lists_every_sub_task_and_how_far_it_is(hub, page):
    ref, run, who = begin(hub)
    answer(hub, run, who, "a")
    answer(hub, run, who, "bad")
    got = page(f"/records/{ref}", "amara")
    assert re.search(r"Do piece \|1 of 3 done\|Aims\|Done\|.*?\|Method\|Failed\|.*?\|Costs\|Planned\|", got, re.S), got
    assert "Stuck: " in got and "cannot be kept" in got and "side by side" not in got
    hub.engine.cancel(who, run["id"], "enough")
    assert "|Planned|" not in page(f"/records/{ref}", "amara")   # over with the work


def test_whoever_may_do_the_open_one_does_it_on_the_record_s_page(hub, page):
    ref, run, who = begin(hub)
    got = page(f"/records/{ref}", "amara")
    part = got[got.index("0 of 3 done|Aims"):got.index("|Method|Planned|")]
    assert "|Done…|" in part and "Go written" not in part, part   # its own button, not the way out's


def test_the_workflow_s_page_and_its_approver_are_told(hub):
    from nova.web.server import App
    begin(hub)
    wf = hub.workflow("pieces-flow")[0]
    said = str(App(hub, dev=True).flow_details(wf)["states"]["draft"])
    assert "Done as sub-tasks" in said and "listed by: test-left" in said and "action: test.keep" in said


def test_it_survives_a_round_trip_through_bpmn(hub):
    from nova import bpmn, workflows
    begin(hub)
    text = bpmn.export_bpmn(hub.workflow("pieces-flow")[0])
    assert text.count("standardLoopCharacteristics") == 1   # drawn as the work done over and over, and nothing else is
    back = workflows.parse(bpmn.import_bpmn(text).source).step("piece")
    assert back.subtasks == "provider:test-left"
