"""All an action may do, set as rows on its form in headless Chrome: settings, what it may move and change, parameters and places.
What the rows can't show stays in the text as written."""
import json

import pytest

from nova import remarks
from test_action_from_file_in_browser import choose, opened
from test_action_rows_in_browser import CODE, ROWS, change, click, text

pytestmark = pytest.mark.integration   # a browser

BLOCKS = ("settings", "move", "params", "output", "asks", "change", "fetches")

DOC = {"id": "tidy-up", "title": "Tidy up", "record": "Task",
       "settings": [{"name": "kinds", "type": "list", "default": ["open", "late"], "help": "Which to ask for"},
                    {"name": "limit", "type": "number", "default": 5}],
       "params": [{"name": "who", "type": "reference", "target": "Customer"},
                  {"name": "extra", "type": "list", "default": ["a"]}],
       "writes": {"move": {"Task": ["done", "gone"]}, "change": {"Task": ["priority", "nope"], "Ghost": ["x"]}},
       "fetches": [{"id": "topics", "address": "https://www.example.org/list?kind={kind}&page={page}",
                    "values": {"kind": {"setting": "kinds"}, "page": {"type": "integer"}}, "why": "the open ones", "megabytes": 4}]}


def filled(page, tmp_path, doc):
    (tmp_path / "a.json").write_text(json.dumps(doc))
    (tmp_path / "a.py").write_text(CODE)
    choose(page, "#ac-from-file input[type=file]", [str(tmp_path / "a.json"), str(tmp_path / "a.py")])
    page.until(f"document.querySelectorAll('{ROWS % 'settings'}').length === {len(doc.get('settings') or [])}")


def as_written(page) -> dict:
    return {name: text(page, name) for name in BLOCKS}


def test_what_the_rows_are_drawn_from_is_left_as_written_until_its_own_control_changes(hub, tmp_path):
    with opened(hub, "/actions/new", who="amara") as page:
        filled(page, tmp_path, DOC)
        move, changes = ROWS % "move", ROWS % "change"
        page.until(f"document.querySelector('{move} select[multiple] option[value=done]')?.selected")
        page.until(f"document.querySelector('{changes} select[multiple] option[value=priority]')?.selected")
        before = as_written(page)
        # a state and a field that are not there, and a type that is not, stay and say so
        assert "not a state offered here" in page.run(f"document.querySelector('{move} option[value=gone]').textContent")
        assert "not a field offered here" in page.run(f"document.querySelector('{changes} option[value=nope]').textContent")
        assert "not a type you can choose" in page.run(f"document.querySelector('{changes}:nth-child(2) option[value=Ghost]').textContent")
        assert "It also says help" in page.run(f"document.querySelector('{ROWS % 'settings'} .ac-kept').textContent")
        assert "It also says target" in page.run(f"document.querySelector('{ROWS % 'params'} .ac-kept').textContent")
        assert "It also says megabytes" in page.run(f"document.querySelector('{ROWS % 'fetches'} .ac-kept').textContent")

        # every row is read again when one control of its block changes: only that one differs
        change(page, f"{ROWS % 'settings'}:nth-child(2) [id^=ac-value]", "n.value = '7'")
        change(page, f"{ROWS % 'params'}:nth-child(2) input[type=checkbox]", "n.checked = true")
        change(page, f"{ROWS % 'fetches'} input[type=text]", "n.value = 'open-topics'")
        after = as_written(page)
        assert after["settings"] == [before["settings"][0], {"name": "limit", "type": "number", "default": 7}]
        assert after["params"] == [before["params"][0], {**before["params"][1], "required": True}]
        assert after["fetches"] == [{**before["fetches"][0], "id": "open-topics"}]
        assert {k: after[k] for k in ("move", "change", "output", "asks")} == {k: before[k] for k in ("move", "change", "output", "asks")}

        # a field chosen beside one that is not there: that one, and the type that is not there, go on being written
        change(page, f"{changes}:nth-child(1) select[multiple]", "[...n.options].find((o) => o.value === 'what').selected = true")
        assert text(page, "change") == {"Task": ["priority", "nope", "what"], "Ghost": ["x"]}


