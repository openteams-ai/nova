"""Where each problem of a workflow's live check is (``workflow_editor.places``, ``states.Problem``): the editor leads
from a problem to the part it is about. The words and the other keys of the reply are what they were."""

import copy
import json

import pytest

from nova import remarks
from nova.web.server import App
from nova.web.workflow_editor import editor_text
from test_flow_details import firm  # noqa: F401 - the fixture: the trail outfitter
from test_subjectless_overlay import firm as no_subject  # noqa: F401 - an organization with no main record type
from three_states import three_states  # noqa: F401 - the fixture: a new workflow with states to work on


def check(hub, who, **body):
    code, _, reply = App(hub, dev=True).handle(
        "POST", "/api/workflows/check",
        {"cookie": f"nova_as={who}", "sec-fetch-site": "same-origin", "content-type": "application/json"},
        json.dumps(body).encode())
    assert code == 200, reply
    reply = json.loads(reply)
    assert len(reply.get("places", reply["problems"])) == len(reply["problems"])
    return reply


def start_from(hub, who="jo"):
    """The workflow a new one starts from, as the editor holds it."""
    return remarks.raw(App(hub, dev=True)._new_workflow(hub.member(who)))


def placed(reply, words):
    """The place of the one problem that says ``words``."""
    got = [(p, w) for p, w in zip(reply["problems"], reply["places"]) if words in p]
    assert got, f"nothing says {words!r}: {reply['problems']}"
    assert all(w == got[0][1] for _, w in got), got
    return got[0][1]


def at(*place, **more):
    return {"at": list(place), **more}


def doing(d):
    return d["state"][0]["work"][0]


def approve(d):
    return d["state"][1]["work"][0]


def auto(d, **more):
    """An automation on the first way out."""
    d["edge"][0].setdefault("do", []).append({"id": "tell", "title": "Tell them", "action": "message.send",
                                              "params": {"to": "x@example.com", "subject": "s", "body": "b"}, **more})


