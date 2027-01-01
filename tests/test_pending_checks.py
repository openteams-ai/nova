"""Checks catch mistakes before approval, and pending changes are seen and kept: a workflow that reads or writes a field
its record's type has none of, or names a state it does not hold, is refused when it is proposed; a skill refuses keys
nobody reads and two answers of one name; a workflow that moves a record its type does not name is warned of; a second
change on the record structure builds on the one waiting; and the policy owners who may approve a changed type, view,
skill or workflow are told on their work."""

from pathlib import Path

import pytest

from conftest import kept_by_schemes, notices_told
from nova import remarks
from nova.pack import parse_skill
from nova.workflows import DefinitionError
from test_core_is_neutral import NEUTRAL, yard  # noqa: F401  (the boatyard, built once)


def _yard_job(change) -> str:
    d = remarks.raw((Path(NEUTRAL) / "workflows" / "yard-job.json").read_text())
    change(d)
    return remarks.dumps(d)


def _edge(d, eid) -> dict:
    return next(e for e in d["edge"] if e["id"] == eid)


def _problems(hub, source) -> list[str]:
    with pytest.raises(DefinitionError) as bad:
        hub.check_workflow(source)
    return bad.value.problems


def test_the_boatyard_job_workflow_passes_every_check(yard):  # noqa: F811
    hub, _ = yard
    assert hub.check_workflow(_yard_job(lambda d: None)).id == "yard-job"


def test_a_condition_naming_a_field_the_type_does_not_have_is_refused(yard):  # noqa: F811
    hub, _ = yard
    problems = _problems(hub, _yard_job(lambda d: _edge(d, "go-ahead").update(when="record.holdr != null")))
    assert any("no field 'holdr'" in p and 'did you mean "holder"' in p for p in problems), problems
    ok = _yard_job(lambda d: _edge(d, "go-ahead").update(when="record.asked_for == 'engine'"))
    assert hub.check_workflow(ok).id == "yard-job"


def test_a_condition_comparing_the_state_to_one_the_type_does_not_hold_is_refused(yard):  # noqa: F811
    hub, _ = yard
    problems = _problems(hub, _yard_job(lambda d: _edge(d, "go-ahead").update(
        when="record.stage in ['working', 'finished']")))
    assert any("'finished'" in p and "not a state of a Job" in p for p in problems), problems


def _automation(params) -> dict:
    return {"id": "mark", "title": "Mark the job", "action": "record.update", "params": params}


def test_a_record_update_of_a_field_not_on_the_type_is_refused(yard):  # noqa: F811
    hub, _ = yard
    source = _yard_job(lambda d: _edge(d, "finished").update(
        do=[_automation({"ref": "{{run.record}}", "set": {"colour": "red", "what": "Done"}})]))
    problems = _problems(hub, source)
    assert any("record.update: set: Yard job has no field 'colour'" in p for p in problems), problems
    assert not any("'what'" in p for p in problems)   # a field it has is fine


def test_a_record_update_setting_the_state_to_one_the_type_does_not_hold_is_refused(yard):  # noqa: F811
    hub, _ = yard
    source = _yard_job(lambda d: _edge(d, "finished").update(
        do=[_automation({"ref": "{{run.record}}", "set": {"stage": "finished"}})]))
    assert any("'finished' is not a state of a Job" in p for p in _problems(hub, source))


def test_a_record_update_of_a_record_another_step_made_is_not_checked_against_this_type(yard):  # noqa: F811
    hub, _ = yard
    source = _yard_job(lambda d: _edge(d, "finished").update(
        do=[_automation({"ref": "{{made.reference}}", "set": {"colour": "red"}})]))
    assert hub.check_workflow(source).id == "yard-job"


