"""A package's suggestions acted on by an organization's own workflow (#770): ``provider:dms-changes``, ``dms.save-changes`` and
``dms.leave-suggestions``. The package of ``tests/test_dms_scores.py``; everything is invented."""
import json

import pytest

from builders import agent_writes as world
from builders.agent_writes import AGENT, SKILL
from conftest import M, set_access
from dmslib import filecomments
from dmstree import read
from nova import agent_writes, flows, hooks, web_access
from test_dms_scores import BOT, NOVA, THEME, TEAM, close, dlib, docs_of, dms, file_of, held, idea, key, pkg, save, start  # noqa: F401
from test_internet_isolation import internet_on  # noqa: F401 (a fixture)

WID = "changing-a-bid"
NEW = "The depot moves by rail, three trains a day, so no truck enters the harbour."


def flow():
    improve = {"id": "improve", "title": "Make the changes", "kind": "task", "skill": SKILL, "risk": "low", "context": ["provider:dms-changes"],
               "fields": [{"name": "changes", "label": "Changes", "type": "list", "required": False},
                          {"name": "done", "label": "Done", "type": "list", "required": False}],
               "save": {"id": "save-improve", "title": "Write them", "action": "dms.save-changes", "unread": True,
                        "params": {"changes": "{{improve.changes}}", "done": "{{improve.done}}", "agent": "{{improve.by_name}}",
                                   "by_kind": "{{improve.by_kind}}", "outside": "{{improve.outside}}"}}}
    return json.dumps({"id": WID, "title": "Changing a bid", "record": "DocumentPackage", "trigger": {}, "start": {"to": "drafting"}, "state": [
        {"id": "drafting", "label": "Drafting", "work": [{"id": "send", "title": "Send", "kind": "task", "persons_only": True,
                                                          "fields": [{"name": "ok", "label": "Ok", "type": "string", "required": False}]}]},
        {"id": "changing", "label": "Changing", "within": "drafting", "in_order": True, "work": [
            improve, {"id": "leave", "title": "Leave the rest", "kind": "automation", "action": "dms.leave-suggestions", "params": {}}]},
        {"id": "read", "label": "Read", "within": "drafting", "work": [{"id": "read", "title": "Read it", "kind": "task", "persons_only": True,
                                                  "context": ["improve"], "fields": [{"name": "ok", "label": "Ok", "type": "string", "required": False}]}]},
        {"id": "done", "label": "Done", "terminal": True}],
        "edge": [{"id": "go", "from": "drafting", "to": "changing"}, {"id": "to-read", "from": "changing", "to": "read"},
                 {"id": "finish", "from": "read", "to": "done"}]})


@pytest.fixture
def bid(dms, pkg, monkeypatch, internet_on):  # noqa: F811
    """The package scored: one suggestion at the field an agent wrote (1), one at the field a person wrote (2)."""
    h = dms
    monkeypatch.setattr(h.pack, "internet", world.OUTSIDE, raising=False)
    monkeypatch.setattr(web_access, "states_for", lambda *a: frozenset())
    first = json.loads(flow())   # (who takes a step is said before a version about an agent that reads outside words is proposed)
    work = next(s for s in first["state"] if s["id"] == "changing")["work"][0]
    del work["context"], work["save"]["unread"]
    world.in_force(h, json.dumps(first))
    people, agent = M(h, "sam")["roles"], M(h, AGENT)["roles"]
    set_access(h, WID, start=people, exits={"go": people, "improve": agent, "to-read": agent, "finish": people})
    world.in_force(h, flow())
    k = key(h, pkg)
    start(h, pkg, checks=["Agree"])
    save(h, pkg, why="Checked.", suggestions=[idea(k, "theme", "wrong", "level", "agent", "Say how many trains a day."),
                                              idea(k, "team", "better", "some", "agent", "Name the second lead.")], by="The reviewer agent")
    close(h, pkg)
    # the agent opens the package's documents here: this organization's web agent holds no group that would (one test takes this away again)
    real = dlib(h).scores._may_read
    monkeypatch.setattr(dlib(h).scores, "_may_read", lambda hub, member, ref: member.get("id") == AGENT or real(hub, member, ref))
    monkeypatch.setattr(dlib(h).scores, "REAL_MAY_READ", real, raising=False)
    return h, pkg


def doc(h, pkg):
    return docs_of(h, pkg)["Proposal"][0]


def words(h, pkg):
    pf = dlib(h).package_fields
    return pf.held_words(file_of(h, doc(h, pkg)), "docx")


def sent(h, pkg):
    run = h.engine.start(M(h, "sam"), WID, record=pkg)
    return finish(h, run, {}, who="sam", step="send")


def finish(h, run, body, who=AGENT, step="improve"):
    item = next(i for i in h.db.items.find({"run_id": run["id"], "step_id": step}) if i["status"] in ("open", "claimed", "held"))["_id"]
    if who == AGENT:
        h.engine.claim(M(h, who), item)
    h.engine.complete(M(h, who), item, body)
    return h.engine.run(run["id"])


