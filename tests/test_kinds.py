"""Which kind of value fits which input (#597, phase 1): ``nova/kinds.py`` is one table for a block's inputs and an action's
parameters. A workflow that gives a title to a number is refused when it is proposed, not when it runs."""
import json
from pathlib import Path

import pytest

from nova import blocks as blockmod
from nova import kinds
from nova import pack as packmod
from nova import schema
from nova import workflows as wfmod
from nova.fields import PARAM_TYPES
from test_core_is_neutral import yard  # noqa: F401 - the boatyard, built once

ROOT = Path(__file__).resolve().parent.parent
TEXTS = {"string", "text", "markdown"}
RECORDS = {"reference", "ref"}
WRITTEN = {"string", "text", "markdown", "number", "decimal", "date", "datetime", "choice", "member", "reference", "ref", "words"}
# each input, and every kind of value it takes; any other pair is refused (``json``, any value, is judged when it runs)
TAKES = {
    "string": WRITTEN, "text": WRITTEN | {"object"},
    "number": {"number", "decimal"}, "decimal": {"number", "decimal"}, "boolean": {"boolean"},
    "date": {"date", "datetime", "words"}, "datetime": {"date", "datetime", "words"},
    "choice": {"choice", "words"}, "member": {"member", "words"},
    "reference": RECORDS | {"words"}, "ref": RECORDS | {"string", "words"},
    "list": {"list", "text", "markdown"}, "object": {"object"},
}


@pytest.mark.parametrize("wanted", sorted(TAKES))
def test_each_pair_of_kinds_is_allowed_or_refused_by_the_one_table(wanted):
    assert set(TAKES) == PARAM_TYPES - {"json", "record", "rows"} == set(kinds.FITS)   # no input type is left out of either list
    assert kinds.problem({"name": "x", "type": "rows"}, "{{a.b}}", {"type": "string", "choices": None, "empty": False})  # judged as an object
    assert kinds.VALUES == WRITTEN | {"boolean", "list", "object", "table", "attachment", "json"} == set(kinds.SAID)
    assert {v for v in kinds.VALUES if kinds.fits(v, wanted)} == TAKES[wanted] | {"json"}
    assert all(kinds.fits(v, "json") for v in kinds.VALUES)
    spec = {"name": "x", "type": wanted}
    for v in kinds.VALUES:
        said = kinds.problem(spec, "{{a.b}}", {"type": v, "choices": None, "empty": False})
        assert (said is None) == kinds.fits(v, wanted), v
        assert said is None or (said.startswith("x takes ") and kinds.SAID[v] in said)


def _type(**more):
    return schema.parse_all({"Task": json.dumps({"id": "Task", "label": "Task", "scheme": "s", "field": [
        {"name": "title", "type": "string", "required": True}, {"name": "due", "type": "date"},
        {"name": "size", "type": "number", "required": True}, {"name": "tags", "type": "choice", "list": True, "choices": ["a"]},
        {"name": "notes", "type": "string", "path": "notes.*"},
        {"name": "level", "type": "choice", "choices": ["low", "high", "worst"], "required": True}], **more})})["Task"]


READ = dict(inputs=[{"name": "why", "type": "text"}, {"name": "from", "type": "date", "default": "{{record.due}}"},
                    {"name": "n", "type": "number", "default": 2}],
            answers={"judge": [{"name": "outcome", "type": "choice", "choices": ["ok", "no"], "required": True},
                               {"name": "note", "type": "text", "required": True, "outcomes": ["no"]}], "act": None})


@pytest.mark.parametrize("path, kind, empty", [
    ("record.title", "string", False), ("record.due", "date", True), ("record.tags", "list", True), ("record.notes", "list", True), ("record.id", "string", False),
    ("input.why", "text", True), ("input.from", "date", True), ("input.n", "number", False),
    ("judge.outcome", "choice", False), ("judge.note", "text", False), ("judge.by", "member", False),
    ("run.record", "ref", False), ("run.today", "date", False), ("run.started_by", "member", False), ("run.before.due", "date", True)])
def test_what_a_placeholder_holds_is_read_from_what_the_workflow_and_the_type_say(path, kind, empty):
    got = kinds.given("{{" + path + "}}", rt=_type(), **READ)
    assert (got["type"], got["empty"]) == (kind, empty)


@pytest.mark.parametrize("value", ["plain", 4, ["a"], "{{act.anything}}", "{{record.nothing}}", "{{each.title}}", "{{run.subject}}",
                                   "{{judge.other}}"])
def test_what_can_not_be_told_is_not_judged(value):
    assert kinds.given(value, rt=_type(), **READ) is None
    assert kinds.problem({"name": "x", "type": "number"}, value, None) is None


def test_a_choice_must_allow_every_value_the_other_may_be():
    got = kinds.given("{{record.level}}", rt=_type(), **READ)
    spec = {"name": "level", "type": "choice", "choices": ["high", "low"]}
    assert kinds.problem(spec, "{{record.level}}", got) == \
        "level takes one of high, low, and {{record.level}} may also be worst"
    assert kinds.problem({**spec, "choices": ["worst", "high", "low", "none"]}, "{{record.level}}", got) is None
    assert kinds.problem({**spec, "choices": None, "choices_from": "input.x"}, "{{record.level}}", got) is None  # the run judges


