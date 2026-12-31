"""A space is made in a browser with a name and one pick (#785), on a wide screen and on a narrow one. All invented: the yard of
``tests/specs.py``."""
import base64
import os

import pytest

import specs
from nova import schema
from conftest import say_access
from specs import RECORDS, WORKFLOWS, approve, draft, follows, offers, written_for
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
@pytest.mark.parametrize("flows", [0, 1, 2], ids=["no workflow specification", "one", "several"])
def test_a_space_is_made_with_a_name_and_one_pick(hub, width, flows):
    specs.lending(hub)
    say_access(hub, "workshop-service", {k: ["document-controller"] for k in ("view", "create", "edit", "move", "delete")})
    loans = approve(hub, draft(hub, RECORDS, name="Loans", types=offers("EquipmentLoan", "LoanNote")))
    lent = written_for(hub, loans)
    written = [approve(hub, draft(hub, WORKFLOWS, name=name, workflows=follows(EquipmentLoan=flow), record_specification={"reference": loans}))
               for name, flow in (("By post", POST), ("By hand", "equipment-loan"))[:flows]]
    with opened(hub, "/records/Space/new", who="rana", window=(width, 900)) as d:
        assert d.run("document.documentElement.scrollWidth <= innerWidth")
        assert d.run("!document.querySelector('details.space-more').open")
        d.run("document.querySelector('form#new input[name=name]').focus()")
        d.type("Loft")
        d.run(f"document.querySelector('input[type=radio][value=\"{lent}\"]').click()")
        chooses = f"form#new select[name=\"then:{lent}:WorkflowSpecification\"]"
        assert d.run(f"!!document.querySelector('{chooses}')") == (flows == 2)
        assert d.run(f"[...document.querySelectorAll('.space-then')].filter(x => x.offsetParent).length") == 1   # beside the one picked
        if flows == 2:
            d.run(f"document.querySelector('{chooses}').value = '{written[1]}'")
        seen(d, f"new-{flows}-{width}.png")
        d.call("Page.enable")
        d.run("setTimeout(() => document.querySelector('form#new').requestSubmit())")
        d.chrome.event("Page.loadEventFired")
        d.until("document.querySelector('.space-chain')")
        assert d.run("document.documentElement.scrollWidth <= innerWidth")
        d.run("document.querySelector('.space-chain').scrollIntoView()")
        seen(d, f"space-{flows}-{width}.png")
    made = [r for r in hub.records.search("Space", limit=None) if r["name"] == "Loft"]
    assert schema.ref_of(made[0]["permission_specification"]) == lent
    assert schema.ref_of(made[0].get("workflow_specification")) == (written[-1] if written else None)
