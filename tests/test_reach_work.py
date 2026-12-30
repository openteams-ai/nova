"""Access scoped to a record's members, as it reaches work and agents (phase G, builder G3): work about a record out of
a member's reach is not theirs to take, whoever it is assigned to; the picker offers only people in reach; a member
removed from a scope has their open work there released to its role; an agent needs membership as a person does; a
directive and reach both apply. Rules 6, 7 and 8 of the plan, on a neutral fixture: a Team (a scope, listing its
members) and a Job under it (a record seen only by its team's members, and by whoever holds the override role)."""
import json

import pytest

from nova import acting, limits, visibility
from nova.hub import Denied, Invalid, NotFound
from nova.limits import SEE
from nova.mentions import mentions_of
from nova.restrictions import NOT_SHOWN
from tests.conftest import M, may_sponsor, item_for, give_workflow_to, off_the_list, set_access, notices_told
from test_limits import may_limit
from test_web import call, server, token  # noqa: F401 - server is a fixture


TEAM = '''id = "Team"
label = "Team"
scheme = "workshop-service"
title = "{name}"
[members]
field = "members"
override = ["workshop-director", "workshop-assistant"]
restricted = "private"
[[field]]
name = "name"
required = true
[[field]]
name = "members"
type = "member"
list = true
agents = true
[[field]]
name = "private"
type = "boolean"
'''
JOB = '''id = "Job"
label = "Job"
scheme = "workshop-service"
title = "{title}"
[access]
scope = "team"
[[field]]
name = "title"
required = true
[[field]]
name = "team"
type = "reference"
target = ["Team"]
required = true
[[field]]
name = "assignee"
type = "member"
[[field]]
name = "customer"
type = "reference"
target = ["Customer"]
rel = "subject"
'''
FLOW = '''id = "job-flow"
title = "Job"
record = "Job"
[start]
to = "todo"

[[state]]
id = "todo"
label = "To do"
tone = "waiting"
[[state.work]]
id = "plan"
title = "Plan the job"
kind = "task"
[[state.work.fields]]
name = "note"
type = "text"
[[edge]]
id = "planned"
from = "todo"
to = "doing"

[[state]]
id = "doing"
label = "Doing"
tone = "active"
[[state.work]]
id = "do"
title = "Do the job"
kind = "task"
[[state.work.fields]]
name = "note"
type = "text"
[[edge]]
id = "finished"
from = "doing"
to = "done"

[[state]]
id = "done"
label = "Done"
tone = "done"
terminal = true
'''
SORT = '''id = "job-sort"
title = "Sort a job"
record = "Job"
[start]
to = "todo"

[[state]]
id = "todo"
label = "To do"
tone = "waiting"
[[state.work]]
id = "sort"
title = "Sort the job"
kind = "task"
skill = "workshop-referral-letter"
risk = "medium"
context = ["record:workshop-service"]
[[edge]]
id = "sorted"
from = "todo"
to = "done"

[[state]]
id = "done"
label = "Done"
tone = "done"
terminal = true
'''


def _in_force(hub, src: str):
    import tomllib
    tid = tomllib.loads(src)["id"]
    p = hub.propose("type", M(hub, "rana"), src, "scopes")
    hub.approve(M(hub, "amara"), "type", tid, p["version"])


def _flow(hub, src: str):
    import tomllib
    wid = tomllib.loads(src)["id"]
    hub.approve_workflow(M(hub, "amara"), wid, hub.propose_workflow(M(hub, "rana"), src, "jobs")["version"])
    # the technicians start every flow and take the work of ``job-flow``; a service assistant sorts (``job-sort``)
    if wid == "job-sort":
        set_access(hub, wid, start=["workshop-technician"], exits={"sorted": ["workshop-service-assistant"]})
    else:
        give_workflow_to(hub, wid, "workshop-technician")


def _world(hub):
    """Two private teams: Alpha (Liam, and the service admin agent) and Beta (Kim); Amara holds the override
    role (workshop director) and reaches both. A job in each, each with its run of ``job-flow``."""
    for src in (TEAM, JOB):
        _in_force(hub, src)
    _flow(hub, FLOW)
    _flow(hub, SORT)
    rana, amara = M(hub, "rana"), M(hub, "amara")
    hub.add_member(rana, {"id": "kim", "kind": "person", "name": "Kim Lee", "roles": ["workshop-technician"]})
    if "workshop-technician" not in M(hub, "kim")["roles"]:
        hub.approve_roles(amara, "kim")
    alpha = hub.create_record(amara, "Team", {"name": "Alpha", "private": True,
                                              "members": ["liam", "service-admin-agent"]})
    beta = hub.create_record(amara, "Team", {"name": "Beta", "private": True, "members": ["kim"]})
    ta, tb = f"Team/{alpha['id']}", f"Team/{beta['id']}"
    ja = hub.create_record(amara, "Job", {"title": "Pack the van", "team": {"reference": ta}})
    jb = hub.create_record(amara, "Job", {"title": "Paint the shed", "team": {"reference": tb}})
    return {"alpha": ta, "beta": tb, "a": f"Job/{ja['id']}", "b": f"Job/{jb['id']}"}


def _item(hub, who, ref, wid="job-flow", step="plan"):
    run = hub.engine.run(hub.engine.start(who, wid, record=ref)["id"])
    return run, hub.engine.item(item_for(hub, run, step))


def test_work_about_a_record_out_of_reach_is_not_a_member_s_to_take_and_the_reason_is_said(hub):
    """Rule 6 (the work): a member with the role who is not in the scope is refused the work with the reason, in the
    inbox as a held item, and at the claim; one in the scope may take it; the override role reaches it."""
    w = _world(hub)
    liam, kim, amara = M(hub, "liam"), M(hub, "kim"), M(hub, "amara")
    run, item = _item(hub, amara, w["b"])
    assert hub.engine.eligibility(liam, item) == (False, "you may not open what it is about")
    assert hub.engine.eligibility(kim, item) == (True, "")
    assert hub.engine.eligibility(amara, item) == (True, "")  # the override role
    assert item["id"] not in [i["id"] for i in hub.engine.inbox(liam)]
    # a list says nothing of what it hides: not even as work held off from them
    assert item["id"] not in [i["id"] for i in hub.engine.inbox(liam, include_ineligible=True)]
    hub.db.items.set(item["id"], {"assignee": "liam"})  # nor when it is theirs
    assert item["id"] not in [i["id"] for i in hub.engine.inbox(liam, include_ineligible=True)]
    hub.db.items.set(item["id"], {"assignee": None})
    with pytest.raises(Denied, match="this item is not yours to open"):  # claim: the item page's words, no step or scope
        hub.engine.claim(liam, item["id"])
    assert [i["id"] for i in hub.engine.inbox(kim) if i["run_id"] == run["id"]] == [item["id"]]
    assert hub.engine.claim(kim, item["id"])["claimed_by"] == "kim"


def test_there_is_no_exemption_for_whom_the_work_is_assigned_to(hub):
    """Rule 6: work assigned to a member who is not (or no longer) in the scope is not theirs to take or see: unlike
    a directive, which keeps the exemption for urgent work, reach has none."""
    w = _world(hub)
    liam, amara = M(hub, "liam"), M(hub, "amara")
    run, item = _item(hub, amara, w["b"])
    hub.db.items.set(item["id"], {"assignee": "liam"})
    item = hub.engine.item(item["id"])
    assert hub.engine.eligibility(liam, item) == (False, "you may not open what it is about")
    assert not visibility.may_see_item(hub, liam, item, run)
    assert item["id"] not in [i["id"] for i in hub.engine.inbox(liam)]
    with pytest.raises(Denied, match="this item is not yours to open"):  # the item page's words, no step, no scope
        hub.engine.context(liam, item["id"])
    # in the scope, the same assignment is theirs
    run_a, item_a = _item(hub, amara, w["a"])
    hub.db.items.set(item_a["id"], {"assignee": "liam"})
    assert hub.engine.eligibility(liam, hub.engine.item(item_a["id"])) == (True, "")
    assert visibility.may_see_item(hub, liam, hub.engine.item(item_a["id"]), run_a)


