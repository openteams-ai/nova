"""The editor of a Python block in headless Chrome, over the running app (#597): a field picked from a record type is written into
the class, Check marks the line that is wrong before anything is proposed, and neither the editor nor the block's page is wider
than the window, a phone's or a desktop's. Goes through tests/chrome_helper.py."""
import contextlib
import json
import threading
from http.server import ThreadingHTTPServer

import pytest
from chrome_helper import chrome_tab
from conftest import M
from test_block_editor import checker  # noqa: F401 - what the type checker answers
from test_block_takes_record import block, boat, put_block, yard  # noqa: F401 - the boatyard with an Errand

from nova.web.server import App, make_handler

pytestmark = pytest.mark.integration   # it needs a browser

WRITE = """(async () => {
  const until = async (f, what) => { for (let i = 0; i < 200; i++) { const v = f(); if (v) return v; await new Promise((r) => setTimeout(r, 50)); }
                                     throw new Error("never: " + what); };
  const at = (id) => document.getElementById(id), ed = await until(() => window.NovaCodeEditor, "the editor");
  const pick = (s, v) => { s.value = v; s.dispatchEvent(new Event("change", { bubbles: true })); };
  const lines = () => [...document.querySelectorAll("#bk-editor .cm-line")];
  ed.set("def run(input):\\n    return {'total': input['amount']}\\n");
  pick(at("bk-type"), "Job");
  await until(() => !at("bk-add").disabled, "the fields");
  const offered = [...at("bk-field").options].map((o) => o.textContent);
  for (const name of ["what", "asked"]) {
    at("bk-field").value = name;
    at("bk-added").textContent = "";
    at("bk-add").click();
    await until(() => at("bk-added").textContent, "the line of " + name);
  }
  const code = ed.get(), added = at("bk-added").textContent;
  ed.set(code.replace("input['amount']", "record.what + 1"));
  at("bk-check").click();
  await until(() => document.querySelector(".cm-nova-mark"), "a marked line");
  const marked = lines().filter((l) => l.classList.contains("cm-nova-mark")).map((l) => l.textContent), status = at("bk-status").textContent;
  ed.set(code);
  at("bk-check").click();
  await until(() => at("bk-status").textContent.includes("accepts"), "a block that is accepted");
  return JSON.stringify({ offered, code, added, marked, status, left: document.querySelectorAll(".cm-nova-mark").length,
                          wide: document.documentElement.scrollWidth });
})()"""


@pytest.fixture
def at(boat):  # noqa: F811
    put_block(boat, block())
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(App(boat, dev=True)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    with contextlib.ExitStack() as stack:
        stack.callback(httpd.server_close)
        stack.callback(httpd.shutdown)

        def go(path, width, script):
            with chrome_tab(f"http://127.0.0.1:{httpd.server_port}{path}", cookie=("nova_as", M(boat, "una")["id"]), window=(width, 900)) as (_, _, run):
                return run(script)
        yield go


@pytest.mark.parametrize("width", [390, 1280])
def test_a_picked_field_is_written_into_the_class_and_check_marks_the_wrong_line(at, width):
    got = json.loads(at("/blocks/new", width, WRITE))
    assert "what: str" in got["offered"] and "asked: date | None" in got["offered"] and not [x for x in got["offered"] if x.startswith("holder")]
    assert got["code"] == ("class Record(Protocol):\n    what: str\n    asked: date | None\n\n\ndef run(record: Record, input):\n"
                           "    return {'total': input['amount']}\n")
    assert got["added"] == "Line 3 of the code: asked: date | None"
    assert got["marked"] == ["    return {'total': record.what + 1}"] and "`+` can't take a text and a whole number" in got["status"]
    assert got["left"] == 0 and got["wide"] <= width


@pytest.mark.parametrize("width", [390, 1280])
def test_the_blocks_page_is_no_wider_than_the_window_with_everything_open(at, width):
    got = json.loads(at("/blocks/due-line", width, """(() => { const d = document.querySelector(".bk-lacks").closest("details"); d.open = true;
      const r = d.getBoundingClientRect(); return JSON.stringify({ wide: document.documentElement.scrollWidth, right: r.right, tall: r.height }) })()"""))
    assert got["wide"] <= width and got["right"] <= width and got["tall"] > 40
