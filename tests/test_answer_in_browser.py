"""Answering work in a dialog, in headless Chrome, with the real script and style: while the answer is being sent the
button that was pressed says "Working…" (with the journey's spinner) and stays that way until the page moves on, however
long that takes; and the page it moves on to is drawn once. The server here is a stand-in that says where to go the way the real
one does for a dialog's post (``X-Redirect``, tests/test_web_answer_speed.py). The post is held in the page until the
button says it is working, so "slow to answer" is made by the page and not by a sleep in the server: real time does
not run under the browser's virtual clock.

Chrome needs its libraries here: NOVA_TEST_CHROME_LIBS=<dir>, as in tests/test_board_columns.py."""

import pytest
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from chrome_helper import app_css, chrome_json
from nova.web import assets

pytestmark = pytest.mark.integration   # a browser

HEAD = "<!doctype html><meta charset=utf-8><style>" + app_css() + "</style>"
JS = "<script>" + assets.JS.replace("</script", "<\\/script") + "</script>"

# the answer's post waits in the page until the button has been seen saying "Working…" (its release is the `open` below):
# the answer is slow however fast the server is, and nothing here depends on how long the real network takes
HOLD = """<script>
const realFetch = window.fetch.bind(window);
let release; const held = new Promise((go) => { release = go; });
window.fetch = (url, opts) => (opts && opts.method === "POST" ? held.then(() => realFetch(url, opts)) : realFetch(url, opts));
</script>"""
HOME = HEAD + """<body><main><a data-modal href="/answer">Keep it…</a></main>""" + HOLD + JS + """<script>
window.addEventListener("load", async () => {
  const wait = (ms) => new Promise((r) => setTimeout(r, ms));
  document.querySelector("a[data-modal]").click();
  for (let i = 0; i < 100 && !document.querySelector("dialog[open] form button"); i++) await wait(50);
  const b = document.querySelector("dialog[open] form button");
  // what a person looks at while they wait: written whenever the button changes (the page moves on before a timer would run)
  new MutationObserver(() => {
    sessionStorage.seen = JSON.stringify({ label: b.textContent.trim(), disabled: b.disabled,
                                           spinner: !!b.querySelector(".jr-spin"), busy: b.form.getAttribute("aria-busy") });
    if (b.disabled && b.querySelector(".jr-spin")) release();   // now the answer may come
  }).observe(b, { childList: true, attributes: true, subtree: true });
  b.click();
});
</script></body>"""
ANSWER = HEAD + """<body><main><div data-modal-body><h1>Keep it</h1>
<form method="post" action="/post"><input type="hidden" name="outcome" value="keep"><button class="primary">Keep it</button></form>
</div></main></body>"""
DONE = HEAD + """<body><main><pre id="out"></pre></main><script>
document.getElementById("out").textContent = sessionStorage.seen || "";
</script></body>"""


def test_the_button_says_it_is_working_until_the_page_moves_on_and_the_page_is_drawn_once():
    seen = {"done": 0, "posts": [], "modal": []}

    class One(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            if self.path == "/done":
                seen["done"] += 1
            page = {"/": HOME, "/answer": ANSWER, "/done": DONE}.get(self.path.split("?")[0])
            self.send_response(200 if page else 404)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write((page or "").encode())

        def do_POST(self):  # noqa: N802
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            seen["posts"].append(self.path)
            seen["modal"].append(self.headers.get("X-Modal"))
            self.send_response(204)
            self.send_header("X-Redirect", "/done#work")
            self.end_headers()

        def log_message(self, *a):
            pass
    server = ThreadingHTTPServer(("127.0.0.1", 0), One)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        got = chrome_json(url=f"http://127.0.0.1:{server.server_port}/", window=(1024, 768), budget=12000)
    finally:
        server.shutdown()
        server.server_close()
    assert got == {"label": "Working…", "disabled": True, "spinner": True, "busy": "true"}, got
    assert seen["posts"] == ["/post"] and seen["modal"] == ["1"] and seen["done"] == 1, seen
