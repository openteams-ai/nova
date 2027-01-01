"""An action a module brings (#770): two files, what it is in JSON and its Python beside it, and once installed a record like an action of the
organization's own: in the same list, run in the same way, changed and approved in the same way. The organization is
tests/test_module_kept.py's: "harbour", with the module pump beside it; lee and kai are its policy owners."""
import json
import re

import pytest

from conftest import M
from nova import actions, cli, module_package, remarks
from nova import pack as packmod
from nova.hub import Invalid
from nova.module_records import MODULE_TYPE
from nova.web.server import App
from test_module_kept import AUTOMATION, _organization, _pump, _put_in, mods  # noqa: F401 - mods is a fixture

HELLO = {"id": "pump.hello", "title": "Greet a pump", "record": "Pump", "summary": "Says hello to it.", "reads": ["name"],
         "writes": {"set": ["name"]}, "output": [{"name": "said", "type": "string"}]}
CODE = 'def run(input):\n    was = input["record"]["fields"]["name"]\n    return {"set": {"name": was + "!"}, "output": {"said": "hello " + was}}\n'
FLOW = {"id": "pump-greet", "title": "Greet a pump", "record": "Pump", "start": {"to": "done", "do": [{"id": "greet", "title": "Greet it", "action": "pump.hello"}]},
        "state": [{"id": "done", "label": "Done", "terminal": True}]}


def write(d, doc=HELLO, code=CODE, flow=FLOW, stem="hello", in_code=False):
    """The module's action as its two files, in place of the one in its pack.py (``in_code``: beside it), and the workflow whose step names it."""
    if not in_code:
        (d / "pack.py").unlink()
    (d / "actions").mkdir(exist_ok=True)
    (d / "actions" / f"{stem}.json").write_text(remarks.dumps(doc))
    if code is not None:
        (d / "actions" / f"{stem}.py").write_text(code)
    if flow:
        (d / "workflows").mkdir(exist_ok=True)
        (d / "workflows" / f"{flow['id']}.json").write_text(remarks.dumps(flow))
    return d


@pytest.fixture
def hub(tmp_path, mods):  # noqa: F811
    """harbour, whose module pump has moved its one action from its code to files, with its second version."""
    _, hub = _organization(tmp_path, mods)
    write(_pump(mods, "2"))
    _put_in(hub, "pump")
    return hub


def greeted(hub, name="Bilge"):
    """A new pump, greeted by the module's workflow."""
    rec = hub.create_record(AUTOMATION, "Pump", {"name": name})
    run = hub.engine.start(AUTOMATION, "pump-greet", record=f"Pump/{rec['id']}", via_automation=True)
    return rec["id"], hub.engine.run(run["id"])


# ------------------------------------------------------------------------------------------------ the files
def test_an_action_is_two_files_read_as_one_text(tmp_path, mods):  # noqa: F811
    m = packmod.load_module(str(write(_pump(mods, "2", mid="sail"), {**HELLO, "id": "sail.hello"}, flow=None)))
    a = actions.parse(m.action_sources["sail.hello"])
    assert (a.id, a.key, a.code, a.record) == ("sail.hello", "sail.hello", CODE, "Pump")
    assert actions.key_of("flag") == "own.flag" and actions.id_of("own.flag") == "flag" and actions.id_of("sail.hello") == "sail.hello"


@pytest.mark.parametrize("doc, code, stem, says", [
    ({**HELLO, "code": CODE}, CODE, "greet", "its Python is written in greet.py beside it, not under code"),
    (HELLO, None, "greet", "its Python is written in greet.py beside it, and there is no such file"),
    ({**HELLO, "id": "greet"}, CODE, "greet", "action ids start with 'pump.': greet"),
    ({**HELLO, "id": "pump.hello"}, CODE, "greet", "pump.hello is in actions/ and in the code of its pack.py: an action is written once")])
def test_what_is_wrong_with_a_modules_action_files_is_said(mods, doc, code, stem, says):  # noqa: F811
    d = write(_pump(mods), doc, code, stem=stem, in_code=True)
    with pytest.raises(ValueError, match=says.replace("(", r"\(").replace(".", r"\.")):
        packmod.load_module(str(d))


def test_python_with_no_definition_beside_it_is_refused(mods):  # noqa: F811
    d = _pump(mods)
    (d / "actions").mkdir()
    (d / "actions" / "lost.py").write_text(CODE)
    with pytest.raises(ValueError, match=r"actions/lost\.py: what the action is called, reads and changes is written in lost\.json"):
        packmod.load_module(str(d))


