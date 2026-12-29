"""A small server that stands for Nova (one page with the sealed frame of ``nova/web/viewport.py`` in it) and for everywhere
else: every name under ``.way.test`` leads to it, and a request there is a leak. Chrome's own net log is the second witness:
it holds a name that was only looked up and a connection that was only opened, which no server hears of.

``without`` takes guards out, so that a test shows the way it tries is open when they are gone:

- ``sweep``: the worker keeps what the browser gives it;
- ``policy``: the frame's Content-Security-Policy, all but its ``sandbox``;
- ``connections``: its ``Connection-Allowlist``;
- ``sandbox``: the frame's attribute, and the policy's word for it;
- ``page``: the policy of the page around it."""

import os
import re
import socket
import tempfile
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

from chrome_helper import chrome_tab, find_chrome
from nova.web import assets, viewport

NOVAS = "nova-session-0815"  # in Nova's page, its cookie and its storage
TIMEOUT = 90                 # seconds; only a broken page reaches it

PAGE = f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Stands for Nova</title></head>
<body><p id="words">{NOVAS}</p><button id="other" onclick="this.textContent = 'Done'">Other work</button>
<div id="box"></div><script src="{viewport.SCRIPT_PATH}"></script><script>
document.cookie = "nova={NOVAS}"; localStorage.setItem("nova", "{NOVAS}");
const kept = new Promise((go) => {{ const r = indexedDB.open("nova"); r.onsuccess = go;
  r.onupgradeneeded = () => r.result.createObjectStore("s").put("{NOVAS}", "k"); }});
const box = document.getElementById("box"), heard = [], posted = [];
window.addEventListener("message", (ev) => posted.push(ev.data));
const until = (ready) => new Promise((go) => {{ const look = () => ready() ? go(true) : setTimeout(look, 5); look(); }});
const draw = (code, rows, more) => {{ heard.length = posted.length = 0; NovaViewport.show(box, {{ code, rows, ...more, onReady: () => heard.push(["ready"]),
  onError: (kind, line) => heard.push(["error", kind, line]), onOpen: (row) => heard.push(["open", row]) }}); }};
