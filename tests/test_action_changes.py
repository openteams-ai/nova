"""What an action changes while it runs (#770, ``nova.change`` in nova/asks.py): each change is refused as one made by hand is, in the same
words, and all of them are made when it has ended, with what it returns, or none. The records are chores beside the audits of
tests/test_action_asks.py, whose helpers these are."""
import json

import pytest

from conftest import M, off_the_list, set_access
from nova import actions, asks, sandbox
from nova import workflows as wfmod
from nova.hub import Invalid
from test_action_asks import CLOCK, act
from test_own_actions import a_problem, approved, in_force, problems
from test_reach_core import _in_force, _world

CHORE = '''id = "Chore"
label = "Chore"
scheme = "workshop-service"
title = "{title}"
[[field]]
name = "title"
required = true
[[field]]
name = "minutes"
type = "number"
[[field]]
name = "about"
type = "reference"
target = "Audit"
[[field]]
name = "stock"
type = "number"
by = "workflow"
[[field]]
name = "verdict"
by = "move"
[[field]]
name = "told"
show = false
[[field]]
name = "sheet"
type = "attachment"
[[field]]
name = "status"
type = "choice"
choices = ["open", "closed"]
[lifecycle]
field = "status"
initial = "open"
locked = ["closed"]
[[lifecycle.transition]]
from = ["open"]
to = "closed"
asks = ["verdict"]
[[lifecycle.transition]]
from = ["closed"]
to = "open"
'''


def doing(todo=(), **over):
    code = "def run(input, nova):\n" + "".join(f"    nova.change({ref!r}, {values!r})\n" for ref, values in todo) + (
        "    if input['params'].get('stop'):\n        raise ValueError('stopped')\n"
        "    return {'set': {'title': 'Audited'}} if input['params'].get('title') else {}\n")
    doc = {"id": "tidy", "title": "Tidy the chores", "record": "Audit", "params": [{"name": n, "type": "string"} for n in ("stop", "title")],
           "writes": {"set": ["title"], "change": {"Chore": ["title", "minutes", "sheet", "about"]}}, "code": code}
    return json.dumps({**doc, **over})


def flow(params=None, wid="tidy-up", changes=("Chore",)):
    return json.dumps({"id": wid, "title": "Tidy", "record": "Audit", "trigger": {}, "start": {"to": "done", "do": [
        {"id": "tidy", "title": "Tidy", "action": "own.tidy", "on_fail": "failed", "params": params or {}, **({"writes": list(changes)} if changes is not None else {})}]},
        "state": [{"id": "done", "label": "Done", "terminal": True}, {"id": "failed", "label": "Failed", "terminal": True}]})


@pytest.fixture
def world(hub):
    refs = _world(hub)
    _in_force(hub, CHORE)
    amara = M(hub, "amara")
    for k in ("sweep", "paint"):
        refs[k] = f"Chore/{hub.create_record(amara, 'Chore', {'title': k.capitalize(), 'minutes': 5})['id']}"
    return hub, refs


def tidied(hub, refs, who, todo, params=None, on="audit_cove"):
    """The step of a run that ``who`` (a member's id, or None: the clock) set going, whose action asks for these changes."""
    approved(hub, doing(todo))
    wid = f"tidy-up-{len(hub.db.workflow_versions.distinct('workflow_id'))}"
    in_force(hub, flow(params, wid))
    set_access(hub, wid, start=M(hub, "liam")["roles"])
    run = hub.engine.start(M(hub, who) if who else CLOCK, wid, record=refs[on], via_automation=not who)
    run = hub.engine.run(run["id"])
    return run, run["steps"]["tidy"]


def asker(hub, refs, who, changes=("Chore",), source=None):
    block = actions.OwnBlock(actions.parse(source or doing()), 1)
    block.follows = hub.reach(None).follows(refs["audit_cove"])
    step = wfmod.Step(id="tidy", title="Tidy", kind="automation", action="own.tidy", writes=list(changes))
    ask = asks.Asks(hub, block, step, refs["audit_cove"], CLOCK, act(hub, who))
    return lambda ref, values: ask("change", {"ref": ref, "values": values})


def rec(hub, ref):
    return hub.records.read(*ref.split("/", 1))