def test_a_value_that_may_be_empty_is_refused_for_an_input_the_run_needs_unless_the_step_asks_first():
    got = kinds.given("{{record.due}}", rt=_type(), **READ)
    need = {"name": "day", "type": "date", "required": True}
    assert "may be empty" in kinds.problem(need, "{{record.due}}", got)
    assert "when: record.due != null" in kinds.problem(need, "{{record.due}}", got)
    assert kinds.problem(need, "{{record.due}}", got, when="record.due != null and record.size > 1") is None
    assert "may be empty" in kinds.problem(need, "{{record.due}}", got, when="record.size > 1")
    assert kinds.problem({**need, "required": False}, "{{record.due}}", got) is None
    assert kinds.problem({**need, "default": "2026-01-01"}, "{{record.due}}", got) is None
    assert kinds.problem(need, "{{record.due}}", got, checked=False) is None   # an action the run does not check says it itself


def test_every_workflow_that_ships_gives_its_blocks_and_actions_values_of_the_right_kind():
    """The modules', the base's, the overlays' and the test organizations' own, read from their files."""
    judged = 0
    for top in ("overlays", "tests/packs"):
        for folder in sorted((ROOT / top).iterdir()):
            if not (folder / "pack.json").exists():
                continue
            try:
                p = packmod.load(str(folder))
            except FileNotFoundError:   # one that stands on a module only its own test brings
                continue
            parts = p.all_parts()
            types = schema.parse_all({t: src for x in parts for t, src in x.type_sources.items()})
            found = {b.id: b for x in parts for b in map(blockmod.parse, x.block_sources.values())}
            for source in (src for x in parts for src in x.workflow_sources.values()):
                wf = wfmod.parse(source)
                assert kinds.problems(wf, rt=types.get(wf.record), skills=p.all_skills(), block_of=found.get,
                                      params_of=lambda a, p=p: p.action_param_specs(a)[0]) == [], wf.id
                known = dict(inputs=wf.inputs, rt=types.get(wf.record),
                             answers=kinds.answers(wf, block_of=found.get, skills=p.all_skills()))
                judged += sum(kinds.given(v, **known) is not None for s in wf.steps for v in (s.params or {}).values())
    assert judged > 400   # what the steps give really was told


# ------------------------------------------------------------------------------------ asked when a workflow is written
@pytest.fixture
def hub(yard):  # noqa: F811
    return yard[0]


CODE = "def run(input):\n    return {'ok': True}\n"


def _block(bid="yard-count", **field):
    return json.dumps({"id": bid, "title": "Count", "runtime": "python", "code": CODE,
                       "input": [{"name": "n", "type": "number", **field}], "output": [{"name": "ok", "type": "boolean"}]})


def _flow(params, *, block="yard-count", wid="yard-try", **step):
    return json.dumps({"id": wid, "title": "Try", "record": "Job",
                       "start": {"label": "Go", "do": [{"id": "count", "params": params, **({"block": block} if block else {}), **step}]}})


def _in_force(hub, source):
    out = hub.propose_block(hub.member("una"), source, "new")
    hub.approve_block(hub.member("finn"), out["block_id"], out["version"])


def _refused(hub, source):
    with pytest.raises(wfmod.DefinitionError) as e:
        hub.check_workflow(source)
    return e.value.problems


def test_a_title_given_to_a_number_is_refused_when_the_workflow_is_proposed(hub):
    _in_force(hub, _block())
    assert _refused(hub, _flow({"n": "{{record.what}}"})) == \
        ["step count: the block 'yard-count': n takes a number, and {{record.what}} is a short text"]
    assert _refused(hub, _flow({"n": "many"})) == ["step count: the block 'yard-count': N: 'many' is not a valid number"]
    assert hub.check_workflow(_flow({"n": 4}))
    # an action's parameters are judged by the same table
    said = _refused(hub, _flow({"set": {"what": "x"}, "ref": "{{record.asked}}"}, block=None, action="record.update"))
    assert said == ["step count: record.update: ref takes a record, and {{record.asked}} is a date"]


def test_a_type_that_would_give_a_block_in_use_the_wrong_kind_is_not_approved(hub):
    _in_force(hub, _block("yard-day", type="date"))
    source = _flow({"n": "{{record.asked}}"}, block="yard-day")
    v = hub.propose_workflow(hub.member("una"), source)["version"]
    hub.approve_workflow(hub.member("finn"), "yard-try", v)
    doc = json.loads(hub._def_row("type", "Job")["source"])
    next(f for f in doc["field"] if f["name"] == "asked")["type"] = "string"
    broken = hub.broken_by_text("type", "Job", json.dumps(doc))
    assert broken == ["Try: step count: the block 'yard-day': n takes a date, and {{record.asked}} is a short text"]


def test_a_workflow_already_in_force_is_read_and_runs_as_it_did(hub, monkeypatch):
    _in_force(hub, _block(required=False))
    source = _flow({"n": "{{record.what}}"})
    with monkeypatch.context() as before:   # approved by a Nova that did not judge it
        before.setattr(kinds, "problems", lambda *a, **kw: [])
        v = hub.propose_workflow(hub.member("una"), source)["version"]
        hub.approve_workflow(hub.member("finn"), "yard-try", v)
    assert hub.workflow("yard-try")[0].step("count").block == "yard-count"
    assert "yard-try" in [w["workflow"].id for w in hub.workflows()]
    assert hub.check_workflow(source, legacy=True)   # as an install or an upgrade reads what is in force
    assert "takes a number" in _refused(hub, source)[0]   # its next version is judged
