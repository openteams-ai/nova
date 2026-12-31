"""A space is made in a browser with a name and one pick (#785), on a wide screen and on a narrow one. All invented: the yard of
``tests/specs.py``."""
import base64
import os

import pytest

import specs
from nova import schema
from conftest import say_access
from specs import RECORDS, approve, draft, offers, written_for
from test_specification_in_browser import opened

pytestmark = pytest.mark.integration


def seen(d, name: str) -> None:
    if folder := os.environ.get("NOVA_SHOTS"):
        with open(os.path.join(folder, name), "wb") as f:
            f.write(base64.b64decode(d.call("Page.captureScreenshot", format="png", captureBeyondViewport=True)["data"]))


@pytest.mark.parametrize("width", [1440, 390])
def test_a_space_is_made_with_a_name_and_one_pick(hub, width):
    specs.lending(hub)
    say_access(hub, "workshop-service", {k: ["document-controller"] for k in ("view", "create", "edit", "move", "delete")})
    lent = written_for(hub, approve(hub, draft(hub, RECORDS, name="Loans", types=offers("EquipmentLoan", "LoanNote"))))
    with opened(hub, "/records/Space/new", who="rana", window=(width, 900)) as d:
        assert d.run("document.documentElement.scrollWidth <= innerWidth")
        assert d.run("!document.querySelector('details.space-more').open")
        d.run("document.querySelector('form#new input[name=name]').focus()")
        d.type("Loft")
        d.run(f"document.querySelector('input[type=radio][value=\"{lent}\"]').click()")
        seen(d, f"new-{width}.png")
        d.call("Page.enable")
        d.run("setTimeout(() => document.querySelector('form#new').requestSubmit())")
        d.chrome.event("Page.loadEventFired")
        d.until("document.querySelector('.space-chain')")
        assert d.run("document.documentElement.scrollWidth <= innerWidth")
        d.run("document.querySelector('.space-chain').scrollIntoView()")
        seen(d, f"space-{width}.png")
    made = [r for r in hub.records.search("Space", limit=None) if r["name"] == "Loft"]
    assert schema.ref_of(made[0]["permission_specification"]) == lent
