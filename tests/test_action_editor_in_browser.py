"""The action editor in headless Chrome, with the real page, the vendored CodeMirror and a real hub behind it (#28, Phase C2):
autocomplete offers a field name of the record type, and Check marks a bad line. Goes through tests/chrome_helper.py."""
import pytest
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from chrome_helper import chrome_json
from conftest import M
from nova.web.server import App

pytestmark = pytest.mark.integration   # a browser

DRIVER = """<pre id="out"></pre><script>
window.addEventListener("load", async () => {
  const out = document.getElementById("out");
  const wait = (ms) => new Promise((r) => setTimeout(r, ms));
  const until = async (f) => { for (let i = 0; i < 200; i++) { const v = f(); if (v) return v; await wait(50); } return null; };
  try {
    const ed = await until(() => window.NovaCodeEditor);
    if (!ed) throw new Error("the editor never started");
    await wait(300);   // the words arrive
    ed.set("def run(input):\\n    return {}\\n# ");
    const end = ed.view.state.doc.length;
    ed.view.dispatch({changes: {from: end, insert: "note"}, selection: {anchor: end + 4}, userEvent: "input.type"});
    const tip = await until(() => document.querySelector(".cm-tooltip-autocomplete li"));
    const offered = [...document.querySelectorAll(".cm-tooltip-autocomplete li")].map((li) => li.textContent);
    ed.set("def run(input):\\n    x = eval('1')\\n    return {}\\n");
    document.getElementById("ac-check").click();
    await until(() => document.querySelector(".cm-nova-mark"));
    const marked = [...document.querySelectorAll(".cm-line")].map((l, i) => l.classList.contains("cm-nova-mark") ? i + 1 : 0).filter(Boolean);
    out.textContent = JSON.stringify({offered, marked, status: document.getElementById("ac-status").textContent,
                                      textarea_hidden: document.getElementById("ac-code").hidden});
  } catch (e) { out.textContent = JSON.stringify({error: String(e)}); }
});
</script>"""


def test_autocomplete_offers_a_field_of_the_type_and_check_marks_the_bad_line(hub):
    app = App(hub, dev=True)
    cookie = f"nova_as={M(hub, 'amara')['id']}"

    class Proxy(BaseHTTPRequestHandler):
        def _go(self, method):
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            headers = {k.lower(): v for k, v in self.headers.items()}
            headers.update({"cookie": cookie, "sec-fetch-site": "same-origin"})
            code, out_headers, out = app.handle(method, self.path, headers, body)
            out = out if isinstance(out, bytes) else out.encode()
            if (out_headers.get("Content-Type") or "").startswith("text/html"):
                out = out.replace(b"</body>", DRIVER.encode() + b"</body>")
            self.send_response(code)
            for k, v in out_headers.items():
                if k.lower() != "content-length":
                    self.send_header(k, v)
            self.send_header("Content-Length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)

        def do_GET(self):  # noqa: N802
            self._go("GET")

        def do_POST(self):  # noqa: N802
            self._go("POST")

        def log_message(self, *a):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Proxy)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        got = chrome_json(url=f"http://127.0.0.1:{server.server_port}/actions/new?id=tidy-note&title=Tidy&record=Task",
                          window=(1200, 900))
    finally:
        server.shutdown()
        server.server_close()
    assert got["textarea_hidden"] is True
    assert any(o.startswith("note_text") for o in got["offered"]), got["offered"]
    assert got["marked"] == [2] and "eval" in got["status"], got
