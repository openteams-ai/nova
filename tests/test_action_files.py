"""An action reads and writes files as bytes (#770): only the fields its definition names, only what whoever set it going may open and change, and
through the checks a file somebody adds goes through."""
import json

import pytest

from conftest import M, off_the_list, set_access
from nova import actions, asks, hooks, sandbox, schema
from nova import workflows as wfmod
from test_own_actions import a_problem, approved, in_force, problems
from test_reach_core import _in_force, _world

DOCX = b"PK\x03\x04 not really a document \x00\xff"
CODE = """def run(input, nova):
    ref, p = input['record']['ref'], input['params']
    got = nova.file(p.get('source') or ref, 'scan')
    if got is None:
        return {'output': {'said': 'nothing'}}
    if p.get('name'):
        nova.change(ref, {'signed': {'name': p['name'], 'bytes': got['bytes'] + b'!'}})
    return {'output': {'said': '%s %d %s' % (got['name'], got['size'], got['bytes'] == bytes(got['bytes']))}}
"""


def copying(**over):
    doc = {"id": "copy", "title": "Copy the scan", "record": "Filing", "reads": ["scan"], "asks": {"Filing": ["scan"]},
           "writes": {"change": {"Filing": ["signed"]}}, "params": [{"name": n, "type": "string"} for n in ("source", "name")],
           "output": [{"name": "said", "type": "string"}], "code": CODE}
    return json.dumps({**doc, **over})


FILING = '''id = "Filing"
label = "Filing"
scheme = "workshop-service"
title = "{title}"
[[field]]
name = "title"
required = true
[[field]]
name = "scan"
type = "attachment"
[[field]]
name = "signed"
label = "Signed copy"
type = "attachment"
accept = ["docx"]
[[field]]
name = "extract"
label = "Extract"
type = "attachment"
accept = ["csv"]
by = "workflow"
[[field]]
name = "status"
type = "choice"
choices = ["open", "review"]
[lifecycle]
field = "status"
initial = "open"
locked = ["review"]
labels = { open = "Open", review = "In review" }
[[lifecycle.transition]]
from = ["open"]
to = "review"
[[lifecycle.transition]]
from = ["review"]
to = "open"
'''


@pytest.fixture
def world(hub):
    _world(hub)
    _in_force(hub, FILING)
    approved(hub, copying())
    return hub


def filing(hub, data=DOCX, who="liam", **over):
    scan = hub.add_file(M(hub, who), "Filing", data, "scan.docx")
    return "Filing/" + hub.create_record(M(hub, who), "Filing", {"title": "A", "scan": scan, **over})["id"]


def held(hub, ref, field="signed"):
    att = hub.records.read(*ref.split("/")).get(field)
    return (att["name"], hub.db.get_file(att["blob"])[0]) if att else None


def run_it(hub, ref, params=None, who="liam", writes=True):
    wid = f"copy-{len(hub.db.workflow_versions.distinct('workflow_id'))}"
    step = {"id": "copy", "title": "Copy", "action": "own.copy", "on_fail": "failed", "params": params or {}, "reads": ["Filing"],
            **({"writes": ["Filing"]} if writes else {})}
    in_force(hub, json.dumps({"id": wid, "title": "Copy", "record": "Filing", "trigger": {}, "start": {"to": "done", "do": [step]},
                              "state": [{"id": "done", "label": "Done", "terminal": True}, {"id": "failed", "label": "Failed", "terminal": True}]}))
    set_access(hub, wid, start=M(hub, "liam")["roles"])
    clock = {"id": "clock", "kind": "automation", "name": "Nova", "status": "active"}
    run = hub.engine.run(hub.engine.start(M(hub, who) if who else clock, wid, record=ref, via_automation=not who)["id"])
    return run, run["steps"]["copy"]


def test_it_reads_the_bytes_and_writes_a_new_version_that_names_the_action(world):
    hub = world
    ref = filing(hub)
    run, st = run_it(hub, ref, {"name": "signed.docx"})
    assert st["state"] == "done", st
    assert run["ctx"]["copy"]["said"] == f"scan.docx {len(DOCX)} True"
    assert held(hub, ref) == ("signed.docx", DOCX + b"!")
    rec = hub.records.read(*ref.split("/"))
    assert rec["signed"]["contentType"].endswith("wordprocessingml.document")
    assert hub.db.record_versions.find_one({"type": "Filing", "id": rec["id"]}, sort=[("version", -1)])["comment"] == "Written by the action Copy the scan"


