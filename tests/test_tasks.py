"""The module ``tasks`` (#510, phase 9): work kept in a space or under other work, to any depth, with the space's numbers; two presses from
To do to Done; a review by someone other than whoever did the work, where the space asks for one; and a word, once, to whoever has a
task that is past its date. In the neutral boatyard (``tests/tasks_yard.py``)."""
import json
import re
from datetime import datetime, timedelta

import pytest

from conftest import M, notices_told
from nova import pack as packmod
from nova.hub import Denied, Invalid, NotFound
from nova.owners import MAX_OWNER_DEPTH
from panel_lines import panel_of
from tasks_yard import a_yard, go, has, reviewed, space, status, stored, task, work
from test_module_added_pages import _get


@pytest.fixture
def hub(tmp_path_factory, monkeypatch):
    return a_yard(tmp_path_factory, monkeypatch)


@pytest.fixture
def looser(tmp_path_factory, monkeypatch):
    """A yard where the shipwrights and the yard's leads move tasks, and the dock office writes them only."""
    def edit(doc):
        doc["access"]["schemes"]["tasks"] = {**doc["access"]["schemes"]["tasks"], "move": ["shipwright", "yard-lead"]}
    return a_yard(tmp_path_factory, monkeypatch, edit=edit, key="tasks-movers")


def quick(hub, who, ref) -> dict:
    """The ways on that ``who`` is offered, each with whether it asks for anything first."""
    item = work(hub, ref)
    run, _, step = hub.engine.step_of(item)
    return {o: hub.engine.asks_first(M(hub, who), run, step, o) for o in hub.engine.open_outcomes(run, step, M(hub, who), item)}


def notices(hub, who, words) -> list:
    return [i for i in notices_told(hub, {"kind": "notice", "assignee": who}) if words in i["title"]]


# ------------------------------------------------------------------------------------------ where a task is, and its number
def test_a_task_has_its_spaces_number_seven_levels_down(hub):
    at = web = space(hub)
    for n in range(1, 8):
        at = task(hub, at, f"Level {n}")
        assert hub.key_of(at) == f"WEB-{n}"
    assert stored(hub, web)["code"] == "WEB"
    assert hub.key_of(task(hub, space(hub, "Customer portal"))) == "CP-1"


def test_a_task_too_deep_is_refused_in_words_and_never_made_without_a_number(hub):
    at = space(hub)
    for n in range(MAX_OWNER_DEPTH):
        at = task(hub, at)
    with pytest.raises(Invalid, match="A task, with what is under it, is kept at most 16 levels deep"):
        task(hub, at)
    assert hub.records.count("Task") == MAX_OWNER_DEPTH and all(hub.key_of(f"Task/{r['id']}") for r in hub.records.search("Task", limit=None))


def test_sections_are_the_spaces_own(hub):
    web, other = space(hub), space(hub, "Winter storage")
    part = lambda place, name: {"reference": f"Section/{hub.create_record(M(hub, 'bo'), 'Section', {'name': name, 'owned_by': {'reference': place}})['id']}"}  # noqa: E731
    top, design = task(hub, web, "Launch"), part(web, "Design")
    one = task(hub, web, "Header", section=design)
    with pytest.raises(Invalid):
        task(hub, web, section=part(other, "Sails"))
    hub.place(M(hub, "mel"), one, top)                                                      # under a task: in no section of the space
    assert "section" not in stored(hub, one) and stored(hub, one)["meta"]["versionId"] == "1" and hub.key_of(one) == "WEB-2"


# ------------------------------------------------------------------------------------------ how it goes
def test_two_presses_and_nothing_asked_from_to_do_to_done(hub):
    ref = task(hub, space(hub))
    assert (status(hub, ref), has(hub, ref), work(hub, ref)["assignee"]) == ("to-do", "bo", "bo")
    assert quick(hub, "bo", ref) == {"begin": False, "drop": False}
    go(hub, "bo", ref, "begin")
    assert quick(hub, "bo", ref) == {"finish": False, "put-back": False, "stop": False}
    go(hub, "bo", ref, "finish")
    assert status(hub, ref) == "done" and hub.finished([stored(hub, ref)]) == {ref}


def test_a_finished_task_is_reopened_with_a_reason_and_is_their_work_again(hub):
    ref = task(hub, space(hub))
    go(hub, "bo", ref, "begin", "put-back", "begin", "finish")
    (back,) = hub.transition_screen(M(hub, "bo"), ref)["may"]
    assert (back["to"], back["label"], back["asks_first"]) == ("in-progress", "Reopen", True)
    with pytest.raises(Invalid, match="why"):
        hub.move_record(M(hub, "bo"), ref, "in-progress")
    hub.move_record(M(hub, "bo"), ref, "in-progress", comment="Not quite")
    assert work(hub, ref)["assignee"] == "bo"
    go(hub, "bo", ref, "stop")
    assert status(hub, ref) == "wont-do"
    hub.move_record(M(hub, "bo"), ref, "to-do", comment="We need it after all")
    go(hub, "bo", ref, "begin", "finish")
    assert status(hub, ref) == "done"


