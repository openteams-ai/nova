"""An agent's answer through an action that changes nothing, into a document (#770, ``nova/through.py``): ``through`` on the one unread
automation of the way out of the agent's work. All invented: the bid of ``tests/test_dms_required_fields.py`` and the sheets of
``tests/builders/agent_writes.py``."""
import io
import json
import zipfile
from types import SimpleNamespace

import pytest

from builders import agent_writes as world
from builders.agent_writes import AGENT, drafted
from coedit_host import require_collabora
from conftest import M, set_access
from dmstree import read
from nova import agent_writes, web_access
from nova.hub import Invalid
from dmslib import collabora as cool
from dmstree import ref, space
from test_dms_fill_comments import attach, cover, history
from test_dms_required_fields import dlib, dms, docs_of, file_of, made  # noqa: F401 - dms is a fixture
from test_dms_templates import fake  # noqa: F401 - fake is a fixture
from test_internet_isolation import internet_on  # noqa: F401 (a fixture)
from test_own_actions import a_problem, approved

SECRET = "Harbour Yard"
CODE = ("def run(input):\n    import json\n    p = input['params']\n    return {'output': {'document': p['doc'], "
        "'values': json.dumps({'client': p['body']})}}\n")
OUTPUT = [{"name": "document", "type": "string"}, {"name": "values", "type": "text"}]


COMMENTS = {"writes": {"comment": True}, "params": [{"name": "body", "type": "string"}, {"name": "doc", "type": "string"},
                                                   {"name": "by", "type": "member"}]}


def work_out(**over) -> str:
    doc = {"id": "work-out", "title": "Work out the cover", "record": "DocumentPackage",
           "params": [{"name": "body", "type": "string"}, {"name": "doc", "type": "string"}], "output": OUTPUT, "code": CODE}
    return json.dumps({**doc, **over})


@pytest.fixture
def made_(request, dms, fake, monkeypatch, internet_on):
    h = dms
    monkeypatch.setattr(h.pack, "internet", world.OUTSIDE, raising=False)
    monkeypatch.setattr(web_access, "states_for", lambda *a: frozenset())
    pkg = made(h)
    letter = docs_of(h, pkg)["Cover letter"][0]
    attach(h, letter, cover(), "Cover.docx")
    for name in ("BATCH", "SHEET") if getattr(request, "param", None) != "as built" else ():   # (in documents' scheme: the same readers)
        monkeypatch.setattr(world, name, {**getattr(world, name), "scheme": "documents"})
    refs = world.build(h)
    approved(h, work_out())
    if not getattr(request, "param", None):   # the run is about the package the letter belongs to, as a fill is
        first = json.loads(world.drafting({"action": "record.comment", "params": {"body": "x", "by": "amara"}}, WID))
        try:
            world.in_force(h, json.dumps({**first, "record": "DocumentPackage"}))
        except Invalid as e:
            raise AssertionError(e.problems) from None
        people, agent = M(h, "amara")["roles"], M(h, AGENT)["roles"]
        set_access(h, WID, start=people, exits={"to-check": agent, "finish": people})
        refs["run"] = pkg
    return h, refs, letter


def writing(letter: str, way=None, **over) -> dict:
    way = {"action": "own.work-out", "params": {"body": "{{write.body}}", "doc": letter}, "as": "workflow", **(way or {})}
    return {"action": "dms.fill-document", "unread": True, "through": way,
            "params": {"document": "{{through.document}}", "values": "{{through.values}}", "mark": False}, **over}


WID = "covering"


def drafting(step, **over):
    return json.dumps({**json.loads(world.drafting(step, WID, web=True, **over)), "record": "DocumentPackage"})


def run_(h, refs, step, body=SECRET):
    try:
        world.in_force(h, drafting(step))
    except Invalid as e:
        raise AssertionError(e.problems) from None
    return drafted(h, WID, refs["run"], body)


def refused(h, source):
    with pytest.raises(Invalid) as e:
        h.propose_workflow(M(h, "jo"), source, "x")
    return e.value.problems


