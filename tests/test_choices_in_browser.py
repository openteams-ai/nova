"""What a form of the running app gives its pickers (tests/test_choices.py), as a person chooses it in headless Chrome with the browser's
own keys.

Chrome needs its libraries here: NOVA_TEST_CHROME_LIBS=<dir>, as in tests/test_board_columns.py."""

import pytest

from conftest import M
from nova import schema
from test_choices import trips  # noqa: F401 - a fixture
from test_form_rows_in_browser import FOCUS, opened

pytestmark = pytest.mark.integration   # a browser

SHOWN = "[...document.querySelectorAll('.live-menu.over [role=option]')].filter((x) => x.getClientRects().length).map((x) => x.innerText.replace(/\\s+/g, ' ').trim())"


def test_a_cell_of_a_row_just_added_finds_a_record_and_saves_it(trips):  # noqa: F811
    with opened(trips, "/records/Trip/new") as d:
        d.run("document.querySelector('[name=title]').value = 'North'; 1")
        d.click('[data-grid="stops"] [data-grid-add]')
        assert d.run(FOCUS) == "Crate, row 1"
        d.type("lid")
        d.until(SHOWN + ".some((x) => x.includes('Blue'))")
        assert d.run(SHOWN) == ["CRT-2 Blue lid"]
        d.key("Enter")
        assert d.run("document.activeElement.value") == "CRT-2 Blue lid"
        d.chrome.events.clear()
        d.run("document.activeElement.closest('form').requestSubmit(); 1")
        d.chrome.event("Page.loadEventFired")
    trip, = trips.search_records(M(trips, "amara"), "Trip")
    assert [schema.ref_of(s["crate"]) for s in trip["stops"]] == [trips.at["Blue lid"]]


def test_the_conditions_of_a_search_stay_searched_and_keep_the_cursor_when_they_are_drawn_again(trips):  # noqa: F811
    kind = "document.querySelector('[data-q-build] select[name=type]')"
    with opened(trips, "/search/advanced?q=type+%3D+Crate") as d:
        d.click(".q-build > summary")
        d.until(f"{kind} && {kind}.dataset.picked")
        d.run(f"{kind}.focus(); 1")
        d.key("a", 2)
        d.type("trip")
        d.key("Enter")
        d.until("document.getElementById('q-text').value.includes('Trip')")
        assert d.run(f"{kind}.value") == "Trip" and d.run(f"{kind}.dataset.picked") == "1"
        assert d.run("document.activeElement.value") == "Trip" and d.run("document.activeElement.getAttribute('role')") == "combobox"