def test_a_skill_with_a_key_nobody_reads_or_two_answers_of_one_name_is_refused():
    base = {"id": "estimate", "title": "Estimate", "instructions": "Say what it costs.",
            "output": [{"name": "total", "type": "number"}]}
    assert parse_skill(remarks.dumps(base)).id == "estimate"
    with pytest.raises(DefinitionError) as bad:
        parse_skill(remarks.dumps({**base, "instruction": "again", "outputs": []}))
    assert 'unknown key "instruction" (did you mean "instructions"?)' in bad.value.problems
    assert any(p.startswith('unknown key "outputs"') for p in bad.value.problems)
    twice = {**base, "output": [*base["output"], {"name": "total", "type": "text"}]}
    with pytest.raises(DefinitionError) as bad:
        parse_skill(remarks.dumps(twice))
    assert any("'total' is the name of more than one answer" in p for p in bad.value.problems)


def test_a_skill_of_an_older_overlay_with_the_keys_it_used_is_still_read():
    older = {"id": "estimate", "title": "Estimate", "instructions": "Say what it costs.", "chat": True,
             "practice_rules": False, "remark": "kept as a remark"}
    assert parse_skill(remarks.dumps(older)).organization_rules is False


def test_a_workflow_the_type_does_not_name_is_warned_of_when_it_is_proposed(yard):  # noqa: F811
    hub, _ = yard
    una = hub.member("una")
    other = remarks.raw((Path(NEUTRAL) / "workflows" / "yard-job.json").read_text())
    other.update(id="yard-job-again", title="Yard job again")
    done = hub.propose_workflow(una, remarks.dumps(other), "a second way")
    notes = hub.agent_impact("yard-job-again", done["version"])
    why = ("Yard jobs are kept in no space, so no workflow specification can name it. They follow Yard job, which their record "
           "type names.")   # why nothing would follow this one
    assert why in notes, notes
    again = hub.propose_workflow(una, _yard_job(lambda d: d.update(summary="In new words.")), "words")
    assert not any("follow" in n for n in hub.agent_impact("yard-job", again["version"]))   # the type names it


# ---------------------------------------------------------------------------------------------- pending changes
def _app(hub):
    from nova.web.server import App
    return App(hub, dev=True)


def _add_link(app, label):
    form = {"label": label, "to": ["Holder"], "many": "1"}
    one = lambda k: form.get(k) or ""  # noqa: E731
    many = lambda k: list(form.get(k) or [])  # noqa: E731
    return app._structure_change("Job", "add-link", one, many)


def test_a_second_structure_change_builds_on_the_one_waiting(yard):  # noqa: F811
    hub, _ = yard
    una, app = hub.member("una"), _app(hub)
    first, _ = _add_link(app, "Photo of the hull")
    hub.propose("type", una, first, "the first")
    second, words = _add_link(app, "Survey report")
    rels = {x["rel"] for x in remarks.raw(second)["link"]}
    assert rels == {"photo-of-the-hull", "survey-report"}   # the first is not dropped
    assert "on top of version" in words and "waits for approval" in words


def test_a_structure_change_after_the_first_was_approved_builds_on_the_one_in_force(yard):  # noqa: F811
    hub, _ = yard
    una, finn, app = hub.member("una"), hub.member("finn"), _app(hub)
    first, _ = _add_link(app, "Mooring plan")
    hub.approve(finn, "type", "Job", hub.propose("type", una, first, "plan")["version"])
    second, words = _add_link(app, "Yard map")
    assert {x["rel"] for x in remarks.raw(second)["link"]} == {"mooring-plan", "yard-map"}
    assert "on top of" not in words


def test_the_structure_page_says_a_change_waits_and_a_new_one_goes_on_top_of_it(yard):  # noqa: F811
    hub, _ = yard
    hub.propose("type", hub.member("una"), _add_link(_app(hub), "Photo of the hull")[0], "wait")
    code, _, body = _app(hub).handle("GET", "/define/structure?type=Job",
                                     {"cookie": "nova_as=una", "sec-fetch-site": "same-origin"}, b"")
    assert code == 200 and "added on top of it" in body.decode()


