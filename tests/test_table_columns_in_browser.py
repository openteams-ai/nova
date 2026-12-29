"""A table field on a record page, drawn in headless Chrome with the app's own stylesheet at a desktop width: a batch of
topics with thirteen columns keeps every word whole (a cell breaks a word only when the word is longer than the cell).

Chrome needs its libraries here: NOVA_TEST_CHROME_LIBS=<dir>, as in tests/test_board_columns.py."""

import pytest
from measure_page import _measure
from test_ui_fixes import _rows_table

pytestmark = pytest.mark.integration   # a browser

COLUMNS = [("topic_number", "string"), ("title", "string"), ("fit", "choice"), ("pursue", "boolean"), ("sme", "member"),
           ("reason", "text"), ("agency", "string"), ("branch", "string"), ("program", "string"), ("phase", "string"),
           ("close_date", "date"), ("link", "string"), ("solicitation_number", "string")]
TITLES = ["Hypersonic reproducible flight control for reusable launch vehicles", "Computing at the edge for autonomous spacecraft operations",
          "Reproducible machine learning models for grid scale energy storage", "Department wide sensors for resilient power systems"]
AGENCIES = ["National Aeronautics and Space Administration", "Department of Energy", "Department of Defense"]


def topics_page(columns=COLUMNS) -> str:
    """The record page's own structure for a table field: the details table, its wide row, the table in its box."""
    rows = [{"topic_number": f"REF25-T0{i}{i}", "title": TITLES[i % 4], "fit": "possible", "pursue": bool(i % 2),
             "reason": "", "agency": AGENCIES[i % 3], "branch": ["Advanced Computing", "Hypersonics", "Space Technology"][i % 3],
             "program": "STTR", "phase": "Phase I", "close_date": "2026-12-15",
             "link": f"https://example.org/topics/example/long/path/to/the/topic/page/{i}0000",
             "solicitation_number": f"2026-DOE-REF-{i}"} for i in range(8)]
    table, *_ = _rows_table(columns, rows)
    return ('<!doctype html><meta charset=utf-8><link rel="stylesheet" href="/static/app.css"><body><main>'
            '<table class="kv"><tr class="kv-wide"><th colspan=2 scope=colgroup>New topics</th></tr>'
            f'<tr class="kv-wide"><td colspan=2>{table}</td></tr></table></main></body>')


WORDS = """
const out = {narrow: [], cells: 0, empty: null};
for (const td of document.querySelectorAll('td.col-mid, td.col-long')) {
  out.cells++;
  const width = td.getBoundingClientRect().width - parseFloat(getComputedStyle(td).paddingLeft) - parseFloat(getComputedStyle(td).paddingRight);
  const words = (td.textContent.match(/\\S+/g) || []);
  let widest = 0;
  const probe = document.createElement('span');
  probe.style.cssText = 'display:inline-block;white-space:nowrap;position:absolute;visibility:hidden';
  td.appendChild(probe);
  for (const w of words) { probe.textContent = w; widest = Math.max(widest, probe.getBoundingClientRect().width); }
  probe.remove();
  if (!td.classList.contains('url') && width + 1 < widest) out.narrow.push({text: td.textContent, width, widest});
}
const th = [...document.querySelectorAll('table.rows th')].find(h => h.textContent.trim() === 'Reason');
out.empty = th.getBoundingClientRect().width;
const box = document.querySelector('.tablewrap');
out.boxScrolls = box.scrollWidth > box.clientWidth + 1;
out.page = document.documentElement.scrollWidth;
return out;
"""


def test_a_wide_table_field_keeps_its_words_whole_and_gives_an_empty_column_no_room():
    got = _measure(topics_page(), 1280, WORDS)
    assert got["cells"] >= 8 * 7, got                                 # the middle and long columns were all looked at
    assert got["narrow"] == [], got["narrow"]                         # no cell is narrower than its widest word
    assert got["empty"] < 80, got                                     # the empty Why column takes room for a dash only
    assert got["page"] <= 1280, got                                   # a wide table scrolls in its box; the page does not