# (what is broken, words the problem says, where it is)
BROKEN = [
    (lambda d: d.update(id="Bad Id"), "id: give the workflow", at(field="id")),
    (lambda d: d.pop("title"), "title: give", at(field="title")),
    (lambda d: d.update(record="Nothing"), "not a record type", at(field="record")),
    (lambda d: d.update(trigger={"schedule": "sometimes"}), "schedule", at(field="schedule")),
    (lambda d: d.update(trigger={"when": "a ("}), "trigger.when:", at(field="when")),
    (lambda d: d.update(deadline={"within": "soon"}), "deadline: within", at(field="within")),
    (lambda d: d.update(deadline={"within": "1d", "escalate_to": "nobody"}), "deadline: there is no group",
     at(field="escalate_to")),
    (lambda d: d.update(cancel_by="x"), "cancel_by:", None),
    (lambda d: d.update(on_cancel=[{"id": "bye", "action": "no.such"}]), "on_cancel bye:", None),
    (lambda d: d["input"][0].update(type="nope"), "nope", at(field="input")),
    (lambda d: d["start"].update(to="gone"), "start: to", at("start", field="to")),
    (lambda d: d["start"].update(untill=1), 'start: unknown key "untill"', at("start")),
    (lambda d: d["start"].update(open="x"), "start: open", at("start")),
    (lambda d: d["state"][2].pop("id"), "give every state its id", at("state", 2, field="id")),
    (lambda d: d["state"][2].update(id="a--b"), "single dashes only", at("state", 2, field="id")),
    (lambda d: d["state"][2].update(id="doing"), "two states share an id", at("state", 2, field="id")),
    (lambda d: d["state"][1].update(colour="red"), "a state takes id", at("state", 1)),
    (lambda d: d["state"][2].update(work="x"), "work is what someone does", at("state", 2)),
    (lambda d: d["state"][2].update(work=[{"id": "w", "fields": [{"name": "n"}]}]), "no edge leads out of it",
     at("state", 2)),
    (lambda d: d["state"][2].pop("terminal"), "nothing leads out of it: say that the work is finished", at("state", 2, field="terminal")),
    (lambda d: d["state"][0].update(terminal=True), "so it holds no work for anyone", at("state", 0, field="terminal")),
    (lambda d: d["state"][2].update(terminal="yes"), "terminal is true or false", at("state", 2, field="terminal")),
    (lambda d: d["state"].append({"id": "x", "work": [{"id": "w", "fields": [{"name": "n"}]}]}),
     "no edge leads into it", at("state", 3)),
    (lambda d: doing(d).update(kind="nope"), "the work on a state is", at("work", 0, 0, field="kind")),
    (lambda d: doing(d).update(after=["x"]), "after is the workflow's", at("work", 0, 0, field="after")),
    (lambda d: doing(d).update(zzz=1), 'unknown key "zzz"', at("work", 0, 0)),
    (lambda d: doing(d).update(place="x"), 'unknown key "place"', at("work", 0, 0)),
    (lambda d: doing(d).update(due="soon"), "due is a duration", at("work", 0, 0, field="due")),
    (lambda d: doing(d).update(assign_to="assignee"), "names nobody", at("work", 0, 0, field="assign_to")),
    (lambda d: doing(d).update(escalate_to="nobody", due="1d"), "there is no group", at("work", 0, 0)),
    (lambda d: doing(d).update(skill="nope"), "there is no skill", at("work", 0, 0, field="skill")),
    (lambda d: doing(d).update(risk="huge"), "risk is one of", at("work", 0, 0, field="risk")),
    (lambda d: doing(d).update(when="record.nope == 1"), "has no field 'nope'", at("work", 0, 0, field="when")),
    (lambda d: doing(d).update(fields=[{"name": "n", "type": "nope"}]), "nope", at("work", 0, 0, field="fields")),
    (lambda d: approve(d).pop("meaning"), "a gate needs the meaning", at("work", 1, 0, field="meaning")),
    (lambda d: approve(d).update(not_by=["gone"]), "refers to a step", at("work", 1, 0)),
    (lambda d: doing(d).pop("id"), "give it its id", at("work", 0, 0, field="id")),
    (lambda d: approve(d).update(id="do-it"), "two steps share this id", at("work", 1, 0, field="id")),
    (lambda d: d["edge"][1].update({"from": "gone"}), "from 'gone' is not", at("edge", 1, field="from")),
    (lambda d: d["edge"][1].update(to="gone"), "to 'gone' is not", at("edge", 1, field="to")),
    (lambda d: d["edge"][1].pop("id"), "give it its id", at("edge", 1, field="id")),
    (lambda d: d["edge"][1].update(id="done"), "two edges share this id", at("edge", 1, field="id")),
    (lambda d: d["edge"][1].update(zzz=1), "an edge takes id", at("edge", 1)),
    (lambda d: d["edge"][1].update(when="a ("), ": when: ", at("edge", 1, field="when")),
    (lambda d: d["edge"][1].update(do="x"), "do is a list", at("edge", 1)),
    (lambda d: d["edge"][1].update(do=["x"]), "do is a list", at("edge", 1)),
    (lambda d: auto(d, action="no.such"), "there is no action", at("do", 0, 0, field="action")),
    (lambda d: auto(d, params={}), "needs its parameter 'to'", at("do", 0, 0, param="to")),
    (lambda d: auto(d, to="gone", when="true"), "to 'gone' is not", at("do", 0, 0, field="to")),
    (lambda d: auto(d, on_fail="gone"), "on_fail 'gone'", at("do", 0, 0, field="on_fail")),
    (lambda d: auto(d, after=["later"]), "not an earlier automation", at("do", 0, 0, field="after")),
    (lambda d: auto(d, kind="task"), "an edge carries automations", at("do", 0, 0)),
    (lambda d: auto(d, to="closed"), "a diversion says when", at("do", 0, 0, field="when")),
    (lambda d: d["start"].update(do=[{"id": "tell", "action": "no.such"}]), "there is no action",
     at("do", -1, 0, field="action")),
]


@pytest.mark.parametrize("broken,words,where", BROKEN, ids=[f"{i}-{b[1]}" for i, b in enumerate(BROKEN)])
def test_each_problem_says_where_it_is(hub, broken, words, where):
    data = start_from(hub)
    broken(data)
    assert placed(check(hub, "jo", model=data), words) == where


