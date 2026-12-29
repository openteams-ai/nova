"""What stands on Your work, in Chrome: nothing touches what is beside it, at computer and phone width.

Chrome needs its libraries here: NOVA_TEST_CHROME_LIBS=<dir>, as in tests/test_board_columns.py."""
import pytest

from test_pick_box import opened

pytestmark = pytest.mark.integration   # a browser

every_window = pytest.mark.parametrize("window", [(1280, 900), (390, 844)], ids=["computer", "phone"])


def person(hub, *roles) -> str:
    hub._create_member({"id": "pack:workshop", "kind": "installer"}, {"id": "james", "name": "James Campbell", "kind": "person", "roles": list(roles)})
    return "james"


@every_window
def test_the_card_that_offers_a_lesson_stands_clear_of_the_button_above_it(hub, window):
    with opened(hub, "/", who=person(hub), window=window, shows="#lesson-offer") as d:
        assert d.run("document.querySelector('#lesson-offer').closest('.card').getBoundingClientRect().top"
                     " - document.querySelector('.pagehead .actions').getBoundingClientRect().bottom") >= 8


@every_window
def test_the_last_line_of_what_may_be_started_stands_clear_of_the_dialogs_edge(hub, window):
    with opened(hub, "/", who=person(hub, "workshop-front-desk", "workshop-manager"), window=window, shows="header [data-modal]") as d:
        d.run("document.querySelector('header a[href=\"/start\"][data-modal]').click()")
        d.until("document.querySelector('dialog.form-modal[open] .fm-body h2.pick-head')")   # (a choice, and no form)
        assert d.run("(() => { const body = document.querySelector('dialog.form-modal .fm-body'); body.scrollTop = body.scrollHeight;"
                     " return body.closest('dialog').getBoundingClientRect().bottom - body.lastElementChild.getBoundingClientRect().bottom; })()") >= 12