def test_a_task_waits_for_what_is_under_it_at_every_level(hub):
    top = task(hub, space(hub))
    child = task(hub, top)
    deep = task(hub, child)
    go(hub, "bo", top, "begin")
    with pytest.raises(Invalid, match="2 records under it are still open"):
        go(hub, "bo", top, "finish")
    go(hub, "bo", deep, "drop")                                                              # one that won't be done is waited for no more
    with pytest.raises(Invalid, match="1 record under it is still open"):
        go(hub, "bo", top, "finish")
    go(hub, "bo", child, "begin", "finish")
    go(hub, "bo", top, "finish")
    assert [status(hub, r) for r in (top, child, deep)] == ["done", "done", "wont-do"]


def test_how_far_a_space_is_leaves_out_what_wont_be_done(hub):
    web = space(hub)
    done, dropped, top = task(hub, web), task(hub, web), task(hub, web)
    under = task(hub, top)
    go(hub, "bo", done, "begin", "finish")
    go(hub, "bo", dropped, "drop")
    go(hub, "bo", top, "begin")
    assert hub.under(M(hub, "bo"), web).progress == {"todo": 1, "doing": 1, "done": 1}
    go(hub, "bo", under, "drop")
    assert hub.under(M(hub, "bo"), web).progress == {"todo": 0, "doing": 1, "done": 1}
    page = re.sub(r"<[^>]+>", "", _get(hub, "bo", f"/records/{web}"))
    assert "1 of 2 done" in page


@pytest.mark.parametrize("yard", ["hub", "looser"])
def test_giving_the_task_to_someone_gives_them_the_work_at_every_stage(yard, request):
    hub = request.getfixturevalue(yard)
    ref = task(hub, space(hub))
    hub.assign(M(hub, "mel"), ref, "finn")
    assert (has(hub, ref), work(hub, ref)["assignee"]) == ("finn", "finn")
    with pytest.raises(Denied):
        go(hub, "bo", ref, "begin")                                                          # it is no longer theirs
    go(hub, "finn", ref, "begin")
    hub.assign(M(hub, "finn"), ref, "bo")
    assert (has(hub, ref), work(hub, ref)["assignee"]) == ("bo", "bo")
    go(hub, "bo", ref, "finish")
    assert status(hub, ref) == "done" and has(hub, ref) == "bo"


# ------------------------------------------------------------------------------------------ a space that has work looked at
def test_whoever_did_the_work_does_not_approve_it(hub):
    ref = task(hub, reviewed(hub))
    go(hub, "bo", ref, "begin", "send")
    before = stored(hub, ref)
    with pytest.raises(Denied):
        go(hub, "bo", ref, "approve")
    assert stored(hub, ref) == before and status(hub, ref) == "in-review"
    why = "You did 'Do it': whoever did it does not also do this."   # and the page says so, to them alone
    assert why in _get(hub, "bo", f"/records/{ref}") and why not in _get(hub, "una", f"/records/{ref}")
    go(hub, "una", ref, "approve")
    now = stored(hub, ref)
    assert (now["status"], now["approved_by"], has(hub, ref)) == ("done", "una", "bo")      # and it is back with whoever did it


def test_one_sent_back_says_why_and_is_with_whoever_did_it(hub):
    ref = task(hub, reviewed(hub))
    go(hub, "bo", ref, "begin", "send")
    with pytest.raises(Invalid, match="why"):
        go(hub, "una", ref, "send-back")
    go(hub, "una", ref, "send-back", comment="The bolts are loose")
    assert (status(hub, ref), has(hub, ref), work(hub, ref)["assignee"]) == ("in-progress", "bo", "bo")
    go(hub, "bo", ref, "send")
    go(hub, "una", ref, "approve")
    assert status(hub, ref) == "done"


def test_an_approved_task_that_is_reopened_is_reviewed_again(hub):
    ref = task(hub, reviewed(hub))
    go(hub, "bo", ref, "begin", "send")
    go(hub, "una", ref, "approve")
    hub.move_record(M(hub, "bo"), ref, "in-progress", comment="It leaks again")
    go(hub, "bo", ref, "send")
    assert status(hub, ref) == "in-review"


def test_what_is_open_under_it_keeps_it_from_a_review(hub):
    ref = task(hub, reviewed(hub))
    child = task(hub, ref)
    go(hub, "bo", ref, "begin")
    with pytest.raises(Invalid, match="1 record under it is still open"):
        go(hub, "bo", ref, "send")
    go(hub, "bo", child, "drop")
    go(hub, "bo", ref, "send")