def test_the_document_is_filled_and_says_nobody_has_read_it(made_):
    h, refs, letter = made_
    run, st = run_(h, refs, writing(letter))
    assert st["state"] == "done", st
    assert any(SECRET in str(f) for f in dlib(h).package_fields.held_words(file_of(h, letter), "docx").values())
    mark = agent_writes.mark_of(read(h, letter))
    assert mark["by"] == M(h, AGENT)["name"] and mark["words"] is True
    assert (read(h, letter).get("meta") or {}).get("kept", {}).get("outside") is True
    assert "Filled: Client." in history(h, letter)


def test_what_the_action_worked_out_is_kept_nowhere(made_):
    h, refs, letter = made_
    approved(h, work_out(code=CODE.replace("p['body']", "'WORKED:' + p['body']")))
    run, st = run_(h, refs, writing(letter))
    assert st["state"] == "done", st
    assert any("WORKED:" in str(f) for f in dlib(h).package_fields.held_words(file_of(h, letter), "docx").values())
    assert "WORKED:" not in json.dumps(run, default=str)
    assert "WORKED:" not in json.dumps(list(h.db.events.find({})), default=str)
    assert "WORKED:" not in json.dumps(list(h.db.items.find({})), default=str)


@pytest.mark.parametrize("over, words", [
    (COMMENTS, "changes something"),
    ({"writes": {"set": ["title"]}}, "changes something"),
    ({"writes": {"notice": True}}, "changes something"),
    ({"goes_on": True, "code": CODE.replace("run(input)", "run(input, nova)")}, "goes on later"),
    ({"refuses": True}, "may refuse"),
])
def test_an_action_that_changes_or_reaches_is_not_approved_in_between(made_, over, words):
    h, refs, letter = made_
    try:
        approved(h, work_out(**over))
    except Invalid as e:
        raise AssertionError(e.problems) from None
    a_problem(refused(h, drafting(writing(letter))), words)


def test_one_that_fetches_is_not_approved_in_between(made_, monkeypatch):
    h, refs, letter = made_
    real = h.action
    monkeypatch.setattr(h, "action", lambda *a, **k: (lambda got, row: (_fetching(got), row))(*real(*a, **k)))
    a_problem(refused(h, drafting(writing(letter))), "fetches from the web")


def _fetching(a):
    import dataclasses
    return dataclasses.replace(a, fetches=[{"id": "x", "url": "https://example.org/"}]) if a.id == "work-out" else a


def test_a_later_version_that_writes_makes_the_way_refused_before_anything_is_written(made_):
    h, refs, letter = made_
    world.in_force(h, drafting(writing(letter)))
    run = h.engine.start(M(h, "rana"), WID, record=refs["run"])
    approved(h, work_out(**COMMENTS))
    was = file_of(h, letter)
    h.engine.complete(M(h, AGENT), world.item(h, run, "write")["_id"], {"body": SECRET})
    st = h.engine.run(run["id"])["steps"]["keep"]
    assert st["state"] == "failed" and "changes nothing" in st["error"], st
    assert file_of(h, letter) == was and agent_writes.mark_of(read(h, letter)) is None


@pytest.mark.parametrize("call", ["nova.keep({'x': 1})", "nova.later(5)"])
def test_in_between_it_is_refused_what_only_a_call_does(made_, call):
    h, refs, letter = made_
    approved(h, work_out(code=CODE.replace("def run(input):\n    import json\n", f"def run(input, nova):\n    import json\n    {call}\n")))
    was = file_of(h, letter)
    run, st = run_(h, refs, writing(letter))
    assert st["state"] == "failed", st
    assert file_of(h, letter) == was


def test_its_error_and_log_say_nothing_of_the_answer(made_):
    h, refs, letter = made_
    approved(h, work_out(code="def run(input):\n    print(input['params']['body'])\n    raise ValueError(input['params']['body'])\n"))
    run, st = run_(h, refs, writing(letter), body="UNSAID words")
    assert st["state"] == "failed" and "UNSAID" not in st["error"], st
    events = [e for e in h.db.events.find({"run_id": run["id"]}) if e["action"] != "item.completed"]
    assert "UNSAID" not in json.dumps(events, default=str)


def test_what_the_document_refuses_is_said_without_the_words(made_):
    h, refs, letter = made_
    approved(h, work_out(code=CODE.replace("{'client': p['body']}", "{p['body']: 'x'}")))
    run, st = run_(h, refs, writing(letter), body="UNSAID words")
    assert st["state"] == "failed" and "UNSAID" not in st["error"], st


