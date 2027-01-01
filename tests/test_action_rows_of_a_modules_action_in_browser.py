"""The rows on the editor of a version of a module's action, whose parameters may be of the kinds only a module declares."""
import pytest

from test_action_from_file_in_browser import opened
from test_action_rows_in_browser import ROWS, change, click, text
from test_module_actions import hub  # noqa: F401 - hub is a fixture
from test_module_kept import mods  # noqa: F401 - mods is a fixture

pytestmark = pytest.mark.integration   # a browser


def test_a_parameter_of_a_version_of_a_modules_action_may_be_one_record(hub):
    with opened(hub, "/actions/pump.hello/edit", who="lee") as page:
        params = ROWS % "params"
        click(page, "[data-rows=params] [data-add]")
        change(page, f"{params} input[type=text]", "n.value = 'which'")
        change(page, f"{params} select[data-plain]", "n.value = 'record'")
        change(page, f"{params} select[multiple]", "[...n.options].forEach((o) => { o.selected = o.value === 'Pump'; })")
        assert text(page, "params")[-1] == {"name": "which", "type": "record", "of": "Pump"}