@pytest.mark.parametrize("who", ["amara", None])
def test_changes_of_several_records_are_made_together_by_nova_and_kept_in_their_history(world, who):
    hub, refs = world
    run, st = tidied(hub, refs, who, [(refs["sweep"], {"minutes": "10"}), (refs["paint"], {"title": "Paint twice"}), (refs["sweep"], {"title": "Sweep all"})], {"title": "yes"})
    assert st["state"] == "done", st
    assert (rec(hub, refs["sweep"])["minutes"], rec(hub, refs["sweep"])["title"], rec(hub, refs["paint"])["title"]) == (10, "Sweep all", "Paint twice")
    assert rec(hub, refs["audit_cove"])["title"] == "Audited"
    for ref in (refs["sweep"], refs["paint"]):
        (ev,) = hub.db.events.find({"action": "record.updated", "subject": ref})
        assert ev["actor_kind"] == "automation" and ev["run_id"] == run["id"] and hub.db.record_versions.count({"type": "Chore", "id": ref.split("/")[1]}) == 2
    (ran,) = hub.db.events.find({"action": "action.ran", "run_id": run["id"], "subject": "step:tidy"})
    assert ran["data"]["writes"]["change"] == ["Chore", "Chore"]


@pytest.mark.parametrize("why", ["it stopped", "one is refused"])
def test_all_of_them_are_made_or_none(world, why):
    hub, refs = world
    todo, params = [(refs["sweep"], {"minutes": 10})], {"title": "yes"}
    if why == "it stopped":
        params["stop"] = "yes"
    else:
        todo.append((refs["paint"], {"title": ""}))   # (it needs one: what the record's type says, asked when it is saved)
    _, st = tidied(hub, refs, None, todo, params)
    assert st["state"] == "failed", st
    assert rec(hub, refs["sweep"])["minutes"] == 5 and rec(hub, refs["audit_cove"])["title"] == "Audit of cove"


def test_a_change_is_refused_with_the_words_a_person_reads(world, monkeypatch):
    hub, refs = world
    amara, ref = M(hub, "amara"), refs["paint"]
    hub.update_record(amara, ref, {"status": "closed", "verdict": "Fine"}, _moved=True)
    with pytest.raises(Invalid) as by_hand:
        hub.update_record(amara, ref, {"minutes": 7})
    for who in ("amara", None):
        with pytest.raises(sandbox.Refused) as said:
            asker(hub, refs, who)(ref, {"minutes": 7})
        assert str(said.value) == str(by_hand.value) and "is closed is not edited" in str(said.value)
    off_the_list(hub, monkeypatch, {"Chore"}, "liam", act="edit")
    with pytest.raises(sandbox.Refused, match="Liam .* may not write chores"):
        asker(hub, refs, "liam")(refs["sweep"], {"minutes": 7})
    asker(hub, refs, None)(refs["sweep"], {"minutes": 7})                 # nobody's click: what its step says
    _, st = tidied(hub, refs, None, [(ref, {"minutes": 7})])
    assert st["state"] == "failed" and str(by_hand.value) in st["error"]


def test_a_person_s_click_changes_no_record_that_is_closed_to_them_and_names_none(world):
    hub, refs = world
    source = doing(writes={"change": {"Audit": ["title"], "Chore": ["about"]}})
    for who, ok in (("liam", False), ("amara", True)):
        ask = asker(hub, refs, who, ["Audit", "Chore"], source)
        if ok:
            ask(refs["audit_acme"], {"title": "New"})
            ask(refs["sweep"], {"about": {"reference": refs["audit_acme"]}})
            continue
        for ref in (refs["audit_acme"], "Audit/nobody-1"):                 # as one that is not there
            with pytest.raises(sandbox.Refused, match=f"there is no {ref} it may change"):
                ask(ref, {"title": "New"})
        with pytest.raises(sandbox.Refused, match="which is not a record you may read"):
            ask(refs["sweep"], {"about": {"reference": refs["audit_acme"]}})


