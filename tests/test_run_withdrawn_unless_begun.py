"""A run of a workflow that ``ends_when_not`` its record still meets the start condition is withdrawn only while no one
has begun it (``Engine.withdraw_unmet``, ``Engine._begun``): work answered, decided or taken over counts as begun, as
well as work claimed and kept, and a run so begun goes on though its record leaves the condition."""

from conftest import M, give_workflow_to, item_for

GREET = ('id = "greet-then-wrap"\ntitle = "Greet a new customer, then wrap up"\nrecord = "Customer"\n[trigger]\n'
         'event = "record.created:Customer"\nwhere = "record.gender == \'female\'"\nends_when_not = true\n'
         '[start]\nto = "greeting"\n[[state]]\nid = "greeting"\n'
         '[[state.work]]\nid = "greet"\ntitle = "Greet"\nkind = "task"\n'
         '[[state.work.fields]]\nname = "met"\ntype = "boolean"\n'
         '[[edge]]\nid = "greeted"\nfrom = "greeting"\nto = "wrapping"\n[[state]]\nid = "wrapping"\n'
         '[[state.work]]\nid = "wrap"\ntitle = "Wrap up"\nkind = "task"\n'
         '[[state.work.fields]]\nname = "tidy"\ntype = "boolean"\n'
         '[[edge]]\nid = "wrapped"\nfrom = "wrapping"\nto = "done"\n[[state]]\nid = "done"\nterminal = true\n')
BODY = {"name": [{"given": ["Ada"], "family": "Lane"}], "birthDate": "1990-02-03", "gender": "female"}


def test_a_run_whose_first_work_was_answered_is_begun_and_is_not_withdrawn_when_its_record_leaves_the_condition(hub):
    jo, rana = M(hub, "jo"), M(hub, "rana")
    hub.approve_workflow(rana, "greet-then-wrap", hub.propose_workflow(jo, GREET, "greet")["version"])
    give_workflow_to(hub, "greet-then-wrap", "workshop-front-desk", start=False)   # the desk takes both works
    runs = lambda ref: [r for r in hub.engine.runs(record=ref) if r["workflow_id"] == "greet-then-wrap"]  # noqa: E731
    answered = f"Customer/{hub.create_record(jo, 'Customer', BODY)['id']}"
    untouched = f"Customer/{hub.create_record(jo, 'Customer', BODY)['id']}"
    (run,) = runs(answered)
    item = item_for(hub, run, "greet")
    hub.engine.claim(jo, item)
    hub.engine.complete(jo, item, {"met": True})            # answered: begun
    assert hub.engine.run(run["id"])["steps"]["wrap"]["state"] == "active"
    assert hub.db.events.exists({"run_id": run["id"], "action": "item.completed"})
    handed = f"Customer/{hub.create_record(jo, 'Customer', BODY)['id']}"
    (back,) = runs(handed)
    hub.engine.take_over(rana, item_for(hub, back, "greet"), "Jo has it today", to="jo")   # given to a named person, never claimed
    for ref in (answered, handed, untouched):
        hub.update_record(jo, ref, {"gender": "male"})
    assert hub.engine.run(back["id"])["status"] == "running"                       # moving work is a beginning too
    assert hub.engine.run(run["id"])["status"] == "running"                       # someone had begun it
    (other,) = runs(untouched)
    assert hub.engine.run(other["id"])["status"] == "cancelled"                    # no one had: withdrawn
    assert hub.engine.run(run["id"])["steps"]["wrap"]["state"] == "active"
