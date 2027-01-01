"""An organization's own version of a module's action, which stands in for the module's everywhere it is used (#769). The
organization is test_module_kept.py's: "harbour", with the module pump beside it; lee and kai are its policy owners."""
import html
import json
import re
from datetime import timedelta
from urllib.parse import urlencode

import pytest

from conftest import M, remove_module, set_access
from nova import actions, remarks, replaced
from nova.hub import Denied, Invalid
from nova.web.server import App
from test_module_actions import CODE, FLOW, HELLO, greeted, hub  # noqa: F401 - hub is a fixture
from test_module_kept import AUTOMATION, _organization, _pump, _put_in, mods  # noqa: F401 - mods is a fixture
from test_action_fetches import clock, place, site  # noqa: F401

OURS = 'def run(input):\n    return {"set": {"name": "ours"}, "output": {"said": "ours"}}\n'


def version(code=OURS, **over):
    return remarks.dumps({**HELLO, "code": code, **over})


def stand_in(hub, source, aid="pump.hello"):
    n = hub.propose_action(M(hub, "lee"), source, "ours")["version"]
    hub.approve_action(M(hub, "kai"), aid, n)
    return n


def refused(hub, source) -> list[str]:
    with pytest.raises(Invalid) as e:
        hub.propose_action(M(hub, "lee"), source, "ours")
    return [str(e.value), *e.value.problems]


def said(run) -> str:
    return run["ctx"]["greet"]["said"]


# ------------------------------------------------------------------------------------------------ an action in two files
def test_a_version_stands_in_and_the_module_s_goes_back(hub):
    assert said(greeted(hub)[1]) == "hello Bilge"
    stand_in(hub, version())
    assert said(greeted(hub)[1]) == "ours"
    assert hub.default_differs("action", "pump.hello") == "the pump module"
    n = hub.propose_default(M(hub, "lee"), "action", "pump.hello")["version"]
    hub.approve_action(M(hub, "kai"), "pump.hello", n)
    assert said(greeted(hub)[1]) == "hello Bilge"


@pytest.mark.parametrize("output, says", [
    ([], "output: the module's action gives back said"),
    ([{"name": "said", "type": "number"}], "output: the module's action gives back said"),
    ([{"name": "told", "type": "string"}], "output: the module's action gives back said")])
def test_a_version_that_gives_back_something_else_is_refused(hub, output, says):
    assert any(says in p for p in refused(hub, version(output=output)))


def test_a_version_may_give_back_more(hub):
    stand_in(hub, version(output=[*HELLO["output"], {"name": "more", "type": "string"}]))
    assert said(greeted(hub)[1]) == "ours"


# ------------------------------------------------------------------------------------------------ an action in the module's Python
TABLES = '''
ACTION_PARAMS = {{"{mid}.hello": [{{"name": "to", "type": "json"}}]}}
ACTION_OUTPUT = {{"{mid}.hello": [{{"name": "said", "type": "string"}}]}}
'''
GREET = '''
def act_hello(engine, run, step, params, actor):
    return {{"said": "theirs"}}


ACTIONS = {{"{mid}.hello": act_hello}}
'''
TO = [{"name": "to", "type": "json"}]
PY = {"id": "pump.hello", "title": "Greet a pump", "record": "Pump", "reads": ["name"], "params": TO,
      "output": [{"name": "said", "type": "string"}], "code": 'def run(input):\n    return {"output": {"said": "ours"}}\n'}


def python_module(tmp_path, mods, code=GREET + TABLES, flow=FLOW):
    """harbour, with the module pump whose one action is Python in its pack.py, and its workflow."""
    _, hub = _organization(tmp_path, mods)
    d = _pump(mods, "2")
    (d / "pack.py").write_text(code.format(mid="pump"))
    (d / "workflows").mkdir(exist_ok=True)
    (d / "workflows" / f"{flow['id']}.json").write_text(remarks.dumps(flow))
    _put_in(hub, "pump")
    return hub