def test_it_changes_only_what_its_definition_and_its_step_name(world):
    hub, refs = world
    ask = asker(hub, refs, None)
    for ref, values, says in ((refs["plain"], {"title": "x"}, r"it would change plains, which its definition does not name \(writes.change\)"),
                              (refs["sweep"], {"stock": 3}, "it would change stock of a chore, which its definition does not name"),
                              (refs["sweep"], {}, "a change is written as"), (refs["sweep"], {"minutes": "many"}, "it would change minutes to a value it cannot hold"),
                              (refs["sweep"], {"sheet": "x"}, "it would change sheet to something that is not a file")):
        with pytest.raises(sandbox.Refused, match=says):
            ask(ref, values)
    with pytest.raises(sandbox.Refused, match=r"it would change chores, which the step that calls it does not name \(writes\)"):
        asker(hub, refs, None, [])(refs["sweep"], {"minutes": 7})
    approved(hub, doing())
    with pytest.raises(Invalid) as exc:
        hub.propose_workflow(M(hub, "jo"), flow(changes=None), "x")
    a_problem(exc.value.problems, "step tidy: own.tidy changes chores: name Chore in the step's writes")
    with pytest.raises(Invalid) as exc:
        hub.propose_workflow(M(hub, "jo"), flow(changes=["Chore", "Nothing"]), "x")
    a_problem(exc.value.problems, "writes: there is no record type 'Nothing'")
    with pytest.raises(Invalid) as exc:
        hub.propose_workflow(M(hub, "jo"), flow().replace('["Chore"]', '"Chore"'), "x")
    a_problem(exc.value.problems, "writes is the list of the record types its action may change")


def test_the_definition_names_only_what_somebody_could_change_by_hand(world):
    hub, refs = world

    def said(change, code=None):
        return problems(hub, doing(writes={"change": change}, **({"code": code} if code else {})))
    a_problem(said({"Chore": ["status"]}), "writes.change: status of a Chore is not changed by an action: it is the lifecycle: only a move changes it")
    a_problem(said({"Chore": ["stock"]}), "stock of a Chore is not changed by an action: it changes only through a workflow")
    a_problem(said({"Chore": ["verdict"]}), "verdict of a Chore is not changed by an action: a move gives it")
    a_problem(said({"Audit": ["client"]}), "client of an Audit is not changed by an action: it says whose record this is")
    a_problem(said({"Chore": []}), "name the fields of Chore it changes")
    a_problem(said({"WorkflowDefinition": ["title"]}), "no action changes definitions")
    a_problem(said({"Chore": ["minutes"]}, "def run(input):\n    return {}\n"), "writes.change: it asks through the second thing `run` is given")
    found = said({"Chore": ["minutes"]}, "def run(input, nova):\n    nova.change('Chore/x', {'title': 'y'})\n    nova.change('Memo/x', {'text': 'y'})\n    return {}\n")
    a_problem(found, "code: line 2: it changes title of Chore, which is not in writes.change")
    a_problem(found, "code: line 3: it changes Memo, which is not in writes.change")
    found = problems(hub, doing(record="Visit", reads=["reason_text"], writes={"change": {"Chore": ["title"]}}, params=[], code="def run(input, nova):\n    return {}\n"))
    a_problem(found, "it reads reason_text (scheme workshop-service) and would change title of a chore (scheme workshop-service)")


def test_what_was_changed_meanwhile_is_not_written_over(world, monkeypatch):
    hub, refs = world
    ran = actions.run_sandboxed

    def meanwhile(code, inputs, **kw):
        out = ran(code, inputs, **kw)
        hub.update_record(M(hub, "amara"), refs["sweep"], {"minutes": 30})
        return out
    monkeypatch.setattr(actions, "run_sandboxed", meanwhile)
    hub.jobs_async = True   # (it runs in a worker, outside any transaction, as somebody's edit is made)
    run, _ = tidied(hub, refs, None, [(refs["sweep"], {"minutes": 10}), (refs["paint"], {"minutes": 10})])
    hub.engine.run_jobs()
    st = hub.engine.run(run["id"])["steps"]["tidy"]
    assert st["state"] == "failed" and "minutes of a chore changed while the action ran: run it again" in st["error"], st
    assert (rec(hub, refs["sweep"])["minutes"], rec(hub, refs["paint"])["minutes"]) == (30, 5)


def test_what_may_be_changed_is_asked_again_when_it_is_made(world, monkeypatch):
    hub, refs = world
    ran = actions.run_sandboxed

    def meanwhile(code, inputs, **kw):
        out = ran(code, inputs, **kw)
        off_the_list(hub, monkeypatch, {"Chore"}, "liam", act="edit")
        return out
    monkeypatch.setattr(actions, "run_sandboxed", meanwhile)
    _, st = tidied(hub, refs, "liam", [(refs["sweep"], {"minutes": 10})])
    assert st["state"] == "failed" and "may not write chores" in st["error"] and rec(hub, refs["sweep"])["minutes"] == 5


