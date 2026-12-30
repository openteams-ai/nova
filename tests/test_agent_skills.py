"""Agents get every skill the organization runs, an agent never rewrites its own skills, escalated work goes to
someone the step lets take it, and a decision is never offered to an agent (the boatyard: tests/packs/neutral)."""

import json
import urllib.parse
from pathlib import Path

import pytest

from conftest import M, notices_told, set_access, snapshot_hub
from nova.hub import Denied
from nova.web.server import App

NEUTRAL = str(Path(__file__).parent / "packs" / "neutral")
LETTER = {"id": "berth-letter", "title": "Write a berth letter", "instructions": "Write a short, kind letter.",
          "output": [{"name": "letter", "type": "text", "required": True}]}
PROMPT = {"id": "haul-notice", "title": "Draft a haul-out notice", "runtime": "prompt",
          "prompt": ["Draft a notice to the berth holder about {{input.when}}."],
          "input": [{"name": "when", "type": "text", "required": True}],
          "output": [{"name": "notice", "type": "text", "required": True}]}
CHECK = {
    "id": "yard-check", "title": "Yard check", "record": "Job",
    "input": [{"name": "kind", "type": "string", "required": True}],
    "start": {"to": "checking"},
    "state": [{"id": "checking", "work": [{
        "id": "check", "title": "Check it", "kind": "gate", "signer": "any",
        "agent_criteria": "input.kind == 'routine'", "skill": "job-estimate", "risk": "low",
        "meaning": "I confirm the check", "context": ["input.kind"]}]}, {"id": "checked", "terminal": True}],
    "edge": [{"id": "ok", "from": "checking", "to": "checked"}, {"id": "not-ok", "from": "checking", "to": "checked"}]}
ESTIMATE = {
    "id": "yard-estimate", "title": "Yard estimate", "record": "Job",
    "start": {"to": "estimating"},
    "state": [{"id": "estimating", "work": [{
        "id": "estimate", "title": "Estimate it", "kind": "task", "skill": "job-estimate",
        "risk": "low", "not_by": ["run"]}]}, {"id": "estimated", "terminal": True}],
    "edge": [{"id": "estimated", "from": "estimating", "to": "estimated"}]}
# Who starts each and who takes its exits (the groups that held the step's role): they are the organization's lists now.
CHECK_ACCESS = {"start": ["dock-office"], "exits": {"ok": ["shipwright"], "not-ok": ["shipwright"]}}
ESTIMATE_ACCESS = {"start": ["shipwright"], "exits": {"estimated": ["shipwright"]}}


@pytest.fixture
def yard(monkeypatch):
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    return snapshot_hub("neutral-agent-skills", NEUTRAL, lambda h: h.install(NEUTRAL))


def _app(hub, who):
    app = App(hub, dev=True)
    head = {"cookie": f"nova_as={who}", "sec-fetch-site": "same-origin"}

    def go(method, path, form=None):
        h, body = dict(head), b""
        if form is not None:
            h["content-type"] = "application/x-www-form-urlencoded"
            body = urllib.parse.urlencode(form, doseq=True).encode()
        code, headers, out = app.handle(method, path, h, body)
        if code == 303 and method == "GET":  # an item's address goes to its record's page
            return go("GET", dict(headers).get("Location") or dict(headers).get("location"))
        return code, out.decode()
    return go


def _approved(hub, kind, source):
    """una proposes it, finn (the other owner) approves it."""
    text = json.dumps(source)
    if kind == "block":
        out = hub.propose_block(M(hub, "una"), text, "a new one")
        hub.approve_block(M(hub, "finn"), source["id"], out["version"])
    else:
        out = hub.propose(kind, M(hub, "una"), text, "a new one")
        hub.approve(M(hub, "finn"), kind, source["id"], out["version"])
    return out


