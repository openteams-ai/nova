"""An own action keeps what it read in a limited scope there (#149): a record it makes from one is in the same scope, and it
never changes who reads the record it works on. The scopes are those of ``test_reach_core``: clients that list their
people (Acme and Bolt are limited to them, Cove is open), an audit under each, memos that are part of an audit."""
import json

import pytest

from conftest import M, set_access
from dmstree import link
from nova import actions
from nova.limits import SEE
from test_limits import leaf, yard  # noqa: F401 - yard is a fixture
from test_own_actions import a_problem, approved, in_force, problems
from test_reach_core import _world

CODE = """def run(input):
    kind, to, f = input['params']['kind'], input['params']['to'], input['record']['fields']
    made = {'Audit': {'title': f['title'], 'client': {'reference': to}},
            'Memo': {'text': f['title'], 'audit': {'reference': to}},
            'Plain': {'title': f['title']}, 'Client': {'name': f['title'], 'people': ['liam'], 'private': True}}
    return {'set': {'notes': 'copied'}, 'create': [{'type': kind, 'data': made[kind]}]}
"""


def copying(record="Audit", **over):
    doc = {"id": "tidy", "title": "Copy an audit", "record": record, "reads": ["title"],
           "params": [{"name": "kind", "type": "string", "required": True}, {"name": "to", "type": "string"}],
           "writes": {"set": ["notes"], "create": ["Audit", "Memo", "Plain", "Client"]}, "code": CODE}
    return json.dumps({**doc, **over})


def flow(wid, params, *before, record="Audit", **more):
    return json.dumps({"id": wid, "title": f"Copy {wid}", "record": record, "trigger": {}, **more,
                       "start": {"to": "done", "do": [*before, {"id": "tidy", "title": "Copy", "action": "own.tidy",
                                                       "on_fail": "failed", "params": params}]},
                       "state": [{"id": "done", "label": "Done", "terminal": True}, {"id": "failed", "label": "Failed", "terminal": True}]})


def started(hub, wid, ref, **params):
    in_force(hub, flow(wid, params))
    set_access(hub, wid, start=M(hub, "amara")["roles"])
    return hub.engine.start(M(hub, "amara"), wid, record=ref)["id"]


def ran(hub, wid, ref, **params):
    return hub.engine.run(started(hub, wid, ref, **params))["steps"]["tidy"]


def held(hub):
    return {t: hub.db.records.count({"type": t}) for t in ("Audit", "Memo", "Plain", "Client")}


def test_what_an_action_makes_from_a_record_in_a_limited_scope_is_in_that_scope(hub):
    refs = _world(hub)
    approved(hub, copying())
    before, notes = held(hub), hub.records.read(*refs["audit_acme"].split("/", 1)).get("notes")
    away = [("Audit", refs["cove"]), ("Audit", refs["bolt"]), ("Memo", refs["audit_cove"]), ("Plain", ""), ("Client", "")]
    for i, (kind, to) in enumerate(away):  # an open client, another limited one, a part there, no client at all, a new one
        st = ran(hub, f"away-{i}", refs["audit_acme"], kind=kind, to=to)
        assert st["state"] == "failed" and st["error"] == (
            f"the action would make {'an' if kind == 'Audit' else 'a'} {kind} that people could see who may not see what it read, which is limited to "
            f"some people: what it makes must be kept under the same limits"), (kind, st)
        assert refs["bolt"] not in st["error"] and "Acme" not in st["error"]
    assert held(hub) == before                                                                 # and nothing is kept
    assert hub.records.read(*refs["audit_acme"].split("/", 1)).get("notes") == notes
    assert ran(hub, "same-client", refs["audit_acme"], kind="Audit", to=refs["acme"])["state"] == "done"
    assert ran(hub, "same-part", refs["audit_acme"], kind="Memo", to=refs["audit_acme"])["state"] == "done"
    made = hub.db.records.find({"type": {"$in": ["Audit", "Memo"]}, "scope": refs["acme"]})
    assert len(made) == 4                                                    # the audit and its memo, and the two made


def test_from_an_open_scope_an_action_makes_records_anywhere(hub):
    refs = _world(hub)
    approved(hub, copying())
    before = held(hub)
    assert ran(hub, "to-another", refs["audit_cove"], kind="Audit", to=refs["bolt"])["state"] == "done"
    assert ran(hub, "to-none", refs["audit_cove"], kind="Plain", to="")["state"] == "done"
    assert held(hub) == {**before, "Audit": before["Audit"] + 1, "Plain": before["Plain"] + 1}