def test_what_it_was_given_of_a_limited_record_goes_into_no_other(world):
    hub, refs = world
    _, st = tidied(hub, refs, "amara", [(refs["sweep"], {"minutes": 10})], on="audit_acme")
    assert st["state"] == "failed" and "was given what a record limited to some people says, and would change a chore" in st["error"], st
    assert rec(hub, refs["sweep"])["minutes"] == 5


def test_a_file_it_writes_is_a_new_version_of_the_one_there_or_the_file_of_a_record_it_makes(world):
    hub, refs = world
    sheet = {"name": "chores.csv", "text": "chore,minutes\nSweep,5\n"}
    _, st = tidied(hub, refs, "amara", [(refs["sweep"], {"sheet": sheet})])
    assert st["state"] == "done", st
    held = rec(hub, refs["sweep"])["sheet"]
    assert (held["name"], held["contentType"], held["size"]) == ("chores.csv", "text/csv", len(sheet["text"]))
    assert hub.read_file(M(hub, "amara"), refs["sweep"], held["blob"])[0].decode() == sheet["text"]
    a = actions.parse(doing(writes={"create": ["Chore"]}, code="def run(input, nova):\n    return {}\n"))
    made = actions.check_writes(hub, a, {"create": [{"type": "Chore", "data": {"title": "Listed", "sheet": sheet}}]})["create"]
    assert made == [{"type": "Chore", "data": {"title": "Listed", "sheet": sheet}}]
    for bad in ({"blob": held["blob"], "name": "x"}, {"name": "x.csv"}, "x"):
        with pytest.raises(ValueError, match="sheet"):
            actions.check_writes(hub, a, {"create": [{"type": "Chore", "data": {"title": "Listed", "sheet": bad}}]})
    approved(hub, doing(id="lister", writes={"create": ["Chore"]}, code=f"def run(input, nova):\n    return {{'create': [{{'type': 'Chore', 'data': {{'title': 'Listed', 'sheet': {sheet!r}}}}}]}}\n"))
    in_force(hub, flow(wid="list-up", changes=None).replace("own.tidy", "own.lister"))
    hub.engine.start(CLOCK, "list-up", record=refs["audit_cove"], via_automation=True)
    (made,) = hub.db.records.find({"type": "Chore", "data.title": "Listed"})
    assert made["data"]["sheet"]["blob"] == held["blob"]


def test_whoever_has_the_record_is_told_and_nobody_who_follows_it_hears_of_what_no_page_shows(world):
    hub, refs = world
    amara, liam, ref = M(hub, "amara"), M(hub, "liam"), refs["sweep"]
    hub.assign(amara, ref, "amara")
    hub.following.follow(liam, ref)
    a_problem(problems(hub, doing(record="Chore", writes={}, params=[], code="def run(input):\n    return {'notice': 'x'}\n")),
              "code: line 2: it tells whoever has the record, which writes.notice does not allow")
    a = actions.parse(doing(record="Chore", writes={"notice": True}, code="def run(input):\n    return {}\n"))
    for bad in ({"text": ""}, {"text": "x", "to": "liam"}, {"text": "x", "urgent": "yes"}, 3, {"text": []}, {"text": [" ", ""]}, {"text": [{"who": "liam"}]},
                {"text": [{"key": 3}]}, {"text": [{"key": ref, "title": ref}]}, {"text": ["x"] * 21}):
        with pytest.raises(ValueError, match="notice: its words, or"):
            actions.check_writes(hub, a, {"notice": bad})
    assert actions.check_writes(hub, a, {"notice": "Late"})["notice"] == {"text": "Late"} and "tells whoever has the record" in a.writes_in_words()
    code = "def run(input):\n    return {'set': {'told': 'yes'}, 'notice': {'text': input['record']['key'] or 'It' + ' is late', 'urgent': True}}\n"
    approved(hub, doing(id="nudge", record="Chore", params=[], writes={"set": ["told"], "notice": True}, code=code))
    in_force(hub, flow(wid="nudge-it", changes=None).replace("own.tidy", "own.nudge").replace('"Audit"', '"Chore"'))
    before = {m: hub.db.items.count({"assignee": m, "kind": "notice"}) for m in ("amara", "liam")}
    run = hub.engine.start(CLOCK, "nudge-it", record=ref, via_automation=True)
    assert hub.engine.run(run["id"])["steps"]["tidy"]["state"] == "done", hub.engine.run(run["id"])["steps"]
    (told,) = hub.db.items.find({"assignee": "amara", "kind": "notice", "priority": "urgent"})
    assert told["title"] and rec(hub, ref)["told"] == "yes"
    assert {m: hub.db.items.count({"assignee": m, "kind": "notice"}) - n for m, n in before.items()} == {"amara": 1, "liam": 0}


