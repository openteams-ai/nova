"""A record's history as a table (``HistoryPages``, over ``Hub.history_rows``): a table field is told a row a line, each
row by its columns' labels and the values it has (a column it leaves empty is not told), a change that empties a field has
no end value and what it was as its initial value, and one that sets it has no initial value. Walked on a trip of the trail outfitter
(tests/packs/flows), whose Draft legs are a table."""

import html
import re
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from conftest import M, snapshot_hub
from nova.web.server import App, make_handler
from test_web import call, token

FLOWS = str(Path(__file__).parent / "packs" / "flows")


@pytest.fixture
def firm(monkeypatch):
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    return snapshot_hub("flow-details:outfitter", FLOWS, lambda h: h.install(FLOWS))


@pytest.fixture
def web(firm):
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(App(firm, dev=False)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_port}"
    httpd.shutdown()


def _cells(page: str) -> list[list[str]]:
    """The History table's rows, each as its cells' words (a line break in a cell is a newline)."""
    body = re.search(r"<table class=.history-table.>(.*?)</table>", page, re.S).group(1)
    rows = []
    for tr in re.findall(r"<tr>(.*?)</tr>", body, re.S):
        tds = re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S)
        if tds:
            rows.append(["\n".join(" ".join(line.split()) for line in html.unescape(re.sub(r"<[^>]+>", " ", c.replace("<br>", "\n"))).split("\n"))
                         for c in tds])
    return rows


def test_a_table_is_told_a_row_a_line_and_a_change_that_empties_it_has_no_end_value_and_what_it_was_before(firm, web):
    lee = M(firm, "lee")
    trip = f"Trip/{firm.create_record(lee, 'Trip', {'title': 'Ridge walk'})['id']}"
    firm.update_record(lee, trip, {"legs": [{"title": "Day one", "days": 2, "description": "Up the ridge"},
                                           {"title": "Day two", "days": 3}]})
    firm.update_record(lee, trip, {"legs": [{"title": "Day two", "days": 3}]})
    firm.update_record(lee, trip, {"legs": []})
    page = call(web, "GET", f"/records/{trip}?tab=history&order=oldest", token(firm, "lee"))[1]
    page = re.sub(r'<tbody class="hist-group hist-now">.*?</tbody>', "", page, flags=re.S)       # the agent's work queued now is no change (#86)
    label = firm.record_type("Trip").field("legs")["label"]
    changes = [(r[2].removesuffix(" Compare versions"), r[3], r[4]) for r in _cells(page)]
    lines = [re.findall(r'<div class="diff-line">(.*?)</div>', c) for c in re.findall(r'<td class="hist-after">(.*?)</td>', page, re.S)]
    one, two = "Leg Day one · Days 2 · What it is Up the ridge", "Leg Day two · Days 3"
    assert changes[0][0].endswith("Created")                                                  # the first version tells what it made
    # a row is a line of its columns' labels and values, a column it leaves empty is not told (Day two has no description);
    # a table is more than one line, so the cell shows its first line and the whole of it opens under it, a row to a line
    assert changes[1][:2] == (f"✎ Field {label}", "—") and changes[1][2].startswith(f"{one}… Show the whole value {one}\n{two}")
    assert lines[1] == []   # there was no value before it: nothing to compare
    assert changes[2][0] == f"✎ Field {label}" and changes[2][1] == f"{one}… Show the whole value {one}\n{two}"
    assert changes[2][2].startswith(f"{two} Show the difference")
    assert lines[2] == [f"<del>{one}</del>", two]
    assert changes[3] == (f"✎ Field {label}", two, "—") and lines[3] == []