# ---------------------------------------------------------------------------------------------- told on their work
def _notices(hub, who):
    return notices_told(hub, {"kind": "notice", "assignee": who, "output.waits": {"$regex": "^(type|view|skill|workflow):"}}, who=who)


def test_a_proposed_type_is_a_notice_on_the_other_policy_owners_work_until_it_is_decided(yard):  # noqa: F811
    hub, _ = yard
    una, finn = hub.member("una"), hub.member("finn")
    src, _ = _add_link(_app(hub), "Photo of the hull")
    version = hub.propose("type", una, src, "a link")["version"]
    told = _notices(hub, "finn")
    assert len(told) == 1 and told[0]["status"] == "open" and told[0]["output"]["waits"] == f"type:Job@{version}"
    assert "waits for your approval" in told[0]["title"] and told[0]["output"]["where"].startswith("/define/types/Job")
    assert _notices(hub, "una") == []   # whoever proposed it is not told of their own change
    assert any("Yard job" in w["what"] for w in hub.waiting_approvals(finn))
    hub.approve(finn, "type", "Job", version)
    assert [i["status"] for i in _notices(hub, "finn")] == ["done"]


def test_a_withdrawn_proposal_closes_its_notice(yard):  # noqa: F811
    hub, _ = yard
    una = hub.member("una")
    version = hub.propose("type", una, _add_link(_app(hub), "Photo of the hull")[0], "a link")["version"]
    hub.withdraw(una, "type", "Job", version, "not now")
    assert [i["status"] for i in _notices(hub, "finn")] == ["done"]


def test_a_proposed_workflow_reaches_the_other_policy_owner_too(yard):  # noqa: F811
    hub, _ = yard
    una = hub.member("una")
    source = _yard_job(lambda d: d.update(summary="A job on a boat, in new words."))
    version = hub.propose_workflow(una, source, "new words")["version"]
    told = _notices(hub, "finn")
    assert len(told) == 1 and told[0]["output"]["waits"] == f"workflow:yard-job@{version}"
    assert told[0]["output"]["where"] == f"/workflows/yard-job#v{version}"


# ---------------------------------------------------------------------------------------------- built on a waiting change
def _structure_post(hub, who, label):
    """A member adds a link on the structure page: what its form posts."""
    import urllib.parse
    form = urllib.parse.urlencode({"type": "Job", "op": "add-link", "label": label, "to": "Holder", "many": "1"})
    code, _, _ = _app(hub).handle("POST", "/define/structure", {"cookie": f"nova_as={who}", "sec-fetch-site": "same-origin",
                                                                 "content-type": "application/x-www-form-urlencoded"},
                                  form.encode())
    assert code == 303, code


def _job_versions(hub):
    return {v["version"]: v for v in hub.definition_versions("type", "Job")}


def test_a_change_built_on_a_waiting_one_is_not_approved_by_whoever_wrote_that_one(yard):  # noqa: F811
    from nova.hub import Denied
    hub, _ = yard
    una, finn = hub.member("una"), hub.member("finn")
    first = hub.propose("type", una, _add_link(_app(hub), "Photo of the hull")[0], "the first")["version"]
    _structure_post(hub, "mel", "Survey report")   # mel is no policy owner: the change is built on una's, and is mel's
    second = first + 1
    rows = _job_versions(hub)
    assert rows[second]["author"] == "mel" and rows[second]["based_on"] == first
    assert {x["rel"] for x in remarks.raw(rows[second]["source"])["link"]} == {"photo-of-the-hull", "survey-report"}
    with pytest.raises(Denied, match="you proposed a change this one builds on"):
        hub.approve(una, "type", "Job", second)   # her own change would be in force with no second person
    assert hub.approval_refusal(finn, rows[second]) is None