def test_a_notice_in_pieces_is_worded_for_whoever_reads_it(world, monkeypatch):
    hub, refs = world
    amara, ref = M(hub, "amara"), refs["sweep"]
    hub.assign(amara, ref, "amara")
    code = "def run(input):\n    of = input['record']['ref']\n    return {'notice': {'text': [{'key': of}, ', ', {'title': input['params'].get('other') or of}, ': 5 minutes']}}\n"
    approved(hub, doing(id="nudge", record="Chore", params=[{"name": "other", "type": "string"}], writes={"notice": True}, code=code))

    def nudged(wid, **params):
        in_force(hub, flow(params, wid, changes=None).replace("own.tidy", "own.nudge").replace('"Audit"', '"Chore"'))
        return hub.engine.run(hub.engine.start(CLOCK, wid, record=ref, via_automation=True)["id"])["steps"]["tidy"]
    assert nudged("nudge-it")["state"] == "done"
    (told,) = hub.db.items.find({"assignee": "amara", "kind": "notice", "output.about": ref})
    reads = lambda: hub.engine.item_told(M(hub, "amara"), hub.engine.item(told["_id"]))["title"]  # noqa: E731
    assert reads() == f"{hub.key_of(ref)}, Sweep: 5 minutes"
    hub.update_record(amara, ref, {"title": "Sweep twice"})
    assert reads() == f"{hub.key_of(ref)}, Sweep twice: 5 minutes"
    st = nudged("nudge-of-another", other=refs["paint"])
    assert st["state"] == "failed" and f"its notice names {refs['paint']}, which it was not given" in st["error"], st
    off_the_list(hub, monkeypatch, {"Chore"}, "amara")
    assert reads() == "Something about a record you may not open."


def test_it_signs_approves_and_ends_nothing_in_anybody_s_name(world):
    hub, refs = world
    words = "one never signs, approves, decides or takes a way out in anybody's name"
    found = problems(hub, doing(code="def run(input, nova):\n    nova.sign('x')\n    nova.records.approve('x')\n    return {}\n"))
    a_problem(found, "code: line 2: Nova does nothing called sign for an action: " + words)
    a_problem(found, "code: line 3: Nova does nothing called approve for an action: " + words)
    for what in ("sign", "approve", "complete", "move"):
        with pytest.raises(sandbox.SandboxError, match=f"Nova does nothing called {what} for an action"):
            sandbox.run_code(f"def run(input, nova):\n    nova.{what}('x')\n    return {{}}\n", {}, answer=lambda *a: None)
        ask = asker(hub, refs, "amara").__closure__[0].cell_contents
        with pytest.raises(sandbox.Refused, match=f"Nova does nothing called {what} for an action"):
            ask(what, {})
    for answer in ({"sign": True}, {"outcome": "approved"}):
        with pytest.raises(ValueError, match="which an action may not"):
            actions.check_writes(hub, actions.parse(doing()), answer)


def test_what_it_is_set_to_is_in_its_definition_and_given_to_the_code(world):
    hub, refs = world
    words = [{"name": "words", "type": "list", "default": ["sweep", "paint"]}]
    a_problem(problems(hub, doing(settings=[{"name": "words", "type": "list", "required": True}])), "settings: ")
    a_problem(problems(hub, doing(settings=words * 2)), "settings: 'words' is given twice")
    code = "def run(input):\n    return {'set': {'title': ' and '.join(input['settings']['words'])}}\n"
    approved(hub, doing(id="setter", settings=words, writes={"set": ["title"]}, code=code))
    in_force(hub, flow(wid="set-up", changes=None).replace("own.tidy", "own.setter"))
    hub.engine.start(CLOCK, "set-up", record=refs["audit_cove"], via_automation=True)
    assert rec(hub, refs["audit_cove"])["title"] == "sweep and paint"