def test_the_review_of_a_module_covers_the_python_of_its_actions(mods):  # noqa: F811
    d = write(_pump(mods, "2", mid="sail"), {**HELLO, "id": "sail.hello"}, flow=None)
    before = packmod.load_module(str(d)).digest
    (d / "actions" / "hello.py").write_text(CODE.replace("!", "?"))
    assert packmod.load_module(str(d)).digest != before


# ------------------------------------------------------------------------------------------------ in the organization
def test_it_runs_as_the_organizations_own_do_apart_from_nova_with_its_version_kept_by_the_run(hub):
    pid, run = greeted(hub)
    assert run["status"] == "completed", run["steps"]
    assert hub.records.read("Pump", pid)["name"] == "Bilge!" and run["ctx"]["greet"]["said"] == "hello Bilge"
    assert run["ctx"]["run"]["actions"] == {"pump.hello": 1}
    [ran] = [e for e in hub.track.list(limit=500) if e["action"] == "action.ran" and e.get("run_id") == run["id"] and e["data"]["step"] == "greet"]
    assert ran["data"]["action_version"] == 1 and ran["data"]["code_sha256"] == hub.action("pump.hello")[0].code_sha256


def test_it_is_a_record_beside_the_organizations_own_and_the_list_says_who_brought_each(hub):
    v = hub.propose_action(M(hub, "lee"), json.dumps({**HELLO, "id": "wave", "title": "Wave at a pump", "code": CODE}))["version"]
    hub.approve_action(M(hub, "kai"), "wave", v)
    assert {(a["row"]["action_id"], a["row"].get("module") or "") for a in hub.actions()} == {("pump.hello", "pump"), ("wave", "")}
    code, _, body = App(hub, dev=True).handle("GET", "/records/ActionDefinition", {"cookie": "nova_as=kai", "sec-fetch-site": "same-origin"}, b"")
    page = body.decode() if isinstance(body, bytes) else body
    rows = {name: page.partition(f">{name}</a>")[2].partition("</tr>")[0] for name in ("Greet a pump", "Wave at a pump")}
    assert code == 200 and "Comes with" in page and hub.record_type("ActionDefinition").plural == "Actions"
    assert "<code>pump.hello</code>" in rows["Greet a pump"] and "<td>pump</td>" in rows["Greet a pump"]
    assert "<code>own.wave</code>" in rows["Wave at a pump"] and "<td>pump</td>" not in rows["Wave at a pump"]
    assert hub.read_record(M(hub, "wren"), f"{MODULE_TYPE}/pump")["brings"] == "1 record type, 1 workflow, 1 action"


def test_its_pages_open_at_its_id(hub):
    app = App(hub, dev=True)
    for path in ("/actions/pump.hello", "/actions/pump.hello/edit", "/records/ActionDefinition/pump.hello"):
        code, _, body = app.handle("GET", path, {"cookie": "nova_as=kai", "sec-fetch-site": "same-origin"}, b"")
        page = body.decode() if isinstance(body, bytes) else body
        assert code == 200 and "Greet a pump" in page, path
    assert "In a step: <code>pump.hello</code>" in app.handle(
        "GET", "/actions/pump.hello/edit", {"cookie": "nova_as=kai", "sec-fetch-site": "same-origin"}, b"")[2].decode()
    offered = {a["id"]: a["source"] for a in app._action_catalog()}
    assert offered["pump.hello"] == "module"


def test_the_organizations_own_version_stands_in_and_an_upgrade_of_the_module_keeps_it(hub, mods):  # noqa: F811
    ours = CODE.replace('"!"', '", ahoy"')
    v = hub.propose_action(M(hub, "lee"), json.dumps({**HELLO, "code": ours}))["version"]
    hub.approve_action(M(hub, "kai"), "pump.hello", v)
    assert greeted(hub, "Fire")[1]["ctx"]["run"]["actions"] == {"pump.hello": 2}
    write(_pump(mods, "3"), code=CODE.replace("hello ", "good day "))
    out = _put_in(hub, "pump")
    assert [(p["kind"], p["id"]) for p in out["proposed"]] == [("action", "pump.hello")]
    assert hub.action("pump.hello")[0].code == ours


def test_a_new_version_of_the_module_brings_its_action_changed_and_one_without_it_retires_it(hub, mods):  # noqa: F811
    write(_pump(mods, "3"), code=CODE.replace("hello ", "good day "))
    _put_in(hub, "pump")
    assert hub.action("pump.hello")[1]["version"] == 2 and greeted(hub)[1]["ctx"]["greet"]["said"] == "good day Bilge"
    d = _pump(mods, "4")
    for gone in ("pack.py", "actions/hello.py", "actions/hello.json", "workflows/pump-greet.json"):
        (d / gone).unlink()
    _put_in(hub, "pump")
    assert "pump.hello" not in hub.own_action_keys() and not hub.pack.knows_action("pump.hello")


