"""Every action says what its parameters are (#28, phase A1): the core's in ``engine.CORE_ACTION_PARAMS``, a module's in
a literal ``ACTION_PARAMS`` in its pack.py (read with ``ast``, never run), and a workflow is checked against them when it
is written: an unknown or missing parameter, or a literal of the wrong type, is refused; a ``{{...}}`` passes."""
import json
from pathlib import Path

import pytest

from nova import engine as engmod
from nova import fields
from nova import pack as packmod
from nova import workflows as wfmod
from nova.web_access import check_action_params, read_action_params
from conftest import notices_told
from test_core_is_neutral import yard  # noqa: F401 - the boatyard, built once


def _flow(action, params):
    return json.dumps({"id": "yard-act", "title": "Act", "record": "Job",
                       "start": {"label": "Go", "do": [{"id": "go", "action": action, "params": params}]}})


def _refused(hub, action, params):
    with pytest.raises(wfmod.DefinitionError) as e:
        hub.check_workflow(_flow(action, params))
    return " | ".join(e.value.problems)


# ---------------------------------------------------------------------------------------------------- the core's table
def test_every_core_action_declares_its_parameters_and_its_words():
    assert set(engmod.CORE_ACTIONS) == set(engmod.CORE_ACTION_PARAMS)   # a stale entry fails too
    assert set(engmod.CORE_ACTIONS) == set(engmod.CORE_ACTION_WORDS)
    assert {"notice.send", "record.child"} <= set(engmod.CORE_ACTION_PARAMS)
    assert not [a for a in engmod.CORE_ACTIONS if a.startswith("own.")]  # own. is for what people write in the web
    for action, specs in engmod.CORE_ACTION_PARAMS.items():
        assert [p for s in specs for p in fields.check_param_spec(s)] == [], action
        names = [s["name"] for s in specs]
        assert len(names) == len(set(names)), action


def test_parameter_only_types_are_read_and_others_are_refused():
    for t in ("object", "ref", "json", "string", "choice"):
        spec = {"name": "x", "type": t, **({"choices": ["a"]} if t == "choice" else {})}
        assert fields.check_param_spec(spec) == [], t
    assert "unknown type" in fields.check_param_spec({"name": "x", "type": "table"})[0]
    assert fields.check_param_spec({"name": "Bad name"})
    assert fields.check_param_spec("to")  # not a table at all
    assert fields.check_param_spec({"name": "x", "type": "ref", "choices": ["a"]})
    # the parameter-only types are not a record's field types
    assert "object" not in fields.TYPES and fields.check_spec({"name": "x", "type": "object"})


def test_a_literal_is_judged_by_its_type_and_a_placeholder_passes():
    ob, ref = {"name": "set", "type": "object"}, {"name": "ref", "type": "ref"}
    assert fields.param_literal_problem(ob, {"a": 1}) is None
    assert "table" in fields.param_literal_problem(ob, "a = 1")
    assert fields.param_literal_problem(ob, "{{record}}") is None
    assert fields.param_literal_problem(ref, "Job/12") is None
    assert fields.param_literal_problem(ref, "{{run.record}}") is None
    assert "reference" in fields.param_literal_problem(ref, "not a reference")
    assert "true or false" in fields.param_literal_problem({"name": "b", "type": "boolean"}, "yes")
    assert "one of" in fields.param_literal_problem({"name": "c", "type": "choice", "choices": ["a", "b"]}, "c")
    assert fields.param_literal_problem({"name": "j", "type": "json"}, [1, {"a": 2}]) is None


# ---------------------------------------------------------------------------------------------------- a workflow's steps
def test_a_workflow_with_an_unknown_missing_or_wrongly_typed_parameter_is_refused(yard):  # noqa: F811
    hub, _ = yard
    assert "no parameter 'colour'" in _refused(hub, "record.update", {"set": {}, "colour": "red"})
    assert "needs its parameter 'text'" in _refused(hub, "notice.send", {"to": "bo"})
    assert "set is a table" in _refused(hub, "record.update", {"set": "name = x"})
    assert "ref is a record's reference" in _refused(hub, "record.update", {"ref": "no slash"})
    assert "optional is true or false" in _refused(hub, "workflow.start", {"workflow": "w", "optional": "yes"})


def test_a_value_with_a_placeholder_and_a_well_typed_literal_pass(yard):  # noqa: F811
    hub, _ = yard
    assert hub.check_workflow(_flow("record.update", {"ref": "{{run.record}}", "set": "{{record.fields}}"})).id == "yard-act"
    assert hub.check_workflow(_flow("record.update", {"ref": "Job/7", "set": {"what": "{{record.what}}"}})).id == "yard-act"
    assert hub.check_workflow(_flow("notice.send", {"to": ["bo", "{{record.holder}}"], "text": "Hi"})).id == "yard-act"
    assert hub.check_workflow(_flow("context.set", {"anything": 1, "at": "all"})).id == "yard-act"  # context.set is open


