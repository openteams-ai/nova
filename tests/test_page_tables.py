"""A page's tables and its full-window editor's title.

A table in a page's text keeps a link's alias bar in its cell (``[[ABC-1|ABC-1]]``, as a page with a table of records does), wraps between
words, breaks inside a word only when that word alone is wider than the cell, and fits the page: one wider than the page's column
takes the whole width of the content (a page has no margin beside its text), and one still wider scrolls and says so.

Chrome needs its libraries here: NOVA_TEST_CHROME_LIBS=<dir>, as in tests/test_board_columns.py."""

import pytest
import re

from nova import markup
from nova.web import assets
from measure_page import _measure

# nine columns: with Nova's own fonts the least width the table can take is 832 px, between the page's column (780) and the
# whole width of the content (876); with fewer columns it fits the column and is not wide at all
HEAD = ["Topic", "Title", "Agency", "Closes", "Fit", "Recommended", "Assignee", "Proposal", "Branch"]
ROWS = [["CALL-C01-01", "Open-source workflow tools for reproducible scientific computing", "Department of Energy", "2027-01-25", "strong", "yes", "@ethan", "[[ABC-1|ABC-1]]", "Hypersonics"],
        ["CALL-C01-02", "Machine learning for noisy sensor data in energy systems", "Department of Energy", "2027-01-25", "strong", "yes", "@ethan", "[[ABC-2|ABC-2]]", "Hypersonics"],
        ["CALL-N02-01", "Research data pipelines on shared cloud infrastructure", "National Science Foundation", "2027-02-08", "strong", "yes", "", "", "Hypersonics"]]
ADDRESS = ["CALL-N02-02", "A cell with an address", "Docs", "2027-02-08", "weak", "no", "", "https://example.org/a/very/long/address/that/does/not/break/anywhere/at/all/0123456789/index.html", "Hypersonics"]


def RESOLVE(target):                                    # a page's own links: the words are the title unless the link has its own
    return f"/records/Document/{target.lower()}", "CALL-C01-01 Open-source workflow tools for reproducible scientific computing", True


def table_md(rows=ROWS, head=HEAD) -> str:
    return "\n".join(["| " + " | ".join(head) + " |", "|" + "---|" * len(head)] + ["| " + " | ".join(r) + " |" for r in rows])


def page(rows=ROWS, head=HEAD, width=876) -> str:
    """A page as the record page draws it: the text in its article, the comments in a section below it, in a main of the
    width the 1440 px window gives it after the two navigation columns."""
    return ('<!doctype html><meta charset=utf-8><link rel="stylesheet" href="/static/app.css"><body>'
            f'<main style="margin:0;padding:0;width:{width}px">'
            f'<article class="page-body"><div class="prose">{markup.render(table_md(rows, head), RESOLVE)}</div></article>'
            '<section class="page-comments"><h2>Comments</h2></section></main>'
            "<script>" + assets.JS.replace("</script", "<\\/script") + "</script></body>")


READ = """
const art = document.querySelector('article.page-body'), box = art.querySelector('.tablewrap');
const probe = document.createElement('span');
probe.style.cssText = 'display:inline-block;white-space:nowrap;position:absolute;visibility:hidden';
document.body.appendChild(probe);
const broken = []; let addr = 0;
for (const td of box.querySelectorAll('td, th')) {
  if (/^https?:/.test(td.textContent)) { addr = td.getBoundingClientRect().width; continue; }   // an address may break, at the cell's cap
  const cs = getComputedStyle(td), room = td.getBoundingClientRect().width - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight);
  for (const w of td.textContent.match(/[^\\s-]+-?/g) || []) {                // a hyphen is a place to break between words
    probe.style.font = cs.font; probe.textContent = w;
    if (probe.getBoundingClientRect().width > room + 1) broken.push([w, room]);
  }
}
const hint = box.nextElementSibling;
return {addr, wide: art.classList.contains('wide'), scrolls: box.scrollWidth > box.clientWidth + 1, broken,
        hint: !!(hint && hint.classList.contains('table-hint')), page: document.documentElement.scrollWidth,
        cells: box.querySelectorAll('tbody tr:first-child td').length,
        links: [...box.querySelectorAll('a.mention, span.mention')].map((a) => a.textContent)};
"""


def test_an_alias_link_stays_in_its_cell_and_shows_its_words():
    html = markup.render("| Topic | Proposal |\n|---|---|\n| CALL-1 | [[ABC-1|ABC-1]] |", RESOLVE)
    assert html.count("<td") == 2 and 'data-mention="ABC-1|ABC-1"' in html and ">ABC-1</a>" in html
    assert markup._cells("| a | [[K-1|k one]] | b |") == ["a", "[[K-1|k one]]", "b"]
    assert markup._cells("| a | [[K-1]] | b |") == ["a", "[[K-1]]", "b"]


def test_the_visual_editor_reads_a_table_cell_the_same_way_as_the_server():
    # the same cut of a row in the editor's script (nova/web/assets.py, MD) as in markup.py
    assert r'split(/\|(?![^\[\]\n]*\]\])/)' in assets.JS
    assert markup.CELL_BREAK.pattern == r"\|(?![^\[\]\n]*\]\])"