def test_the_waiting_list_and_the_notices_leave_out_what_the_person_may_not_approve(yard):  # noqa: F811
    hub, _ = yard
    una, finn = hub.member("una"), hub.member("finn")
    first = hub.propose("type", una, _add_link(_app(hub), "Photo of the hull")[0], "the first")["version"]
    _structure_post(hub, "mel", "Survey report")
    second = first + 1
    mine = lambda who: {w["href"].split("#")[-1] for w in hub.waiting_approvals(who) if "Yard job" in w["what"]}  # noqa: E731
    assert mine(finn) == {f"v{first}", f"v{second}"}
    assert mine(una) == set()   # hers, and the one built on hers: no Approve button, so no place on the list
    assert [i["output"]["waits"] for i in _notices(hub, "una")] == []
    assert f"type:Job@{second}" in [i["output"]["waits"] for i in _notices(hub, "finn")]


def test_approving_the_change_built_on_a_waiting_one_closes_the_one_it_carries(yard):  # noqa: F811
    hub, _ = yard
    una, finn = hub.member("una"), hub.member("finn")
    first = hub.propose("type", una, _add_link(_app(hub), "Photo of the hull")[0], "the first")["version"]
    _structure_post(hub, "mel", "Survey report")
    second = first + 1
    hub.approve(finn, "type", "Job", second)
    rows = _job_versions(hub)
    assert rows[second]["status"] == "active" and rows[first]["status"] == "withdrawn"
    assert rows[first]["replaced_by"] == second
    assert [i["status"] for i in _notices(hub, "finn")] == ["done", "done"]
    assert [w for w in hub.waiting_approvals(finn) if "Yard job" in w["what"]] == []


def test_a_declined_change_is_not_built_on(yard):  # noqa: F811
    from nova.hub import Invalid
    hub, _ = yard
    una, finn = hub.member("una"), hub.member("finn")
    first = hub.propose("type", una, _add_link(_app(hub), "Photo of the hull")[0], "the first")["version"]
    hub.withdraw(finn, "type", "Job", first, "not this")   # declined
    _structure_post(hub, "mel", "Survey report")           # built on what is in force, not on the declined one
    second = _job_versions(hub)[first + 1]
    assert second.get("based_on") is None
    assert {x["rel"] for x in remarks.raw(second["source"])["link"]} == {"survey-report"}
    with pytest.raises(Invalid, match="no longer waiting for approval"):   # a change made on it meanwhile is refused
        hub.propose("type", hub.member("mel"), second["source"], "late", based_on=first)


# ---------------------------------------------------------------------------------------------- who issued the way in
def test_whoever_gave_a_policy_owner_a_code_does_not_approve_that_owners_proposals(yard, monkeypatch):  # noqa: F811
    from nova.hub import Denied
    hub, _ = yard
    kept_by_schemes(hub, monkeypatch)   # (a change of an access list, as a third kind of proposal)
    una, finn = hub.member("una"), hub.member("finn")
    link = hub.propose("type", una, _add_link(_app(hub), "Photo of the hull")[0], "a link")["version"]
    lists = hub.propose_access(una, ("scheme", "yardwork"), {"edit": ["yard-lead"]}, "a tighter edit list")
    hub.db.set_setting("module_removal:crm", {"by": "una", "at": "2026-12-10T09:00:00+00:00"})
    assert hub.approval_refusal(finn, hub.db.type_versions.get(f"Job@{link}")) is None   # nothing issued yet
    hub.issue_setup_code(finn, "una")   # finn has the code
    why = "you gave whoever proposed this change a setup code"
    with pytest.raises(Denied, match=why):
        hub.approve(finn, "type", "Job", link)                                           # a definition
    with pytest.raises(Denied, match=why):
        hub.approve_policy(finn, "access", "scheme:yardwork", lists["version"])           # a policy change
    with pytest.raises(Denied, match=why):
        hub.approve_module_removal(finn, "crm")                                          # a module's removal
    assert not [w for w in hub.waiting_approvals(finn) if "Yard job" in w["what"] or "access to" in w["what"]
                or "crm" in w["what"]]                                                    # and none is offered to them