def test_an_action_that_declares_nothing_is_not_checked(yard):  # noqa: F811
    hub, _ = yard
    hub.pack.actions["yard.odd"] = lambda *a: {}
    assert hub.check_workflow(_flow("yard.odd", {"whatever": 1})).id == "yard-act"


# ------------------------------------------------------------------------------------------------------ a module's table
DMS_LIKE = b'''
ACTIONS = {"x.one": None}
ACTION_PARAMS = {"x.one": [{"name": "to", "type": "string", "required": True}], "x.two": []}
OTHER = 1
'''


def test_a_table_is_read_from_the_bytes_without_running_them():
    got, built = read_action_params({"pack.py": DMS_LIKE})
    assert got["x.one"][0]["name"] == "to" and built is False
    assert read_action_params({}) == ({}, False)
    assert read_action_params({"pack.py": b"ACTION_PARAMS = dict(a=1)"}) == ({}, True)  # built in code: not read
    assert read_action_params({"pack.py": b"ACTION_PARAMS = ("}) == ({}, True)  # does not parse
    assert read_action_params({"pack.py": b"ACTIONS = {}"}) == ({}, False)


def test_dms_declares_its_actions_and_they_are_merged(hub):
    dms = packmod.load_module("dms")
    assert {"dms.notify", "dms.make-package"} <= set(dms.action_params)
    assert set(dms.action_params) <= set(dms.actions)
    mine = packmod.forked(hub.pack)
    packmod.add_module(mine, dms)
    assert mine.action_params["dms.notify"] is dms.action_params["dms.notify"]
    specs, is_open = mine.action_param_specs("dms.notify")
    assert [s["name"] for s in specs][:2] == ["to", "text"] and not is_open
    packmod.remove_module(mine, dms)
    assert "dms.notify" not in mine.action_params


def test_every_action_a_shipped_module_offers_declares_its_parameters_so_the_editor_shows_a_form():
    """#28: an action with no declaration falls back to a JSON box in the workflow editor. An action that takes nothing
    declares an empty list (that is "none", unlike a missing entry)."""
    root = Path(packmod.__file__).resolve().parent.parent
    folders = sorted(p for p in (root / "modules").iterdir() if (p / "pack.py").is_file())
    assert folders, "no shipped module found"
    for folder in folders:
        part = packmod.load_module(folder.name)
        undeclared = sorted(set(part.actions) - set(part.action_params))
        assert undeclared == [], f"{folder.name}: no declared parameters for {', '.join(undeclared)}"
        assert all(isinstance(v, list) for v in part.action_params.values())


def test_a_module_may_declare_only_its_own_actions(hub):
    theirs = packmod.load_module("dms")
    theirs.action_params = {**theirs.action_params, "message.send": []}  # one of the core's
    with pytest.raises(ValueError, match="module dms: ACTION_PARAMS names message.send"):
        packmod.add_module(packmod.forked(hub.pack), theirs)
    theirs.action_params = {"dms.notify": []}
    mine = packmod.forked(hub.pack)
    mine.actions = {"yard.other": lambda *a: None}
    check_action_params({"yard.other": []}, set(mine.actions), "x")  # its own: fine
    with pytest.raises(ValueError, match="names yard.other"):  # another part's
        check_action_params({"yard.other": []}, {"dms.notify"}, "module dms")


def test_a_module_whose_code_is_not_run_still_cannot_declare_a_core_action():
    with pytest.raises(ValueError, match="ACTION_PARAMS names message.send"):
        check_action_params({"message.send": []}, None, "module x")  # its own actions are not known: the core's are
    check_action_params({"x.one": []}, None, "module x")


def test_own_is_reserved_for_what_people_write(hub):
    with pytest.raises(ValueError, match="ACTION_PARAMS names own.flag"):
        check_action_params({"own.flag": []}, {"own.flag"}, "module x")
    theirs = packmod.load_module("dms")
    theirs.actions = {**theirs.actions, "own.sneaky": lambda *a: None}
    with pytest.raises(ValueError, match="own is reserved"):
        packmod.add_module(packmod.forked(hub.pack), theirs)
    renamed = packmod.load_module("dms")
    renamed.id = "own"
    with pytest.raises(ValueError, match="own is reserved"):
        packmod.add_module(packmod.forked(hub.pack), renamed)


def test_a_table_whose_parameters_do_not_read_is_refused():
    with pytest.raises(ValueError, match="unknown type 'table'"):
        check_action_params({"x.one": [{"name": "a", "type": "table"}]}, {"x.one"}, "module x")
    with pytest.raises(ValueError, match="a list of parameters"):
        check_action_params({"x.one": {"a": 1}}, {"x.one"}, "module x")
    with pytest.raises(ValueError, match="parameter 'a' twice"):
        check_action_params({"x.one": [{"name": "a"}, {"name": "a"}]}, {"x.one"}, "module x")