def test_a_kind_of_file_the_field_does_not_take_is_refused_as_it_is_for_a_person(world):
    hub = world
    ref = filing(hub)
    _, st = run_it(hub, ref, {"name": "signed.exe"})
    assert st["state"] == "failed" and "is not a kind of file it takes" in st["error"], st
    assert held(hub, ref) is None


@pytest.mark.parametrize("who", ["liam", None])
def test_a_locked_record_takes_no_file_from_an_action(world, who):
    hub = world
    ref = filing(hub)
    hub.update_record(M(hub, "liam"), ref, {"status": "review"})
    _, st = run_it(hub, ref, {"name": "signed.docx"}, who=who)
    assert st["state"] == "failed" and "is in review is not edited" in st["error"], st
    assert held(hub, ref) is None


def test_somebody_who_may_not_change_the_record_writes_no_file_through_it(world, monkeypatch):
    hub = world
    ref = filing(hub)
    off_the_list(hub, monkeypatch, "Filing", "liam", act="edit")
    _, st = run_it(hub, ref, {"name": "signed.docx"})
    assert st["state"] == "failed" and "may not write" in st["error"], st
    assert held(hub, ref) is None


def test_a_file_open_in_the_editor_is_not_replaced(world, monkeypatch):
    hub = world
    ref = filing(hub, signed=None)
    hub.update_record(M(hub, "liam"), ref, {"signed": hub.add_file(M(hub, "liam"), "Filing", b"old", "old.docx")})
    asked = []
    monkeypatch.setattr(hooks, "held_open", lambda h, r, field, blob: asked.append((r, field)) or True)
    _, st = run_it(hub, ref, {"name": "signed.docx"})
    assert st["state"] == "failed" and "is open in the editor" in st["error"], st
    assert held(hub, ref) == ("old.docx", b"old") and asked[0] == (ref, "signed")


def test_an_editor_is_asked_by_its_open_else_by_what_it_holds(monkeypatch, hub):
    for spec, got in (({"open": lambda *a: True}, True), ({"open": lambda *a: False, "working": lambda *a: b"x"}, False),
                      ({"working": lambda *a: b"x"}, True), ({"working": lambda *a: None}, False), ({}, False)):
        monkeypatch.setattr(hooks, "editors", lambda pack, spec=spec: [("m.e", spec)])
        assert hooks.held_open(hub, "A/1", "f", "b") is got, spec


def test_what_it_may_not_open_is_not_given_to_it(world, monkeypatch):
    hub = world
    ref = filing(hub)
    off_the_list(hub, monkeypatch, "Filing", "liam")
    block = actions.OwnBlock(actions.parse(copying()), 1)
    block.follows = hub.reach(None).follows(ref)
    step = wfmod.Step(id="copy", title="Copy", kind="automation", action="own.copy", reads=["Filing"])
    clock = {"id": "clock", "kind": "automation", "name": "Nova", "status": "active"}
    for who, says in (("liam", "may not"), (None, None)):
        cause = hub.track.append(M(hub, who) if who else clock, "test.clicked", "")
        ask = asks.Asks(hub, block, step, ref, clock, cause)
        if says:
            try:
                got = ask("file", {"ref": ref, "field": "scan"})
            except sandbox.Refused as exc:
                got = str(exc)
            assert got is None or says in got, got
        else:
            assert ask("file", {"ref": ref, "field": "scan"})["bytes"] == DOCX


def test_an_agent_whose_model_is_off_the_premises_is_given_no_bytes(world, monkeypatch):
    hub = world
    ref = filing(hub)
    monkeypatch.setattr(type(hub), "kept_from_files", lambda self, member: member.get("kind") == "agent")
    block = actions.OwnBlock(actions.parse(copying()), 1)
    block.follows = hub.reach(None).follows(ref)
    step = wfmod.Step(id="copy", title="Copy", kind="automation", action="own.copy", reads=["Filing"])
    agent = next(m for m in hub.db.members.find({"kind": "agent"}) if hub.may_read(hub.member(m["id"]), "Filing"))
    cause = hub.track.append(hub.member(agent["id"]), "test.clicked", "")
    with pytest.raises(sandbox.Refused, match="stays on the premises"):
        asks.Asks(hub, block, step, ref, {"id": "clock", "kind": "automation", "name": "Nova"}, cause)("file", {"ref": ref, "field": "scan"})


