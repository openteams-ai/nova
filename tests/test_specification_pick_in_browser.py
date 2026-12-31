"""A space is made in a browser with a name and one pick (#785), on a wide screen and on a narrow one. All invented: the yard of
``tests/specs.py``."""
import base64
import os

import pytest

import specs
from nova import schema, specifications
from conftest import say_access
from specs import RECORDS, WORKFLOWS, approve, draft, follows, offers, space_specification
from test_carried_workflow import POST
from test_specification_in_browser import opened

pytestmark = pytest.mark.integration


def seen(d, name: str) -> None:
    if folder := os.environ.get("NOVA_SHOTS"):
        for mode in ("light", "dark"):
            d.call("Emulation.setEmulatedMedia", features=[{"name": "prefers-color-scheme", "value": mode}])
            with open(os.path.join(folder, f"{mode}-{name}"), "wb") as f:
                f.write(base64.b64decode(d.call("Page.captureScreenshot", format="png", captureBeyondViewport=True)["data"]))


@pytest.mark.parametrize("width", [1440, 390])
@pytest.mark.parametrize("flows", [False, True], ids=["no workflow specification", "one"])
def test_a_space_is_made_with_a_name_and_one_pick(hub, width, flows):
    specs.lending(hub)
    say_access(hub, "workshop-service", {k: ["document-controller"] for k in ("view", "create", "edit", "move", "delete")})
    loans = approve(hub, draft(hub, RECORDS, name="Loans", types=offers("EquipmentLoan", "LoanNote")))
    named = {"record_specification": loans}
    if flows:
        named["workflow_specification"] = approve(hub, draft(hub, WORKFLOWS, name="By post", workflows=follows(EquipmentLoan=POST),
                                                             record_specification={"reference": loans}))
    lent = space_specification(hub, **named)
    with opened(hub, "/records/Space/new", who="rana", window=(width, 900)) as d:
        assert d.run("document.documentElement.scrollWidth <= innerWidth")
        assert d.run("!document.querySelector('details.space-more').open")
        d.run("document.querySelector('form#new input[name=name]').focus()")
        d.type("Loft")
        d.run(f"document.querySelector('input[type=radio][value=\"{lent}\"]').click()")
        assert d.run("!document.querySelector('form#new select[name^=\"then:\"]')")   # one pick, and nothing beside it
        seen(d, f"new-{int(flows)}-{width}.png")
        d.call("Page.enable")
        d.run("setTimeout(() => document.querySelector('form#new').requestSubmit())")
        d.chrome.event("Page.loadEventFired")
        d.until("document.querySelector('.space-chain')")
        assert d.run("document.documentElement.scrollWidth <= innerWidth")
        d.run("document.querySelector('.space-chain').scrollIntoView()")
        seen(d, f"space-{int(flows)}-{width}.png")
    made = next(r for r in hub.records.search("Space", limit=None) if r["name"] == "Loft")
    assert schema.ref_of(made["space_specification"]) == lent
    assert specifications.followed(hub, WORKFLOWS, made) == named.get("workflow_specification", "")