def _workflow(hub, source, access):
    """The workflow, and (una proposes, finn approves) who starts it and who takes its exits."""
    out = hub.propose_workflow(M(hub, "una"), json.dumps(source), "a new one")
    hub.approve_workflow(M(hub, "finn"), source["id"], out["version"])
    set_access(hub, source["id"], by="una", approved_by="finn", **access)


def _job(hub):
    mel = M(hub, "mel")
    holder = hub.create_record(mel, "Holder", {"name": "Ida Rafuse", "berth": "C14"})
    job = hub.create_record(mel, "Job", {"holder": {"reference": f"Holder/{holder['id']}"}, "what": "Antifoul",
                                         "asked": "2026-11-02", "stage": "estimating"})
    return f"Job/{job['id']}"


def test_the_agent_page_lists_skills_made_in_the_browser_and_approved_prompt_blocks_by_title(yard):
    _approved(yard, "skill", LETTER)
    _approved(yard, "block", PROMPT)
    assert yard.skill_choices()["berth-letter"] == "Write a berth letter"
    assert yard.skill_choices()["haul-notice"] == "Draft a haul-out notice"
    code, page = _app(yard, "una")("GET", "/team/yard-agent")
    assert code == 200 and "Write a berth letter" in page and "Draft a haul-out notice" in page
    assert 'value="berth-letter"' in page and "Berth letter" not in page  # the title, not the id as words
    cat = App(yard, dev=True)._catalog()
    assert cat["skills"]["berth-letter"]["title"] == "Write a berth letter"  # the workflow editor offers it too


def test_saving_a_profile_keeps_a_skill_made_in_the_browser(yard):
    _approved(yard, "skill", LETTER)
    una, finn = M(yard, "una"), M(yard, "finn")
    prop = yard.propose_agent_profile(una, "yard-agent", {"max_risk": "medium", "skills": ["job-estimate", "berth-letter"]})
    yard.approve_agent_profile(finn, "yard-agent", prop["version"])
    assert M(yard, "yard-agent")["profile"]["skills"] == ["job-estimate", "berth-letter"]
    go = _app(yard, "una")
    page = go("GET", "/team/yard-agent")[1]
    assert 'value="berth-letter" checked' in page
    # lowering the risk on the form (what the person did) takes nothing else away
    go("POST", "/team/yard-agent/profile", {"model": "standin", "max_risk": "low",
                                            "skills": ["job-estimate", "berth-letter"]})
    prof = M(yard, "yard-agent")["profile"]
    assert prof["max_risk"] == "low" and prof["skills"] == ["job-estimate", "berth-letter"]


def test_an_agent_does_not_propose_a_change_to_a_skill_on_its_own_profile(yard):
    _approved(yard, "skill", LETTER)
    agent = M(yard, "yard-agent")
    mine = yard.skill("job-estimate").source
    with pytest.raises(Denied, match="on its own profile"):
        yard.propose("skill", agent, mine.replace("Do not promise a date.", "Promise a date."), "better")
    # a skill it does not take is another matter: any agent may propose it, and a person approves
    other = yard.propose("skill", agent, json.dumps({**LETTER, "instructions": "Write a longer letter."}), "longer")
    assert other["version"] == 2


def test_the_sponsor_of_an_agent_is_not_offered_to_approve_what_it_proposed(yard):
    _approved(yard, "skill", LETTER)
    agent = M(yard, "yard-agent")
    yard.propose("skill", agent, json.dumps({**LETTER, "instructions": "Write a longer letter."}), "longer")
    una, finn = _app(yard, "una"), _app(yard, "finn")  # una sponsors the agent; finn is the other owner
    mine = una("GET", "/define/skills/berth-letter")[1]
    theirs = finn("GET", "/define/skills/berth-letter")[1]
    assert "Approve and sign" not in mine and "Approve and sign" in theirs
    with pytest.raises(Denied, match="sponsor"):
        yard.approve(M(yard, "una"), "skill", "berth-letter", 2)


