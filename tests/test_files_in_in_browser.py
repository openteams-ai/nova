"""Bring in files (#770), as a person does it: choose the files, read what the page says, propose, and another person approves."""
import base64
import os

import pytest

from conftest import M
from nova import specifications
from test_action_from_file_in_browser import choose, opened
from test_files_in import the_files
from test_web import server  # noqa: F401

pytestmark = pytest.mark.integration


def shot(page, name: str, width: int) -> None:
    """A picture of the page at this width, where NOVA_SHOTS names a folder for them."""
    page.call("Emulation.setDeviceMetricsOverride", width=width, height=1000, deviceScaleFactor=1, mobile=width < 600)
    assert page.run("document.documentElement.scrollWidth <= window.innerWidth + 1"), f"{name} is wider than {width}"
    if folder := os.environ.get("NOVA_SHOTS"):
        data = page.call("Page.captureScreenshot", format="png", captureBeyondViewport=True)["data"]
        with open(f"{folder}/{name}-{width}.png", "wb") as f:
            f.write(base64.b64decode(data))
    page.call("Emulation.clearDeviceMetricsOverride")


def test_a_set_of_files_is_chosen_read_proposed_and_approved(hub, tmp_path):
    paths = []
    for name, text in the_files(**{"crew.json": {"name": "Crew", "members": ["amara"]}}):
        (tmp_path / name).write_text(text)
        paths.append(str(tmp_path / name))
    with opened(hub, "/define/files", who="rana") as page:
        shot(page, "files-empty", 390)
        choose(page, "input[type=file]", paths)
        said = page.run("document.querySelector('.files-in').innerText")
        assert "Make this on its own page" in said and "loan-ok.py" in said and page.run("document.querySelector('.files-count').innerText") == "6 ready, 1 made elsewhere"
        assert hub.record_type("EquipmentLoan") is None and not hub.versions("equipment-loan")
        shot(page, "files-read", 1440)
        shot(page, "files-read", 390)
        page.press("button[value=propose]")
        assert "The change that is approved as one" in page.run("document.body.innerText")
        [row] = hub.db.workflow_versions.find({"status": "proposed"})
        tid = row["together"]
        page.go(f"/define/together/{tid}", who=M(hub, "amara")["id"])
        assert "Yard loans" in page.run("document.getElementById('specifications').innerText")
        shot(page, "files-approve", 1440)
        shot(page, "files-approve", 390)
        page.run("document.querySelector('#decide [name=_sign_ok]').click()")
        page.press(f'form[action="/define/together/{tid}/approve"] button.primary')
        assert hub.record_type("EquipmentLoan") and hub.workflow("equipment-loan") and hub.action_versions("loan-ok")[0]["status"] == "active"
        assert specifications.says(hub, "WorkflowSpecification/" + hub.records.search("WorkflowSpecification")[-1]["id"]) is not None