def test_a_pages_tables_wrap_between_words_and_the_editors_title_wraps_too():
    rule = assets.CSS.split(".prose th,.prose td{", 1)[1].split("}", 1)[0]
    assert "overflow-wrap:break-word" in rule and "anywhere" not in rule and "break-all" not in rule and "max-width:32em" in rule
    t = assets.CSS.split("textarea.live-title{", 1)[1].split("}", 1)[0]
    assert "overflow:hidden" in t and "resize:none" in t and "white-space:pre-wrap" in t
    assert 'el("textarea", { class: "live-title", rows: "1"' in assets.JS and "function growTitle()" in assets.JS
    assert 'el("input", { type: "text", class: "live-title"' not in assets.JS            # no one-line box that cuts a long title


@pytest.mark.integration   # a browser
def test_in_a_browser_a_pages_table_fits_its_column_by_taking_the_whole_width_and_keeps_every_word_whole():
    got = _measure(page(), 1440, READ)
    assert got["cells"] == len(HEAD) and got["links"][:2] == ["ABC-1", "ABC-2"], got
    assert got["broken"] == [], got["broken"]                       # no cell is narrower than its widest word (an address apart)
    assert got["wide"] and not got["scrolls"] and not got["hint"], got
    assert got["page"] <= 1440, got


@pytest.mark.integration   # a browser
def test_in_a_browser_a_table_too_wide_even_for_the_whole_width_scrolls_and_says_so():
    head = HEAD + [f"Column {i}" for i in range(6)]
    rows = [r + [f"A longer cell {i}-{j} words" for j in range(6)] for i, r in enumerate(ROWS)]
    got = _measure(page(rows=rows, head=head), 1440, READ)
    assert got["wide"] and got["scrolls"] and got["hint"], got
    assert got["page"] <= 1440, got


@pytest.mark.integration   # a browser
def test_in_a_browser_an_address_alone_wider_than_a_cell_breaks_at_the_cells_cap_and_other_words_stay_whole():
    got = _measure(page(rows=ROWS + [ADDRESS]), 1440, READ)
    assert got["broken"] == [], got["broken"]
    assert 0 < got["addr"] < 560, got                               # the address breaks at the cap (32em); it does not make the table as wide as itself


def test_a_cell_that_is_one_key_id_or_date_stays_on_one_line_and_prose_wraps_as_before():
    md = ("| Topic | Closes | Link | Why |\n|---|---|---|---|\n"
          "| CALL-C01-01 | 2027-01-25 | https://topics.example/calls/doe-2027-01/c01-01 | Open-source workflow tools for science |\n"
          "| [[ABC-1|ABC-1]] | CALL-DOE-2027-01 | see below | state of the art |")
    first, second = markup.render(md, RESOLVE).split("<tr>")[2:]
    assert first.count("<td class='tok'>") == 2 and "<td class='url'>" in first and first.count("<td>") == 1
    assert "<td class='tok'>" in second and second.count("<td class='tok'>") == 2 and second.count("<td>") == 2
    assert markup.cell_class("CALL-C01-01") == markup.cell_class("2027-01-25") == "tok"
    assert markup.cell_class("Open-source workflow tools") == markup.cell_class("Energy") == markup.cell_class("") == ""
    rules = assets.CSS
    assert ".prose td.tok{white-space:nowrap}" in rules and "overflow-wrap:anywhere" in rules.split(".prose td.url{", 1)[1].split("}", 1)[0]
    assert "table.kv table.rows td.tok{white-space:nowrap" in rules
    # a page-layout record shows its table fields in .page-meta, not table.kv: the same widths there
    for kind in ("col-short", "col-mid", "col-long", "url", "tok"):
        assert f".page-meta table.rows td.{kind},table.kv table.rows td.{kind}{{" in rules


def test_a_table_fields_key_and_date_strings_take_the_tok_class_and_prose_does_not():
    from test_ui_fixes import _rows_table
    _, _, cells = _rows_table([("topic", "string"), ("closes", "string"), ("why", "text"), ("link", "string")],
                              [{"topic": "CALL-C01-01", "closes": "2027-01-25", "why": "state-of-the-art tools", "link": "https://a.example/x"}])
    assert "tok" in cells[0][0].split() and "tok" in cells[0][1].split()
    assert "tok" not in cells[0][2].split() and "url" in cells[0][3].split() and "tok" not in cells[0][3].split()


LINES = """
const out = {tok: [], url: 0, page: document.documentElement.scrollWidth};
const one = (td) => { const r = document.createRange(); r.selectNodeContents(td); return r.getClientRects().length; };
for (const td of document.querySelectorAll('.tablewrap td')) {
  if (td.classList.contains('tok')) out.tok.push([td.textContent, one(td)]);
  if (td.classList.contains('url')) out.url = Math.max(out.url, td.getBoundingClientRect().width);
}
return out;
"""


@pytest.mark.integration   # a browser
def test_in_a_browser_keys_and_dates_stay_on_one_line_beside_a_long_address_column():
    url = "https://topics.example/calls/doe-2027-01/c01-01/with/a/long/path/that/goes/on/and/on/0123456789"
    rows = [[f"CALL-C0{i}-01", f"Topic {i} with some ordinary words in its title", "Department of Energy", "2027-01-25", "strong", "yes", "@ethan", url, "Hypersonics"]
            for i in range(1, 5)]
    got = _measure(page(rows=rows), 1440, LINES)
    assert len(got["tok"]) == 8 and all(lines == 1 for _, lines in got["tok"]), got["tok"]      # no key or date breaks in the middle
    assert 0 < got["url"] <= 20 * 16 + 1 and got["page"] <= 1440, got                                # the address breaks anywhere, at its cap