def test_the_words_and_the_other_keys_are_what_they_were_and_a_place_is_only_added(hub):
    data = start_from(hub)
    doing(data).update(due="soon")
    reply = check(hub, "jo", model=data)
    assert set(reply) == {"ok", "problems", "places", "data", "source", "old", "words", "source_words", "gate_words", "agent_work", "ends",
                          "unnamed", "warnings"}
    assert reply["problems"] == ["step do-it: due is a duration like '30m', '4h', '2d' or '1w', or one placeholder "
                                 "giving a date or a time, optionally moved by a duration, e.g. \"{{record.due}} - 2d\""]


def test_a_title_with_a_colon_and_two_parts_of_one_name_lead_to_the_right_one(hub):
    data = start_from(hub)
    data["state"][0]["label"] = data["state"][1]["label"] = "Look: again"
    doing(data)["title"] = approve(data)["title"] = "when: now"
    approve(data)["outcomes"] = ["x"]
    assert placed(check(hub, "jo", model=data), "outcomes is the workflow's") == at("work", 1, 0)


def test_a_way_out_is_found_where_the_editor_has_it_though_the_text_lists_it_elsewhere(hub):
    data = start_from(hub)
    data["edge"].reverse()  # the text groups the ways out by the state they leave
    last = next(i for i, x in enumerate(data["edge"]) if x["id"] == "done")
    data["edge"][last]["zzz"] = 1
    reply = check(hub, "jo", model=data)
    assert placed(reply, "an edge takes id") == at("edge", last)
    assert json.loads(editor_text(data))["edge"][0]["id"] == "done" != data["edge"][0]["id"]
    # sent as text, the places are the text's own
    assert placed(check(hub, "jo", source=editor_text(data)), "an edge takes id") == at("edge", 0)


def test_problems_with_no_one_place_are_plain(hub):
    assert check(hub, "jo", source='{ # no\n')["problems"]
    data = start_from(hub)
    data["state"] = "x"
    assert placed(check(hub, "jo", model=data), "state: a list of states") is None


def test_a_problem_in_the_record_type_says_so_and_links_to_it_for_who_may_read_it(firm, monkeypatch):  # noqa: F811
    wf = next(w["workflow"] for w in firm.workflows() if w["workflow"].record and w["workflow"].shape.get("states"))
    rt = firm.record_type(wf.record)
    words = f"lifecycle.abandoned: only the {wf.id} workflow moves a record out of 'x'"
    monkeypatch.setattr(firm, "_state_problems", lambda _wf: [words])
    who = firm.members()[0]["id"]
    monkeypatch.setattr(firm, "may_read", lambda me, rtype: True)
    reply = check(firm, who, source=wf.source)
    assert placed(reply, "lifecycle.") == {"type": rt.id, "href": f"/define/types/{rt.id}"}
    monkeypatch.setattr(firm, "may_read", lambda me, rtype: False)
    assert placed(check(firm, who, source=wf.source), "lifecycle.") == {"type": rt.id, "href": None}


def test_a_new_workflow_opens_ready_where_there_is_a_main_record_type(hub):
    assert check(hub, "jo", model=start_from(hub))["problems"] == []


def test_with_no_main_record_type_the_untouched_starter_asks_only_what_it_is_about(no_subject):  # noqa: F811
    boat = no_subject[0]
    reply = check(boat, "sophie", model=start_from(boat, "sophie"))
    assert reply["problems"] and all(w == at(field="record", needs="record") for w in reply["places"]), reply


def test_an_assign_to_is_a_person_or_a_placeholder_that_gives_one(hub):
    data = start_from(hub)
    for said in ("assignee", "no-such-person", "document-author", "Member/nobody"):   # words, an id of nobody, a group
        doing(data).update(assign_to=said)
        [told] = [p for p in check(hub, "jo", model=data)["problems"] if "assign_to" in p]
        assert f"{said!r} names nobody" in told and '"{{record.meta.assignee}}"' in told and '"{{run.started_by}}"' in told, told
    for said in ("jo", "Member/jo", "{{record.meta.assignee}}", "{{run.started_by}}"):
        doing(data).update(assign_to=said)
        assert not [p for p in check(hub, "jo", model=data)["problems"] if "assign_to" in p], said