def test_a_run_is_named_for_its_record_only_to_a_member_in_reach(hub):
    """A run is titled with its record's name only where the member reaches the record; out of reach it is the
    workflow's own title, and no more."""
    w = _world(hub)
    liam, kim = M(hub, "liam"), M(hub, "kim")
    run, _ = _item(hub, M(hub, "amara"), w["b"])
    run = hub.engine.run(run["id"])
    assert "Paint the shed" in hub.run_title(kim, run)
    assert "Paint the shed" not in hub.run_title(liam, run) and hub.run_title(liam, run) == "Job"


def test_the_picker_offers_only_people_in_reach_and_a_typed_name_out_of_reach_is_refused_in_words(hub):
    """Rule 6 (assign): the people a move or an answer may give work to leave out whoever is not in the scope the work
    is about; one named by hand anyway is refused saying why."""
    w = _world(hub)
    amara = M(hub, "amara")
    run, item = _item(hub, amara, w["b"])
    step = hub.workflow("job-flow")[0].step("do")
    n = hub.engine.assignable("job-flow", "Job", step, run=hub.engine.run(run["id"]))
    assert {m["id"] for m in n["people"]} == {"kim", "amara"} and [u["id"] for u in n["unreached"]] == ["liam"]
    assert "liam" not in str(n["barred"])  # not named as kept out: the picker says nothing of them
    other, _ = _item(hub, amara, w["a"])
    n = hub.engine.assignable("job-flow", "Job", step, run=hub.engine.run(other["id"]))
    assert {m["id"] for m in n["people"]} == {"liam", "amara"}
    with pytest.raises(Invalid, match="Liam Fraser may not open it, so cannot be given this work"):
        hub.engine.complete(amara, item["id"], {"note": "x"}, assign={"job-flow/do": "liam"})
    hub.engine.complete(amara, item["id"], {"note": "x"}, assign={"job-flow/do": "kim"})
    nxt = hub.engine.item(item_for(hub, hub.engine.run(run["id"]), "do"))
    assert nxt["assignee"] == "kim"


PICK = FLOW.replace('id = "job-flow"', 'id = "job-pick"').replace(
    '[[state.work.fields]]\nname = "note"\ntype = "text"\n[[edge]]\nid = "planned"',
    '[[state.work.fields]]\nname = "who"\nlabel = "Who does it"\ntype = "member"\nroles = ["workshop-technician"]\n'
    '[[edge]]\nid = "planned"', 1)


def test_where_a_scope_lists_its_people_the_picker_offers_only_them_though_anyone_may_read_it(hub):
    """Rule 6 (the team): an open scope that lists members is read by everyone, but work about its records is given
    to its members (and the holders of its override role), not to anyone else who holds the role: the picker of the
    work a move sets going and a step's "Who does it" offer only them, and one named by hand is refused in words. A
    scope that lists no one has no team, so every reader who holds the role is offered."""
    from nova.web.server import App
    w = _world(hub)
    _flow(hub, PICK)
    amara, kim, liam = M(hub, "amara"), M(hub, "kim"), M(hub, "liam")
    gamma = hub.create_record(amara, "Team", {"name": "Gamma", "private": False, "members": ["kim"]})
    anyone = hub.create_record(amara, "Team", {"name": "Anyone", "private": False, "members": []})
    jg = hub.create_record(amara, "Job", {"title": "Mow the lawn", "team": {"reference": f"Team/{gamma['id']}"}})
    ja = hub.create_record(amara, "Job", {"title": "Rake the leaves", "team": {"reference": f"Team/{anyone['id']}"}})
    assert not hub.reach(liam).keeps_from(f"Job/{jg['id']}")          # liam reads it: the scope is open
    step = hub.workflow("job-flow")[0].step("do")
    for ref, who in ((f"Job/{jg['id']}", {"kim", "amara"}), (f"Job/{ja['id']}", {"kim", "amara", "liam"})):
        run = hub.engine.run(hub.engine.start(amara, "job-flow", record=ref)["id"])
        n = hub.engine.assignable("job-flow", "Job", step, run=run)
        assert {m["id"] for m in n["people"]} == who, (ref, n["people"])
    run = hub.engine.run(hub.engine.start(amara, "job-flow", record=f"Job/{jg['id']}")["id"])
    n = hub.engine.assignable("job-flow", "Job", step, run=run)
    assert [u["id"] for u in n["unreached"]] == ["liam"] and n["unreached"][0]["why"] == "is not a member of this team"
    item = hub.engine.item(item_for(hub, run, "plan"))
    with pytest.raises(Invalid, match="Liam Fraser is not a member of this team, so cannot be given this work"):
        hub.engine.complete(amara, item["id"], {"note": "x"}, assign={"job-flow/do": "liam"})
    # a step's "Who does it": offered to its members only, and refused for anyone else
    run = hub.engine.run(hub.engine.start(amara, "job-pick", record=f"Job/{jg['id']}")["id"])
    item = hub.engine.item(item_for(hub, run, "plan"))
    field = next(f for f in hub.engine.fields_for(hub.workflow("job-pick")[0].step("plan"), run) if f["name"] == "who")
    offered = {m["id"] for m in App(hub, dev=False).member_choices(field)}
    assert {"kim", "amara"} <= offered and "liam" not in offered, offered
    with pytest.raises(Invalid) as refused:
        hub.engine.complete(amara, item["id"], {"who": "liam"})
    assert "Who does it: Liam Fraser is not a member of this team, so cannot be picked" in refused.value.problems
    hub.engine.complete(amara, item["id"], {"who": "kim"})
    # a scope that lists no one: every reader who holds the role is offered
    run = hub.engine.run(hub.engine.start(amara, "job-pick", record=f"Job/{ja['id']}")["id"])
    field = next(f for f in hub.engine.fields_for(hub.workflow("job-pick")[0].step("plan"), run) if f["name"] == "who")
    assert "liam" in {m["id"] for m in App(hub, dev=False).member_choices(field)}


def test_work_a_workflow_assigns_to_a_member_out_of_reach_waits_for_its_role_instead(hub):
    """A step that names its member (``assign_to``) and names one out of the scope is not given to them: it waits for
    the role, where only those in reach may take it."""
    w = _world(hub)
    src = FLOW.replace('id = "job-flow"', 'id = "job-named"').replace(
        'id = "plan"\ntitle = "Plan the job"\nkind = "task"',
        'id = "plan"\ntitle = "Plan the job"\nkind = "task"\nassign_to = "liam"')
    _flow(hub, src)
    amara = M(hub, "amara")
    _, item = _item(hub, amara, w["a"], "job-named")
    assert item["assignee"] == "liam"
    _, item = _item(hub, amara, w["b"], "job-named")
    assert item["assignee"] is None and item["role"] == "workshop-technician"


def test_naming_a_non_member_as_assignee_is_refused(hub):
    """Rule 6 (the field): a member field of a scoped record names a member of its scope, or an override holder."""
    w = _world(hub)
    amara = M(hub, "amara")
    with pytest.raises(Invalid, match="has problems") as e:
        hub.update_record(amara, w["b"], {"assignee": "liam"})
    assert "is not a member of this team" in e.value.problems[0]
    assert hub.update_record(amara, w["b"], {"assignee": "kim"})["assignee"] == "kim"


