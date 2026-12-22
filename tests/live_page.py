"""A page of the running app in headless Chrome, its own scripts fetched as a browser fetches them.

``live`` puts a small server in front of the app's: it signs every request in as one member (the dev sign-in's cookie)
and adds a test's script to the page asked for. Everything else, the page's script, the scripts it loads later and the
screens a dialog fetches, passes through untouched."""

import json
import re
import threading
import urllib.error
import urllib.request
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from chrome_helper import NO_FRAMES_JS, after_load, chrome_json, chrome_say
from nova.web.server import App, make_handler


class _Stay(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def graphs_in(page: str) -> list[dict]:
    """The graphs a page asks its script to draw (``.ng-host``), as the server said them."""
    return [json.loads(data) for data in re.findall(
        r'<div class="ng-host"[^>]*><script type="application/json">(.*?)</script></div>', page, re.S)]


@contextmanager
def _serving(handler):
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()


def live(hub, path: str, script: str, width: int, height: int, *, who: str, shot: str | None = None,
         seen: list | None = None, before: str = "", prefix: str = "", without: str = "") -> dict:
    """``script`` run, once loaded, on the page at ``path`` as ``who`` reads it. It writes its result as JSON into
    ``<pre id=out>``. ``shot``: also a picture of the window. ``seen``: every address asked for is added to it.
    ``before``: a script run before the page's own. ``prefix``: a leading path the front takes off, as a gateway does.
    ``without``: addresses starting so are not found."""
    injected = ("<pre id=out></pre><script>const out = {}; window.onerror = (m, u, l) => { out.error = String(m) + ' @' + l;"
                " document.getElementById('out').textContent = JSON.stringify(out); };" + NO_FRAMES_JS + "</script>"
                "<script>" + before + "</script><script>" + after_load(script) + "</script></body>")
    with _serving(make_handler(App(hub, dev=True))) as app:
        opener = urllib.request.build_opener(_Stay)

        class Front(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                if seen is not None:
                    seen.append(self.path)
                headers = {"Cookie": f"nova_as={who}"}
                modal = self.headers.get("X-Modal")
                if modal:
                    headers["X-Modal"] = modal
                try:
                    at = self.path.removeprefix(prefix) if prefix else self.path
                    if without and at.startswith(without):
                        at = "/static/none"
                    with opener.open(urllib.request.Request(app + at, headers=headers), timeout=60) as r:
                        status, got, body = r.status, r.headers, r.read()
                except urllib.error.HTTPError as err:
                    status, got, body = err.code, err.headers, err.read()
                if self.path == path and not modal:
                    body = body.replace(b"</body>", injected.encode())
                self.send_response(status)
                for name in ("Content-Type", "Location"):
                    if got.get(name):
                        self.send_header(name, got[name])
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass

        with _serving(Front) as front:
            if shot:
                chrome_say(url=front + path, window=(width, height), budget=24000, shot=shot)
                return {}
            return chrome_json(url=front + path, window=(width, height), budget=24000)
