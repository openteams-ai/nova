"""A message or a notice that quotes a field is told whole to who may read it; whoever may not gets the field's name in
its place, and no run fails for it."""
from __future__ import annotations

import json

import pytest
from conftest import M
from gates_yard import a_yard
from test_carried_values import HOURS, flow, limit, painted
from test_carried_values_shown import shown
from test_gates_asked import use

from nova import agent_writes, field_lines

HIDDEN = "(Hours: not shown to you)"


@pytest.fixture
def hub(tmp_path_factory, monkeypatch):
    def edit(doc):
        doc["access"]["workflows"]["yard-watch"] = {"start": ["yard-lead"]}
    return a_yard(tmp_path_factory.getbasetemp() / "told", monkeypatch, key="carried-told", edit=edit)


def message(to, body="It took {{record.hours}} hours.", subject="The hull"):
    return {"id": "write", "title": "Write", "action": "message.send", "params": {"to": to, "subject": subject, "body": body}}


def notice(to, text="It took {{record.hours}} hours."):
    return {"id": "warn", "title": "Warn", "action": "notice.send", "params": {"to": to, "text": text}}


def ran(hub, *steps):
    use(hub, flow(*steps))
    limit(hub)
    ref = painted(hub)
    run = hub.db.runs.find_one({"record": ref, "workflow_id": "yard-watch"})
    failed = [e["data"] for e in hub.db.events.find({"run_id": run["_id"], "action": "step.failed"}) if e["data"]["step"] != "start--to"]
    assert not failed, failed
    return hub.engine.run(run["_id"])


def kept_for(hub, who, row) -> bool:
    """Whether the hours a message quotes keep it from ``who``."""
    return "field:Job.hours" in hub.message_missing(M(hub, who), row)


def sent(hub, run) -> dict[str, str]:
    return {m["recipient"]: m["body"] for m in hub.db.outbox.find({"run_id": run["id"]})}


@pytest.mark.parametrize("value", ["It took {{record.hours}} hours.", "It took {{keep.hours}}."], ids=["the field", "kept"])
def test_a_message_gives_the_value_only_to_who_may_read_it(hub, value):
    run = ran(hub, HOURS, message("member:una", value), {**message("member:bo", value), "id": "too"})
    got = sent(hub, run)
    assert "4321" in got["member:una"], got
    assert "4321" not in got["member:bo"] and HIDDEN in got["member:bo"], got


def test_a_message_to_a_group_is_worded_for_each(hub):
    run = ran(hub, message("role:shipwright"))
    got = sent(hub, run)
    assert HIDDEN in " ".join(got.values()) and "4321" not in " ".join(got.values()), got


def test_a_message_outside_goes_whole_and_is_kept_from_who_may_not_read(hub):
    run = ran(hub, message("ida@example.com"))
    assert sent(hub, run) == {"ida@example.com": "It took 4321 hours."}
    (row,) = hub.db.outbox.find({"run_id": run["id"]})
    assert kept_for(hub, "bo", row) and not kept_for(hub, "una", row)
    assert "4321" not in shown(hub, "bo", run)


def test_what_carries_it_still_sends_it(hub):
    run = ran(hub, message("ida@example.com"))
    (row,) = hub.db.outbox.find({"run_id": run["id"]})
    assert kept_for(hub, "dock-portal", row)
    hub.grant_channel(M(hub, "finn"), "dock-portal", row["channel"])
    assert not kept_for(hub, "dock-portal", row)


def test_a_members_address_is_that_member(hub):
    hub.db.members.set("bo", {"email": "Bo@example.com"})
    run = ran(hub, message("bo@example.com"))
    assert sent(hub, run) == {"bo@example.com": f"It took {HIDDEN} hours."}


def test_whoever_approves_the_workflow_reads_that_it_goes_outside(hub):
    limit(hub)
    lines = agent_writes.told(hub, hub.check_workflow(json.dumps(flow(message("ida@example.com")))))
    assert [x for x in lines if x.startswith("“Write” sends the hours of yard jobs to somebody outside. Only ") and x.endswith(" may read it here.")]
    assert not [x for x in lines if "everyone else" in x], lines


def test_whoever_approves_a_limit_is_told_of_a_workflow_that_sends_the_field_outside(hub):
    use(hub, flow(message("ida@example.com")))
    lines = [{"types": ["Job"], "fields": {"Job": {"hours": {"view": ["yard-lead"]}}}}]
    assert [who for _, who in field_lines.copies(hub, [], lines)] == [[f"the workflow {hub.workflow('yard-watch')[0].title}"]]


def test_who_may_not_read_the_field_does_not_find_it_in_the_outbox(hub):
    run = ran(hub, message("member:una"))
    (row,) = hub.db.outbox.find({"run_id": run["id"]})
    assert kept_for(hub, "bo", row) and not kept_for(hub, "una", row)


def test_a_notice_gives_the_value_only_to_who_may_read_it(hub):
    run = ran(hub, notice(["member:una", "member:bo"]))
    told = {who: [hub.engine.item_told(M(hub, who), i)["title"] for i in hub.db.items.find({"run_id": run["id"], "kind": "notice", "assignee": who})]
            for who in ("una", "bo")}
    assert told["una"] == ["It took 4321 hours."]
    assert told["bo"] == [f"It took {HIDDEN} hours."]
    assert "4321" not in shown(hub, "bo", run)


def test_whoever_approves_the_workflow_reads_which_step_quotes_it(hub):
    limit(hub)
    wf = hub.check_workflow(json.dumps(flow(notice("member:bo"))))
    assert "“Warn” puts the hours of yard jobs in a notice. Only some may read it: everyone else is told that it is not shown to them." \
        in agent_writes.told(hub, wf)