def waiting(flow=FLOW):
    """The module's workflow with a person's task before the action, so that a run is under way."""
    do = [{"id": "greet", "title": "Greet it", "action": "pump.hello"}]
    return {"id": "pump-greet", "title": "Greet a pump", "record": "Pump", "start": {"to": "open"},
            "state": [{"id": "open", "label": "Open", "work": [{"id": "look", "title": "Look", "kind": "task", "signer": "person",
                                                                 "fields": [{"name": "seen"}], "persons_only": True}]},
                      {"id": "done", "label": "Done", "terminal": True}],
            "edge": [{"id": "on", "label": "On", "from": "open", "to": "done", "do": do}]}


def finish(hub, run):
    """The person's task is done, by lee."""
    item = hub.db.items.find_one({"run_id": run["id"], "status": "open"})
    hub.engine.claim(M(hub, "lee"), item["id"])
    hub.engine.complete(M(hub, "lee"), item["id"], {"seen": "yes"})
    return hub.engine.run(run["id"])


def test_it_stands_in_for_new_work_and_work_under_way_keeps_what_it_began_with(tmp_path, mods):  # noqa: F811
    hub = python_module(tmp_path, mods, flow=waiting())
    set_access(hub, "pump-greet", exits={"on": ["kit-lead"]}, by="lee", approved_by="kai")
    before = greeted(hub)[1]
    stand_in(hub, remarks.dumps(PY))
    during = greeted(hub)[1]
    assert said(finish(hub, before)) == "theirs"
    after = greeted(hub)[1]
    hub.retire(M(hub, "lee"), "action", "pump.hello", "back to the default")
    hub.approve_retirement(M(hub, "kai"), "action", "pump.hello")
    assert said(finish(hub, during)) == "ours"
    assert said(finish(hub, after)) == "ours"
    assert said(finish(hub, greeted(hub)[1])) == "theirs"


def test_an_action_whose_module_does_not_say_what_it_gives_back_cannot_be_replaced(tmp_path, mods):  # noqa: F811
    hub = python_module(tmp_path, mods, code=GREET)
    assert any("does not say what parameters this action takes" in p for p in refused(hub, remarks.dumps(PY)))


def test_a_version_takes_each_parameter_the_module_s_does(tmp_path, mods):  # noqa: F811
    hub = python_module(tmp_path, mods)
    assert any("params: the module's action is given to" in p for p in refused(hub, remarks.dumps({**PY, "params": []})))


def test_a_version_that_asks_where_the_step_gives_nothing_to_ask_with_is_refused_by_name(tmp_path, mods):  # noqa: F811
    hub = python_module(tmp_path, mods)
    got = refused(hub, remarks.dumps({**PY, "asks": {"Pump": ["name"]}, "code": 'def run(input, nova):\n    return {}\n'}))
    assert any("Greet a pump: step greet: pump.hello asks for pumps" in p and "gives it nothing to ask Nova" in p for p in got), got


def test_a_version_an_action_cannot_be_run_as_is_refused_where_a_workflow_runs_it_so(tmp_path, mods):  # noqa: F811
    flow = {"id": "pump-greet", "title": "Greet a pump", "record": "Pump", "start": {"to": "done"},
            "state": [{"id": "done", "label": "Done", "terminal": True}],
            "on_cancel": [{"id": "greet", "action": "pump.hello"}]}
    hub = python_module(tmp_path, mods, flow=flow)
    assert any("on_cancel greet: pump.hello does not run when a run is cancelled" in p for p in refused(hub, remarks.dumps(PY)))


def test_the_approval_is_refused_too_when_a_workflow_since_runs_it_another_way(tmp_path, mods):  # noqa: F811
    hub = python_module(tmp_path, mods)
    n = hub.propose_action(M(hub, "lee"), remarks.dumps({**PY, "reads": [], "params": TO}), "ours")["version"]
    source = hub.db.workflow_versions.find_one({"workflow_id": "pump-greet", "status": "active"})["source"]
    changed = remarks.loads(source)
    changed["start"]["do"][0]["for_each"] = "{{input.list}}"
    m = hub.propose_workflow(M(hub, "lee"), remarks.dumps(changed), "each")["version"]
    hub.approve_workflow(M(hub, "kai"), "pump-greet", m)
    with pytest.raises(Invalid) as e:
        hub.approve_action(M(hub, "kai"), "pump.hello", n)
    assert any("does not run once per item" in p for p in e.value.problems), e.value.problems