def test_it_goes_on_where_it_stopped_for_whoever_set_it_going(world, monkeypatch):
    hub, refs = world
    code = ("def run(input, nova):\n    was = nova.kept() or {'page': 0}\n    nova.keep({'page': was['page'] + 1})\n"
            "    if input['params'].get('stop'):\n        raise ValueError('stopped')\n    return {'set': {'title': f\"Page {was['page']}\"}}\n")
    approved(hub, doing(writes={"set": ["title"]}, code=code))
    for wid, params in (("tidy-up", {}), ("tidy-stop", {"stop": "yes"})):
        in_force(hub, flow(params, wid, changes=None))
        set_access(hub, wid, start=M(hub, "liam")["roles"])

    def page(who, wid="tidy-up", on="audit_cove"):
        hub.engine.start(M(hub, who) if who else CLOCK, wid, record=refs[on], via_automation=not who)
        return rec(hub, refs[on])["title"]
    assert [page(None), page(None), page("liam"), page(None), page(None, on="audit_acme")] == ["Page 0", "Page 1", "Page 0", "Page 2", "Page 0"]
    page(None, "tidy-stop")                                                       # one that stopped keeps nothing
    assert hub.db.action_kept.count({"_id": {"$regex": "tidy-stop"}}) == 0
    source = json.dumps({**json.loads(doing()), "asks": {"Audit": ["title"]}})
    step = wfmod.Step(id="tidy", title="Tidy", kind="automation", action="own.tidy", reads=["Audit"])

    def asked(who):
        block = actions.OwnBlock(actions.parse(source), 1)
        block.follows = hub.reach(None).follows(refs["audit_cove"])
        return asks.Asks(hub, block, step, refs["audit_cove"], CLOCK, act(hub, who), "wf")
    first = asked("amara")
    first("records.one", {"ref": refs["audit_acme"]})
    first("keep", {"value": ["Audit of acme"]})
    first.keep_it("run-1", "2027-01-04T00:00:00Z")
    again = asked("amara")
    assert again("kept", {}) == ["Audit of acme"] and again.given == [refs["audit_acme"]] and not again.kept()
    hub.update_record(M(hub, "amara"), refs["acme"], {"people": ["rana"]})
    assert asked("amara")("kept", {}) is None                                     # what it quotes is closed to them now
    with pytest.raises(sandbox.Refused, match="at most 64 KiB"):
        asked("amara")("keep", {"value": "x" * asks.MAX_KEPT})
    first.given = [refs["audit_acme"]] * (asks.MAX_FOUND + 1)
    with pytest.raises(ValueError, match="too many to keep where it stopped"):
        first.keep_it("run-1", "2027-01-04T00:00:00Z")


def test_the_editor_the_approval_and_the_workflow_say_what_it_changes(world):
    from nova.web.server import App
    hub, _ = world
    approved(hub, doing(settings=[{"name": "words", "label": "Words to look for", "type": "list", "default": ["sweep", "paint"]}]))
    app = App(hub, dev=True)

    def get(path):
        code, _, body = app.handle("GET", path, {"cookie": "nova_as=rana", "sec-fetch-site": "same-origin"}, b"")
        assert code == 200, path
        return body.decode() if isinstance(body, bytes) else body
    ev = next(e for e in hub.track.list(limit=5000) if e["action"] == "action.approved")
    said = "changes about, minutes, sheet, title of any Chore its step lets it"
    assert ev["data"]["writes"]["change"] == {"Chore": ["about", "minutes", "sheet", "title"]} and said in json.dumps(ev)
    page = get("/actions/tidy")
    assert said in page and "<tr><th>Words to look for</th><td>sweep, paint</td></tr>" in page
    form = app._values_of(hub.action("tidy")[1])
    kept = json.loads(app._source_of(form))
    assert kept["writes"]["change"] == {"Chore": ["title", "minutes", "sheet", "about"]} and kept["settings"][0]["default"] == ["sweep", "paint"]
    assert next(a for a in app._action_catalog() if a["id"] == "own.tidy")["changes"] == [["Chore", "chores"]]
    in_force(hub, flow())
    assert "It may change chores" in json.dumps(app.flow_details(hub.workflow("tidy-up")[0]), default=str)
    new = hub.check_action(doing(writes={"set": ["title"]}, code="def run(input, nova):\n    return {}\n"))
    told = hub.action_impact_of(hub.action("tidy")[0], new)
    assert any("What it writes changes. Until now: sets title; " + said in t for t in told) and any("New runs of these workflows will use it: Tidy" in t for t in told)