def test_a_member_removed_from_a_scope_has_their_open_work_there_released_to_its_role_with_a_note(hub):
    """Rule 6 (removal): their claimed and assigned work on the scope's records goes back to the role, with a note and
    on the track, in the write that removes them; their work in another scope, and anyone else's, stays."""
    w = _world(hub)
    amara, liam = M(hub, "amara"), M(hub, "liam")
    both = hub.create_record(amara, "Team", {"name": "Gamma", "private": True, "members": ["liam", "kim"]})
    other = f"Team/{both['id']}"
    jc = hub.create_record(amara, "Job", {"title": "Mend the fence", "team": {"reference": other}})
    run_a, mine = _item(hub, amara, w["a"])
    hub.engine.claim(liam, mine["id"])
    run_g, kept = _item(hub, amara, f"Job/{jc['id']}")
    hub.engine.claim(liam, kept["id"])
    run_x, assigned = _item(hub, amara, w["a"])
    hub.db.items.set(assigned["id"], {"assignee": "liam"})
    hub.update_record(amara, w["alpha"], {"members": ["service-admin-agent"]})
    for iid in (mine["id"], assigned["id"]):
        got = hub.engine.item(iid)
        assert got["status"] == "open" and got["claimed_by"] is None and got["assignee"] is None, got
        assert got["note"] == "may not open it any more"
        assert got["role"] == "workshop-technician"
    assert hub.engine.item(kept["id"])["claimed_by"] == "liam"  # another scope: still theirs
    released = [e for e in hub.db.events.find({"action": "item.released"}) if e["data"].get("from") == "liam"]
    assert {e["subject"] for e in released} == {f"item:{mine['id']}", f"item:{assigned['id']}"}
    assert hub.engine.eligibility(liam, hub.engine.item(mine["id"])) == (False, "you may not open what it is about")


def test_a_member_who_holds_the_override_role_keeps_their_work_when_taken_off_the_list(hub):
    """Removal releases only what they no longer reach: an override holder reaches every record of the scope type."""
    w = _world(hub)
    amara = M(hub, "amara")
    hub.update_record(amara, w["alpha"], {"members": ["liam", "amara"]})
    run, item = _item(hub, amara, w["a"])
    hub.engine.claim(amara, item["id"])
    hub.update_record(amara, w["alpha"], {"members": ["liam"]})
    assert hub.engine.item(item["id"])["claimed_by"] == "amara"


def test_an_agent_not_in_the_scope_gets_a_stub_and_no_work_and_one_in_it_gets_the_record(hub):
    """Rule 7: an agent needs membership as a person does: not in the list, a record of the scope is a stub, the
    work about it is not its to take; in the list, it reads and takes it; and the
    override role opens it to an agent as to a person."""
    w = _world(hub)
    amara = M(hub, "amara")
    agent = M(hub, "service-admin-agent")
    rec = hub.records.read(*w["a"].split("/", 1))
    stub = hub.redact(agent, hub.records.read(*w["b"].split("/", 1)))
    assert hub.redact(agent, rec).get("title") == "Pack the van"
    assert (visibility.withheld(stub) or {}).get("whole") and "title" not in stub
    assert hub.read_record(agent, w["a"])["title"] == "Pack the van"
    with pytest.raises(Denied):
        hub.read_record(agent, w["b"])
    _, mine = _item(hub, amara, w["a"], "job-sort", "sort")
    _, theirs = _item(hub, amara, w["b"], "job-sort", "sort")
    assert hub.engine.eligibility(agent, mine) == (True, "")
    ok, why = hub.engine.eligibility(agent, theirs)
    assert not ok and why == "Service admin agent may not open it"
    assert theirs["id"] not in [i["id"] for i in hub.engine.inbox(agent)]
    # the override role, held by an agent, opens it like a person's
    may_sponsor(hub, "noor")
    hub.add_member(M(hub, "rana"), {"id": "sweeper", "kind": "agent", "name": "Sweeper", "sponsor": "noor",
                                    "roles": ["workshop-assistant"]})
    hub.approve_roles(amara, "sweeper")
    sweeper = M(hub, "sweeper")
    assert "workshop-assistant" in sweeper["roles"]
    assert hub.read_record(sweeper, w["b"])["title"] == "Paint the shed"
    assert hub.read_record(sweeper, w["a"])["title"] == "Pack the van"


def test_an_agent_is_handed_work_about_a_record_it_is_kept_from_by_a_person_instead(hub):
    """Work about a record out of an agent's reach goes to people only: the agents of its role are not offered it
    (``_directive_route``), and the people in reach are."""
    w = _world(hub)
    amara = M(hub, "amara")
    wf, _ = hub.workflow("job-sort")
    step = wf.step("sort")
    run, theirs = _item(hub, amara, w["b"], "job-sort", "sort")
    assert theirs["persons_only"]
    run, mine = _item(hub, amara, w["a"], "job-sort", "sort")
    assert not mine["persons_only"]


def test_the_work_about_a_record_gives_an_agent_none_of_the_records_it_is_kept_from(hub):
    """What an agent reads for its work (``Engine.context``): a record about the same subject that is in a private scope it is not in
    is not there for it, and nothing says that there is one."""
    w = _world(hub)
    amara = M(hub, "amara")
    ellen = max((f"Customer/{p['id']}" for p in hub.records.search("Customer")),
                key=lambda ref: len(hub.records.search(subject=ref, limit=None)))
    ja = hub.create_record(amara, "Job", {"title": "Visit Ellen", "team": {"reference": w["alpha"]},
                                          "customer": {"reference": ellen}})
    jb = hub.create_record(amara, "Job", {"title": "Call Ellen", "team": {"reference": w["beta"]},
                                          "customer": {"reference": ellen}})
    _, item = _item(hub, amara, f"Job/{ja['id']}", "job-sort", "sort")
    agent = M(hub, "service-admin-agent")
    ctx = hub.engine.context(agent, item["id"])
    jobs = [r for r in ctx["context"]["record:workshop-service"] if r["resourceType"] == "Job"]
    shown = {r["id"]: r for r in jobs}
    assert shown[ja["id"]]["title"] == "Visit Ellen"
    assert jb["id"] not in str(ctx["context"]) and "withheld" not in ctx["context"]


def test_the_work_about_a_record_says_nothing_to_an_agent_of_one_that_a_limit_keeps_from_it(hub, at_a_page):
    """A record about the same subject that is limited to others is not among what the agent is given, nor is the rest said to be incomplete (#682)."""
    w = _world(hub)
    amara, agent = M(hub, "amara"), M(hub, "service-admin-agent")
    may_limit(hub, "Job", *amara["roles"])
    ellen = max((f"Customer/{p['id']}" for p in hub.records.search("Customer")), key=lambda ref: len(hub.records.search(subject=ref, limit=None)))
    make = lambda title: hub.create_record(amara, "Job", {"title": title, "team": {"reference": w["alpha"]}, "customer": {"reference": ellen}})  # noqa: E731
    here, there = make("Visit Ellen"), make("Call Ellen")
    _, item = _item(hub, amara, f"Job/{here['id']}", "job-sort", "sort")

    def given() -> tuple[set, bool]:
        ctx = hub.engine.context(agent, item["id"])["context"]
        return {r.get("title") for r in ctx["record:workshop-service"] if r["resourceType"] == "Job"}, "withheld" in ctx
    assert given() == ({"Visit Ellen", "Call Ellen"}, False)
    with acting.at_a_page(amara):
        hub.set_limit(amara, f"Job/{there['id']}", SEE, people=["amara"], why="Not yet")
    assert given() == ({"Visit Ellen"}, False)


