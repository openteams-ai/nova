"""A widget's conditions set up on the view canvas (``DASH_JS`` in ``nova/web/assets.py``), in headless Chrome over the running
app: the values ticked for "is one of" and "is none of" are the ones the person ticked, and the condition written says the same.

Chrome needs its libraries here: NOVA_TEST_CHROME_LIBS=<dir>, as in tests/test_board_columns.py."""
import contextlib
import json
import threading
from http.server import ThreadingHTTPServer

import pytest

from chrome_helper import chrome_tab
from conftest import UNTIL_JS
from nova.web.server import App, make_handler
from test_view_numbers import _type

pytestmark = pytest.mark.integration   # a browser

JOB = '''id = "Job"
key = "JBX"
scheme = "workshop-service"
[[field]]
name = "stage"
type = "choice"
choices = ["to do", "doing", "done", "cancelled"]
[[field]]
name = "memo"
[[field]]
name = "customer"
type = "reference"
target = ["Customer"]
rel = "subject"
'''

PAGE_JS = UNTIL_JS + """
const rule = (what) => document.querySelector(`#dz-panel [aria-label="Condition 1: ${what}"]`);
const pick = (box, value) => { box.value = value; box.dispatchEvent(new Event("change", { bubbles: true })); };
const ticks = () => [...rule("value").querySelectorAll("input[type=checkbox]")];
const words = (box) => box.closest("label").textContent;
const ticked = () => ticks().filter((x) => x.checked).map(words);
const tick = (...names) => names.forEach((n) => ticks().find((x) => words(x) === n).click());
const written = async () => {  // the condition as the view's text says it, then the canvas again with the widget chosen
  document.querySelector("dialog.sp[open] [data-primary]").click();
  document.querySelector('.dz-mode [data-mode="code"]').click();
  await until(() => !document.getElementById("dz-code").hidden, "the text");
  const where = JSON.parse(document.getElementById("dz-toml").value).widget[0].where;
  document.querySelector('.dz-mode [data-mode="canvas"]').click();
  await until(() => !document.getElementById("dz-main").hidden, "the canvas");
  document.querySelector("#dz-canvas .dz-w").click();
  return where;
};
"""

NEW_CONDITION = """
  document.querySelector('#dz-palette [data-kind="table"]').click();
  pick([...document.querySelectorAll("#dz-panel select")].find((s) => [...s.options].some((o) => o.value === "Job")), "Job");
  [...document.querySelectorAll("#dz-panel button")].find((b) => b.textContent === "+ Add a condition").click();
"""


@pytest.fixture
def run(hub):
    """A script run on the page for a new view, in its own tab, after a table of jobs with one condition is put on it."""
    _type(hub, JOB, "Job")
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(App(hub, dev=True)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    with contextlib.ExitStack() as stack:
        stack.callback(httpd.server_close)
        stack.callback(httpd.shutdown)
        _, _, script = stack.enter_context(chrome_tab(
            f"http://127.0.0.1:{httpd.server_port}/define/views/new", cookie=("nova_as", "rana"), window=(1440, 900)))
        yield lambda js: json.loads(script("(async () => {" + PAGE_JS + NEW_CONDITION + js + "})()"))


@pytest.mark.parametrize("how, condition", [("in", "record.stage in ['done', 'cancelled']"),
                                            ("not in", "not record.stage in ['done', 'cancelled']")])
def test_a_list_of_values_holds_only_the_ones_the_person_ticked(run, how, condition):
    got = run("""
      const before = rule("value").value;
      pick(rule("how"), %s);
      const start = ticked();
      tick("done", "cancelled");
      return JSON.stringify({ before, start, ticked: ticked(), where: await written() });""" % json.dumps(how))
    assert got == {"before": "to do", "start": [], "ticked": ["done", "cancelled"], "where": condition}


def test_what_was_ticked_stays_between_one_of_and_none_of_and_a_single_value_is_the_one_shown(run):
    got = run("""
      pick(rule("how"), "in");
      tick("doing", "done");
      pick(rule("how"), "not in");
      const kept = ticked();
      pick(rule("how"), "==");
      const one = rule("value").value, oneWhere = await written();
      pick(rule("how"), "in");
      const again = ticked();
      pick(rule("how"), "==");  // nothing was ticked: the list shows its first choice, and the condition says it
      const none = rule("value").value, noneWhere = await written();
      return JSON.stringify({ kept, one, oneWhere, again, none, noneWhere });""")
    assert got == {"kept": ["doing", "done"], "one": "doing", "oneWhere": "record.stage == 'doing'", "again": [],
                   "none": "to do", "noneWhere": "record.stage == 'to do'"}


def test_words_a_person_typed_stay_when_the_condition_takes_a_list(run):
    got = run("""
      pick(rule("field"), "memo");
      const typed = rule("value");
      typed.value = "urgent";
      typed.dispatchEvent(new Event("input", { bubbles: true }));
      pick(rule("how"), "in");
      return JSON.stringify({ list: rule("value").value, where: await written() });""")
    assert got == {"list": "urgent", "where": "record.memo in ['urgent']"}