def test_a_workflow_the_approver_may_not_open_is_only_counted(tmp_path, mods, monkeypatch):  # noqa: F811
    hub = python_module(tmp_path, mods)
    monkeypatch.setattr(hub, "definition_shut", lambda actor, kind, did: True)
    got = refused(hub, remarks.dumps({**PY, "asks": {"Pump": ["name"]}, "code": 'def run(input, nova):\n    return {}\n'}))
    assert got[1:] == ["1 workflow you may not open would not pass"]


def test_the_code_of_a_version_proposed_runs_nowhere_until_approved(tmp_path, mods):  # noqa: F811
    hub = python_module(tmp_path, mods)
    hub.propose_action(M(hub, "lee"), remarks.dumps(PY), "ours")
    assert said(greeted(hub)[1]) == "theirs"
    assert actions.key_of("pump.hello") not in hub.own_action_keys()


# ------------------------------------------------------------------------------------------------ on the pages
def get(hub, path: str, who: str = "lee") -> str:
    code, head, body = App(hub, dev=True).handle("GET", path, {"cookie": f"nova_as={who}"}, b"")
    assert code == 200, (code, path, body[:400])
    return html.unescape(body.decode())


def test_the_module_s_action_offers_a_version_that_starts_from_what_goes_in_and_comes_out(tmp_path, mods):  # noqa: F811
    hub = python_module(tmp_path, mods)
    page = get(hub, "/actions/pump.hello")
    assert "Make your own version" in page and "<code>said</code>" in page
    editor = get(hub, "/actions/pump.hello/edit")
    assert 'return {"output": {"said": None}}' in editor and '"name": "to"' in editor


def test_its_approver_reads_every_workflow_it_will_run_in_and_the_way_back_says_so(tmp_path, mods):  # noqa: F811
    hub = python_module(tmp_path, mods)
    n = hub.propose_action(M(hub, "lee"), remarks.dumps(PY), "ours")["version"]
    page = get(hub, "/actions/pump.hello", "kai")
    assert "Once approved it runs in place of the module’s here" in page and "Greet a pump: Greet it" in page
    assert "New runs of these workflows" not in page   # (that line names them whoever reads it)
    hub.approve_action(M(hub, "kai"), "pump.hello", n)
    page = get(hub, "/actions/pump.hello", "kai")
    assert "Back to the default" in page and "It runs in its place." in page and 'return {"said": "theirs"}' in page


def test_a_page_says_why_an_action_cannot_be_replaced(tmp_path, mods):  # noqa: F811
    page = get(python_module(tmp_path, mods, code=GREET), "/actions/pump.hello")
    assert "does not say what parameters this action takes" in page and "Make your own version" not in page


def test_the_module_s_page_lists_what_was_changed_here(tmp_path, mods):  # noqa: F811
    hub = python_module(tmp_path, mods)
    assert "Changed here" not in get(hub, "/modules/pump")
    stand_in(hub, remarks.dumps(PY))
    page = get(hub, "/modules/pump")
    assert 'id="changed-here"' in page and "a version of yours runs in its place" in page


# ------------------------------------------------------------------------------------------------ tried on a record
def pump(hub, name="Bilge") -> str:
    return f"Pump/{hub.create_record(AUTOMATION, 'Pump', {'name': name})['id']}"


def seen(monkeypatch, hub):
    """``hub``, whose pumps the person trying may open (as their groups' View list would let them)."""
    monkeypatch.setattr(hub, "read_record", lambda member, ref, **_: hub.face_of(member, hub.records.read(*ref.split("/"))))
    return hub