def test_a_setting_a_parameter_what_it_moves_and_a_place_are_added_on_rows_and_proposed(hub, tmp_path):
    doc = {"id": "tidy-up", "title": "Tidy up", "record": "Task"}
    with opened(hub, "/actions/new", who="amara") as page:
        filled(page, tmp_path, doc)
        settings, params, move, changes, places = (ROWS % k for k in ("settings", "params", "move", "change", "fetches"))

        click(page, "[data-rows=settings] [data-add]")
        change(page, f"{settings} input[type=text]", "n.value = 'kinds'")
        change(page, f"{settings} select[data-plain]", "n.value = 'list'")
        change(page, f"{settings} textarea", "n.value = 'open\\nlate'")
        assert text(page, "settings") == [{"name": "kinds", "type": "list", "default": ["open", "late"]}]

        click(page, "[data-rows=params] [data-add]")
        change(page, f"{params} input[type=text]", "n.value = 'who'")
        # the kinds only a module declares are not offered to an action of one's own, which would be refused them
        assert "record" not in page.run(f"[...document.querySelector('{params} select[data-plain]').options].map((o) => o.value)")
        change(page, f"{params} select[data-plain]", "n.value = 'member'")
        assert text(page, "params") == [{"name": "who", "type": "member"}]

        click(page, "[data-rows=move] [data-add]")
        change(page, f"{move} select:not([multiple])", "n.value = 'Task'")
        page.until(f"document.querySelector('{move} select[multiple] option[value=done]')")
        change(page, f"{move} select[multiple]", "[...n.options].forEach((o) => { o.selected = o.value === 'done'; })")
        assert text(page, "move") == {"Task": ["done"]}

        click(page, "[data-rows=change] [data-add]")
        change(page, f"{changes} select:not([multiple])", "n.value = 'Task'")
        page.until(f"document.querySelector('{changes} select[multiple] option[value=priority]')")
        change(page, f"{changes} select[multiple]", "[...n.options].forEach((o) => { o.selected = o.value === 'priority'; })")
        assert text(page, "change") == {"Task": ["priority"]}

        click(page, "[data-rows=fetches] [data-add]")
        boxes = f"{places} > label input[type=text]"
        page.run(f"""(() => {{ const [id, address, why] = document.querySelectorAll('{boxes}');
          for (const [n, v] of [[id, 'topics'], [address, 'https://www.example.org/list?kind={{kind}}'], [why, 'the open ones']]) {{
            n.value = v; n.dispatchEvent(new Event('change', {{bubbles: true}})); }} }})()""")
        change(page, f"{places} [data-value=kind]", "n.value = 'setting'")
        change(page, f"{places} [data-setting=kind]", "n.value = 'kinds'")
        assert text(page, "fetches") == [{"id": "topics", "address": "https://www.example.org/list?kind={kind}", "why": "the open ones",
                                          "values": {"kind": {"setting": "kinds"}}}]

        click(page, "[data-rows=move] [data-undo]")
        page.until(f"document.querySelector('{move} select[multiple] option[value=done]')?.selected === false")
        assert text(page, "move") == {"Task": []}
        change(page, f"{move} select[multiple]", "[...n.options].forEach((o) => { o.selected = o.value === 'done'; })")

        page.run("document.querySelector('#ac-form [name=note]').value = 'rows'")
        page.press("#ac-form button:not([type])")
        [v] = hub.action_versions("tidy-up")
        kept = remarks.loads(v["source"])
        assert kept["settings"][0]["default"] == ["open", "late"] and kept["params"][0]["type"] == "member"
        assert (kept["writes"]["move"], kept["writes"]["change"]) == ({"Task": ["done"]}, {"Task": ["priority"]})
        assert kept["fetches"][0]["values"] == {"kind": {"setting": "kinds"}}