# ------------------------------------------------------------------------------------------ past its date
def test_whoever_has_it_is_told_once_of_each_date_that_passed(hub):
    today = hub.engine.now().date()
    morning = lambda n: datetime(*(today + timedelta(days=n)).timetuple()[:3], 7, 0)         # noqa: E731
    on = lambda n: (today + timedelta(days=n)).isoformat()                                   # noqa: E731
    web = space(hub)
    late, done, dateless = task(hub, web, due=on(2)), task(hub, web, due=on(2)), task(hub, web)
    go(hub, "bo", done, "begin", "finish")
    hub.assign(M(hub, "bo"), late, "mel")
    hub.engine.tick(morning(2))
    assert not notices(hub, "mel", "was due")                                                # due today is not late
    for n in (3, 4, 5):
        hub.engine.tick(morning(n))
    (told,) = notices(hub, "mel", "was due")
    assert told["title"] == f"WEB-1 was due on {on(2)}" and told["priority"] == "urgent"
    assert len(list(hub.db.runs.find({"workflow_id": "tasks-overdue"}))) == 1                # and no run is made each morning to say nothing
    assert not notices(hub, "bo", "was due") and stored(hub, late)["overdue_told"] == on(2)
    assert all("overdue_told" not in stored(hub, r) for r in (done, dateless))
    hub.update_record(M(hub, "mel"), late, {"due": on(6)})
    hub.engine.tick(morning(6))
    assert len(notices(hub, "mel", "was due")) == 1
    hub.engine.tick(morning(7))
    assert [i["title"][-10:] for i in notices(hub, "mel", "was due")] == [on(2), on(6)]
    go(hub, "mel", late, "begin", "finish")                                                  # done late: nothing is left to look at
    assert not [i for i in notices(hub, "mel", "was due") if i["status"] == "open"]


# ------------------------------------------------------------------------------------------ who sees it, and its pages
def test_a_private_spaces_tasks_are_not_there_for_anyone_else(hub):
    ref = task(hub, space(hub, "Refit", people=["mel", "bo"]), "Survey the keel")
    assert hub.read_record(M(hub, "mel"), ref)["title"] == "Survey the keel"
    with pytest.raises((Denied, NotFound)):
        hub.read_record(M(hub, "finn"), ref)
    assert "Survey the keel" not in _get(hub, "finn", "/records/Task")


def test_its_pages_are_there(hub):
    web = space(hub)
    ref = task(hub, web, "Survey the keel", due="2026-12-01")
    under = task(hub, ref, "Haul her out")
    hub.create_record(M(hub, "mel"), "Section", {"name": "Ashore", "owned_by": {"reference": web}})
    for path in ("/records/Task", "/records/Section", f"/records/{web}", f"/records/{ref}", f"/records/{under}", "/records/Task/new",
                 f"/records/Task/new?owned_by={ref}"):
        assert _get(hub, "mel", path)
    page = _get(hub, "bo", f"/records/{ref}")
    assert "WEB-1" in page and "Survey the keel" in page and re.search(r">\s*Start\s*<", page)
    assert "Told it is overdue" not in page


def test_ten_tasks_are_typed_into_a_space_without_leaving_its_list(hub):
    """On its List, on its board's first column and under a task: a title and Enter. A task is what is offered first."""
    web = space(hub)
    rid = web.partition("/")[2]
    of_box = lambda page: re.findall(r'<form method="post" action="/records/(\w+)/add" class="aip".*?aria-label="(Add [^"]*)"[^>]*enterkeyhint', page, re.S)
    empty = {}
    for tab, where in (("list", "Add a record to List"), ("board", "Add a task to To do")):   # an empty one too; no work is done on what else a space keeps here
        empty[tab] = _get(hub, "mel", f"/records/{web}?tab=view-base-space-{tab}-{rid}")
        assert of_box(empty[tab]) == [("Task", where)], tab
    ref = task(hub, web, "Survey the keel")
    for tab, before in empty.items():   # as many areas to draw again with the first one as with none: the page need not be loaded anew
        now = _get(hub, "mel", f"/records/{web}?tab=view-base-space-{tab}-{rid}")
        assert before.count("data-ip-area") == now.count("data-ip-area") == 2, tab
    assert of_box(_get(hub, "mel", f"/records/{ref}")) == []   # nothing under it yet: its button opens the form
    task(hub, ref, "Haul her out")
    page = _get(hub, "mel", f"/records/{ref}")
    assert of_box(page) == [("Task", "Add a task to Survey the keel")] and f'data-id="{ref}"' in panel_of(page)   # though the left panel has tasks too


def test_the_module_stands_on_spaces_alone_and_names_no_group():
    said = json.loads((packmod.MODULES_DIR / "tasks" / "module.json").read_text())
    assert said["module"]["requires"] == ["spaces>=2"] and not said.get("needs_groups")
    words = " ".join(p.read_text() for p in (packmod.MODULES_DIR / "tasks").rglob("*.json"))
    assert not re.search(r'"(roles|only_by|people_role|escalate_to|groups)"', words)