def test_a_directive_and_reach_both_apply_and_neither_opens_the_other(hub):
    """Rule 8: a directive's allowance does not open reach, and reach (member or override) does not open a directive."""
    w = _world(hub)
    amara, liam, kim, rana = M(hub, "amara"), M(hub, "liam"), M(hub, "kim"), M(hub, "rana")
    ellen = max((f"Customer/{p['id']}" for p in hub.records.search("Customer")),
                key=lambda ref: len(hub.records.search(subject=ref, limit=None)))
    both = hub.create_record(amara, "Team", {"name": "Delta", "private": True, "members": ["liam", "kim"]})
    here = hub.create_record(amara, "Job", {"title": "Visit Ellen", "team": {"reference": f"Team/{both['id']}"},
                                            "customer": {"reference": ellen}})
    there = hub.create_record(amara, "Job", {"title": "Call Ellen", "team": {"reference": w["beta"]},
                                             "customer": {"reference": ellen}})
    ref, away = f"Job/{here['id']}", f"Job/{there['id']}"
    hub.create_record(rana, "Consent", {"customer": {"reference": ellen}, "status": "active", "received": "2026-11-01",
                                        "request": "Keep my file from everyone but my technician.",
                                        "withhold_classes": ["workshop-service"],
                                        "allow_members": [{"reference": "Practitioner/liam"}]})
    # in the team and allowed by the directive: read
    assert not hub.kept_from(liam, ref, reaching=True)
    assert hub.read_record(liam, ref)["title"] == "Visit Ellen"
    # in the team (kim) or in reach by the override role (amara) but not allowed: the directive keeps it
    for who in (kim, amara):
        assert hub.kept_from(who, ref, reaching=True) and not hub.reach(who).keeps_from(ref)
        assert (visibility.withheld(hub.read_record(who, ref)) or {}).get("whole")
    # allowed by the directive but not in the team: reach keeps it
    assert hub.kept_from(liam, away, reaching=True) and hub.reach(liam).keeps_from(away)
    with pytest.raises(Denied):
        hub.read_record(liam, away)
    # the work says which keeps each one from it
    _, item = _item(hub, amara, ref)
    # of the technicians only Liam is both let in by the directive and in the team: the work is offered to him first
    assert item["assignee"] == "liam"
    hub.db.items.set(item["id"], {"assignee": None})
    item = hub.engine.item(item["id"])
    assert hub.engine.eligibility(liam, item) == (True, "")
    assert "withheld from you at the customer's request" in hub.engine.eligibility(kim, item)[1]
    _, other = _item(hub, amara, away)
    assert hub.engine.eligibility(liam, hub.engine.item(other["id"])) == (False, "you may not open what it is about")


def test_the_mention_picker_offers_only_people_in_reach(hub):
    """The ``@`` picker on a record lists the members who reach it (and whether they may read it); one out of the
    scope is not listed, nor said to be kept out."""
    w = _world(hub)
    amara = M(hub, "amara")
    ids = {c["id"] for c in mentions_of(hub).candidates(amara, w["a"])}
    assert {"liam", "amara", "service-admin-agent"} <= ids and "kim" not in ids
    ids = {c["id"] for c in mentions_of(hub).candidates(amara, w["b"])}
    assert {"kim", "amara"} <= ids and "liam" not in ids and "service-admin-agent" not in ids
    with pytest.raises(Invalid, match="may not read this, so cannot be mentioned here"):
        mentions_of(hub).check(amara, w["b"], "ask @liam")


def _queued(hub, to: str, run: dict) -> dict:
    """A message waiting to be sent to ``to``, from the work of ``run``."""
    oid = hub.db.next_seq("outbox")
    row = {"_id": oid, "id": oid, "at": "2026-12-02T00:00:00Z", "channel": "message", "recipient": to,
           "subject": "Paint", "body": "Paint the shed", "run_id": run["id"], "sent_by": "amara", "status": "queued",
           "classes": ["workshop-service"], "claimed_by": None, "claimed_at": None, "done_at": None, "done_by": None,
           "note": "", "escalated": 0, "purpose": None, "address": None, "files": []}
    hub.db.outbox.insert(row)
    return row


def test_a_message_about_a_record_out_of_reach_is_withheld_whoever_it_is_addressed_to(hub):
    """A message quotes its record: it is kept from a member out of the record's scope, the one it is addressed to by
    name included, and the words said in its place name no scope; a role's message is split when it is queued so that
    those out of reach are sent a neutral one."""
    from nova.engine import _split_for_directive
    w = _world(hub)
    amara, liam, kim = M(hub, "amara"), M(hub, "liam"), M(hub, "kim")
    run, _ = _item(hub, amara, w["b"])
    row = _queued(hub, "member:liam", run)
    assert hub.message_restricted(liam, row) and not hub.message_restricted(kim, row)
    assert "Paint the shed" not in hub.message_kept_note(row, liam) and "Beta" not in hub.message_kept_note(row, liam)
    marks = _split_for_directive(hub, hub.engine.run(run["id"]), "role:workshop-technician")
    assert {m["id"]: k for m, k in marks} == {"amara": None, "liam": "limit", "kim": None}


def test_a_message_to_a_customer_is_withheld_with_the_record_its_work_is_about(hub):
    """What is written to a customer quotes the record the work is about too: whoever that record is kept from reads the message nowhere, though
    they may open the customer's own. In the outbox it isn't there for them."""
    from test_access_page import _get
    w = _world(hub)
    amara, liam, kim = M(hub, "amara"), M(hub, "liam"), M(hub, "kim")
    customer = f"Customer/{hub.records.search('Customer', limit=1)[0]['id']}"
    of_beta, of_none = _queued(hub, customer, _item(hub, amara, w["b"])[0]), _queued(hub, customer, {"id": None})
    assert hub.message_about(of_beta) == customer and not hub.kept_from(liam, customer)
    assert [hub.may_read_message(m, of_beta) for m in (kim, amara, liam)] == [True, True, False]
    assert all(hub.may_read_message(m, of_none) for m in (kim, amara, liam))   # of no other work: whoever reads the customer's reads it
    assert hub.message_kept_note(of_beta, liam) == "You may not open the record this is about" and not hub.may_deliver_by_hand(liam, of_beta)
    outbox = {who: _get(hub, who, "/outbox")[2].decode() for who in ("kim", "liam")}
    assert "Paint the shed" in outbox["kim"].split(f'id="msg-{of_beta["id"]}"', 1)[1].split("</tr>", 1)[0]
    assert f'id="msg-{of_none["id"]}"' in outbox["liam"] and f'id="msg-{of_beta["id"]}"' not in outbox["liam"]
    assert not [x for x in ("Beta", w["b"]) if x in outbox["liam"]]
    service = next(m for m in hub.members() if m["kind"] == "service" and m["status"] == "active")
    hub.grant_channel(M(hub, "rana"), service["id"], "message")
    assert not hub.message_restricted(M(hub, service["id"]), of_beta)   # who carries it on its channel still can


def test_a_view_of_work_does_not_list_work_about_a_record_out_of_reach(hub):
    """A view's table of work items leaves out an item about a record out of the viewer's reach: not listed, not
    counted as hidden."""
    from test_view_numbers import _show
    w = _world(hub)
    amara = M(hub, "amara")
    run, item = _item(hub, amara, w["b"])
    work = dict(kind="table", source="items", workflow="job-flow", status=["open", "claimed"])
    assert [r["id"] for r in _show(hub, "kim", **work)["rows"] if r["run_id"] == run["id"]] == [item["id"]]
    assert [r for r in _show(hub, "liam", **work)["rows"] if r["run_id"] == run["id"]] == []


