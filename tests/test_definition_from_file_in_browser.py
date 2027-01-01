"""A person in headless Chrome chooses a workflow's file on the editor, and the diagram is drawn from it."""
import json

import pytest

from test_action_from_file_in_browser import choose, opened
from test_definition_from_file import WORKFLOW
from test_agent_skills import yard  # noqa: F401 - yard: a fixture

pytestmark = pytest.mark.integration   # a browser


def test_a_workflows_file_fills_the_diagram_and_proposes_nothing(yard, tmp_path):  # noqa: F811
    (tmp_path / "buoy-check.json").write_text(json.dumps(WORKFLOW, indent=2))
    with opened(yard, "/workflows/new", who="una") as page:
        choose(page, ".from-file input[type=file]", [str(tmp_path / "buoy-check.json")])
        page.until("document.querySelectorAll('#wf-canvas .ng-node').length > 1")
        said = page.run("document.getElementById('wf-canvas').textContent")
        assert "Open" in said and "Done" in said and yard.versions("buoy-check") == []
