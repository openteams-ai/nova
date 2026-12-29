"""The row of tabs of Your work (``tests/test_work_tabs.py``) in headless Chrome over the running app: it stands in one place on the four pages, and
where the page is too narrow for it, it scrolls within itself.

Chrome needs its libraries here: NOVA_TEST_CHROME_LIBS=<dir>, as in tests/test_board_columns.py."""
import pytest

from test_pick_box import opened
from test_work_tabs import ALL, hub  # noqa: F401 - hub is the fixture

pytestmark = pytest.mark.integration   # it needs a browser

ROW = "document.querySelector('nav.work-tabs')"
# where each tab and the page's heading stand: [name, left, top, width, height]
PLACES = """[...document.querySelectorAll('nav.work-tabs a, .pagehead')].map((n) => { const r = n.getBoundingClientRect();
  return [n.dataset.name || '', r.left, r.top, n.dataset.name ? r.width : 0, n.dataset.name ? r.height : 0]; })"""
SIDEWAYS = "document.documentElement.scrollWidth > document.documentElement.clientWidth"


@pytest.mark.parametrize("window", [(1280, 900), (390, 844)], ids=["computer", "phone"])
def test_nothing_moves_from_one_tab_to_the_next(hub, window):  # noqa: F811
    with opened(hub, "/", who="una", window=window, shows="nav.work-tabs") as d:
        first = d.run(PLACES)
        assert [p[0] for p in first] == [*ALL.values(), ""] and len({p[2] for p in first[:4]}) == 1   # one line of them
        for path, name in [*list(ALL.items())[1:], ("/", "Your work")]:
            d.run(f"document.querySelector('nav.work-tabs a[href=\"{path}\"]').click()")
            d.chrome.event("Page.loadEventFired")   # nothing is asked of the page that goes
            assert d.run(f"location.pathname + ' ' + {ROW}.querySelector('[aria-current=page]').textContent") == f"{path} {name}"
            assert d.run(PLACES) == first, name
            assert not d.run(SIDEWAYS), name


def test_a_page_narrower_than_the_row_does_not_scroll_with_it(hub):  # noqa: F811
    with opened(hub, "/board", who="una", window=(390, 844), shows="nav.work-tabs") as d:
        d.run(f"{ROW}.style.fontSize = '28px'")   # as somebody has it who reads large letters: the four don't fit
        assert d.run(f"{ROW}.scrollWidth > {ROW}.clientWidth && {ROW}.scrollHeight === {ROW}.clientHeight") and not d.run(SIDEWAYS)
        d.run(f"{ROW}.lastElementChild.focus()")   # by the keyboard too, the last comes into sight
        d.until(f"{ROW}.lastElementChild.getBoundingClientRect().right <= innerWidth")