def test_a_live_session_and_its_comments_ask_for_reach_on_every_operation(hub):
    """A held page of a record, its comments and a comment on it ask for the member's reach each time, as they ask for
    the grant: a member out of the scope is refused in words and the refusal is on the track with the scope's type."""
    from nova.live import Live
    w = _world(hub)
    live = Live(hub)
    liam, kim = M(hub, "liam"), M(hub, "kim")
    assert live.comments(kim, w["b"]) == []
    with pytest.raises(Denied, match="You may not read its comments: it is limited to other people"):
        live.comments(liam, w["b"])
    with pytest.raises(Denied, match="You may not comment on it"):
        live.comment(liam, w["b"], "hello")
    assert live.comment(kim, w["b"], "hello")["body"] == "hello"
    denied = hub.db.events.find_one({"action": "access.denied", "actor": "liam", "subject": w["b"]})
    assert denied and denied["data"]["scope"] == "Team" and "Beta" not in str(denied["data"])


def test_work_handed_from_an_agent_to_people_goes_only_to_people_in_reach(hub):
    """``Engine._to_people``: the escalation role's holders, the starter and the one it was assigned to are chosen
    among those who reach the record; with none of the role in reach it goes to the person who started it."""
    w = _world(hub)
    amara = M(hub, "amara")
    _, theirs = _item(hub, amara, w["b"], "job-sort", "sort")
    assert hub.engine._to_people(theirs) == ("workshop-service-assistant", "amara")  # not the workshop manager's role
    assert not hub.engine.eligibility(M(hub, "rana"), {**theirs, "role": "workshop-manager"})[0]


def test_a_list_of_work_reads_the_limits_once_not_once_per_item(hub, monkeypatch):
    """One Reach serves a whole inbox, queue or eligibility pass: what it asks the database about the limits there are does not grow with the items of
    the list (a fresh Reach for each asks again for each)."""
    w = _world(hub)
    amara, liam, kim = M(hub, "amara"), M(hub, "liam"), M(hub, "kim")
    gamma = hub.create_record(amara, "Team", {"name": "Gamma", "private": True, "members": ["kim"]})
    teams = [w["alpha"], w["beta"], f"Team/{gamma['id']}"]
    items = []
    for n, team in enumerate(teams * 5):  # fifteen jobs, five under each of three teams
        job = hub.create_record(amara, "Job", {"title": f"Job {n}", "team": {"reference": team}})
        items.append(_item(hub, amara, f"Job/{job['id']}")[1])
    reads: list[tuple] = []
    for name in ("open_to", "stood_for"):   # the two that read who is on a limit
        monkeypatch.setattr(limits, name, lambda h, *a, real=getattr(limits, name), name=name: reads.append((name, *a)) or real(h, *a))

    mine = hub.engine.inbox(liam, include_ineligible=True)
    assert len([i for i in mine if i["record"] and i["id"] in {x["id"] for x in items}]) == 5  # only Alpha's five
    assert 0 < len(reads) <= len(teams), reads
    reads.clear()
    board = hub.engine.queue(liam)
    assert {i["id"] for i in board} >= {x["id"] for x in items if x["run_id"] in {m["run_id"] for m in mine}}
    assert len(reads) <= len(teams), reads
    reads.clear()
    reach = hub.reach(liam)
    assert [hub.engine.eligibility(liam, i, reach)[0] for i in items].count(True) == 5
    assert 0 < len(reads) <= len(teams), reads
    reads.clear()  # a Reach for each item reads them again for each
    for i in items:
        hub.engine.eligibility(liam, i)
    assert len(reads) >= len(items), reads


def test_emergency_access_to_a_record_out_of_reach_is_refused_and_its_notice_names_it_only_to_a_reviewer_who_may_open_it(hub, monkeypatch):
    """Opening a record with emergency access is not a way past a scope (it opens a directive, never reach): a
    technician who is not on the team is refused. The notice a reviewer gets names the record, by title and address,
    only while the reviewer may open it: the privacy officer is on no team and has no implicit reach, so for a job on a
    team she is not on she is told only that a record she may not open was opened, and by whom."""
    w = _world(hub)
    amara, noor, rana, liam = M(hub, "amara"), M(hub, "noor"), M(hub, "rana"), M(hub, "liam")
    ellen = max((f"Customer/{p['id']}" for p in hub.records.search("Customer")),
                key=lambda ref: len(hub.records.search(subject=ref, limit=None)))
    hub.create_record(rana, "Consent", {"customer": {"reference": ellen}, "status": "active", "received": "2026-11-01",
                                        "request": "Keep my file from everyone.", "withhold_classes": ["workshop-service"]})
    job = hub.create_record(amara, "Job", {"title": "Visit Ellen secretly", "team": {"reference": w["beta"]},
                                           "customer": {"reference": ellen}})
    ref = f"Job/{job['id']}"
    with pytest.raises(Denied):  # a technician (who may break the glass) on the other team: not past a scope
        hub.break_glass(liam, ref, "Collapsed in the waiting room; need the file now")
    assert not [i for i in notices_told(hub, {"kind": "notice"}) if "used emergency access" in i["title"]]  # nothing was opened
    got = hub.break_glass(noor, ref, "Collapsed in the waiting room; need the file now")  # the assistant holds override
    assert hub.reach(rana).keeps_from(ref) and "rana" in got["told"]
    mine = next(iter(notices_told(hub, {"run_id": got["run"], "assignee": "rana", "kind": "notice"}, who="rana")), None)
    assert "secretly" not in str(mine) and ref not in str(mine) and "Job/" not in str(mine)
    assert "a record you may not open" in mine["output"]["summary"] and "record" not in mine["output"]
    assert mine["output"]["reason"].startswith("Collapsed")  # the review itself is whole
    # she joins the team, and is on no list of who sees jobs; once she is on one she may open it
    hub.update_record(amara, w["beta"], {"members": ["kim", "rana"]})
    got = hub.break_glass(noor, ref, "Collapsed in the waiting room; need the file now again")

    def seen() -> dict:
        return next(iter(notices_told(hub, {"run_id": got["run"], "assignee": "rana", "kind": "notice"}, who="rana")))["output"]
    assert not hub.reach(M(hub, "rana")).keeps_from(ref) and "a record you may not open" in seen()["summary"] and "record" not in seen()
    off_the_list(hub, monkeypatch, ("Job",), "rana", on=True)
    assert "Job, restricted at the customer's request" in seen()["summary"] and seen()["record"] == ref   # the customer's directive holds for her too
    assert "secretly" not in str(seen()) and seen()["reason"].startswith("Collapsed")
    # why is for a reviewer the directive does not mean to keep out: read among the service records, it means her too
    hub.authz.write([("group:workshop-technician", "member", "member:rana")])
    assert seen()["reason"] == NOT_SHOWN


# ------------------------------------------------------------------------------- G7 (c): writes that must check reach
LINKED = JOB + '''
[[link]]
rel = "relates"
label = "Relates to"
to = ["Job"]
many = true
'''
REFFLOW = FLOW.replace('id = "job-flow"', 'id = "job-ref"').replace(
    '[start]', '[[input]]\nname = "other"\nlabel = "Other job"\ntype = "reference"\ntarget = ["Job"]\n'
              'of_record = false\n\n[start]', 1)
GONE = "Job/000000000000"