def test_escalated_work_does_not_go_to_whoever_the_step_keeps_off_it(yard):
    """bo started the run and the step says whoever started it does not also do it: the agent's escalation goes to
    the yard lead (the organization's escalation role), not back to bo, and keeps what the agent had drafted."""
    _workflow(yard, ESTIMATE, ESTIMATE_ACCESS)
    bo, una, agent = M(yard, "bo"), M(yard, "una"), M(yard, "yard-agent")
    ref = _job(yard)
    run = yard.engine.start(bo, "yard-estimate", record=ref)
    item = yard.db.items.find_one({"run_id": run["id"], "step_id": "estimate"})
    eng = yard.engine
    eng.claim(agent, item["id"])
    draft = {"hours": 6, "summary": "Probably six hours, unsure about the paint"}
    out = eng.release(agent, item["id"], "I am not sure of the paint", escalate=True, draft=draft)
    assert out["persons_only"] and out["assignee"] != "bo" and out["role"] == "yard-lead"
    assert not eng.eligibility(bo, out)[0] and eng.eligibility(una, out)[0]
    got = eng.context(una, item["id"])
    assert got["agent_draft"] == {"by": "yard-agent", "answer": draft}
    page = _app(yard, "una")("GET", f"/items/{item['id']}")[1]
    assert "Its draft" in page and "Probably six hours" in page
    # the dialog that finishes the step starts from the agent's draft (the person edits it and submits)
    dialog = _app(yard, "una")("GET", f"/items/{item['id']}/answer")[1]
    assert "Probably six hours, unsure about the paint" in dialog and 'value="6"' in dialog


def test_work_an_agent_gives_up_goes_to_the_person_the_step_names_when_they_hold_the_people_role(yard):
    """A named person, the role only limiting who may be picked: with ``assign_to`` on the step, what the agent passes up goes to
    that person (not to the role's queue); one who does not hold the role is not given it (walk 4)."""
    eng = yard.engine
    bo, agent = M(yard, "bo"), M(yard, "yard-agent")
    for assign, people_role, who in (("finn", "yard-lead", "finn"), ("mel", "yard-lead", None), ("finn", "dock-office", None)):
        wf = json.loads(json.dumps(ESTIMATE))
        wf["id"] = f"yard-estimate-{who or assign}-{people_role}"
        _workflow(yard, wf, ESTIMATE_ACCESS)
        # a task given to a person needs its exit's list to name who else may take it (people_role): the lists can only be set
        # once the workflow exists, so the person comes in with the next version of it, as it would in the browser
        wf["state"][0]["work"][0].update({"assign_to": assign, "people_role": people_role})
        again = yard.propose_workflow(M(yard, "una"), json.dumps(wf), "to a person")
        yard.approve_workflow(M(yard, "finn"), wf["id"], again["version"])
        run = eng.start(bo, wf["id"], record=_job(yard))
        item = yard.db.items.find_one({"run_id": run["id"], "step_id": "estimate"})
        eng.claim(agent, item["id"])
        out = eng.release(agent, item["id"], "unsure", escalate=True)
        assert out["assignee"] == who, (assign, people_role)
        if who:
            assert out["role"] == "yard-lead" and eng.eligibility(M(yard, who), out)[0] and not eng.eligibility(M(yard, "una"), out)[0]


def test_an_agent_s_kept_draft_is_shown_as_readable_text_not_as_markdown_marks(yard):
    """What an agent had when it passed the work up is shown as headings and lists, never as raw ``##`` and ``-`` marks (walk 4)."""
    _workflow(yard, ESTIMATE, ESTIMATE_ACCESS)
    bo, una, agent = M(yard, "bo"), M(yard, "una"), M(yard, "yard-agent")
    run = yard.engine.start(bo, "yard-estimate", record=_job(yard))
    item = yard.db.items.find_one({"run_id": run["id"], "step_id": "estimate"})
    yard.engine.claim(agent, item["id"])
    yard.engine.release(agent, item["id"], "unsure", escalate=True,
                        draft={"summary": "## Technical objectives\n\n- strip the paint\n- **reseal** the hull"})
    page = _app(yard, "una")("GET", f"/items/{item['id']}")[1]
    card = page.split("Its draft, to finish rather than start again", 1)[1].split("</details>", 1)[0]
    assert "Technical objectives" in card and "## " not in card and "- strip" not in card
    assert "<h" in card and "<li>strip the paint</li>" in card and "<strong>reseal</strong>" in card


