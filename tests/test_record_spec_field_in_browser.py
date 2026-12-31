"""Another record specification chosen in a browser: the form comes back for it with what was typed, in its dialog too (#791)."""
import pytest

import specs
from specs import RECORDS, approve, draft, offers, written_for
from test_specification_in_browser import opened
from test_specification_pick_in_browser import seen

pytestmark = pytest.mark.integration


@pytest.mark.parametrize("width", [1440, 390])
@pytest.mark.parametrize("kind", ["PermissionSpecification", "WorkflowSpecification", "ScreenSpecification", "SpaceSpecification"])
def test_the_form_keeps_what_was_typed(hub, width, kind):
    specs.lending(hub)
    loans = approve(hub, draft(hub, RECORDS, name="Loans", types=offers("EquipmentLoan", "LoanNote")))
    written_for(hub, loans)
    with opened(hub, f"/records/{kind}", who="rana", window=(width, 900)) as d:
        d.run(f"document.querySelector('a[data-modal][href$=\"/records/{kind}/new\"]').click()")
        d.until("document.querySelector('dialog.form-modal input[name=name]')")
        d.run("document.querySelector('dialog input[name=name]').focus()")
        d.type("Desk")
        d.run("document.querySelector('dialog textarea[name=about]').value = 'For the counter.'")
        seen(d, f"{kind}-{width}-a.png")
        if kind != "PermissionSpecification":
            assert d.run("document.querySelector('dialog button[name=_redraw]').offsetParent") is None
        d.run(f"const s = document.querySelector('dialog select[name=record_specification]'); s.value = '{loans}';"
              " window.before = s; s.dispatchEvent(new Event('change', {bubbles: true}))")
        if kind != "PermissionSpecification":
            d.until("document.querySelector('dialog select[name=record_specification]') !== window.before")
        assert d.run("document.querySelector('dialog input[name=name]').value") == "Desk"
        assert d.run("document.querySelector('dialog textarea[name=about]').value") == "For the counter."
        assert d.run("document.querySelector('dialog select[name=record_specification]').value") == loans
        assert d.run("document.documentElement.scrollWidth <= innerWidth && (() => { const b = document.querySelector('dialog .fm-body');"
                     " return b.scrollWidth <= b.clientWidth; })()")
        seen(d, f"{kind}-{width}-b.png")