def test_starting_a_run_on_a_record_out_of_reach_is_refused_as_a_read_is_and_a_missing_id_is_refused_the_same(hub):
    """Engine.start: a starter outside the scope cannot open work on a record in it, and the call does not say whether
    the record exists. Automation is exempt."""
    w = _world(hub)
    liam, kim, amara = M(hub, "liam"), M(hub, "kim"), M(hub, "amara")
    runs, items = hub.db.runs.count({}), hub.db.items.count({})
    with pytest.raises(Denied) as read:
        hub.read_record(liam, w["b"])
    with pytest.raises(Denied) as out:
        hub.engine.start(liam, "job-flow", record=w["b"])
    with pytest.raises(Denied) as gone:
        hub.engine.start(liam, "job-flow", record=GONE)
    assert "it is limited to other people" in str(out.value)
    assert str(out.value).replace("start work on", "open") == str(read.value)
    assert str(gone.value).replace(GONE, "X") == str(out.value) and "no Job" not in str(gone.value)
    assert (hub.db.runs.count({}), hub.db.items.count({})) == (runs, items)  # no run, no work item
    assert hub.engine.start(kim, "job-flow", record=w["b"])["workflow_id"] == "job-flow"  # a member
    assert hub.engine.start(amara, "job-flow", record=w["a"])["workflow_id"] == "job-flow"  # the override role
    robot = {"id": "workflow:x", "kind": "automation", "name": "x", "status": "active"}
    assert hub.engine.start(robot, "job-flow", record=w["b"], via_automation=True)["workflow_id"] == "job-flow"
    with pytest.raises(Denied):  # an event about it is refused before it is taken
        hub.engine.emit(liam, "record.created:Job", record=w["b"], data={})
    assert not hub.db.events.find({"action": "event.received", "subject": w["b"]})


def test_a_run_started_over_the_api_on_a_record_out_of_reach_is_a_403_and_a_missing_id_is_the_same(hub, server):
    w = _world(hub)
    tk = token(hub, "liam")
    code, out = call(server, "POST", "/api/runs", tk, body={"workflow": "job-flow", "record": w["b"]})
    code2, gone = call(server, "POST", "/api/runs", tk, body={"workflow": "job-flow", "record": GONE})
    assert code == code2 == 403 and "Paint the shed" not in out
    assert gone.replace(GONE, w["b"]) == out
    assert call(server, "POST", "/api/runs", token(hub, "kim"), body={"workflow": "job-flow", "record": w["b"]})[0] == 200
    code, _ = call(server, "POST", "/api/events", tk, body={"type": "record.created:Job", "record": w["b"]})
    assert code == 403


def test_a_reference_on_the_start_form_out_of_reach_is_answered_as_one_that_is_not_there(hub):
    """_check_references: the same words for a record out of reach and a missing one; one in reach is taken."""
    w = _world(hub)
    _flow(hub, REFFLOW)
    liam, amara = M(hub, "liam"), M(hub, "amara")
    said = {}
    for name, ref in (("kept", w["b"]), ("missing", GONE)):
        with pytest.raises(Invalid) as exc:
            hub.engine.start(liam, "job-ref", record=w["a"], inputs={"other": ref})
        said[name] = exc.value.problems
    assert said["kept"] == [f"Other job: there is no {w['b']}"]
    assert [p.replace(GONE, w["b"]) for p in said["missing"]] == said["kept"]
    assert "Paint the shed" not in str(said)
    mine = hub.create_record(amara, "Job", {"title": "Mine too", "team": {"reference": w["alpha"]}})
    assert hub.engine.start(liam, "job-ref", record=w["a"], inputs={"other": f"Job/{mine['id']}"})["id"]
    assert hub.engine.start(amara, "job-ref", record=w["a"], inputs={"other": w["b"]})["id"]  # the override role


def _linked_world(hub):
    w = _world(hub)
    _in_force(hub, LINKED)
    amara, liam = M(hub, "amara"), M(hub, "liam")
    mine = hub.create_record(amara, "Job", {"title": "Mine too", "team": {"reference": w["alpha"]}})
    w["c"] = f"Job/{mine['id']}"
    return w, liam, amara


def test_link_and_unlink_need_reach_to_both_ends_and_a_missing_end_is_refused_the_same(hub):
    """Hub._hand_link: no link from or to a record out of reach, none to a guessed id, and an unlink says nothing of
    what is linked."""
    w, liam, amara = _linked_world(hub)
    hub.link(amara, w["b"], "relates", w["a"])  # a link made across the two, by one who reaches both
    said = []
    for call_ in (lambda: hub.link(liam, w["b"], "relates", w["c"]),      # from an end out of reach
                  lambda: hub.link(liam, w["c"], "relates", w["b"]),      # to an end out of reach
                  lambda: hub.link(liam, w["c"], "relates", GONE),        # to an id nothing has
                  lambda: hub.unlink(liam, w["b"], "relates", w["a"]),    # unlink: from out of reach
                  lambda: hub.unlink(liam, w["a"], "relates", w["b"]),    # unlink: to out of reach
                  lambda: hub.unlink(liam, w["a"], "relates", GONE)):
        with pytest.raises(Denied) as exc:
            call_()
        said.append(str(exc.value))
    assert all("it is limited to other people" in s and "linked" not in s.replace("link ", "") for s in said), said
    assert hub.db.links.find_one({"_id": f"{w['b']}|relates|{w['a']}"})  # nothing was unlinked
    assert not hub.db.links.find_one({"_id": f"{w['c']}|relates|{w['b']}"})  # nothing was linked
    # in reach, both ways, as before
    assert hub.link(liam, w["a"], "relates", w["c"])["changed"] is True
    assert hub.unlink(liam, w["a"], "relates", w["c"])["changed"] is True
    with pytest.raises(NotFound):
        hub.unlink(liam, w["a"], "relates", w["c"])
    assert hub.link(amara, w["b"], "relates", w["c"])["changed"] is True  # the override role reaches both


def test_the_web_and_api_routes_for_a_link_refuse_a_record_out_of_reach(hub, server):
    w, liam, amara = _linked_world(hub)
    tk = token(hub, "liam")
    ref = w["c"]
    for body in ({"rel": "relates", "to": w["b"]}, {"rel": "relates", "to": GONE}):
        code, out = call(server, "POST", f"/api/records/{ref}/link", tk, body=body)
        assert code == 403 and "Paint the shed" not in out, (code, out)
        code, _ = call(server, "POST", f"/api/records/{ref}/unlink", tk, body=body)
        assert code == 403
    code, _ = call(server, "POST", f"/api/records/{w['b']}/link", tk, body={"rel": "relates", "to": ref})
    assert code == 403
    code, _ = call(server, "POST", f"/records/{ref}/link", tk, form={"rel": "relates", "to": w["b"]})
    assert code in (401, 403)
    assert call(server, "POST", f"/api/records/{ref}/link", tk, body={"rel": "relates", "to": w["a"]})[0] == 200


def test_a_linked_record_is_listed_as_any_other_is(hub, server):
    """``hand_links``: the links from a record name what the reader may open, for the API and on its page, as the links to it do."""
    w, liam, amara = _linked_world(hub)
    for to in (w["b"], w["c"]):
        hub.link(amara, w["a"], "relates", to)
    assert hub.hand_links(amara, w["a"]) == {"relates": sorted([w["b"], w["c"]])}
    assert hub.hand_links(liam, w["a"]) == {"relates": [w["c"]]}
    for who, there in (("amara", True), ("liam", False)):
        code, out = call(server, "GET", f"/api/records/{w['a']}/links", token(hub, who))
        assert code == 200 and w["c"] in out and (w["b"] in out) is there, out
        code, page = call(server, "GET", f"/records/{w['a']}?tab=links", token(hub, who))
        assert code == 200 and w["c"] in page and (w["b"] in page) is there