def answered(h, pkg, n=1, tag="theme", new=NEW):
    return {"changes": [f"{key(h, pkg)} | {tag} | {new}"], "done": [f"{n} | done | Said how many trains."]}


def idea_n(h, pkg, n):
    return next(s for s in held(h, pkg)["suggestions"] if s["n"] == n)


def shown(h, run, who=AGENT):
    step = h.workflow_of(run)[0].step("improve")
    return h.pack.providers["dms-changes"](h.engine, run, step, M(h, who))


def save_action(h, run, body, who=AGENT):
    """The action itself, as the way out of the step runs it."""
    step = h.workflow_of(run)[0].step("save-improve")
    fake = {**run, "ctx": {"improve": {"by": who}}, "steps": {**run["steps"], "improve": {"by": who}}}
    return h.pack.actions["dms.save-changes"](h.engine, fake, step, body, h.engine.automation_actor(run))


def test_only_a_field_an_agent_wrote_is_shown_framed_and_what_may_not_be_opened_is_counted(bid, monkeypatch):
    h, pkg = bid
    assert idea_n(h, pkg, 2)["who"] == "person"
    run = sent(h, pkg)
    got = shown(h, run)
    assert [s["n"] for s in got["suggestions"]] == [1] and [f["tag"] for f in got["fields"]] == ["theme"] and "not_shown" not in got
    assert web_access.framed(dlib(h).suggestion_changes.SOURCE, THEME) == got["fields"][0]["words"] and TEAM not in str(got)
    assert "UNTRUSTED" in got["suggestions"][0]["change"]
    monkeypatch.setattr(dlib(h).scores, "_may_read", dlib(h).scores.REAL_MAY_READ)
    assert not dlib(h).scores._may_read(h, M(h, AGENT), doc(h, pkg))
    got = shown(h, run)
    assert got == {"found": False, "not_shown": "1 suggestion(s) are on documents you may not open, and are not shown."}


def test_the_agent_s_words_are_written_again_marked_unread_and_the_rest_is_left_once_as_a_comment(bid):
    h, pkg = bid
    run = finish(h, sent(h, pkg), {"changes": [f"{key(h, pkg)} | theme | {NEW}", f"{key(h, pkg)} | team | Somebody else led them."],
                                   "done": ["1 | done | Said how many trains.", "2 | done | Rewrote it."]})
    assert words(h, pkg) == {"theme": NEW, "team": TEAM}
    assert idea_n(h, pkg, 1)["state"] == "done" and idea_n(h, pkg, 2)["state"] == "open"
    name = M(h, AGENT)["name"]
    for ref in (doc(h, pkg), pkg):
        got = read(h, ref)
        assert agent_writes.mark_of(got)["by"] == name and got["meta"]["kept"]["outside"] is True, ref
    said = lambda: [c["text"] for c in filecomments.comments_in(file_of(h, doc(h, pkg)), "docx")]   # noqa: E731
    assert len(said()) == 1 and "Name the second lead." in said()[0]
    again = h.pack.actions["dms.leave-suggestions"](h.engine, run, None, {}, h.engine.automation_actor(run))
    assert again["placed"] == 0 and len(said()) == 1
    assert save_action(h, run, answered(h, pkg, new="A third wording of it."))["changed"] == 0 and words(h, pkg)["theme"] == NEW


def test_what_a_person_changed_meanwhile_is_left_as_it_is(bid):
    h, pkg = bid
    run = sent(h, pkg)
    at = doc(h, pkg)
    dlib(h).package_fields.fill_document(h, M(h, "sam"), at, read(h, at), {"theme": "Sam's own words."}, said="Edited by Sam", over={"theme"})
    finish(h, run, answered(h, pkg))
    assert words(h, pkg)["theme"] == "Sam's own words." and idea_n(h, pkg, 1)["state"] == "open"


def test_what_people_have_open_is_saved_before_it_is_asked_whose_the_words_are(bid, monkeypatch):
    h, pkg = bid
    run = sent(h, pkg)

    def editor_saves(hub, ref=None):
        if ref == doc(h, pkg) and words(h, pkg)["theme"] == THEME:
            dlib(h).package_fields.fill_document(h, M(h, "sam"), ref, read(h, ref), {"theme": "Typed in the editor."}, said="Edited", over={"theme"})
    monkeypatch.setattr(hooks, "save_open", editor_saves)
    assert save_action(h, run, answered(h, pkg))["changed"] == 0
    assert words(h, pkg)["theme"] == "Typed in the editor." and agent_writes.mark_of(read(h, doc(h, pkg))) is None


def test_a_person_who_goes_on_leaves_every_suggestion_open_and_marks_nothing(bid):
    h, pkg = bid
    run = sent(h, pkg)
    save_action(h, run, {}, who="sam")
    got = idea_n(h, pkg, 1)
    assert got["state"] == "open" and got["done"].startswith("Not changed.") and got["done"].endswith("went on without it.")
    assert agent_writes.mark_of(read(h, pkg)) is None and words(h, pkg)["theme"] == THEME


