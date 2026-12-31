"""A space specification and its parts written and approved in a browser (#791), on a wide screen and a narrow one. All invented: the
yard of ``tests/specs.py``."""
import pytest

import specs
from nova import specification_set, specifications
from conftest import M
from test_specification_in_browser import opened
from test_specification_pick_in_browser import seen

pytestmark = pytest.mark.integration

SPEC = specifications.SPACE
FITS = "document.documentElement.scrollWidth <= innerWidth"


def click(d, selector: str, until: str) -> None:
    d.run(f"setTimeout(() => document.querySelector('{selector}').click())")
    d.until(until)


@pytest.mark.parametrize("width", [1440, 390])
def test_new_in_the_form_comes_back_filled_in_and_the_set_is_approved(hub, width):
    specs.lending(hub)
    with opened(hub, f"/records/{SPEC}/new", who="rana", window=(width, 900)) as d:
        assert d.run(FITS)
        d.run("document.querySelector('form#new input[name=name]').focus()")
        d.type("Sales")
        seen(d, f"form-{width}.png")
        click(d, "button[name=_new][value=WorkflowSpecification]", "!!document.querySelector('input[name=_for_space]')")
        assert d.run("document.querySelector('form#new input[name=name]').value") == "Sales workflows"
        assert d.run(FITS)
        seen(d, f"part-{width}.png")
        click(d, "form#new button.primary", "location.search.includes('draft=1') && !!document.querySelector('select[name=workflow_specification]')")
        assert d.run("document.querySelector('form#new input[name=name]').value") == "Sales"
        assert d.run("document.querySelector('select[name=workflow_specification]').value")
        seen(d, f"back-{width}.png")
        click(d, "form#new .filters button.primary", "!!document.querySelector('.spec-set-link')")
        seen(d, f"draft-{width}.png")
        click(d, ".spec-set-link a", "!!document.querySelector('.set-who')")
        assert d.run(FITS)
        seen(d, f"set-{width}.png")
        click(d, "form[action$=\"/send\"] button", "document.body.textContent.includes('wrote or sent')")
        seen(d, f"sent-{width}.png")
    ref = f"{SPEC}/{next(r['id'] for r in hub.records.search(SPEC, limit=None) if r['name'] == 'Sales')}"
    with opened(hub, f"/specification-sets/{ref.partition('/')[2]}", who="amara", window=(width, 900)) as d:
        assert d.run(FITS)
        d.run("document.querySelector('input[name=_sign_ok]').scrollIntoView()")
        seen(d, f"approve-{width}.png")
    assert specification_set.waiting(hub, ref)
    assert specification_set.judged(hub, M(hub, "amara"), ref)[0] is None


@pytest.mark.parametrize("width", [1440, 390])
def test_new_in_the_dialog_leads_to_the_form_of_the_kind(hub, width):
    specs.lending(hub)
    with opened(hub, f"/records/{SPEC}", who="rana", window=(width, 900)) as d:
        click(d, f"a[data-modal][href*=\"/records/{SPEC}/new\"]", "!!document.querySelector('dialog button[name=_new]')")
        d.run("document.querySelector('dialog input[name=name]').value = 'Trade'")
        seen(d, f"dialog-{width}.png")
        click(d, "dialog button[name=_new][value=RecordSpecification]", "location.pathname.endsWith('/RecordSpecification/new') && !!document.querySelector('input[name=_for_space]')")
        assert d.run("document.querySelector('form#new input[name=name]').value") == "Trade records"
        seen(d, f"records-{width}.png")