def test_a_version_is_tried_on_a_record_and_nothing_is_written(tmp_path, mods, monkeypatch):  # noqa: F811
    hub = seen(monkeypatch, python_module(tmp_path, mods))
    ref = pump(hub)
    source = remarks.dumps({**PY, "writes": {"set": ["name"]},
                            "code": 'def run(input):\n    was = input["record"]["fields"]["name"]\n'
                                    '    return {"set": {"name": was + "!"}, "output": {"said": was}}\n'})
    done = replaced.try_on(hub, M(hub, "lee"), source, ref, {})
    assert (done["set"], done["output"], done["missing"]) == ({"name": "Bilge!"}, {"said": "Bilge"}, [])
    assert hub.records.read(*ref.split("/"))["name"] == "Bilge" and not hub.action_versions("pump.hello")


def test_a_try_says_what_the_module_gives_and_it_did_not(tmp_path, mods, monkeypatch):  # noqa: F811
    hub = seen(monkeypatch, python_module(tmp_path, mods))
    source = remarks.dumps({**PY, "code": 'def run(input):\n    return {}\n'})
    assert replaced.try_on(hub, M(hub, "lee"), source, pump(hub), {})["missing"] == ["said"]


def test_only_a_policy_owner_tries_code_nobody_has_approved(tmp_path, mods):  # noqa: F811
    hub = python_module(tmp_path, mods)
    with pytest.raises(Denied, match="is for a policy owner"):
        replaced.try_on(hub, M(hub, "wren"), remarks.dumps(PY), pump(hub), {})


def test_a_try_only_reads_while_it_runs(tmp_path, mods, monkeypatch):  # noqa: F811
    hub = seen(monkeypatch, python_module(tmp_path, mods))
    source = remarks.dumps({**PY, "code": 'def run(input, nova):\n    nova.keep({"a": 1})\n    return {}\n'})
    with pytest.raises(actions.ActionRefused, match="a try reads, changes nothing"):
        replaced.try_on(hub, M(hub, "lee"), source, pump(hub), {})


def test_the_editor_tries_it_and_keeps_what_was_written(tmp_path, mods, monkeypatch):  # noqa: F811
    hub = seen(monkeypatch, python_module(tmp_path, mods))
    ref = pump(hub)
    form = {"id": "pump.hello", "record": "Pump", "title": "Greet a pump", "params": json.dumps(TO),
            "output": json.dumps(PY["output"]), "reads": "name", "code": PY["code"], "try_ref": ref, "try_params": "{}"}
    code, _, body = App(hub, dev=True).handle("POST", "/actions/try", {"cookie": "nova_as=lee", "sec-fetch-site": "same-origin", "content-type": "application/x-www-form-urlencoded"},
                                              urlencode(form).encode())
    page = html.unescape(body.decode())
    assert code == 200 and "Nothing was changed." in page and '{"said": "ours"}' in page, page[-3000:]


def test_a_try_is_given_only_a_record_its_trier_may_open(tmp_path, mods):  # noqa: F811
    hub = python_module(tmp_path, mods)   # (no list lets lee open a pump)
    with pytest.raises(Invalid, match="you may open"):
        replaced.try_on(hub, M(hub, "lee"), remarks.dumps(PY), pump(hub), {})


def test_a_workflow_s_page_no_longer_says_what_the_module_s_did(tmp_path, mods):  # noqa: F811
    hub = python_module(tmp_path, mods, code=GREET.replace("actor):\n", 'actor):\n    """Greet as the module does."""\n') + TABLES)
    assert "Greet as the module does" in get(hub, "/workflows/pump-greet")
    stand_in(hub, remarks.dumps(PY))
    assert "Greet as the module does" not in get(hub, "/workflows/pump-greet")


# ------------------------------------------------------------------------------------------ the module moves on
def newer(hub, mods, version, code=GREET + TABLES, flow=FLOW):  # noqa: F811
    """The module pump as its ``version``, written over the one that is there."""
    d = _pump(mods, version)
    (d / "pack.py").write_text(code.format(mid="pump"))
    (d / "workflows").mkdir(exist_ok=True)
    (d / "workflows" / f"{flow['id']}.json").write_text(remarks.dumps(flow))


GREETING = TABLES.replace('"type": "json"}}]', '"type": "json"}}, {{"name": "greeting", "type": "string"}}]')
PASSES = json.loads(json.dumps(FLOW))
PASSES["start"]["do"][0]["params"] = {"greeting": "hi"}