def test_an_action_no_workflow_names_is_pointed_out_when_the_module_is_checked(hub, mods, tmp_path, capsys):  # noqa: F811
    d = write(_pump(mods, "3"))
    assert hub.module_plan("pump")["unnamed"] == []
    write(d, {**HELLO, "id": "pump.wave"}, stem="wave", in_code=True)
    plan = hub.module_plan("pump")
    assert plan["unnamed"] == ["pump.wave"]
    assert "No workflow of this module names pump.wave, so nothing runs it." in App._module_changes_html(plan)
    _, data = module_package.build(d)
    file = tmp_path / "pump-3.nova-module"
    file.write_bytes(data)
    with pytest.raises(SystemExit):   # (nobody signed it)
        cli.main(["module", "check", str(file)])
    out = capsys.readouterr().out
    assert "no workflow in it names the action pump.wave, so nothing runs it" in out and "pump.hello" not in out
    also = json.dumps({"edge": [{"edge": "x", "do": [{"id": "w", "action": "pump.wave"}]}]})
    assert packmod.unnamed_actions(["pump.hello", "pump.wave"], [json.dumps(FLOW), also]) == []   # what it adds to another's workflow counts


def test_who_approves_a_version_that_reads_or_changes_more_reads_which_workflows_use_it(hub):
    v = hub.propose_action(M(hub, "lee"), json.dumps({**HELLO, "reads": [], "code": CODE.replace('input["record"]["fields"]["name"]', '""')}))["version"]
    code, _, body = App(hub, dev=True).handle("GET", "/actions/pump.hello", {"cookie": "nova_as=kai", "sec-fetch-site": "same-origin"}, b"")
    page = body.decode()
    card = page[page.index("Once approved it runs in place of the module’s here"):]   # the steps it will run at, by their workflow
    assert code == 200 and re.search(r'<a href="/workflows/[\w-]+">Greet a pump: [^<]+</a>', card[:600])
    assert "What it reads of the record it works on changes. Until now: name." in page
    hub.approve_action(M(hub, "kai"), "pump.hello", v)


def test_an_id_with_a_dot_is_a_modules_to_bring(hub):
    with pytest.raises(Invalid) as exc:
        hub.propose_action(M(hub, "lee"), json.dumps({**HELLO, "id": "pump.other", "code": CODE}))
    assert any("no module brought pump.other" in p for p in exc.value.problems)


def test_a_module_whose_workflow_names_an_action_nobody_has_is_not_put_in(hub, mods):  # noqa: F811
    flow = {**FLOW, "id": "pump-wave", "start": {"to": "done", "do": [{"id": "wave", "title": "Wave", "action": "pump.wave"}]}}
    write(_pump(mods, "3"), flow=flow)
    with pytest.raises(Invalid) as exc:
        _put_in(hub, "pump")
    assert "there is no action 'pump.wave'" in " ".join([str(exc.value), *exc.value.problems])
    assert hub.module_version("pump") == "2"


@pytest.mark.parametrize("flow, says", [
    ({"start": {"to": "done", "do": [{"id": "greet", "title": "Greet it", "action": "pump.hello", "for_each": "{{input.pumps}}"}]},
      "input": [{"name": "pumps", "type": "string", "list": True}], "state": [{"id": "done", "label": "Done", "terminal": True}]},
     "step greet: pump.hello does not run once per item (for_each) yet"),
    ({"start": {"to": "look"}, "edge": [{"id": "seen", "from": "look", "to": "done"}],
      "state": [{"id": "look", "label": "Look", "work": [{"id": "say", "title": "Say", "assign_to": "{{record.assignee}}", "fields": [{"name": "word"}], "gates": [{"gate": "a-person"}], "save": {"id": "keep", "action": "pump.hello"}}]},
                {"id": "done", "label": "Done", "terminal": True}]},
     "step keep: pump.hello runs after the answer is taken, so it cannot keep it (save)")])
def test_a_step_that_a_written_action_cannot_do_is_refused_for_a_modules_too(hub, mods, flow, says):  # noqa: F811
    write(_pump(mods, "3"), flow={**{k: FLOW[k] for k in ("id", "title", "record")}, **flow})
    with pytest.raises(Invalid) as exc:
        _put_in(hub, "pump")
    assert says in " ".join([str(exc.value), *exc.value.problems])
