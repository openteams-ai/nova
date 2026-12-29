"""The driver of the browser tests itself (``chrome_helper``)."""
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from chrome_helper import chrome_tab
from test_workflow_editor_in_browser import Driven

pytestmark = pytest.mark.integration   # a browser


class Pages(BaseHTTPRequestHandler):
    """Pages that each lead to the next: ``/3`` to ``/4``. They are answered at once, sooner than Chrome makes a picture."""

    def do_GET(self):
        n = int(self.path[1:]) if self.path[1:].isdigit() else 0
        page = f"<!doctype html><title>{n}</title><a id=on href=/{n + 1}>On from {n}</a>{'<p>Words.' * 60}".encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(page)))
        self.end_headers()
        self.wfile.write(page)

    def log_message(self, *a):
        pass


@pytest.mark.parametrize("by", ["click", "key"])
def test_what_leads_to_another_page_is_over_once_that_page_is_there(by):
    """Undo: draw the frame after a click with a plain ``Page.captureScreenshot``. Chrome never answers it when the next page is
    there before the picture is, which here is nine times in ten: on Nova's own, slower pages it was now and then."""
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Pages)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        with chrome_tab(f"http://127.0.0.1:{httpd.server_port}/0", window=(1280, 900), timeout=60) as (chrome, tab, _):
            d = Driven(chrome, tab)
            for n in range(1, 21):
                if by == "click":
                    d.click("#on")
                else:
                    d.run("document.querySelector('#on').focus()")
                    d.key("Enter")
                chrome.event("Page.loadEventFired")
                assert d.run("document.title") == str(n)
    finally:
        httpd.shutdown()
        httpd.server_close()


@pytest.mark.parametrize("by", ["mouse", "finger"])
def test_a_person_points_at_what_is_drawn(by, tmp_path):
    """What a page puts off to its next frame is done before a point of it is taken: a table laid out for a phone once the list
    is drawn again moved from under the finger (it was where the table had been that the tap went)."""
    (tmp_path / "page.html").write_text("<!doctype html><div id=above></div><button id=it onclick='n++'>It</button><script>let n = 0;</script>")
    with chrome_tab((tmp_path / "page.html").as_uri(), window=(390, 844), timeout=60) as (chrome, tab, _):
        d = Driven(chrome, tab)
        for n in range(1, 11):
            d.run("document.querySelector('#above').style.height = 0; requestAnimationFrame(() => { document.querySelector('#above').style.height = '300px'; }); 0")
            d.click("#it") if by == "mouse" else d.swipe(d.at("#it"))
            assert d.run("n") == n
