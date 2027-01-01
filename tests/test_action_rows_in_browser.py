"""An action's outputs, and the records it may ask Nova for, set as rows on its form in headless Chrome: what a row has no control
for is kept and said, each change has its Undo, and the text is still there to edit."""
import json

import pytest

from nova import remarks
from test_action_from_file_in_browser import choose, opened

pytestmark = pytest.mark.integration   # a browser

CODE = "def run(input, nova):\n    return {}\n"
DOC = {"id": "add-up", "title": "Add up", "record": "Task", "asks": {"Task": ["what"]},
       "output": [{"name": "total", "type": "number", "help": "Of what is open"}]}

ROWS = "[data-rows=%s] .ac-rows-list>.ac-row"


def text(page, name: str):
    return json.loads(page.run(f"document.querySelector('[name={name}]').value"))


def change(page, selector: str, js: str) -> None:
    """The control ``selector`` given a value, as a person leaving it does."""
    page.run(f"(() => {{ const n = document.querySelector({json.dumps(selector)}); {js}; n.dispatchEvent(new Event('change', {{bubbles: true}})); }})()")


def click(page, selector: str) -> None:
    page.run(f"document.querySelector({json.dumps(selector)}).click()")


def test_outputs_and_what_it_may_ask_for_are_rows_with_an_undo_for_each_change(hub, tmp_path):
    (tmp_path / "add-up.json").write_text(json.dumps(DOC))
    (tmp_path / "add-up.py").write_text(CODE)
    with opened(hub, "/actions/new", who="amara") as page:
        choose(page, "#ac-from-file input[type=file]", [str(tmp_path / "add-up.json"), str(tmp_path / "add-up.py")])
        out, asks = ROWS % "output", ROWS % "asks"
        page.until(f"document.querySelectorAll('{out}').length === 1 && document.querySelectorAll('{asks}').length === 1")
        assert "It also says help" in page.run(f"document.querySelector('{out} .ac-kept').textContent")
        assert page.run("document.querySelector('[data-rows=output] textarea').hidden")
        page.until(f"document.querySelector('{asks} select[multiple] option[value=what]')?.selected")

        click(page, "[data-rows=output] [data-add]")
        change(page, f"{out}:nth-child(2) input[type=text]", "n.value = 'how_many'")
        assert [o["name"] for o in text(page, "output")] == ["total", "how_many"]
        change(page, f"{out}:nth-child(1) input[type=checkbox]", "n.checked = true")
        assert text(page, "output")[0] == {"name": "total", "type": "number", "help": "Of what is open", "required": True}
        click(page, "[data-rows=output] [data-undo]")
        page.until(f"!document.querySelector('{out} input[type=checkbox]').checked")
        assert [o["name"] for o in text(page, "output")] == ["total", "how_many"]
        click(page, f"{out}:nth-child(2) button")
        assert [o["name"] for o in text(page, "output")] == ["total"]

        change(page, f"{asks} select[multiple]", "[...n.options].forEach((o) => { if (o.value === 'priority') o.selected = true; })")
        assert text(page, "asks") == {"Task": ["what", "priority"]}
        click(page, "[data-rows=asks] [data-add]")
        change(page, f"{asks}:nth-child(2) select:not([multiple])", "n.value = 'Customer'")
        assert text(page, "asks") == {"Task": ["what", "priority"], "Customer": []}
        click(page, "[data-rows=asks] [data-undo]")
        page.until(f"document.querySelectorAll('{asks}').length === 1")
        assert text(page, "asks") == {"Task": ["what", "priority"]}

        click(page, "[data-rows=output] [data-text]")
        assert not page.run("document.querySelector('[data-rows=output] textarea').hidden")
        change(page, "[data-rows=output] textarea", "n.value = '{broken'")
        click(page, "[data-rows=output] [data-text]")
        assert "not valid JSON" in page.run("document.querySelector('[data-rows=output] .ac-rows-said').textContent")
        click(page, "[data-rows=output] [data-undo]")
        page.until(f"document.querySelectorAll('{out}').length === 1")

        page.run("document.querySelector('#ac-form [name=note]').value = 'rows'")
        page.press("#ac-form button:not([type])")
        [v] = hub.action_versions("add-up")
        kept = remarks.loads(v["source"])
        assert kept["asks"] == {"Task": ["what", "priority"]}
        assert kept["output"] == [{"name": "total", "type": "number", "help": "Of what is open"}]


