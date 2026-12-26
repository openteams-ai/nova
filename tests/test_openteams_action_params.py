"""Every action the OpenTeams overlay's scripts give declares its parameters (issue #28), so the workflow editor draws a
typed form for it and a step is checked against it, and the overlay's own workflows pass that check."""

import json
from pathlib import Path
from types import SimpleNamespace

from nova import pack as packmod

OVERLAY = str(Path(__file__).resolve().parents[1] / "overlays" / "openteams")
EXPECTED = {
    "openteams.sbir-open-batch": [], "openteams.sbir-load-export": [], "openteams.sbir-stop-collecting": [],
    "openteams.sbir-write-draft": ["title", "body", "assessments", "gaps", "agent", "by_kind", "outside"],
    "openteams.sbir-keep-review": ["title", "body", "assessments", "gaps", "agent", "person", "outside", "blank"],
    "openteams.sbir-fill-document": ["fields", "rows", "gaps", "notes", "figures", "left_blank", "by", "agent", "by_kind", "outside"],
    "openteams.sbir-accept-batch": ["by"], "openteams.sbir-use-template": ["template", "strict"],
    "openteams.sbir-new-template": ["start_from"], "openteams.sbir-tell": ["ref", "managers", "reason", "answer"],
    "openteams.sbir-write-summary": ["how", "by", "reason"],
    "openteams.sbir-pick-research": [], "openteams.sbir-write-research": ["overview", "gaps", "agent", "by_kind", "outside"],
    "openteams.sbir-check-dossier": [], "openteams.sbir-without-dossier": [],
    "openteams.sbir-write-dossier": ["argument", "risks", "contradictions", "decisions", "agent", "by_kind", "comment", "outside"],
    "openteams.sbir-write-profile": ["profile", "gaps", "agent", "by_kind", "outside"],
    "openteams.sbir-supersede-profile": ["by"],
    "openteams.sbir-pick-research": [],
    "openteams.sbir-write-research": ["overview", "gaps", "agent", "by_kind", "outside"],
    "openteams.sbir-write-table": ["record", "file", "field", "columns", "key", "key_extra", "place", "heading", "size", "make"],
    "openteams.sbir-read-assignees": ["record", "file", "field", "column", "group", "key", "key_extra", "title", "none", "missing",
                                      "refusal"],
    "openteams.sbir-start-scoring": ["again", "after_changes"], "openteams.sbir-scoring-next": [], "openteams.sbir-leave-suggestions": [],
    "openteams.sbir-pick-changes": [], "openteams.sbir-save-changes": ["changes", "done", "agent", "by_kind", "outside"],
    "openteams.sbir-save-score": ["score", "why", "passages", "suggestions", "agent", "by_kind", "outside"],
}


def test_every_action_of_the_overlay_declares_its_parameters():
    pack = packmod.load(OVERLAY)
    own = {a for a in pack.actions if a.startswith("openteams.")}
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


def test_the_overlay_s_own_workflows_give_only_the_parameters_declared():
    """Each openteams.sbir-* automation of the overlay's workflows: a name the action does not have, one it needs and is
    not given, or a literal of the wrong type, is a problem named by its step."""
    pack = packmod.load(OVERLAY)
    seen, problems = 0, []
    for path in sorted(Path(OVERLAY, "workflows").glob("*.json")):
        for node in _steps(json.loads(path.read_text())):
            if node["action"].startswith("openteams."):
                seen += 1
                step = SimpleNamespace(action=node["action"], params=node.get("params") or {})
                problems += pack._param_problems(step, path.name)
    assert seen >= 25 and problems == []