def test_a_record_moved_while_the_action_ran_keeps_what_was_read_where_it_was(hub):
    refs = _world(hub)
    approved(hub, copying(writes={"set": ["notes"], "create": ["Audit"]}))
    hub.jobs_async = True
    run = started(hub, "moved", refs["audit_acme"], kind="Audit", to=refs["cove"])
    job = hub.engine.job_start(run, "tidy")
    call = hub.engine.job_call(job)
    rec = hub.records.read(*refs["audit_acme"].split("/", 1))
    hub.update_record(M(hub, "amara"), refs["audit_acme"], {**rec, "client": {"reference": refs["cove"]}})  # now in the open one
    before = held(hub)
    hub.engine.job_finish(job, *call)
    st = hub.engine.run(run)["steps"]["tidy"]
    assert st["state"] == "failed" and "limited to some people" in st["error"], st
    assert held(hub) == before


def test_an_action_does_not_set_what_decides_who_reads_a_record(hub, monkeypatch):
    refs = _world(hub)
    quiet = {"reads": [], "params": [], "code": "def run(input):\n    return {}\n"}
    for record, name, why in (("Audit", "client", "whose record this is"), ("Memo", "audit", "where the record is kept"),
                              ("Client", "people", "who is in it"), ("Client", "private", "who is in it")):
        a_problem(problems(hub, copying(record, **quiet, writes={"set": [name]})), f"writes.set: {name} cannot be set")
        a_problem(problems(hub, copying(record, **quiet, writes={"set": [name]})), why)
    hub.check_action(copying("Audit", **quiet, writes={"set": ["notes", "title"]}))
    assert "client" in actions.audience_fields(hub, hub.record_type("Engagement"))   # a type above: its kinds' too
    # a version approved before this was checked is refused when it runs
    move = f"def run(input):\n    return {{'set': {{'client': '{refs['cove']}'}}}}\n"
    with monkeypatch.context() as m:
        m.setattr(actions, "audience_fields", lambda *a: {})
        approved(hub, copying(**{**quiet, "code": move}, writes={"set": ["client"]}))
        in_force(hub, flow("move-it", {}))
    set_access(hub, "move-it", start=M(hub, "amara")["roles"])
    st = hub.engine.run(hub.engine.start(M(hub, "amara"), "move-it", record=refs["audit_acme"])["id"])["steps"]["tidy"]
    assert st["state"] == "failed" and "the action set client, which it may not" in st["error"], st
    assert hub.db.records.get(refs["audit_acme"])["scope"] == refs["acme"]


def test_the_approver_reads_and_signs_that_records_may_be_made_in_another_scope(hub):
    _world(hub)
    said = "it may make a Memo outside the client of the record it works on (not where that client is limited to some people)"
    quiet = {"params": [], "code": "def run(input):\n    return {}\n"}
    src = copying(**quiet, writes={"create": ["Memo"]})
    assert actions.class_flows(hub, hub.check_action(src)) == {"refused": [], "listed": [said], "carried": []}
    approved(hub, src)
    ev = [e for e in hub.track.list(limit=5000) if e["action"] == "action.approved"][0]
    assert ev["data"]["flows"] == [said]
    assert said in (ev.get("signed") or ev["data"].get("signed") or {}).get("meaning", "")
    plain = copying("Plain", **quiet, reads=[], writes={"create": ["Memo"]})
    assert actions.class_flows(hub, hub.check_action(plain))["listed"] == []           # its records fall under no scope


LEAVES = """def run(input):
    p, f = input['params'], input['record']['fields']
    said, on = p.get('text') or f['title'], p.get('on')
    new = {'title': said, 'owned_by': {'reference': p.get('at')}, **({'parent': {'reference': p['under']}} if p.get('under') else {})}
    return {'set': {'parent': p['put']} if p.get('put') else {'title': said} if on == 'set' else {},
            'create': [{'type': 'Leaf', 'data': new}] if p.get('at') else [],
            'comment': said if on == 'comment' else None, 'output': {'said': said} if on == 'output' else {}}
"""


