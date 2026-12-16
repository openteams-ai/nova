"""Shared pieces of the co-editing spike: a WOPI host over the real Wopi class, a host page for Collabora's editor frame,
headless Chrome driven over DevTools, and measuring helpers. The only things the spike touches are the test Collabora
(CODE) container, a scratch Mongo database (the test hub) and the ports it picks itself."""
from __future__ import annotations

import glob
import json
import os
import re
import socket
import subprocess
import tempfile
import threading
import time
import urllib.parse
import urllib.request
import zipfile
import io
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from wsclient import CDP

CODE_URL = os.environ.get("SPIKE_COLLABORA", "http://127.0.0.1:19981")
CODE_CONTAINER = os.environ.get("SPIKE_COLLABORA_CONTAINER", "nova-test-collabora")
BRIDGE = os.environ.get("SPIKE_BRIDGE", "172.17.0.1")   # the address the container reaches this machine on
CHROME = os.environ.get("NOVA_TEST_CHROME") or (glob.glob(os.path.expanduser(
    "~/.cache/ms-playwright/chromium_headless_shell-*/chrome-headless-shell-linux64/chrome-headless-shell")) or [""])[0]
CHROME_LIBS = os.environ.get("NOVA_TEST_CHROME_LIBS") or os.path.expanduser("~/.cache/practicehub-video/chromelibs/lib")

HOST_PAGE = """<!doctype html><html><head><meta charset=utf-8><title>%(who)s</title></head><body>
<form id=f method=post target=fr action="%(action)s"><input type=hidden name=access_token value="%(token)s">
<input type=hidden name=access_token_ttl value="%(ttl)s"></form>
<iframe id=fr name=fr style="width:1200px;height:800px;border:0"></iframe>
<script>
window.msgs = []; window.t0 = Date.now(); window.loaded = 0;
function post(o) { document.getElementById('fr').contentWindow.postMessage(JSON.stringify(o), '*'); }
addEventListener('message', e => {
  let d; try { d = JSON.parse(e.data); } catch (x) { return; }
  window.msgs.push({t: Date.now() - window.t0, id: d.MessageId, v: d.Values});
  if (d.MessageId == 'App_LoadingStatus' && d.Values && d.Values.Status == 'Frame_Ready') post({MessageId: 'Host_PostmessageReady'});
  if (d.MessageId == 'App_LoadingStatus' && d.Values && d.Values.Status == 'Document_Loaded') window.loaded = Date.now() - window.t0;
});
window.post = post;
window.uno = (cmd, args) => post({MessageId: 'Send_UNO_Command', SendTime: Date.now(), Values: {Command: cmd, Args: args || {}, NotifyWhenFinished: true}});
window.save = () => post({MessageId: 'Action_Save', Values: {DontTerminateEdit: true, DontSaveIfUnmodified: false, Notify: true}});
document.getElementById('f').submit();
</script></body></html>"""


def free_port() -> int:
    s = socket.socket()
    s.bind(("0.0.0.0", 0))
    p = s.getsockname()[1]
    s.close()
    return p


class WopiHost:
    """The hub's own WOPI endpoint (``Wopi.handle``) and a host page per member, on one port the container can reach.
    Every WOPI call is logged with the member its token names."""
    def __init__(self, wopi, ref: str, blob: str, port: int | None = None):
        self.wopi, self.ref, self.blob, self.hub = wopi, ref, blob, wopi.hub
        self.port = port or free_port()
        self.calls: list[dict] = []
        self.lock = threading.Lock()
        outer = self

        class H(BaseHTTPRequestHandler):
            def _do(self, method):
                url = urllib.parse.urlsplit(self.path)
                n = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(n) if n else b""
                if url.path.startswith("/wopi/"):
                    hdrs = {k.lower(): v for k, v in self.headers.items()}
                    query = dict(urllib.parse.parse_qsl(url.query))
                    claims = outer.wopi.verify(query.get("access_token", ""), url.path.split("/")[3]) or {}
                    code, h, out = outer.wopi.handle(method, url.path, query, hdrs, body, self.path)
                    with outer.lock:
                        outer.calls.append({"t": time.time(), "method": method, "path": url.path.split("/", 3)[3][41:] or "CheckFileInfo",
                                            "override": hdrs.get("x-wopi-override", ""), "member": claims.get("m"),
                                            "autosave": hdrs.get("x-cool-wopi-isautosave", ""), "exitsave": hdrs.get("x-cool-wopi-isexitsave", ""),
                                            "code": code, "bytes": len(body)})
                elif url.path == "/host":
                    q = dict(urllib.parse.parse_qsl(url.query))
                    code, h, out = 200, {"Content-Type": "text/html; charset=utf-8"}, outer.page(q["who"]).encode()
                else:
                    code, h, out = 404, {}, b""
                self.send_response(code)
                for k, v in h.items():
                    self.send_header(k, v)
                self.send_header("Content-Length", str(len(out)))
                self.end_headers()
                self.wfile.write(out)

            do_GET = lambda self: self._do("GET")      # noqa: E731
            do_POST = lambda self: self._do("POST")    # noqa: E731
            log_message = lambda self, *a: None        # noqa: E731

        self.httpd = ThreadingHTTPServer(("0.0.0.0", self.port), H)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def session_for(self, mid: str):
        """The member's WOPI session on the draft, and a token issued by ``Wopi.issue`` for it (the same call the editor page makes)."""
        m = self.hub.member(mid)
        att = self.hub.read_record(m, self.ref)["file"]  # a save is a new version: the record's file now
        self.blob = (att[-1] if isinstance(att, list) else att)["blob"]
        sess = self.wopi.open(m, self.ref, "file", self.blob)
        token, ttl = self.wopi.issue(m, sess["_id"], write=True, origin=f"http://127.0.0.1:{self.port}")
        return sess, token, ttl

    def action_url(self, sess) -> str:
        action = self.wopi.cool.action("docx", "edit")
        src = urllib.parse.quote(f"{self.wopi.cool.wopi_base}/wopi/files/{sess['_id']}", safe="")
        return f"{action}WOPISrc={src}&lang=en"

    def page(self, who: str) -> str:
        sess, token, ttl = self.session_for(who)
        return HOST_PAGE % {"who": who, "action": self.action_url(sess), "token": token, "ttl": ttl}

    def stop(self):
        self.httpd.shutdown()
        self.httpd.server_close()