def test_an_upgrade_that_passes_more_than_the_version_takes_goes_in_and_says_so(tmp_path, mods):  # noqa: F811
    hub = python_module(tmp_path, mods)
    stand_in(hub, remarks.dumps(PY))
    newer(hub, mods, "3", GREET + GREETING, PASSES)
    review = get(hub, "/modules/pump", "kai")
    assert "Your version of pump.hello no longer fits" in review and "passes greeting" in review, re.sub("<[^>]+>", " ", review)[-2500:]
    _put_in(hub, "pump")
    assert hub.module_version("pump") == "3" and hub.action("pump.hello")[1]["module"] == ""
    assert "passes greeting" in get(hub, "/actions/pump.hello")


def test_a_version_goes_with_the_action_and_comes_back_with_it(tmp_path, mods):  # noqa: F811
    hub = python_module(tmp_path, mods)
    stand_in(hub, remarks.dumps(PY))
    newer(hub, mods, "3", "", {**FLOW, "start": {"to": "done"}})
    assert "Your version of pump.hello goes with it" in get(hub, "/modules/pump", "kai")
    _put_in(hub, "pump")
    assert [v["status"] for v in hub.action_versions("pump.hello")] == ["retired"]
    newer(hub, mods, "4")
    _put_in(hub, "pump")
    assert hub.action("pump.hello")[1]["module"] == "" and 'return {"output": {"said": "ours"}}' in hub.action("pump.hello")[0].code
    assert said(greeted(hub)[1]) == "ours"


def test_a_version_goes_with_a_module_removed_and_comes_back_when_it_is_installed_again(tmp_path, mods):  # noqa: F811
    hub = python_module(tmp_path, mods)
    stand_in(hub, remarks.dumps(PY))
    remove_module(hub, M(hub, "lee"), "pump")
    assert [v["status"] for v in hub.action_versions("pump.hello")] == ["retired"]
    assert any("took this action away" in p for p in refused(hub, remarks.dumps(PY)))
    _put_in(hub, "pump")
    assert hub.action("pump.hello")[1]["module"] == ""


def test_an_action_moved_into_files_keeps_the_organization_s_version_in_force(tmp_path, mods):  # noqa: F811
    hub = python_module(tmp_path, mods)
    stand_in(hub, remarks.dumps(PY))
    d = mods / "pump"
    newer(hub, mods, "3", "")
    (d / "actions").mkdir(exist_ok=True)
    (d / "actions" / "hello.json").write_text(remarks.dumps({k: v for k, v in PY.items() if k != "code"}))
    (d / "actions" / "hello.py").write_text('def run(input):\n    return {"output": {"said": "from files"}}\n')
    assert hub.module_plan("pump")["clashes"] == []
    _put_in(hub, "pump")
    assert '"ours"' in hub.action("pump.hello")[0].code and hub.action("pump.hello")[1]["module"] == ""
    assert [v["module"] for v in hub.action_versions("pump.hello") if v["status"] == "proposed"] == ["pump"]
    assert said(greeted(hub)[1]) == "ours"


def test_an_upgrade_that_no_longer_passes_what_the_version_needs_says_the_step_would_fail(tmp_path, mods):  # noqa: F811
    hub = python_module(tmp_path, mods, flow=PASSES, code=GREET + GREETING)
    needs = [*TO, {"name": "greeting", "type": "string", "required": True}]
    stand_in(hub, remarks.dumps({**PY, "params": needs}))
    newer(hub, mods, "3")
    review = get(hub, "/modules/pump", "kai")
    assert "does not pass greeting, which yours needs" in review and "is no longer given" in review

MORE = TABLES.replace('"type": "string"}}]}}', '"type": "string"}}, {{"name": "more", "type": "string"}}]}}')
READS = json.loads(json.dumps(FLOW))
READS["start"]["do"].append({"id": "again", "title": "Again", "action": "pump.hello", "params": {"to": "greet.more"}})