def _leaves(h):
    """An action that makes a leaf like the one it works on, kept ``at`` a place and ``under`` a leaf, or ``put``s its own under another; it
    says a ``text`` it is given in what it makes, or ``on`` its own leaf: as its title, a comment or its answer."""
    names = [{"name": n, "type": "string"} for n in ("at", "under", "put", "text", "on")]
    approved(h, copying("Leaf", params=[*names, {"name": "by", "type": "member"}], output=[{"name": "said", "type": "string"}],
                        writes={"set": ["parent", "title"], "create": ["Leaf"], "comment": True}, code=LEAVES))
    n = iter(range(99))

    def start(ref, *before, asked=None, **params):
        wid = f"leaves-{next(n)}"
        in_force(h, flow(wid, {"by": "amara", **params}, *before, record="Leaf", input=[{"name": "asked", "type": "string"}]))
        set_access(h, wid, start=M(h, "amara")["roles"])
        return h.engine.start(M(h, "amara"), wid, record=ref, inputs={"asked": asked} if asked else None)["id"]
    return start


def test_what_an_action_makes_from_a_limited_record_is_under_the_same_limits(yard, at_a_page):  # noqa: F811
    """Each of them, its own and every one above it: the leaf is kept in a folder that is limited, and sits under a leaf that has a limit too."""
    h, at = yard
    start = _leaves(h)
    up = leaf(h, "Up", at["level 1"])
    mine, beside, free = leaf(h, "Zephyr", at["level 1"], up), leaf(h, "Beside", at["level 1"]), leaf(h, "Free", at["space"])
    h.set_limit(M(h, "sam"), at["level 1"], SEE, people=["sam", "amara", "rana"])   # one more than the one below names
    h.set_limit(M(h, "sam"), up, SEE, people=["sam", "amara"])
    leaves = lambda: h.db.records.count({"type": "Leaf"})   # noqa: E731
    step = lambda ref, **params: h.engine.run(start(ref, **params))["steps"]["tidy"]   # noqa: E731
    before = leaves()
    for params in ({"at": at["space"]}, {"at": at["level 1"]}, {"at": at["level 1"], "under": beside}, {"at": at["space"], "under": free}):
        st = step(mine, **params)
        assert st["state"] == "failed" and st["error"].endswith("what it makes must be kept under the same limits"), (params, st)
    st = step(mine, put=beside)
    assert st["state"] == "failed" and "a limit on who may see it no longer holds" in st["error"], st
    assert leaves() == before and h.records.read(*mine.split("/"))["parent"] == link(up)
    for params in ({"at": at["level 1"], "under": up}, {"at": at["level 2"], "under": mine}, {"put": leaf(h, "Another", at["level 1"], up)},
                   {"on": "set"}, {"on": "comment"}, {"on": "output"}):
        assert step(mine, **params)["state"] == "done", params
    assert step(free, at=at["level 3"])["state"] == step(free, at=at["space"])["state"] == "done"   # of what isn't limited, anywhere
    h.set_limit(M(h, "sam"), mine, SEE, people=["sam", "amara"])   # one of its own too: what is made from it is made under it
    assert step(mine, at=at["level 1"])["state"] == "failed" and step(mine, at=at["level 1"], under=mine)["state"] == "done"
    assert step(mine, at=at["level 1"], under=up)["state"] == "done"   # another limit that names the same people: the same readers


def test_what_an_action_is_given_from_several_limited_records_stays_under_each_of_their_limits(yard, at_a_page):  # noqa: F811
    """The leaf it works on is open to all; what it is given an earlier step took from one that is in a limited folder, and from one that is
    limited itself. It may say that under both limits alone, and on its own leaf not at all."""
    h, at = yard
    start = _leaves(h)
    free, one, two = leaf(h, "Free", at["space"]), leaf(h, "One", at["level 1"]), leaf(h, "Two", at["space"])
    h.set_limit(M(h, "sam"), at["level 1"], SEE, people=["sam", "amara", "rana"])   # each names one the other does not
    h.set_limit(M(h, "sam"), two, SEE, people=["sam", "amara", "liam"])
    took = [{"id": "first", "title": "First", "action": "context.set", "params": {"of": one, "words": "What One says"}},
            {"id": "then", "title": "Then", "action": "context.set", "params": {"of": link(two), "words": "{{first.words}}, and Two"}}]
    step = lambda ref=free, **params: h.engine.run(start(ref, *took, **params))["steps"]["tidy"]   # noqa: E731
    words, before = "{{then.words}}", h.db.records.count({"type": "Leaf"})
    for params in ({"at": at["space"]}, {"at": at["level 1"]}, {"at": at["space"], "under": two}):
        st = step(text=words, **params)
        assert st["state"] == "failed" and st["error"].endswith("what it makes must be kept under the same limits"), (params, st)
    for on in ("set", "comment", "output"):
        st = step(text=words, on=on)
        assert st["state"] == "failed" and "was given what another record says" in st["error"] and "One" not in st["error"], (on, st)
    assert h.db.records.count({"type": "Leaf"}) == before and h.records.read(*free.split("/"))["title"] == "Free"
    assert step(text=words, at=at["level 1"], under=two)["state"] == "done"   # both hold there
    h.set_limit(M(h, "sam"), two, SEE, people=["sam", "amara", "rana"])
    assert step(text=words, at=at["level 1"])["state"] == "done"   # the two name the same people: either alone has the same readers
    st = step(text="{{first.words}}", at=at["level 1"])
    assert st["state"] == "done", st   # and of the one alone, where the one holds
    st = step(text="{{first.of}}", at=at["space"])
    assert st["state"] == "done", st   # the name of a record, and no more, says nothing of what is in it
    st = step(text="{{input.asked}}", asked=f"{one} says so", at=at["space"])
    assert st["state"] == "failed" and st["error"].endswith("must be kept under the same limits"), st
    st = step(leaf(h, f"After {one}", at["space"]), text="{{record.title}}", at=at["space"])
    assert st["state"] == "done", st   # what its own leaf says is for whoever may see that
    for ref in (at["level 1"], two):
        h.lift_limit(M(h, "sam"), ref, SEE)
    assert step(text=words, on="set")["state"] == "done"