def test_a_refusal_to_pick_someone_names_them_and_the_role_not_their_ids(yard):
    needed = [{"key": "a/b", "title": "Agree it", "role": "dock-office", "people": [{"id": "mel", "name": "Mel Tanner"}]}]
    with pytest.raises(Exception) as why:
        yard.engine.pick_problems(needed, {"a/b": "bo"})
    said = str(why.value)
    assert "Bo Zwicker does not" in said and "bo " not in said and "dock-office" not in said


def test_a_decision_is_never_offered_to_an_agent_and_a_task_only_when_its_step_allows_agents(yard):
    _workflow(yard, CHECK, CHECK_ACCESS)
    mel, agent = M(yard, "mel"), M(yard, "yard-agent")
    run = yard.engine.start(mel, "yard-check", record=_job(yard), inputs={"kind": "routine"})
    item = yard.engine.item(yard.db.items.find_one({"run_id": run["id"], "step_id": "check"})["id"])
    step = yard.engine.step_of(item)[2]
    # the agent holds the role, the risk is low and the criteria hold: still a person's to decide
    assert step.role in agent["roles"] and step.risk == "low"
    ok, why = yard.engine.eligibility(agent, item)
    assert not ok and "person" in why
    assert not yard.engine.agents_could(step) and not step.agents_may
    assert item["id"] not in {i["id"] for i in yard.engine.inbox(agent)}
    # a task that is for people only is not offered either, though the agent holds its role
    work = yard.workflow("yard-job")[0].step("work")
    assert work.role in agent["roles"] and not work.agents_may and not yard.engine.agents_could(work)


def test_the_approver_is_told_when_a_change_lets_agents_take_a_task(yard):
    """The approver's impact notes say which work agents may now take: a task made open to agents, not a decision."""
    source = json.loads(yard.workflow("yard-job")[1]["source"])
    step = next(s for st in source["state"] for s in st.get("work", []) if s["id"] == "work")
    assert step["persons_only"] is True
    step["persons_only"] = False
    out = yard.propose_workflow(M(yard, "una"), json.dumps(source), "let agents do the work")
    notes = yard.agent_impact("yard-job", out["version"])
    assert any("may now" in n and "Do the work" in n for n in notes)


def test_the_engine_refuses_a_signature_from_an_agent_and_the_agent_is_told_in_words(yard):
    _workflow(yard, CHECK, CHECK_ACCESS)
    mel, agent = M(yard, "mel"), M(yard, "yard-agent")
    run = yard.engine.start(mel, "yard-check", record=_job(yard), inputs={"kind": "routine"})
    iid = yard.db.items.find_one({"run_id": run["id"], "step_id": "check"})["id"]
    item = yard.engine.item(iid)
    r, wf, step = yard.engine.step_of(item)
    with pytest.raises(Denied):
        yard.engine._finish(agent, item, r, step, {"outcome": "ok", "comment": ""}, action="gate.decided",
                            signed={"meaning": "I confirm the check", "signer": agent["id"]})
    with pytest.raises(Denied, match="only a person may decide this"):
        yard.engine.decide(agent, iid, "ok", "")
    assert not [e for e in yard.track.list(run_id=run["id"]) if e["action"] == "gate.decided"]
    assert "propose_decision" not in {t["name"] for t in __import__("nova.mcp", fromlist=["x"])._core_tools(agent)}