def test_a_remark_is_no_parameter_and_a_list_may_say_the_body_s_lines(yard):  # noqa: F811
    hub, _ = yard
    flow = _flow("notice.send", {"to": "bo", "text": "Hi", "remark": "a note to whoever reads this"})
    assert hub.check_workflow(flow).id == "yard-act"
    assert fields.param_literal_problem(
        {p["name"]: p for p in engmod.CORE_ACTION_PARAMS["message.send"]}["body"], ["line one", "line two"]) is None
    assert fields.param_literal_problem({"name": "to", "type": "json"}, ["readers", "keeper"]) is None  # one or a list


def test_a_workflow_s_on_cancel_steps_are_checked_like_its_other_steps(yard):  # noqa: F811
    hub, _ = yard
    src = json.loads(_flow("notice.send", {"to": "bo", "text": "Hi"}))
    src["on_cancel"] = [{"id": "cancelled", "action": "notice.send", "params": {"to": "bo"}}]
    with pytest.raises(wfmod.DefinitionError) as e:
        hub.check_workflow(json.dumps(src))
    assert any("on_cancel cancelled" in p and "needs its parameter 'text'" in p for p in e.value.problems), e.value.problems


def test_a_ref_may_be_a_reference_table_and_a_parameter_s_words_say_parameter():
    ref = {"name": "ref", "type": "ref"}
    assert fields.param_literal_problem(ref, {"reference": "Job/7"}) is None
    assert fields.param_literal_problem(ref, {"other": 1})
    assert fields.param_literal_problem(ref, {"reference": "nonsense"})   # judged as the same text is
    assert fields.param_literal_problem(ref, {"reference": 5})
    assert fields.param_literal_problem(ref, {"reference": ""}) is None   # as the empty text is
    assert all(p.startswith("parameter ") for p in fields.check_param_spec({"name": "Bad", "type": "object"}))
    assert all(p.startswith("parameter ") for p in fields.check_param_spec({"name": "Bad", "type": "string"}))


def test_approving_a_skill_answers_only_for_the_problems_it_brings_to_the_workflows_that_use_it(yard, monkeypatch):  # noqa: F811
    from nova.hub import Invalid
    hub, _ = yard
    una, finn = hub.member("una"), hub.member("finn")
    src = hub.skill("job-estimate").source
    asked = []

    def stored_workflow_checks(source, approving=False, **kw):  # a stored workflow with a problem the change did not make
        asked.append(1)
        raise wfmod.DefinitionError(["a stray parameter it already had"] + (["and one the change made"] if len(asked) > 1 and new else []))
    monkeypatch.setattr(hub, "check_workflow", stored_workflow_checks)
    new = False
    v = hub.propose("skill", una, src.replace("Do not promise a date.", "Say when it may start."), "wording")["version"]
    assert hub.approve(finn, "skill", "job-estimate", v)["version"] == v   # what was already wrong is not this change's to answer for
    assert len(asked) >= 2   # it was asked before and after
    new, asked[:] = True, []
    v = hub.propose("skill", una, src.replace("Do not promise a date.", "Give a date."), "wording")["version"]
    with pytest.raises(Invalid) as e:
        hub.approve(finn, "skill", "job-estimate", v)
    assert e.value.problems and all("and one the change made" in p for p in e.value.problems), e.value.problems


def test_a_notice_reads_a_reference_table_as_the_record_it_names(yard):  # noqa: F811
    from test_list_fixes import _a_crew_chore
    hub, ids = yard
    run = _a_crew_chore(hub, ids)
    ref = run["record"]
    for how, value in (("text", ref), ("table", {"reference": ref})):
        out = engmod.CORE_ACTIONS["notice.send"](hub.engine, run, None, {"to": "member:bo", "text": f"Look {how}",
                                                 "link": value, "about": value}, hub.member("mel"))
        (item,) = notices_told(hub, {"_id": out["notices"][0]}, who="bo")
        assert item["output"]["visit"] == ref and item["output"]["about"] == ref, (how, item["output"])


def test_a_module_s_additions_answer_only_for_the_problems_they_bring_to_the_workflows_that_use_them(yard, monkeypatch):  # noqa: F811
    import types
    from nova.hub import Invalid
    hub, _ = yard
    una = hub.member("una")
    asked, state = [], {"new": False}

    def stored_workflow_checks(source, approving=False, **kw):  # a stored workflow with a problem the module did not make
        asked.append(1)
        raise wfmod.DefinitionError(["a stray parameter it already had"] + (["and one the module made"] if state["new"] and len(asked) > 1 else []))
    monkeypatch.setattr(hub, "check_workflow", stored_workflow_checks)
    monkeypatch.setattr(hub, "_extended_source", lambda source, mid, fragment: source)
    monkeypatch.setattr(hub, "_check_source", lambda *a: None)
    monkeypatch.setattr(hub, "_put_version", lambda *a, **k: None)
    module = types.SimpleNamespace(id="extender", kind="module", extensions={("type", "Job"): "{}"})
    hub._install_extensions(una, module, 1)      # what was already wrong does not block the install
    assert len(asked) >= 2                       # it was asked before and after
    state["new"], asked[:] = True, []
    with pytest.raises(Invalid) as e:
        hub._install_extensions(una, module, 1)
    assert e.value.problems and all("and one the module made" in p for p in e.value.problems), e.value.problems
