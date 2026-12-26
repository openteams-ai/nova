"""The bottom guard's question for a web agent's write on an item (``Engine.web_work_ok``): it fails closed, so what
cannot be read is not allowed: a member who is gone, an item that is not there, an item someone else has."""

from conftest import M


def test_the_guard_refuses_what_it_cannot_read_and_what_is_not_the_agents_to_write(hub):
    task = hub.db.items.find_one({"kind": "task", "status": "open", "assignee": None, "claimed_by": None})
    assert task, "the workshop has open work for a role"
    ok = hub.engine.web_work_ok
    assert ok(task["id"], {"id": "ghost", "kind": "agent"}) is False     # a member the hub cannot find
    assert ok("item-that-is-not-there", M(hub, "amara")) is False
    hub.db.items.set(task["id"], {"claimed_by": "noor", "status": "claimed"})
    assert ok(task["id"], M(hub, "amara")) is False                      # someone else has taken it
    hub.db.items.set(task["id"], {"claimed_by": None, "status": "open", "assignee": "noor"})
    assert ok(task["id"], M(hub, "amara")) is False                      # or it is given to someone else
    hub.db.items.set(task["id"], {"assignee": None, "run_id": "run-that-is-gone"})
    assert ok(task["id"], M(hub, "amara")) is False                      # or its run cannot be read
    hub.db.items.set(task["id"], {"run_id": task["run_id"]})


def test_open_work_nobody_holds_is_for_the_role_of_its_step_not_for_a_member_without_it(hub, monkeypatch):
    """Open work no one holds is the agent's to write only for a role it holds, unless it is given to it by name. The
    rest of the guard (``web_access.work_barred``) is let through here, so what the answers show is the role alone."""
    from nova import web_access
    monkeypatch.setattr(web_access, "work_barred", lambda *a, **kw: None)
    task = hub.db.items.find_one({"kind": "task", "status": "open", "assignee": None, "claimed_by": None})
    assert task, "the workshop has open work for a role"
    run = hub.db.runs.get(task["run_id"])
    role = hub.workflow(run["workflow_id"], run["version"])[0].step(task["step_id"]).role
    members = hub.members()
    holder = next((m for m in members if role in m["roles"]), None)
    lacking = next((m for m in members if role not in m["roles"]), None)
    assert holder and lacking, f"the workshop has members with and without the role {role!r}"
    ok = hub.engine.web_work_ok
    assert ok(task["id"], lacking) is False     # open work for a role it does not hold is not its to write
    assert ok(task["id"], holder) is True       # the same work for a member who holds the role is: the role decided
    hub.db.items.set(task["id"], {"assignee": lacking["id"]})
    assert ok(task["id"], lacking) is True      # given to it by name, it is its own whatever its roles