def test_only_a_draft_is_written(made_):
    h, refs, letter = made_
    world.in_force(h, drafting(writing(letter)))
    run = h.engine.start(M(h, "rana"), WID, record=refs["run"])
    real = type(h).at_start
    was = file_of(h, letter)
    h.at_start = lambda doc: False if doc.get("resourceType") == "Document" else real(h, doc)
    h.engine.complete(M(h, AGENT), world.item(h, run, "write")["_id"], {"body": SECRET})
    st = h.engine.run(run["id"])["steps"]["keep"]
    del h.at_start
    assert st["state"] == "failed" and "only a draft is filled" in st["error"], st
    assert file_of(h, letter) == was


def test_one_open_in_the_editor_is_not_written(made_, monkeypatch):
    h, refs, letter = made_
    from nova import hooks
    monkeypatch.setattr(hooks, "held_open", lambda *a: True)
    was = file_of(h, letter)
    run, st = run_(h, refs, writing(letter))
    assert st["state"] == "failed" and "open in the editor" in st["error"], st
    assert file_of(h, letter) == was


def test_who_may_read_the_document_is_asked_against_what_the_action_read(made_, monkeypatch):
    h, refs, letter = made_
    from nova.engine import Engine
    asked = []

    def carries(self, run, block, target, fields=()):
        asked.append((target, list(fields)))
        return False
    monkeypatch.setattr(Engine, "_own_carries", carries)
    was = file_of(h, letter)
    run, st = run_(h, refs, writing(letter))
    assert asked == [(letter, ["file", "left_blank", "blank_because"])]
    assert st["state"] == "failed" and "another permission specification" in st["error"], st
    assert file_of(h, letter) == was and agent_writes.mark_of(read(h, letter)) is None


def test_who_answered_is_not_the_action_s_to_say(made_):
    h, refs, letter = made_
    approved(h, work_out(output=[*OUTPUT, {"name": "by", "type": "string"}, {"name": "why", "type": "string"}],
                         code=CODE.replace("'document': p['doc']", "'document': p['doc'], 'by': 'sam', 'why': 'Not needed'")))
    step = writing(letter)
    said = {**step, "params": {**step["params"], "by": "{{through.by}}"}}
    assert any("says who answered" in p for p in refused(h, drafting(said)))
    step["params"] = {**step["params"], "left_blank": "{{through.why}}"}
    run, st = run_(h, refs, step)
    assert st["state"] == "failed", st   # (an agent leaves blank only what its template says is needed at times)
    assert not read(h, letter).get("left_blank")


def test_several_documents_are_written_all_or_none(made_):
    h, refs, letter = made_
    pkg_notes = next(r for r, d in ((r, d) for r, d in _all(h)) if d["title"] == "Notes")
    approved(h, work_out(output=[{"name": "documents", "type": "list"}, {"name": "values", "type": "text"}],
                         code=CODE.replace("'document': p['doc']", "'documents': p['doc'].split()")))
    was = file_of(h, letter)
    step = writing(f"{letter} {pkg_notes}")
    step["params"] = {"documents": "{{through.documents}}", "values": "{{through.values}}", "mark": True}
    run, st = run_(h, refs, step)
    assert st["state"] == "failed", st   # (Notes has no file to fill, so neither is written)
    assert file_of(h, letter) == was and agent_writes.mark_of(read(h, letter)) is None


def _all(h):
    from nova import schema  # noqa: F401
    return [(f"Document/{d['id']}", d) for d in h.records.search("Document", limit=None)]


def test_a_write_that_does_more_than_write_the_draft_is_undone(made_, monkeypatch):
    h, refs, letter = made_
    real = h.pack.actions["dms.fill-document"]

    def also_comments(engine, run, step, params, actor):
        out = real(engine, run, step, params, actor)
        engine.hub.create_record(actor, "Sheet", {"title": "Beside it", "owned_by": {"reference": refs["mine"]}})
        return out
    monkeypatch.setitem(h.pack.actions, "dms.fill-document", also_comments)
    was = file_of(h, letter)
    run, st = run_(h, refs, writing(letter))
    assert st["state"] == "failed" and "more than write the draft" in st["error"], st
    assert file_of(h, letter) == was