def test_a_limit_holds_for_what_an_action_read_before_it_was_set_or_the_record_moved(yard, at_a_page):  # noqa: F811
    h, at = yard
    start = _leaves(h)
    h.jobs_async = True

    def meanwhile(ref, do) -> dict:
        run = start(ref, at=at["space"])
        job = h.engine.job_start(run, "tidy")
        call = h.engine.job_call(job)
        do()
        h.engine.job_finish(job, *call)
        return h.engine.run(run)["steps"]["tidy"]
    sam, late, moved, opened = M(h, "sam"), leaf(h, "Late", at["space"]), leaf(h, "Moved", at["level 1"]), leaf(h, "Opened", at["space"])
    h.set_limit(sam, at["level 1"], SEE, people=["sam", "amara"])
    h.set_limit(sam, opened, SEE, people=["sam", "amara"])
    assert meanwhile(late, lambda: h.set_limit(sam, late, SEE, people=["sam", "amara"]))["state"] == "failed"
    assert meanwhile(moved, lambda: h.update_record(sam, moved, {"owned_by": link(at["space"])}))["state"] == "failed"
    assert meanwhile(opened, lambda: h.lift_limit(sam, opened, SEE))["state"] == "done"   # everybody may read what it read by now


FINDS = """def run(input, nova):
    got = nova.records.find('Leaf', whole=True)
    one = nova.records.one(input['params']['to'])
    return {'comment': ', '.join(sorted(r['fields']['title'] for r in got)) + ('' if one is None else ' and ' + one['fields']['title'])}
"""


@pytest.mark.parametrize("leaves_out", [True, False])
def test_a_record_it_may_not_be_given_is_left_out_where_its_ask_says_so(yard, at_a_page, leaves_out):  # noqa: F811
    """One leaf is limited: an action that would write on an open one is given the others and nothing of it, however it asks. Without
    ``leaves_out`` it is given it, and what it would write is refused."""
    h, at = yard
    free, open_, shut = leaf(h, "Free", at["space"]), leaf(h, "Open", at["space"]), leaf(h, "Shut", at["space"])
    h.set_limit(M(h, "sam"), shut, SEE, people=["sam", "amara"])
    ask = {"fields": ["title"], "leaves_out": True} if leaves_out else ["title"]
    approved(h, copying("Leaf", params=[{"name": "by", "type": "member"}, {"name": "to", "type": "string"}], asks={"Leaf": ask},
                        writes={"comment": True}, code=FINDS))
    wf = json.loads(flow("finds", {"by": "amara", "to": shut}, record="Leaf"))
    wf["start"]["do"][0]["reads"] = ["Leaf"]
    in_force(h, json.dumps(wf))
    set_access(h, "finds", start=M(h, "amara")["roles"])
    run = h.engine.start(M(h, "amara"), "finds", record=free)
    step = h.engine.run(run["id"])["steps"]["tidy"]
    said = [c["body"] for c in h.db.live_comments.find({"ref": free})]
    words = h.action("tidy")[0].asks_in_words(h)
    if leaves_out:
        assert step["state"] == "done" and said == ["Free, Open"], (step, said)
        assert words.endswith("; records of leaves it may not be given are left out, and it isn't told"), words
    else:
        assert step["state"] == "failed" and "limited to some people" in step["error"] and said == [], (step, said)
        assert "left out" not in words
