"""``sbir.start-scoring`` as an organization's own action with document control's two steps (#770): the round it begins is the module's.
The submission of ``tests/test_sbir_scores.py``; everything is invented."""
import json
from pathlib import Path

import pytest

from conftest import say_access, set_access
from nova import remarks, web_access
from nova.hub import Invalid
from test_sbir import NOON, firm, web  # noqa: F401
from test_sbir_dossier import team  # noqa: F401
from test_sbir_scores import CRITERIA, REVIEWER, dms, filled, held, profile, read  # noqa: F401 - filled is a fixture

OWN = Path(__file__).resolve().parents[1] / "modules" / "sbir" / "own"
WID = "scoring-of-our-own"


def text(name="start-scoring"):
    doc = remarks.raw((OWN / f"{name}.json").read_text(encoding="utf-8"))
    return remarks.dumps({**doc, "id": name, "code": (OWN / f"{name}.py").read_text(encoding="utf-8")})


def person(step):
    return {"id": step, "title": step.title(), "kind": "task", "persons_only": True, "fields": [{"name": "ok", "label": "Ok", "type": "string", "required": False}]}


def flow(first=False, **params):
    score = {"id": "score", "title": "Score", "kind": "task", "skill": "sbir-reviewer", "risk": "low", "context": ["provider:dms-scoring"],
             "subtasks": "provider:dms-left-to-score", "fields": [{"name": "score", "label": "Score", "type": "number"}, {"name": "why", "label": "Why", "type": "text"}],
             "save": {"id": "save-score", "title": "Save it", "action": "dms.save-score", "unread": True,
                      "params": {"score": "{{score.score}}", "why": "{{score.why}}", "agent": "{{score.by_name}}", "by_kind": "{{score.by_kind}}"}}}
    if first:   # (who takes a step is said before a version about an agent that reads outside words is proposed)
        del score["context"], score["save"]["unread"]
        score["save"] = dict(score["save"])
    work = [{"id": "look", "title": "Look", "kind": "automation", "action": "own.start-scoring", "params": params, "reads": ["SbirSolicitation"]},
            {"id": "begin", "title": "Begin", "kind": "automation", "action": "dms.start-score", "when": "look.start == true",
             "params": {k: "{{look.%s}}" % k for k in ("title", "criteria", "checks", "said", "note")}}, score,
            {**score, "id": "verify", "subtasks": "provider:dms-left-to-check", "fields": [{"name": "why", "label": "Why", "type": "text"}],
             "save": {**score["save"], "id": "save-verify", "params": {k: v.replace("score.", "verify.") for k, v in score["save"]["params"].items() if k != "score"}}}]
    return json.dumps({"id": WID, "title": "Scoring of our own", "record": "SbirPackage", "trigger": {}, "start": {"to": "ready"}, "state": [
        {"id": "ready", "label": "Ready", "work": [person("send")]},
        {"id": "weighing", "label": "Weighing", "within": "ready", "in_order": True, "work": work},
        {"id": "looking", "label": "Looking", "within": "ready", "work": [{**person("read"), "context": ["score", "verify"]}]},
        {"id": "done", "label": "Done", "terminal": True}],
        "edge": [{"id": "go", "from": "ready", "to": "weighing"}, {"id": "to-read", "from": "weighing", "to": "looking"},
                 {"id": "finish", "from": "looking", "to": "done"}]})


def approve(h, source):
    try:
        got = h.propose_workflow(h.member("ethan"), source, "x")
    except Invalid as e:
        raise AssertionError(e.problems) from None
    h.approve_workflow(h.member("sophie"), WID, got["version"])


@pytest.fixture
def own(filled):  # noqa: F811
    h = filled
    # (as for the other own actions: who may read a submission may read what it is scored by, or the action is refused as it is proposed)
    say_access(h, "sbir", {"view": ["everyone"]}, by="priya", approver="sophie")
    try:
        got = h.propose_action(h.member("sophie"), text())
    except Invalid as e:
        raise AssertionError(e.problems) from None
    h.approve_action(h.member("sophie"), "start-scoring", got["version"], alone="the only policy owner of this organization")
    approve(h, flow(first=True))
    h._create_member(h.member("priya"), {"id": "olivia", "kind": "person", "name": "Olivia Brown", "roles": ["director"]})
    people = h.member("ethan")["roles"]
    set_access(h, WID, start=people, exits={"go": people, "score": [REVIEWER], "verify": [REVIEWER], "to-read": [REVIEWER], "finish": people}, by="sophie", approved_by="olivia")
    return h


def run(h, source=None):
    approve(h, source or flow())
    r = h.engine.start(h.member("ethan"), WID, record=h.ref)
    item = next(i for i in h.db.items.find({"run_id": r["id"], "step_id": "send"}))["_id"]
    h.engine.complete(h.member("ethan"), item, {})
    return h.engine.run(r["id"])


def test_the_round_is_the_module_s(own):
    h = own
    got = run(h)
    assert got["steps"]["look"]["state"] == "done", got["steps"]["look"]
    assert got["steps"]["begin"]["state"] == "done", got["steps"]["begin"]
    now = held(h)["rounds"][-1]
    lib = h._lib.solicitation
    want = lib.criteria_for(h, lib.profile_for(h, read(h, h.ref)["solicitation_number"], h.ref), read(h, h.ref)["phase"])
    assert [(c["name"], c["asks"], c["weight"]) for c in now["criteria"]] == [(c["name"], c["asks"], c["weight"]) for c in want["criteria"]]
    assert now["said"] == want["said"] and now["title"] == "First score"
    assert [c["id"] for c in now["checks"]] == ["agree", "rules"] and "Say what each month delivers." in now["checks"][1]["asks"]


def test_with_nothing_to_score_by_it_says_so(own):
    h = own
    profile(h, h.ref, [], sections=[])
    run(h)
    assert held(h)["rounds"][-1]["criteria"] == [] and held(h)["note"].startswith("There is no score, only suggestions")


def test_one_a_limit_holds_is_not_used(own, monkeypatch):
    h = own
    from nova import limits
    real = limits.holding
    monkeypatch.setattr(limits, "holding", lambda hub, *refs: {"x"} if any(str(r).startswith("SbirSolicitation/") for r in refs) else real(hub, *refs))
    got = run(h)
    assert got["steps"]["begin"]["state"] == "done", got["steps"]
    assert held(h)["rounds"][-1]["criteria"] == [] and "no approved profile" in held(h)["note"]


def test_a_score_that_was_asked_for_with_no_reviewer_is_refused_in_words(own):
    h = own
    h.db.members.set(REVIEWER, {"status": "retired"})
    got = run(h, flow(strict=True))
    assert got["steps"]["look"]["state"] == "failed" and "no agent here can do it" in json.dumps(got, default=str)
    assert not held(h)["rounds"]


def test_what_did_not_change_is_not_scored_again(own):
    h = own
    got = run(h, flow(after_changes=True))
    assert got["steps"]["look"]["state"] == "done" and got["steps"]["begin"]["state"] != "done" and not held(h)["rounds"]
