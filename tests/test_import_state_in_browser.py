"""The import page's table (``web.import_table``): a file is chosen and read, its columns come matched by name, a word that matched
nothing is marked and matched by hand, and the check says what the import then does.

Chrome needs its libraries here: NOVA_TEST_CHROME_LIBS=<dir>, as in tests/test_board_columns.py."""

import json

import pytest

from conftest import M
from test_form_rows_in_browser import opened
from test_import_state import deals, yard  # noqa: F401 - yard is a fixture
from test_views_of_workflow_states import shop  # noqa: F401 - shop is a fixture

pytestmark = pytest.mark.integration   # a browser

FILE = "Title,customer,Stage,Value,Note\nRoy,Roy,Closed won,5,x\nLee,Lee,quoted,6,y\n"
CHOOSE = ("(() => {{ const t = new DataTransfer(); t.items.add(new File([{}], 'deals.csv', {{type: 'text/csv'}})); "
          "document.querySelector('input[type=file]').files = t.files; return 1 }})()")
PICKED = "[...document.querySelectorAll('.importmap tbody select[name^=col]')].map((s) => s.options[s.selectedIndex].text)"


def press(d, selector: str) -> None:
    d.chrome.events.clear()
    d.run(f"document.querySelector('{selector}').click(); 1")
    d.chrome.event("Page.loadEventFired")


def test_a_file_is_read_matched_checked_and_imported(yard):  # noqa: F811
    hub, where = yard
    with opened(hub, "/records/Deal/import", who="rana") as d:
        d.run(CHOOSE.format(json.dumps(FILE)))
        press(d, "button[value=read]")
        assert d.run(PICKED) == ["Title", "Customer", "State", "Value", "Leave out"]
        assert d.run("[...document.querySelectorAll('.importword.unmatched span')].map((x) => x.textContent)")[0] == "“Closed won”"
        d.run("document.querySelector('.unmatched select').value = 'Won'; 1")
        d.run(f"document.querySelector('[name=owner]').value = '{where}'; 1")
        press(d, "button[value=table]")   # check only
        said = d.run("document.querySelector('[role=status]').textContent")
        assert "2 rows would give 2 created" in said and deals(hub) == {}
        assert d.run("document.querySelectorAll('.importword.unmatched').length") == 0
        assert d.run("!document.querySelector('[name=dry_run]')")   # nothing about the box: one button, which imports
        assert d.run("[...document.querySelectorAll('#import button')].map((b) => b.textContent)") == ["Import 2 records"]
        press(d, "button[value=table]")
        assert "2 created" in d.run("document.querySelector('[role=status]').textContent")
    assert {t: r["status"] for t, r in deals(hub).items()} == {"Roy": "won", "Lee": "quoted"}
    assert hub.db.record_versions.find_one({"type": "Deal", "id": deals(hub)["Roy"]["id"]})["actor"] == M(hub, "rana")["id"]