@pytest.mark.parametrize("change, words", [
    (lambda s: s.pop("through"), "name that action in through"),
    (lambda s: s["through"]["params"].update(body="the answer {{write.body}}"), "exactly one placeholder over write"),
    (lambda s: s["through"].update(params={"doc": "x"}), "given nothing of write"),
    (lambda s: s.update(params={"values": "x"}), "writes nothing through gave back"),
    (lambda s: s["params"].update(values="{{write.body}}"), "exactly one placeholder over through"),
    (lambda s: s["params"].update(values="{{through.nothing}}"), "gives back no"),
    (lambda s: s.pop("unread"), "through goes with unread = true"),
    (lambda s: s.update(action="record.comment"), "listed" if False else "UNREAD"),
])
def test_the_way_is_checked_when_the_workflow_is(made_, change, words):
    h, refs, letter = made_
    step = writing(letter)
    change(step)
    a_problem(refused(h, drafting(step)), words)


def test_nothing_else_reads_the_answer_or_what_came_through(made_):
    h, refs, letter = made_
    a_problem(refused(h, drafting(writing(letter), check={"context": ["write", "keep"]})), "keep")


def test_the_approver_reads_the_way(made_):
    h, refs, letter = made_
    version = h.propose_workflow(M(h, "jo"), drafting(writing(letter)), "x")["version"]
    wf = h.workflow(WID, version)[0]
    said = " ".join(agent_writes.told(h, wf))
    assert ("goes through Work out the cover, which changes nothing, into whichever draft documents Work out the cover names, chosen from the "
            "agent's answer: the file" in said)
    assert "nobody has read it yet" in said and "read the web" in said


@pytest.mark.parametrize("made_", ["as built"], indirect=True)
def test_a_value_of_another_scheme_does_not_reach_the_document(made_):
    h, refs, letter = made_
    approved(h, work_out(record="Sheet"))
    a_problem(refused(h, world.drafting(writing(letter), web=True)), "may read all of that")


def test_several_documents_are_written_in_one_write(made_):
    h, refs, letter = made_
    other = next(r for r, d in _all(h) if d["title"] == "Notes")
    attach(h, other, cover(), "Notes.docx")
    approved(h, work_out(output=[{"name": "documents", "type": "list"}, {"name": "values", "type": "text"}],
                         code=CODE.replace("'document': p['doc']", "'documents': p['doc'].split()")))
    step = writing(f"{letter} {other}")
    step["params"] = {"documents": "{{through.documents}}", "values": "{{through.values}}", "mark": False}
    run, st = run_(h, refs, step)
    assert st["state"] == "done", st
    assert all(agent_writes.mark_of(read(h, r))["words"] for r in (letter, other))


def test_the_save_of_the_work_writes_the_same_way(made_):
    h, refs, letter = made_
    doc = json.loads(drafting(writing(letter)))
    edge = doc["edge"][0]
    doc["state"][0]["work"][0]["save"] = {k: v for k, v in edge.pop("do")[0].items()}
    try:
        world.in_force(h, json.dumps(doc))
    except Invalid as e:
        raise AssertionError(e.problems) from None
    run, st = drafted(h, WID, refs["run"], SECRET)
    assert st["state"] == "done", st
    assert agent_writes.mark_of(read(h, letter))["words"] is True
    assert "through" in " ".join(agent_writes.told(h, h.workflow(WID)[0]))


ASKS = {"asks": {"Batch": ["note"]},
        "code": ("def run(input, nova):\n    import json\n    p = input['params']\n    got = nova.records.find('Batch')\n"
                 "    return {'output': {'document': p['doc'], 'values': json.dumps({'client': ' '.join(str(r['fields'].get('note')) for r in got)})}}\n")}


def reading(letter):
    return writing(letter, way={"reads": ["Batch"], "as": "workflow", "tells_agent": ["Batch -> Document.file", "Batch -> Document.left_blank",
                                                                                     "Batch -> Document.blank_because"]})