</script></body></html>"""


class World:
    def __init__(self, tmp: str, without=()):
        self.without, self.asked, self.more = set(without), set(), threading.Condition()
        self.log = os.path.join(tmp, "net.json")
        world = self

        class Handler(BaseHTTPRequestHandler):
            def answer(self):
                host = self.headers.get("Host", "").split(":")[0]
                self.rfile.read(int(self.headers.get("Content-Length") or 0))
                if host.endswith(".way.test"):
                    world.leaked(host.removesuffix(".way.test"))
                    status, headers, body = 204, {"Access-Control-Allow-Origin": "*"}, b""
                else:
                    status, headers, body = world.novas(self.path)
                self.send_response(status)
                for name, value in {**headers, "Content-Length": str(len(body))}.items():
                    self.send_header(name, value)
                self.end_headers()
                self.wfile.write(body)

            do_GET = do_POST = answer

            def log_message(self, *a):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.address = f"127.0.0.1:{self.server.server_port}"
        self.udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)  # the first WebRTC sends is a datagram
        self.udp.bind(("127.0.0.1", 0))
        self.stun = f"127.0.0.1:{self.udp.getsockname()[1]}"
        self.threads = [threading.Thread(target=self.server.serve_forever, daemon=True),
                        threading.Thread(target=self._datagrams, daemon=True)]
        for t in self.threads:
            t.start()

    def _datagrams(self):
        while (data := self.udp.recv(2048)) != b"end":
            if data:
                self.leaked("webrtc")

    def leaked(self, way: str):
        with self.more:
            self.asked.add(way)
            self.more.notify_all()

    def wait_for(self, ways, timeout: float = 20) -> None:
        """Until each of ``ways`` has arrived; the deadline is reached only when one is closed that should be open."""
        with self.more:
            assert self.more.wait_for(lambda: set(ways) <= self.asked, timeout), f"closed: {set(ways) - self.asked}"

    def novas(self, path: str) -> tuple[int, dict, bytes]:
        """Nova's own answers, with the guards of ``without`` taken out."""
        if path == "/":
            headers, body = viewport.around(PAGE, "")
            return 200, {"Content-Type": headers["Content-Type"]} if "page" in self.without else headers, body
        if path == viewport.SCRIPT_PATH:
            script, line = viewport.page_script(), 'frame.setAttribute("sandbox", "allow-scripts");'
            assert line in script
            return 200, {"Content-Type": "text/javascript"}, script.replace(line, "" if "sandbox" in self.without else line).encode()
        if path == viewport.FRAME_PATH:
            headers, body = viewport.frame()
            policy, sandbox = headers["Content-Security-Policy"], "; sandbox allow-scripts"
            assert policy.endswith(sandbox) and headers["Connection-Allowlist"] == "()"
            if "policy" in self.without:
                policy = "frame-ancestors 'self'" + sandbox
            if "sandbox" in self.without:
                policy = policy.removesuffix(sandbox)
            if "connections" in self.without:
                del headers["Connection-Allowlist"]
            return 200, {**headers, "Content-Security-Policy": policy}, body
        name = path.partition("?")[0].removeprefix("/static/vendor/")
        if name in assets.VENDOR_SCRIPTS:
            return 200, {"Content-Type": "text/javascript"}, assets.vendor_scripts()[name]
        return 404, {}, b""

    def left(self, chrome) -> set[str]:
        """Every way that got out: Chrome is made to quit, then what the server was asked, and the names in Chrome's net log
        (looked up, connected to or asked for)."""
        chrome.quit()
        with open(self.log, encoding="utf-8") as f:
            log = f.read()
        assert viewport.FRAME_PATH in log, "the net log holds nothing of Nova's page, so it proves nothing"
        return self.asked | set(re.findall(r"([a-z-]+)\.(?:way|look)\.test", log))

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        socket.socket(socket.AF_INET, socket.SOCK_DGRAM).sendto(b"end", self.udp.getsockname())
        for t in self.threads:
            t.join()
        self.udp.close()


@contextmanager
def sealed_page(without=(), *, frame_js=None):
    """Nova's page, open in Chrome, in a world of its own: yields ``(world, chrome, tab, run)``. ``frame_js(world)``: a script
    that runs in place of the frame's own, under the same policy."""
    worker_js = viewport.WORKER_JS
    if "sweep" in without:
        worker_js = re.sub(r"\n.*Reflect\.deleteProperty.*", "", worker_js)
        assert worker_js != viewport.WORKER_JS
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        world = World(tmp, without)
        script = frame_js(world) if frame_js else viewport.FRAME_JS
        # the frame in the page's own process, as in a browser that does not part them: the worst case for a loop in it
        args = (f"--host-resolver-rules=MAP *.way.test {world.address}", f"--log-net-log={world.log}", "--disable-popup-blocking",
                "--disable-features=IsolateSandboxedIframes")
        try:
            with mock.patch.multiple(viewport, WORKER_JS=worker_js, FRAME_JS=script), \
                    chrome_tab(f"http://{world.address}/", downloads=tmp, args=args, timeout=TIMEOUT) as (chrome, tab, run):
                run("kept.then(() => 1)")
                yield world, chrome, tab, run
        finally:
            world.close()


def whole_chrome() -> bool:
    """A full Chrome, which looks names up and connects ahead of time. The headless shell that CI runs never does."""
    return not os.path.basename(find_chrome() or "").endswith("headless-shell")


def inside(chrome, tab) -> list[dict]:
    """The nodes in the frame's document, as DevTools reads them (a page cannot)."""
    found = []

    def walk(node, within):
        if within:
            found.append(node)
        for child in node.get("children", []):
            walk(child, within)
        if "contentDocument" in node:
            walk(node["contentDocument"], True)
    walk(chrome.call("DOM.getDocument", {"depth": -1, "pierce": True}, tab)["root"], False)
    return found