def test_a_table_as_an_output_names_its_columns_on_its_row(hub, tmp_path):
    table = {"name": "topics", "type": "table", "columns": [{"name": "ref", "type": "string"}, {"name": "kind", "type": "choice", "choices": ["a"]}]}
    (tmp_path / "add-up.json").write_text(json.dumps({**DOC, "output": [table]}))
    (tmp_path / "add-up.py").write_text(CODE)
    with opened(hub, "/actions/new", who="amara") as page:
        choose(page, "#ac-from-file input[type=file]", [str(tmp_path / "add-up.json"), str(tmp_path / "add-up.py")])
        out = ROWS % "output"
        page.until(f"document.querySelector('{out} [data-columns]')")
        assert page.run(f"document.querySelector('{out} select').value") == "table"
        assert page.run(f"document.querySelector('{out} [data-columns]').value") == "ref: string, kind: choice"
        assert not page.run(f"document.querySelector('{out} [data-columns]').closest('label').hidden")
        change(page, f"{out} [data-columns]", "n.value += ', text: text'")
        assert text(page, "output")[0]["columns"] == [*table["columns"], {"name": "text", "type": "text"}]   # (a choice keeps its choices)
        change(page, f"{out} select", "n.value = 'string'")
        assert "columns" not in text(page, "output")[0]
        assert page.run(f"document.querySelector('{out} [data-columns]').closest('label').hidden")


def test_what_is_left_out_and_what_it_asks_of_agents_are_kept_through_rows_and_text(hub, tmp_path):
    doc = {**DOC, "asks": {"Task": {"fields": ["what"], "leaves_out": True}}, "asks_agents": ["dossier"]}
    (tmp_path / "add-up.json").write_text(json.dumps(doc))
    (tmp_path / "add-up.py").write_text(CODE)
    with opened(hub, "/actions/new", who="amara") as page:
        choose(page, "#ac-from-file input[type=file]", [str(tmp_path / "add-up.json"), str(tmp_path / "add-up.py")])
        asks = ROWS % "asks"
        page.until(f"document.querySelector('{asks} select[multiple] option[value=what]')?.selected")
        assert page.run(f"document.querySelector('{asks} input[type=checkbox]').checked")
        assert page.run("document.querySelector('[name=asks_agents]').value") == "dossier"
        change(page, f"{asks} select[multiple]", "[...n.options].forEach((o) => { if (o.value === 'priority') o.selected = true; })")
        assert text(page, "asks") == {"Task": {"fields": ["what", "priority"], "leaves_out": True}}
        click(page, "[data-rows=asks] [data-text]")
        click(page, "[data-rows=asks] [data-text]")
        page.until(f"document.querySelector('{asks} input[type=checkbox]')?.checked")
        page.run("document.querySelector('#ac-form [name=note]').value = 'left out'")
        page.press("#ac-form button:not([type])")
        [v] = hub.action_versions("add-up")
        kept = remarks.loads(v["source"])
        assert kept["asks"] == {"Task": {"fields": ["what", "priority"], "leaves_out": True}} and kept["asks_agents"] == ["dossier"]
    with opened(hub, "/actions/add-up/edit", who="amara") as page:
        page.until(f"document.querySelector('{ROWS % 'asks'} input[type=checkbox]')?.checked")
        assert page.run("document.querySelector('[name=asks_agents]').value") == "dossier"