def test_what_the_action_reads_is_named_to_the_approver(made_):
    h, refs, letter = made_
    approved(h, work_out(**ASKS))
    version = h.propose_workflow(M(h, "jo"), drafting(reading(letter)), "x")["version"]
    said = " ".join(agent_writes.told(h, h.workflow(WID, version)[0])).lower()
    assert "batch" in said and "note" in said


def test_what_the_action_reads_reaches_only_a_document_whose_readers_may_read_it(made_, monkeypatch):
    h, refs, letter = made_
    approved(h, work_out(**ASKS))
    was = file_of(h, letter)
    from nova import flows
    world.in_force(h, drafting(reading(letter)))
    monkeypatch.setattr(flows, "lets", lambda *a, **k: False)
    run, st = drafted(h, WID, refs["run"], SECRET)
    assert st["state"] == "failed", st
    assert file_of(h, letter) == was


# ------------------------------------------------------------------ where a worker runs the jobs (`nova serve`): two halves
def queued(h, refs, step, body=SECRET, save=False):
    """A run whose agent has answered, the write waiting as a job."""
    h.jobs_async = True
    run = h.engine.start(M(h, "rana"), WID, record=refs["run"])
    h.engine.complete(M(h, AGENT), world.item(h, run, "write")["_id"], {"body": body})
    return h.engine.run(run["id"])


def force(h, step, save=False):
    doc = json.loads(drafting(step))
    if save:
        doc["state"][0]["work"][0]["save"] = doc["edge"][0].pop("do")[0]
    try:
        world.in_force(h, json.dumps(doc))
    except Invalid as e:
        raise AssertionError(e.problems) from None


def keep_of(h, run):
    return h.engine.run(run["id"])["steps"]["keep"]


@pytest.mark.parametrize("save", [False, True])
def test_with_a_worker_the_action_runs_with_no_transaction_open(made_, monkeypatch, save):
    h, refs, letter = made_
    from nova import through
    force(h, writing(letter), save)
    open_, real = [], through.call
    monkeypatch.setattr(through, "call", lambda *a: (open_.append(h.db.in_transaction()), real(*a))[1])
    was = file_of(h, letter)
    run = queued(h, refs, writing(letter), save=save)
    assert keep_of(h, run)["state"] == "queued" and not open_ and file_of(h, letter) == was
    assert h.engine.run_jobs() == 1
    assert keep_of(h, run)["state"] == "done", keep_of(h, run)
    assert open_ == [False] and agent_writes.mark_of(read(h, letter))["words"] is True
    events = [e for e in h.db.events.find({"run_id": run["id"]}) if e["action"] in ("step.started", "step.done", "step.queued")]
    assert events and SECRET not in json.dumps([e for e in events if e["subject"] == "step:keep"], default=str)


def test_a_worker_killed_between_the_halves_leaves_nothing_and_the_job_runs_again(made_):
    h, refs, letter = made_
    force(h, writing(letter))
    was = file_of(h, letter)
    run = queued(h, refs, writing(letter))
    job = h.engine.job_start(run["id"], "keep")
    h.engine.job_call(job)
    assert file_of(h, letter) == was and agent_writes.mark_of(read(h, letter)) is None
    st = h.engine.run(run["id"])["steps"]["keep"]
    h.db.runs.set(run["id"], {"steps.keep": {**st, "started_at": "2020-01-01T00:00:00Z"}})
    assert h.engine.recover_jobs() == 1
    assert keep_of(h, run)["state"] == "queued"
    assert h.engine.run_jobs() == 1 and keep_of(h, run)["state"] == "done"


def test_a_document_that_goes_to_review_between_the_halves_is_not_written(made_, monkeypatch):
    h, refs, letter = made_
    force(h, writing(letter))
    was = file_of(h, letter)
    run = queued(h, refs, writing(letter))
    job = h.engine.job_start(run["id"], "keep")
    got = h.engine.job_call(job)
    real = agent_writes.not_a_draft
    monkeypatch.setattr(agent_writes, "not_a_draft", lambda hub, rec: "is in review" if rec["resourceType"] == "Document" else real(hub, rec))
    h.engine.job_finish(job, *got)
    st = keep_of(h, run)
    assert st["state"] == "failed" and st["error"] == through_words("NOT_DRAFT"), st
    assert file_of(h, letter) == was