def test_the_title_endpoint_checks_reach_before_it_compares_the_title(hub, server):
    """api_record_title: a non-member gets the same refusal for the exact title and for another, so titles cannot be
    guessed one at a time; a member's save still works, and an unchanged title writes nothing."""
    w = _world(hub)
    jid = w["b"].split("/")[1]
    liam, kim = token(hub, "liam"), token(hub, "kim")
    got = [call(server, "POST", f"/api/records/Job/{jid}/title", liam, body={"title": t})
           for t in ("Paint the shed", "Paint the barn")]
    assert got[0][0] == got[1][0] == 403 and got[0][1] == got[1][1]
    assert hub.records.read("Job", jid)["title"] == "Paint the shed"
    code, _ = call(server, "POST", f"/api/records/Job/{jid}/title", kim, body={"title": "Paint the barn"})
    assert code == 200 and hub.records.read("Job", jid)["title"] == "Paint the barn"
    versions = hub.db.events.count({"action": "record.updated", "subject": w["b"]})
    assert call(server, "POST", f"/api/records/Job/{jid}/title", kim, body={"title": "Paint the barn"})[0] == 200
    assert hub.db.events.count({"action": "record.updated", "subject": w["b"]}) == versions


# ---------------------------------------------------------------------------------------------- G7: runs and events
def _runs_world(hub):
    """The ``_world``, with a run of ``job-flow`` on each job (Alpha: Liam; Beta: Kim), both jobs about one customer
    (so the customer's own pages are where their work might show). Other runs are the workshop's own."""
    w = _world(hub)
    amara = M(hub, "amara")
    pid = hub.search_records(amara, "Customer", limit=1)[0]["id"]
    for ref in (w["a"], w["b"]):
        hub.update_record(amara, ref, {"customer": {"reference": f"Customer/{pid}"}})
    run_a, _ = _item(hub, amara, w["a"])
    run_b, item_b = _item(hub, amara, w["b"])
    return {**w, "pid": pid, "run_a": run_a, "run_b": run_b, "item_b": item_b}


def _auditor(hub) -> dict:
    """A policy owner who is in no team and holds no override role: the track's reader, with no reach of their own."""
    return next(m for m in hub.members() if m["kind"] == "person" and hub.is_policy_owner(m)
                and not set(m["roles"]) & {"workshop-director", "workshop-assistant"})


def test_the_events_and_a_chain_leave_out_what_is_about_a_record_out_of_reach(hub, server):
    """The events a member lists (``/api/events``) and a cause's chain hold none about a record out of their reach
    (its subject, who, when and workflow are the record's): left out, not stubbed. The policy owner is told of every event on the
    track, as on the track page: of one about it, that something happened to a limited record, when and by whom."""
    w = _runs_world(hub)
    jb, ja = w["b"], w["a"]
    liam, auditor = token(hub, "liam"), token(hub, _auditor(hub)["id"])
    code, body = call(server, "GET", "/api/events?limit=2000", liam)
    mine = json.loads(body)["events"]
    assert code == 200
    assert not [e for e in mine if jb in json.dumps(e, default=str) or e.get("run_id") == w["run_b"]["id"]], "Job B"
    assert any(e["subject"] == ja for e in mine) and any(e.get("run_id") == w["run_a"]["id"] for e in mine)
    code, body = call(server, "GET", f"/api/events?run={w['run_b']['id']}", liam)
    assert code == 200 and json.loads(body)["events"] == []
    code, body = call(server, "GET", "/api/events?limit=2000", auditor)
    seen, made = json.loads(body)["events"], hub.db.events.find_one({"subject": jb, "action": "record.created"})
    assert {e["seq"] for e in seen} >= {e["seq"] for e in hub.db.events.find({"subject": jb})}  # the auditor's track is whole
    assert jb not in json.dumps(seen, default=str) and "Paint the shed" not in json.dumps(seen, default=str)
    assert next(e["subject"] for e in seen if e["seq"] == made["seq"]) == "a limited record"
    code, body = call(server, "GET", f"/api/events/{made['seq']}/chain", liam)
    assert code == 404 and jb not in body
    code, body = call(server, "GET", f"/api/events/{made['seq']}/chain", auditor)
    assert code == 200 and json.loads(body)["chain"] and jb not in body
    started = next(e for e in mine if e.get("run_id") == w["run_a"]["id"])
    code, body = call(server, "GET", f"/api/events/{started['seq']}/chain", liam)
    assert code == 200 and json.loads(body)["chain"]


def test_a_member_s_events_are_dropped_by_the_record_they_are_about(hub):
    """``Viewer.events`` is the one place events are dropped by reach: an event about a record out of reach, a refused
    attempt on it too (which names it), and a run's events through the run's record; the override role reaches both."""
    w = _runs_world(hub)
    liam = M(hub, "liam")
    evs = hub.track.list(limit=2000)
    shown = visibility.Viewer(hub, liam).events(evs)
    assert all(w["b"] not in json.dumps(e, default=str) and e.get("run_id") != w["run_b"]["id"] for e in shown)
    assert len(shown) < len(evs) and any(e["subject"] == w["a"] for e in shown)
    with pytest.raises(Denied):
        hub.read_record(liam, w["b"])  # writes access.denied, with the ref
    denied = [e for e in hub.track.list(limit=2000) if e["action"] == "access.denied" and e["subject"] == w["b"]]
    assert denied and not visibility.Viewer(hub, liam).events(denied)
    assert visibility.Viewer(hub, _auditor(hub)).events(denied)
    assert len(visibility.Viewer(hub, M(hub, "amara")).events(evs)) >= len(shown)


def test_the_runs_api_and_page_list_only_runs_about_records_in_reach_and_a_run_out_of_reach_is_refused(hub, server):
    """``/api/runs`` and ``/runs`` hold no run about a record out of reach (no ref, workflow, step, who did it), a run
    opened by its id is refused as the record is, and no view of it goes in the access report."""
    w = _runs_world(hub)
    liam, kim = token(hub, "liam"), token(hub, "kim")
    hub.engine.claim(M(hub, "kim"), w["item_b"]["id"])
    hub.engine.complete(M(hub, "kim"), w["item_b"]["id"], {"note": "SECRET-NOTE"})
    code, body = call(server, "GET", "/api/runs?status=running", liam)
    ids = [r["id"] for r in json.loads(body)["runs"]]
    assert code == 200 and w["run_a"]["id"] in ids and w["run_b"]["id"] not in ids
    assert w["b"] not in body and "SECRET-NOTE" not in body and "Paint the shed" not in body
    ids = {r["id"] for r in json.loads(call(server, "GET", "/api/runs?status=running", kim)[1])["runs"]}
    assert w["run_b"]["id"] in ids and w["run_a"]["id"] not in ids
    ids = {r["id"] for r in json.loads(call(server, "GET", "/api/runs?status=running", token(hub, "amara"))[1])["runs"]}
    assert {w["run_a"]["id"], w["run_b"]["id"]} <= ids
    code, body = call(server, "GET", "/runs?status=any", liam)
    assert code == 200 and w["b"].split("/")[1] not in body and w["run_b"]["id"] not in body and "Do the job" not in body
    assert f"/records/{w['a']}" in body
    before = hub.db.events.count({"action": "record.viewed", "subject": w["b"]})
    for path in (f"/api/runs/{w['run_b']['id']}", f"/runs/{w['run_b']['id']}"):
        code, body = call(server, "GET", path, liam)
        assert code == 403 and "SECRET-NOTE" not in body and "Paint the shed" not in body, path
    assert hub.db.events.count({"action": "record.viewed", "subject": w["b"]}) == before
    assert call(server, "GET", f"/api/runs/{w['run_b']['id']}", kim)[0] == 200
    assert call(server, "GET", f"/api/runs/{w['run_a']['id']}", liam)[0] == 200
    # the engine, asked with no member, is whole: automation lists them all
    assert {r["id"] for r in hub.engine.runs(status="running")} >= {w["run_a"]["id"], w["run_b"]["id"]}
    ids = {r["id"] for r in hub.engine.runs(status="running", member=M(hub, "liam"))}
    assert w["run_a"]["id"] in ids and w["run_b"]["id"] not in ids