@pytest.mark.parametrize("shut", [False, True])
def test_a_step_that_reads_what_the_version_does_not_give_is_named_or_counted(tmp_path, mods, monkeypatch, shut):  # noqa: F811
    hub = python_module(tmp_path, mods)
    stand_in(hub, remarks.dumps(PY))
    newer(hub, mods, "3", GREET + MORE, READS)
    if shut:
        monkeypatch.setattr(hub, "definition_shut", lambda actor, kind, did: True)
    review = get(hub, "/modules/pump", "kai")
    assert ("reads more, which yours does not give" in review) is not shut
    assert ("1 workflow you may not open" in review) is shut


def test_a_version_that_waits_is_closed_when_its_module_is_removed(tmp_path, mods):  # noqa: F811
    hub = python_module(tmp_path, mods)
    hub.propose_action(M(hub, "lee"), remarks.dumps(PY), "ours")
    remove_module(hub, M(hub, "lee"), "pump")
    assert [v["status"] for v in hub.action_versions("pump.hello")] == ["withdrawn"]


def test_a_version_of_an_action_now_in_files_goes_and_comes_back_too(tmp_path, mods):  # noqa: F811
    hub = python_module(tmp_path, mods)
    stand_in(hub, remarks.dumps(PY))
    d = mods / "pump"
    for version in ("3", "4"):   # the move, and a version after it: neither clashes
        newer(hub, mods, version, "")
        (d / "actions").mkdir(exist_ok=True)
        (d / "actions" / "hello.json").write_text(remarks.dumps({k: v for k, v in PY.items() if k != "code"}))
        (d / "actions" / "hello.py").write_text(f'def run(input):\n    return {{"output": {{"said": "files {version}"}}}}\n')
        assert hub.module_plan("pump")["clashes"] == []
        _put_in(hub, "pump")
    remove_module(hub, M(hub, "lee"), "pump")
    assert not hub.db.action_versions.exists({"action_id": "pump.hello", "status": {"$in": ["active", "proposed"]}})
    _put_in(hub, "pump")
    assert '"ours"' in hub.action("pump.hello")[0].code and hub.action("pump.hello")[1]["module"] == ""
    assert hub.verify()["problems"] == []


def test_a_version_that_came_back_is_as_approved_to_nova_s_own_check(tmp_path, mods):  # noqa: F811
    hub = python_module(tmp_path, mods)
    stand_in(hub, remarks.dumps(PY))
    remove_module(hub, M(hub, "lee"), "pump")
    _put_in(hub, "pump")
    assert hub.verify()["problems"] == [] and said(greeted(hub)[1]) == "ours"


def test_who_approves_the_module_again_reads_that_the_version_comes_back_and_where_it_no_longer_fits(tmp_path, mods):  # noqa: F811
    hub = python_module(tmp_path, mods)
    stand_in(hub, remarks.dumps(PY))
    remove_module(hub, M(hub, "lee"), "pump")
    assert "Your version of pump.hello comes back in force</b> with this version" in get(hub, "/modules/pump", "kai")
    assert "no longer fits" not in get(hub, "/modules/pump", "kai")
    newer(hub, mods, "3", GREET + GREETING, PASSES)
    review = get(hub, "/modules/pump", "kai")
    assert "comes back in force</b> with this version" in review and "passes greeting" in review, re.sub("<[^>]+>", " ", review)[-2500:]


def test_a_version_whose_stored_text_has_changed_since_does_not_come_back(tmp_path, mods):  # noqa: F811
    hub = python_module(tmp_path, mods)
    stand_in(hub, remarks.dumps(PY))
    remove_module(hub, M(hub, "lee"), "pump")
    row = hub.db.action_versions.get("pump.hello@1")
    hub.db.action_versions.update({"_id": row["_id"]}, {"$set": {"source": row["source"].replace("ours", "altered")}})
    assert "Your version of pump.hello does not come back</b>" in get(hub, "/modules/pump", "kai")
    _put_in(hub, "pump")
    assert not hub.db.action_versions.exists({"action_id": "pump.hello", "status": "active"})
    assert said(greeted(hub)[1]) != "altered"
    assert "did not come back with the module" in get(hub, "/actions/pump.hello")
    stand_in(hub, remarks.dumps(PY))   # (and it can be written again)
    assert said(greeted(hub)[1]) == "ours" and "did not come back" not in get(hub, "/actions/pump.hello")