def through_words(name):
    from nova import through
    return getattr(through, name)


def test_what_changed_between_the_halves_is_worked_out_again_once_and_then_refused(made_):
    h, refs, letter = made_
    force(h, writing(letter))
    was = file_of(h, letter)
    run = queued(h, refs, writing(letter))

    def change():
        h.update_record(M(h, "rana"), refs["run"], {"title": f"Changed {len(list(h.db.events.find({})))}"})
    for _ in range(2):
        job = h.engine.job_start(run["id"], "keep")
        got = h.engine.job_call(job)
        change()
        h.engine.job_finish(job, *got)
        assert file_of(h, letter) == was
    st = keep_of(h, run)
    assert st["state"] == "failed" and st["error"] == through_words("MOVED"), st


def test_two_saves_at_once_for_one_draft_are_both_written_in_turn(made_):
    h, refs, letter = made_
    force(h, writing(letter), save=True)
    one = queued(h, refs, writing(letter), body="Cedar Lane", save=True)
    two = queued(h, refs, writing(letter), body="Birch Road", save=True)
    jobs = [h.engine.job_start(r["id"], "keep") for r in (one, two)]
    got = [h.engine.job_call(j) for j in jobs]
    for j, g in zip(jobs, got):
        h.engine.job_finish(j, *g)
    assert keep_of(h, one)["state"] == keep_of(h, two)["state"] == "done", (keep_of(h, one), keep_of(h, two))
    held = str(dlib(h).package_fields.held_words(file_of(h, letter), "docx"))
    assert "Cedar Lane" in held and "Birch Road" not in held   # (a field that holds words is not written over)
    assert agent_writes.mark_of(read(h, letter))["n"] == 1
    assert keep_of(h, two)["state"] == "done" and h.engine.run(two["id"])["ctx"]["keep"]["summary"] == "Nothing was written."


def _refused_alike(h, refs, letter, step):
    """The answer of ``step``'s refusal for the cover letter, and for a document that is not there."""
    was = file_of(h, letter)
    run, closed = drafted(h, WID, refs["run"], SECRET)
    assert file_of(h, letter) == was and agent_writes.mark_of(read(h, letter)) is None
    approved(h, work_out(code=CODE.replace("p['doc'], 'values'", "'Document/nothing', 'values'")))
    run, gone = drafted(h, WID, refs["run"], SECRET)
    assert closed["state"] == gone["state"] == "failed", (closed, gone)
    assert closed["error"] == gone["error"] == through_words("NOT_THERE"), (closed, gone)


def test_not_as_the_workflow_a_draft_whoever_answered_may_not_open_reads_as_one_that_is_not_there(made_):
    h, refs, letter = made_   # (the agent reads the web: it opens no document)
    step = writing(letter)
    step["through"].pop("as")
    force(h, step)
    _refused_alike(h, refs, letter, step)


def test_a_draft_that_is_not_the_run_s_reads_as_one_that_is_not_there(made_):
    h, refs, letter = made_
    loose = h.create_record(M(h, "sam"), "Document", {"title": "Loose", "owned_by": {"reference": ref(space(h, "Work"))}})
    other = f"Document/{loose['id']}"
    attach(h, other, cover(), "Cover.docx")
    step = writing(other)
    force(h, step)
    _refused_alike(h, refs, other, step)


BOTH = CODE.replace("{'client': p['body']}", "{'client': p['body'], 'theme': p['body']}")


def a_person_answers(h, monkeypatch, tag):
    """The template says a person answers the field ``tag``."""
    monkeypatch.setattr(dlib(h).package_fields, "definitions_of_document", lambda hub, doc: {tag: {"by": "person"}})


def test_an_agent_s_answer_never_goes_into_a_field_a_person_answers_marked_or_not(made_, monkeypatch):
    h, refs, letter = made_
    a_person_answers(h, monkeypatch, "client")
    approved(h, work_out(code=BOTH))
    run, st = run_(h, refs, writing(letter))
    assert st["state"] == "done", st
    held = dlib(h).package_fields.held_words(file_of(h, letter), "docx")
    assert SECRET in str(held.get("theme")) and SECRET not in str(held.get("client"))
    assert "Filled: Theme." in history(h, letter) and "Left for a person, as the template says: Client." in history(h, letter)
    assert run["ctx"]["keep"]["for_a_person"] == 1 and run["ctx"]["keep"]["summary"].endswith("1 field left for a person.")
    assert "Client" not in json.dumps(run["ctx"]["keep"])   # (which field is for the document's readers)


