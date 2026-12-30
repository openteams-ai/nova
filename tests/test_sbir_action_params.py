"""Every action the SBIR module gives declares its parameters (issue #28), so the workflow editor draws a
typed form for it and a step is checked against it, and the module's own workflows pass that check."""

import json
from pathlib import Path
from types import SimpleNamespace

from builders.sbir import ORG
from nova import pack as packmod

MODULE = Path(__file__).resolve().parents[1] / "modules" / "sbir"
EXPECTED = {
    "sbir.open-batch": [], "sbir.load-export": [], "sbir.stop-collecting": [],
    "sbir.write-draft": ["title", "body", "assessments", "gaps", "agent", "by_kind", "outside"],
    "sbir.keep-review": ["title", "body", "assessments", "gaps", "agent", "person", "outside", "blank"],
    "sbir.fill-document": ["fields", "rows", "gaps", "notes", "figures", "left_blank", "by", "agent", "by_kind", "outside"],
    "sbir.accept-batch": ["by"], "sbir.use-template": ["template", "strict"],
    "sbir.new-template": ["start_from"], "sbir.tell": ["ref", "managers", "reason", "answer"],
    "sbir.write-summary": ["how", "by", "reason"],
    "sbir.pick-research": [], "sbir.write-research": ["overview", "gaps", "agent", "by_kind", "outside"],
    "sbir.check-dossier": [], "sbir.without-dossier": [],
    "sbir.write-dossier": ["argument", "risks", "contradictions", "decisions", "agent", "by_kind", "comment", "outside"],
    "sbir.write-profile": ["profile", "gaps", "agent", "by_kind", "outside"],
    "sbir.supersede-profile": ["by"],
    "sbir.pick-research": [],
    "sbir.write-research": ["overview", "gaps", "agent", "by_kind", "outside"],
    "sbir.write-table": ["record", "file", "field", "columns", "key", "key_extra", "place", "heading", "size", "make"],
    "sbir.read-assignees": ["record", "file", "field", "column", "group", "key", "key_extra", "title", "none", "missing",
                                      "refusal"],
    "sbir.start-scoring": ["again", "after_changes", "strict"], "sbir.scoring-next": [], "sbir.leave-suggestions": [],
    "sbir.pick-changes": ["asked_again"], "sbir.close-fill": [], "sbir.save-changes": ["changes", "done", "agent", "by_kind", "outside"],
    "sbir.save-score": ["score", "why", "passages", "suggestions", "agent", "by_kind", "outside"],
}


def test_every_action_of_the_module_declares_its_parameters():
    pack = packmod.load(str(ORG))
    own = {a for a in pack.actions if a.startswith("sbir.")}
    assert own == set(EXPECTED)
    for action in sorted(own):
        specs, _ = pack.action_param_specs(action)
        assert specs is not None, f"{action} declares no parameters (an action that takes none declares [])"
        assert [s["name"] for s in specs] == EXPECTED[action], action


def _steps(node):
    """Every automation of a workflow's JSON that names an action, with its params."""
    if isinstance(node, dict):
        if isinstance(node.get("action"), str):
            yield node
        for v in node.values():
            yield from _steps(v)
    elif isinstance(node, list):
        for v in node:
            yield from _steps(v)


def test_the_module_s_own_workflows_give_only_the_parameters_declared():
    """Each sbir.* automation of the module's workflows: a name the action does not have, one it needs and is
    not given, or a literal of the wrong type, is a problem named by its step."""
    pack = packmod.load(str(ORG))
    seen, problems = 0, []
    for path in sorted((MODULE / "workflows").glob("*.json")):
        for node in _steps(json.loads(path.read_text())):
            if node["action"].startswith("sbir."):
                seen += 1
                step = SimpleNamespace(action=node["action"], params=node.get("params") or {})
                problems += pack._param_problems(step, path.name)
    assert seen >= 25 and problems == []


def test_the_code_shown_for_each_action_of_the_module_is_the_function_that_does_the_work():
    pack = packmod.load(str(ORG))
    for action in sorted(a for a in pack.actions if a.startswith("sbir.")):
        code = packmod.code_of(pack.actions[action])
        assert code and "getattr(getattr(lib" not in code and code.startswith(("def ", "@")), action
