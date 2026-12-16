"""What the co-editing tests (``test_coedit.py``) need around the real test Collabora: the hub's own WOPI endpoint served over
HTTP on a port the Collabora container can reach, and the person's browser (a headless Chrome through ``chrome_helper``)
open on Collabora's editor page, as Nova's editor page opens it.

The Collabora is the test one (``scripts/test-collabora.sh``, the container ``nova-test-collabora`` on 127.0.0.1:19981).
Where it is expected (CI, or ``NOVA_TEST_COLLABORA`` set) a Collabora that does not answer FAILS the test; elsewhere the
test skips. The container reaches this machine on ``NOVA_TEST_BRIDGE`` (docker's bridge, 172.17.0.1)."""

from __future__ import annotations

import json
import os
import socket
import threading
import time
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

CODE_URL = os.environ.get("NOVA_TEST_COLLABORA", "http://127.0.0.1:19981")
BRIDGE = os.environ.get("NOVA_TEST_BRIDGE", "172.17.0.1")


def expected() -> bool:
    return bool(os.environ.get("NOVA_TEST_COLLABORA") or os.environ.get("CI"))


def require_collabora() -> str:
    """The test Collabora's address, once it answers discovery (a container just started may take a while to come up)."""
    last = ""
    deadline = time.monotonic() + (120 if expected() else 3)
    while True:
        try:
            with urllib.request.urlopen(CODE_URL + "/hosting/discovery", timeout=3) as r:
                if r.status == 200:
                    return CODE_URL
        except Exception as exc:  # noqa: BLE001
            last = str(exc)
        if time.monotonic() > deadline:
            break
        time.sleep(1)
    why = f"the test Collabora does not answer at {CODE_URL} ({last}): scripts/test-collabora.sh starts it"
    if expected():
        pytest.fail(why, pytrace=False)
    pytest.skip(why)


def free_port() -> int:
    s = socket.socket()
    s.bind(("0.0.0.0", 0))
    port = s.getsockname()[1]
    s.close()
    return port


HOST_PAGE = """<!doctype html><html><head><meta charset=utf-8><title>%(who)s</title></head><body>
<form id=f method=post target=fr action="%(action)s"><input type=hidden name=access_token value="%(token)s">
<input type=hidden name=access_token_ttl value="%(ttl)s"></form>
<iframe id=fr name=fr style="width:1200px;height:800px;border:0"></iframe>
<script>
window.msgs = []; window.loaded = 0;
function post(o) { document.getElementById('fr').contentWindow.postMessage(JSON.stringify(o), '*'); }
addEventListener('message', e => {
  let d; try { d = JSON.parse(e.data); } catch (x) { return; }
  window.msgs.push({id: d.MessageId, v: d.Values});
  if (d.MessageId == 'App_LoadingStatus' && d.Values && d.Values.Status == 'Frame_Ready') post({MessageId: 'Host_PostmessageReady'});
  if (d.MessageId == 'App_LoadingStatus' && d.Values && d.Values.Status == 'Document_Loaded') window.loaded = 1;
});
document.getElementById('f').submit();
</script></body></html>"""


class WopiHost:
    """``Wopi.handle`` served over HTTP (every call a Collabora makes), and a host page per member that opens the editor on a
    session with a token ``Wopi.issue`` made, as the record's page does."""

    def __init__(self, wopi, ref: str, field: str = "file"):
        self.wopi, self.ref, self.field = wopi, ref, field
        self.port = int(wopi.cool.wopi_base.rsplit(":", 1)[1])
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
                        outer.calls.append({"method": method, "override": hdrs.get("x-wopi-override", ""),
                                            "member": claims.get("m"), "code": code, "contents": url.path.endswith("/contents"),
                                            "autosave": hdrs.get("x-cool-wopi-isautosave", "")})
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

    def page(self, who: str) -> str:
        hub, w = self.wopi.hub, self.wopi
        m = hub.member(who)
        att = hub.read_record(m, self.ref)[self.field]
        blob = (att[-1] if isinstance(att, list) else att)["blob"]
        sess = w.open(m, self.ref, self.field, blob)
        token, ttl = w.issue(m, sess["_id"], write=True, origin=f"http://127.0.0.1:{self.port}")
        ext = "docx"
        src = urllib.parse.quote(f"{w.cool.wopi_base}/wopi/files/{sess['_id']}", safe="")
        return HOST_PAGE % {"who": who, "action": f"{w.cool.action(ext, 'edit')}WOPISrc={src}&lang=en", "token": token, "ttl": ttl}

    def puts(self, member: str | None = None) -> list[dict]:
        with self.lock:
            return [c for c in self.calls if c["contents"] and c["method"] == "POST" and (member is None or c["member"] == member)]

    def stop(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