def test_only_a_field_its_definition_names_is_opened(world):
    hub = world
    ref = filing(hub)
    block = actions.OwnBlock(actions.parse(copying(reads=[], asks={})), 1)
    block.follows = hub.reach(None).follows(ref)
    step = wfmod.Step(id="copy", title="Copy", kind="automation", action="own.copy", reads=["Filing"])
    ask = asks.Asks(hub, block, step, ref, {"id": "clock", "kind": "automation", "name": "Nova"}, None)
    with pytest.raises(sandbox.Refused, match="does not name"):
        ask("file", {"ref": ref, "field": "scan"})
    block = actions.OwnBlock(actions.parse(copying(reads=[], asks={"Filing": ["title"]})), 1)   # the type is named, the file's field is not
    block.follows = hub.reach(None).follows(ref)
    with pytest.raises(sandbox.Refused, match="it asks for the file in 'scan'"):
        asks.Asks(hub, block, step, ref, {"id": "clock", "kind": "automation", "name": "Nova"}, None)("file", {"ref": ref, "field": "scan"})
    a_problem(problems(hub, copying(asks={"Filing": []}, reads=[], code="def run(input, nova):\n    nova.file('Filing/x', 'scan')\n    return {}\n")),
              "it asks for the file in scan")


def test_a_file_and_a_run_have_a_limit(world, monkeypatch):
    hub = world
    ref = filing(hub)
    monkeypatch.setattr(asks, "MAX_FILE_BYTES", len(DOCX) - 1)
    _, st = run_it(hub, ref)
    assert st["state"] == "failed" and "MB, which an action is not given" in st["error"], st
    monkeypatch.setattr(asks, "MAX_FILE_BYTES", len(DOCX))
    monkeypatch.setattr(asks, "MAX_FILES_BYTES", 2 * len(DOCX) - 1)
    approved(hub, copying(code="def run(input, nova):\n    ref = input['record']['ref']\n    nova.file(ref, 'scan')\n    nova.file(ref, 'scan')\n    return {}\n"))
    _, st = run_it(hub, ref)
    assert st["state"] == "failed" and "of files in one run" in st["error"], st


def test_what_it_writes_has_a_limit_whether_changed_or_made(world, monkeypatch):
    hub = world
    monkeypatch.setattr(actions, "MAX_FILES_BYTES", 5)
    a = actions.parse(copying(writes={"create": ["Filing"]}))
    made = {"create": [{"type": "Filing", "data": {"title": "B", "scan": {"name": "a.docx", "bytes": b"123"}}}]}
    assert actions.check_writes(hub, a, made)["create"]
    with pytest.raises(ValueError, match="of files in one run"):
        actions.check_writes(hub, a, made, 3)
    monkeypatch.setattr(actions, "MAX_FILE_BYTES", 2)
    with pytest.raises(ValueError, match="MB, which an action does not write"):
        actions.check_writes(hub, a, made)


@pytest.mark.parametrize("answer, says", [
    ({"create": [{"type": "Filing", "data": {"title": b"x"}}]}, "holds no file"),
    ({"output": {"said": b"x"}}, "where words go"),
    ({"create": [{"type": "Filing", "data": {"scan": {"name": "a.docx", "bytes": b""}}}]}, "not a file"),
])
def test_bytes_go_only_in_a_file_field(world, answer, says):
    with pytest.raises(ValueError, match=says):
        actions.check_writes(world, actions.parse(copying(writes={"create": ["Filing"]})), answer)


def test_it_makes_a_record_with_a_file(world):
    hub = world
    ref = filing(hub)
    made = ("def run(input, nova):\n    got = nova.file(input['record']['ref'], 'scan')\n"
            "    return {'create': [{'type': 'Filing', 'data': {'title': 'B', 'scan': {'name': 'b.docx', 'bytes': got['bytes']}}}]}\n")
    approved(hub, copying(writes={"create": ["Filing"]}, code=made))
    _, st = run_it(hub, ref, writes=False)
    assert st["state"] == "done", st
    new = next(r for r in hub.records.search("Filing", limit=None) if r["title"] == "B")
    assert hub.db.get_file(new["scan"]["blob"])[0] == DOCX


def test_the_approver_reads_which_files_it_opens_and_writes(world):
    said = world.action("copy")[0].files_in_words(world)
    assert "it may open the files in Scan of the record it works on" in said and "it may put a file in Signed copy of filings" in said, said