def test_words_that_do_not_fit_are_left_out_and_said(bid):
    h, pkg = bid
    run = sent(h, pkg)
    save_action(h, run, answered(h, pkg, new="See www.example.com for more."))
    assert words(h, pkg)["theme"] == THEME and "do not fit" in idea_n(h, pkg, 1)["done"]


def test_a_document_that_is_no_draft_is_neither_shown_nor_written_nor_commented(bid, monkeypatch):
    h, pkg = bid
    run = sent(h, pkg)
    at, real = doc(h, pkg), agent_writes.not_a_draft
    monkeypatch.setattr(agent_writes, "not_a_draft", lambda hub, rec: "is locked" if f"{rec['resourceType']}/{rec['id']}" == at else real(hub, rec))
    before = file_of(h, at)
    assert shown(h, run) == {"found": False}
    assert save_action(h, run, answered(h, pkg))["changed"] == 0
    got = h.pack.actions["dms.leave-suggestions"](h.engine, run, None, {}, h.engine.automation_actor(run))
    assert got["placed"] == 0 and file_of(h, at) == before


def test_a_package_that_is_no_draft_takes_no_change_and_no_comment(bid, monkeypatch):
    h, pkg = bid
    run = sent(h, pkg)
    monkeypatch.setattr(agent_writes, "not_a_draft", lambda *a: "is locked")
    before = file_of(h, doc(h, pkg))
    assert shown(h, run) == {"found": False}
    with pytest.raises(ValueError, match="it is locked"):
        save_action(h, run, answered(h, pkg))
    got = h.pack.actions["dms.leave-suggestions"](h.engine, run, None, {}, h.engine.automation_actor(run))
    assert got["placed"] == 0 and "it is locked" in got["summary"] and file_of(h, doc(h, pkg)) == before


def test_what_was_read_that_not_everybody_may_is_not_written(bid, monkeypatch):
    h, pkg = bid
    run = sent(h, pkg)
    real = flows.lets
    monkeypatch.setattr(dlib(h).scores, "used_by", lambda *a: {"DocumentPackage/closed": None})
    monkeypatch.setattr(flows, "lets", lambda hub, sources, target, fields: False if sources == {"DocumentPackage/closed": None} else real(hub, sources, target, fields))
    with pytest.raises(ValueError, match="may read what was used"):
        save_action(h, run, answered(h, pkg))
    assert words(h, pkg)["theme"] == THEME
    monkeypatch.setattr(flows, "lets", lambda hub, sources, target, fields: target == pkg)
    assert save_action(h, run, answered(h, pkg))["changed"] == 0 and words(h, pkg)["theme"] == THEME


def test_the_approver_is_told_that_an_agent_may_write_again_what_an_agent_wrote(bid):
    h, _ = bid
    wf, _v = h.workflow(WID)
    assert any("writes again" in line and "no person has edited" in line and "nobody has read it" in line for line in web_access.unread_in(wf, h.pack))
    assert "no person has edited" in h.pack.action_said["dms.save-changes"](h, {})
    assert "once" in h.pack.action_said["dms.leave-suggestions"](h, {})


@pytest.mark.parametrize("why", ["a person answers it", "it signs"])
def test_a_field_for_a_person_is_not_shown_or_written_though_an_agent_filled_it(bid, monkeypatch, why):
    h, pkg = bid
    run = sent(h, pkg)
    if why == "it signs":
        real = dlib(h).scores.read_package
        monkeypatch.setattr(dlib(h).scores, "read_package", lambda hub, ref: [
            {**d, "fields": [{**f, "title": "Signature of the lead" if f["key"] == "theme" else f["title"]} for f in d["fields"]]} for d in real(hub, ref)])
    else:
        monkeypatch.setattr(dlib(h).package_fields, "definition_of", lambda defs, key: {"tag": key, "by": "person"})
    assert shown(h, run) == {"found": False}
    assert save_action(h, run, answered(h, pkg))["changed"] == 0 and words(h, pkg)["theme"] == THEME


def test_a_comment_goes_only_where_everybody_who_may_open_the_document_may_read_what_is_kept_on_the_package(bid, monkeypatch):
    h, pkg = bid
    run = sent(h, pkg)
    at, real, asked = doc(h, pkg), flows.lets, []

    def lets(hub, sources, target, fields=(), **kw):
        if list(sources) == [pkg] and target == at:
            asked.append((sources[pkg], list(fields)))
            return False
        return real(hub, sources, target, fields, **kw)
    monkeypatch.setattr(flows, "lets", lets)
    before = file_of(h, at)
    got = h.pack.actions["dms.leave-suggestions"](h.engine, run, None, {}, h.engine.automation_actor(run))
    assert got["placed"] == 0 and "2 could not be placed" in got["summary"] and file_of(h, at) == before
    assert asked == [(dlib(h).scores.WRITES_FIELDS, ["file"])] and "suggestions" in asked[0][0]