@pytest.mark.parametrize("by", ["Sarah", "{{send.by}}", "{{write.by_name}}", "Practitioner/{{write.by}}"])
def test_who_answered_is_said_by_nova_never_by_the_workflow_s_words(made_, by):
    h, refs, letter = made_
    step = {"action": "dms.fill-document", "params": {"document": letter, "by": by}}
    assert any("says who answered" in p for p in refused(h, drafting(step)))
    run, _ = run_(h, refs, writing(letter))
    taken = SimpleNamespace(action="dms.fill-document", params={"by": by})
    with pytest.raises(ValueError, match="says who answered"):
        h.engine._said_who_answered(run, taken, {"by": M(h, "amara")["id"]})


FIGURE = {"approach": {"kind": "chart", "source": {"type": "gantt", "title": "Plan", "tasks": [{"name": "Design", "start": 1, "end": 3}]},
                       "caption": "The plan"}}
DRAWN = CODE.replace("{'client': p['body']})", "{'client': p['body']}), 'figures': json.dumps(" + repr(FIGURE) + ")")


@pytest.mark.integration   # a real Collabora
@pytest.mark.parametrize("answered", ["the field is the agent's", "the field is a person's"])
def test_a_figure_worked_out_from_an_answer_is_drawn_with_a_real_collabora(made_, monkeypatch, answered):
    url = require_collabora()
    monkeypatch.setenv("NOVA_COLLABORA_CONVERT_URL", url)
    cool.reset_conversion()
    h, refs, letter = made_
    if "person" in answered:
        a_person_answers(h, monkeypatch, "approach")
    approved(h, work_out(output=[*OUTPUT, {"name": "figures", "type": "text"}], code=DRAWN))
    step = writing(letter)
    step["params"] = {**step["params"], "figures": "{{through.figures}}"}
    run, st = run_(h, refs, step)
    assert st["state"] == "done", st
    data = file_of(h, letter)
    assert any(SECRET in str(v) for v in dlib(h).package_fields.held_words(data, "docx").values())
    xml = zipfile.ZipFile(io.BytesIO(data)).read("word/document.xml").decode()
    assert xml.count("<w:drawing") == (0 if "person" in answered else 1)
    assert agent_writes.mark_of(read(h, letter))["by"] == M(h, AGENT)["name"]
    assert ("The plan" in xml) == ("person" not in answered)


def test_leaving_who_answered_out_gets_no_agent_s_answer_into_a_field_a_person_answers(made_, monkeypatch, fake):
    fake()
    h, refs, letter = made_
    a_person_answers(h, monkeypatch, "client")
    wf = json.loads(world.drafting({"action": "record.comment", "params": {"body": "x", "by": "amara"}}, WID))
    wf["edge"][0].pop("do")   # filled once a person has decided on the answer, so nothing else holds it back
    wf["edge"][1]["do"] = [{"id": "keep", "title": "Fill", "action": "dms.fill-document", 
                            "params": {"document": letter, "values": {"client": "{{write.body}}", "theme": "{{write.body}}"}, "mark": False}}]
    try:
        world.in_force(h, json.dumps({**wf, "record": "DocumentPackage"}))
    except Invalid as e:
        raise AssertionError(e.problems) from None
    run = h.engine.start(M(h, "rana"), WID, record=refs["run"])
    h.engine.complete(M(h, AGENT), world.item(h, run, "write")["_id"], {"body": SECRET})
    h.engine.complete(M(h, "amara"), world.item(h, run, "check")["_id"], {})
    run = h.engine.run(run["id"])
    st = run["steps"]["keep"]
    assert st["state"] == "done", st
    held = dlib(h).package_fields.held_words(file_of(h, letter), "docx")
    assert SECRET in str(held.get("theme")) and SECRET not in str(held.get("client")), held
    assert run["ctx"]["keep"]["person"] == ["Client"]