CODE = {"id": "berth-total", "title": "Add up berth fees", "runtime": "python",
        "code": ["def run(input):", "    return {'total': input['a'] + input['b']}"],
        "input": [{"name": "a", "type": "number", "required": True}, {"name": "b", "type": "number", "required": True}],
        "output": [{"name": "total", "type": "number", "required": True}]}
EXTENDING = {**PROMPT, "id": "estimate-notice", "title": "Estimate notice", "extends": "job-estimate"}


def test_only_prompt_blocks_are_listed_and_one_that_extends_a_skill_is_that_skill(yard):
    _approved(yard, "block", PROMPT)
    _approved(yard, "block", CODE)
    _approved(yard, "block", EXTENDING)
    choices = yard.skill_choices()
    assert "haul-notice" in choices                                  # a prompt block with its own capability
    assert "berth-total" not in choices                              # code is an automation, no agent's
    assert "estimate-notice" not in choices and "job-estimate" in choices   # it is the skill it extends


def test_an_agent_may_not_propose_a_change_to_a_prompt_block_that_extends_a_skill_it_has(yard):
    _approved(yard, "block", EXTENDING)
    agent = M(yard, "yard-agent")                                     # its profile lists job-estimate
    with pytest.raises(Denied, match="own profile"):
        yard.propose_block(agent, json.dumps({**EXTENDING, "prompt": ["Draft something else."]}), "mine now")
    # a block that extends a skill it does not have is another matter
    other = json.dumps({**EXTENDING, "id": "letter-notice", "extends": "berth-letter"})
    _approved(yard, "skill", LETTER)
    assert yard.propose_block(agent, other, "a new one")["version"] == 1


def test_saving_a_profile_keeps_a_skill_the_form_could_not_offer(yard):
    """A browser-made skill since retired: the profile still lists it, the form no longer does, and saving
    (here, lowering the risk) does not take it away."""
    _approved(yard, "skill", LETTER)
    una, finn = M(yard, "una"), M(yard, "finn")
    prop = yard.propose_agent_profile(una, "yard-agent", {"max_risk": "medium", "skills": ["job-estimate", "berth-letter"]})
    yard.approve_agent_profile(finn, "yard-agent", prop["version"])
    yard.retire(una, "skill", "berth-letter", "no longer used")
    yard.approve_retirement(finn, "skill", "berth-letter")
    assert "berth-letter" not in yard.skill_choices()
    page = _app(yard, "una")("GET", "/team/yard-agent")[1]
    assert 'value="berth-letter"' not in page
    _app(yard, "una")("POST", "/team/yard-agent/profile", {"model": "standin", "max_risk": "low", "skills": ["job-estimate"]})
    prof = M(yard, "yard-agent")["profile"]
    assert prof["max_risk"] == "low" and prof["skills"] == ["job-estimate", "berth-letter"]


def test_when_not_by_leaves_nobody_the_owners_are_told_the_work_has_no_one(yard):
    _workflow(yard, ESTIMATE, {**ESTIMATE_ACCESS, "start": ["yard-lead", "shipwright"]})
    una, agent = M(yard, "una"), M(yard, "yard-agent")
    run = yard.engine.start(una, "yard-estimate", record=_job(yard))
    iid = yard.db.items.find_one({"run_id": run["id"], "step_id": "estimate"})["id"]
    for who in ("bo", "finn"):                                        # only una is on duty, and she started it
        yard.db.members.set(who, {"status": "disabled"})
    yard.engine.claim(agent, iid)
    yard.engine.release(agent, iid, "unsure", escalate=True)
    told = [i for i in notices_told(yard, {"run_id": run["id"], "kind": "notice"}) if "Nobody is left" in i["title"]]
    assert told and "Estimate it" in told[0]["title"]
    assert any(i["assignee"] == "una" for i in told)                  # the policy owner on duty is told by name