def test_a_replaced_action_stands_once_in_the_list_beside_the_page(tmp_path, mods):  # noqa: F811
    hub = python_module(tmp_path, mods)
    assert get(hub, "/actions/pump.hello").count('<li><a href="/actions/pump.hello"') == 1
    stand_in(hub, remarks.dumps(PY))
    assert get(hub, "/actions/pump.hello").count('<li><a href="/actions/pump.hello"') == 1


# ------------------------------------------------------------------------------------------ back to the default, under way
FETCHES = """def run(input, nova):
    got = nova.fetch('topics')
    if nova.kept() is None:
        nova.keep(1)
        nova.later(5, "once more")
        return {}
    return {'output': {'said': 'ours ' + got['text']}}
"""


def fetching_under_way(tmp_path, mods, site, goes: bool):  # noqa: F811
    """A run under way on the organization's version, which fetches; then the module's own put back. ``goes``: its action has
    fetched once and goes on; else it comes after a person's task, and has not run."""
    hub = python_module(tmp_path, mods, flow=FLOW if goes else waiting())
    if not goes:
        set_access(hub, "pump-greet", exits={"on": ["kit-lead"]}, by="lee", approved_by="kai")
    version = remarks.dumps({**PY, "goes_on": True, "fetches": [place(site.url, "/topics")], "code": FETCHES})
    stand_in(hub, version)
    asked = hub.propose_internet_asked(M(hub, "lee"), "fetch:pump.hello:topics")
    hub.approve_policy(M(hub, "kai"), "internet", asked["key"], asked["version"])
    run = greeted(hub)[1]
    hub.retire(M(hub, "lee"), "action", "pump.hello", "back to the default")
    hub.approve_retirement(M(hub, "kai"), "action", "pump.hello")
    return hub, run


def test_work_under_way_goes_on_and_fetches_with_the_version_it_began_with(tmp_path, mods, site):  # noqa: F811
    hub, run = fetching_under_way(tmp_path, mods, site, goes=True)
    assert run["steps"]["greet"]["state"] == "waiting" and len(site.hits) == 1, run["steps"]["greet"]
    assert hub.action_fetches("pump.hello")   # (so what it read is still held as words from strangers)
    hub.engine.tick(hub.engine.instant() + timedelta(minutes=6))
    run = hub.engine.run(run["id"])
    assert run["steps"]["greet"]["state"] == "done", run["steps"]["greet"]
    assert said(run) == "ours " + site.said and len(site.hits) == 2
    assert not hub.action_fetches("pump.hello") and hub.places_asked() == []


def test_a_step_not_yet_run_fetches_too_and_a_place_can_still_be_stopped(tmp_path, mods, site):  # noqa: F811
    hub, run = fetching_under_way(tmp_path, mods, site, goes=False)
    assert [(x["name"], x["state"]) for x in hub.places_asked()] == [("fetch:pump.hello:topics", "approved")]
    stop = hub.propose_internet_asked(M(hub, "lee"), "fetch:pump.hello:topics", drop=True)
    hub.approve_policy(M(hub, "kai"), "internet", stop["key"], stop["version"])
    run = finish(hub, run)
    assert site.hits == [] and run["steps"]["greet"]["state"] != "waiting"


def test_what_an_approver_compares_leaves_out_only_what_is_said_twice():
    from nova import remarks
    from nova.web.action_pages import _comparable
    short = {"id": "a", "writes": {"create": {"Note": ["text"]}}}
    long = {**short, "params": [], "refuses": False, "writes": {**short["writes"], "set": []}}
    then, now = _comparable(remarks.dumps(short), remarks.dumps(long))
    assert then == now
    then, now = _comparable(remarks.dumps(short), remarks.dumps({**long, "writes": {"create": {"Note": ["text"], "Report": []}}}))
    assert '"Report"' in now and '"Report"' not in then   # one more type it may make, with no field of it named