# ------------------------------------------------------------------------------------------------ a CSV file, in pieces
CSV = '\ufefftitle,words\r\n"Rockets","two\nlines, and a comma"\n\nBoats,"said ""so"""\nCars,Été\n'.encode()
ROWS = [["title", "words"], ["Rockets", "two\nlines, and a comma"], ["Boats", 'said "so"'], ["Cars", "Été"]]


def table_of(hub, data=CSV, name="topics.csv"):
    scan = hub.add_file(M(hub, "liam"), "Filing", data, name)
    ref = "Filing/" + hub.create_record(M(hub, "liam"), "Filing", {"title": "A", "scan": scan})["id"]
    block = actions.OwnBlock(actions.parse(copying()), 1)
    block.follows = hub.reach(None).follows(ref)
    step = wfmod.Step(id="copy", title="Copy", kind="automation", action="own.copy", reads=["Filing"])
    ask = asks.Asks(hub, block, step, ref, {"id": "clock", "kind": "automation", "name": "Nova"}, None)
    return ask, lambda **more: ask("table", {"ref": ref, "field": "scan", **more})


def test_a_csv_file_is_read_whole_or_in_pieces_and_counted_once(world, monkeypatch):
    monkeypatch.setattr(asks, "MAX_FILES_BYTES", len(CSV) + 1)
    ask, table = table_of(world)
    assert table() == ROWS and table(start=1, count=2) == ROWS[1:3] and table(start=4) == [] and table(n=2) is None
    assert ask.read == len(CSV)


def test_a_piece_is_no_more_than_fits_an_answer(world, monkeypatch):
    monkeypatch.setattr(asks, "CSV_ANSWER", 60)
    _, table = table_of(world)
    got, start = [], 0
    while piece := table(start=start):
        got, start = got + piece, start + len(piece)
    assert got == ROWS and len(table()) < len(ROWS)
    monkeypatch.setattr(asks, "CSV_ANSWER", 5)
    with pytest.raises(sandbox.Refused, match="one row"):
        table()


@pytest.mark.parametrize("given, says", [({"count": 1001}, "from 1 to 1000"), ({"count": 0}, "from 1 to 1000"), ({"start": -1}, "from 0")])
def test_a_piece_is_asked_for_in_whole_rows(world, given, says):
    with pytest.raises(sandbox.Refused, match=says):
        table_of(world)[1](**given)


@pytest.mark.parametrize("data, says", [(b"a,b\n\xe9,2\n", "not text in UTF-8"), (b'a,b\n"x,2\n', "does not read as CSV")])
def test_a_file_that_is_no_csv_is_refused_in_words(world, data, says):
    with pytest.raises(sandbox.Refused, match=says):
        table_of(world, data)[1]()


def test_a_step_reads_a_csv_file_through_nova(world):
    hub = world
    approved(hub, copying(code="def run(input, nova):\n    return {'output': {'said': str(len(nova.table(input['record']['ref'], 'scan', start=1)))}}\n"))
    scan = hub.add_file(M(hub, "liam"), "Filing", CSV, "topics.csv")
    ref = "Filing/" + hub.create_record(M(hub, "liam"), "Filing", {"title": "A", "scan": scan})["id"]
    run, st = run_it(hub, ref)
    assert st["state"] == "done" and run["ctx"]["copy"]["said"] == "3", st


KEEP = "def run(input, nova):\n    return {'set': {'extract': {'name': input['params']['name'], 'text': input['params']['name'] + '\\n'}}}\n"


def keeping(**over):
    return copying(**{"reads": [], "asks": {}, "writes": {"set": ["extract"]}, "output": [], "code": KEEP, **over})


def test_it_sets_a_file_only_a_workflow_writes_on_its_own_record_through_a_person_s_checks(world):
    hub = world
    approved(hub, keeping())
    assert "Extract of the record it works on" in actions.parse(keeping()).files_in_words(hub)
    ref = filing(hub)
    _, st = run_it(hub, ref, {"name": "month.csv"}, writes=False)
    assert st["state"] == "done", st
    assert held(hub, ref, "extract") == ("month.csv", b"month.csv\n")
    _, st = run_it(hub, ref, {"name": "month.exe"}, writes=False)
    assert st["state"] == "failed" and "is not a kind of file it takes" in st["error"], st
    assert held(hub, ref, "extract")[0] == "month.csv"


def test_a_file_a_person_attaches_is_not_set_by_an_action(world):
    a_problem(problems(world, keeping(writes={"set": ["scan"]})), "scan cannot be set by an action: it is a file")