def test_the_engine_runs_page_through_what_is_left_out_so_a_limit_is_still_full(hub):
    """The newest ``limit`` runs a member reaches, whatever lies between them that they do not."""
    w = _runs_world(hub)
    amara, liam = M(hub, "amara"), M(hub, "liam")
    for _ in range(3):
        _item(hub, amara, w["b"], "job-sort", "sort")  # newer runs, out of Liam's reach
    whole = [r["id"] for r in hub.engine.runs(limit=1000) if r.get("record") != w["b"]  # (and the hub's notices told to others)
             and (r["version"] != 0 or visibility.involved_in_run(hub, liam, r))]
    assert [r["id"] for r in hub.engine.runs(limit=1000, member=liam)] == whole
    for n in (1, 2, 5, len(whole)):
        assert [r["id"] for r in hub.engine.runs(limit=n, member=liam)] == whole[:n]


def test_a_view_of_runs_lists_and_counts_what_the_reader_reaches(hub):
    """The ``runs`` source of a view is reach-filtered as the ``items`` source is."""
    from nova import views as viewmod
    w = _runs_world(hub)

    def shown(who, **kw):
        one, wrong = viewmod.widget({"kind": "table", "title": "T", "source": "runs", "status": ["running"], **kw}, 0)
        assert not wrong, wrong
        return viewmod.compute(hub, M(hub, who), viewmod.View(id="t", title="T", widgets=[one]))[0]

    def refs(who):
        return {r["record"] for r in shown(who, columns=[{"path": "record"}])["rows"]}

    assert w["a"] in refs("liam") and w["b"] not in refs("liam")
    assert {w["a"], w["b"]} <= refs("amara")
    assert w["b"] in refs("kim") and w["a"] not in refs("kim")
    assert "Paint the shed" not in json.dumps(shown("liam", columns=[{"path": "title"}]), default=str)


def test_work_about_a_record_out_of_reach_is_not_on_its_subject_s_page_or_work_tab(hub, server):
    """A customer's page and Work tab list the runs about them, and a panel of open work: a run about a Job in a team the
    viewer is not in is not there (its key, link, step, status); one in their team is."""
    import re
    w = _runs_world(hub)
    ja, jb, pid = w["a"], w["b"], w["pid"]
    liam, kim = token(hub, "liam"), token(hub, "kim")
    for path in (f"/customers/{pid}", f"/records/Customer/{pid}?tab=work"):
        code, body = call(server, "GET", path, liam)
        assert code == 200, path
        assert f"/records/{jb}" not in body, path
        assert f"/records/{ja}" in body, path  # their own team's is there
        code, body = call(server, "GET", path, kim)
        assert f"/records/{jb}" in body and f"/records/{ja}" not in body, path
    panel = re.sub(r"\s+", " ", call(server, "GET", f"/customers/{pid}", liam)[1])
    assert "Paint the shed" not in panel and jb.split("/")[1] not in panel
    mentioned = {r["record"] for r in hub.engine.runs(mentions=f"Customer/{pid}", member=M(hub, "liam"))}
    assert ja in mentioned and jb not in mentioned


def test_the_board_does_not_count_work_out_of_reach_as_kept_back(hub, server):
    """Finished and waiting work about a record out of reach is not shown, and not in the footer's count of what a
    member may not open: the board says nothing of it."""
    import re
    w = _runs_world(hub)
    kim, liam = M(hub, "kim"), token(hub, "liam")
    run = w["run_b"]
    for step in ("plan", "do"):
        it = hub.engine.item(item_for(hub, hub.engine.run(run["id"]), step))
        hub.engine.claim(kim, it["id"])
        hub.engine.complete(kim, it["id"], {"note": "n"})
    done = [i["id"] for i in hub.db.items.find({"run_id": run["id"], "status": "done"})]
    assert done
    for path in ("/board", "/board?who=mine"):
        code, body = call(server, "GET", path, liam)
        text = re.sub(r"\s+", " ", re.sub("<[^>]+>", " ", body))
        assert code == 200 and "may not open" not in text and "Paint the shed" not in text, path
        assert not [i for i in done if f"/items/{i}" in body], path
    assert [i for i in done if f"/items/{i}" in call(server, "GET", "/board", token(hub, "kim"))[1]]  # whose it is


def test_the_item_context_api_refuses_work_out_of_reach_as_the_item_page_does(hub, server):
    """``/api/items/<id>/context`` of work about a record out of reach says only what the item's page says: there is no such
    item, or it is not theirs to open. It names no step and no scope type, and it is on the track as a refusal."""
    w = _runs_world(hub)
    item = w["item_b"]
    liam, kim = token(hub, "liam"), token(hub, "kim")
    code, body = call(server, "GET", f"/api/items/{item['id']}/context", liam)
    page_code, page = call(server, "GET", f"/items/{item['id']}", liam)
    assert code == page_code == 404 and "there is no such item, or it is not yours to open" in body
    assert "There is no such item, or it is not yours to open" in page
    assert "Plan the job" not in body and "team" not in body.lower() and "Paint the shed" not in body, body
    assert any(e["subject"] == f"item:{item['id']}" for e in hub.track.list(actor="liam", limit=50)
               if e["action"] == "access.denied")
    assert call(server, "GET", f"/api/items/{item['id']}/context", kim)[0] == 200  # a member of the team


def test_claim_complete_and_take_over_of_work_out_of_reach_say_nothing_of_the_step_or_the_scope(hub):
    """Every write on an item that asks if the member may do it (claim, finish, take over) about a record in a scope the member is not in
    refuses in the item page's words, "this item is not yours to open": not the step's title nor the scope type. Work
    about a record they reach is claimed as before, and refused for another reason in that reason's words."""
    w = _world(hub)
    liam, amara, kim = M(hub, "liam"), M(hub, "amara"), M(hub, "kim")
    _, item = _item(hub, amara, w["b"])  # a job of Beta, which Liam is not in
    hub.db.items.set(item["id"], {"assignee": "liam"})  # even work given to him by name
    for act in (lambda: hub.engine.claim(liam, item["id"]),
                lambda: hub.engine.complete(liam, item["id"], {"note": "done"}),
                lambda: hub.engine.take_over(liam, item["id"], "mine now", to="liam")):
        with pytest.raises(Denied) as e:
            act()
        assert str(e.value) == "this item is not yours to open", str(e.value)
    assert hub.engine.item(item["id"])["status"] == "open"
    hub.db.items.set(item["id"], {"assignee": None})
    assert hub.engine.claim(kim, item["id"])["claimed_by"] == "kim"  # a member of Beta takes it
    _, mine = _item(hub, amara, w["a"])
    assert hub.engine.claim(liam, mine["id"])["claimed_by"] == "liam"
    with pytest.raises(Denied) as e:  # a refusal that is not about reach keeps its own words
        hub.engine.claim(amara, mine["id"])  # she reaches it (override role) but does not hold its role
    assert "may not take 'Plan the job'" in str(e.value)