class Chrome:
    """One headless Chrome (its own process tree and profile) with one tab, driven over DevTools."""
    def __init__(self, tag: str):
        self.tmp = tempfile.mkdtemp(prefix=f"coedit-{tag}-")
        self.port = free_port()
        env = {**os.environ, "LD_LIBRARY_PATH": CHROME_LIBS}
        self.proc = subprocess.Popen([CHROME, "--headless", "--disable-gpu", "--no-sandbox", f"--user-data-dir={self.tmp}",
                                      f"--remote-debugging-port={self.port}", "--window-size=1280,900", "about:blank"],
                                     env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(100):
            try:
                tabs = json.load(urllib.request.urlopen(f"http://127.0.0.1:{self.port}/json"))
                self.page = next(t for t in tabs if t["type"] == "page")
                break
            except Exception:  # noqa: BLE001
                time.sleep(0.1)
        else:
            raise RuntimeError("Chrome did not start")
        self.cdp = CDP(self.page["webSocketDebuggerUrl"])
        self.cdp.call("Page.enable")

    def open(self, url: str):
        self.cdp.call("Page.navigate", {"url": url})

    def js(self, expr: str):
        return self.cdp.eval(expr)

    def wait(self, expr: str, what: str, timeout: float = 90.0, every: float = 0.25):
        t = time.time()
        while time.time() - t < timeout:
            v = self.js(expr)
            if v:
                return v
            time.sleep(every)
        raise TimeoutError(f"waiting for {what}; messages so far: {self.js('JSON.stringify(window.msgs.slice(-8))')}")

    def skip_tour(self):
        """Collabora's first-run tour (a fresh profile) sits over the page and takes the first commands; click Skip, give the frame focus.
        (In production the agent's profile would carry <kind>.onboardingTourSeen, as Nova's editor page does for people.)"""
        for typ in ("mousePressed", "mouseReleased"):
            self.cdp.call("Input.dispatchMouseEvent", {"type": typ, "x": 587, "y": 453, "button": "left", "clickCount": 1})
        time.sleep(1)
        self.js("window.post({MessageId: 'Grab_Focus'})")

    def shot(self, path: str):
        import base64
        r = self.cdp.call("Page.captureScreenshot", {"format": "png"})
        with open(path, "wb") as f:
            f.write(base64.b64decode(r["data"]))

    def rss_mb(self) -> float:
        """Resident memory of Chrome and its children, in MB (shared pages counted in each process)."""
        total, pids = 0, {self.proc.pid}
        out = subprocess.run(["ps", "-eo", "pid,ppid,rss"], capture_output=True, text=True).stdout.split("\n")[1:]
        rows = [tuple(map(int, l.split())) for l in out if l.strip()]
        grew = True
        while grew:
            grew = False
            for pid, ppid, rss in rows:
                if ppid in pids and pid not in pids:
                    pids.add(pid)
                    grew = True
        total = sum(rss for pid, _, rss in rows if pid in pids)
        return total / 1024

    def close(self):
        self.proc.terminate()
        try:
            self.proc.wait(10)
        except subprocess.TimeoutExpired:
            self.proc.kill()


def code_memory_mb() -> float:
    """What the CODE container uses now, in MB (docker's own figure)."""
    out = subprocess.run(["docker", "stats", "--no-stream", "--format", "{{.MemUsage}}", CODE_CONTAINER],
                         capture_output=True, text=True).stdout.split("/")[0].strip()
    num = float(re.match(r"[\d.]+", out).group())
    return num * (1024 if out.endswith("GiB") else 1 / 1024 if out.endswith("KiB") else 1)


def code_version() -> str:
    try:
        d = json.load(urllib.request.urlopen(f"{CODE_URL}/hosting/capabilities"))
        return f"{d.get('productName')} {d.get('productVersion')} ({d.get('productVersionHash')}), lokit {d.get('lokitVersion', {}).get('ProductVersion', '?')}"
    except Exception as exc:  # noqa: BLE001
        return f"unknown ({exc})"


def docx_parts(data: bytes) -> dict[str, str]:
    z = zipfile.ZipFile(io.BytesIO(data))
    return {n: z.read(n).decode("utf-8", "replace") for n in z.namelist() if n.startswith("word/") and n.endswith(".xml")}


def tracked(data: bytes) -> dict:
    """What the saved Word file holds: insertions, deletions, comments, their authors."""
    p = docx_parts(data)
    doc = p.get("word/document.xml", "")
    return {"ins": len(re.findall(r"<w:ins\b", doc)), "del": len(re.findall(r"<w:del\b", doc)),
            "comments": len(re.findall(r"<w:comment\b", p.get("word/comments.xml", ""))),
            "authors": sorted(set(re.findall(r'w:author="([^"]*)"', doc + p.get("word/comments.xml", "")))),
            "comment_text": re.findall(r"<w:t[^>]*>([^<]*)</w:t>", p.get("word/comments.xml", "")),
            "text": " ".join(re.findall(r"<w:t[^>]*>([^<]*)</w:t>", doc))}
