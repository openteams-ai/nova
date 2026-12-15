"""A stand-in for an outside agency's solicitation page, for recording a scene where Nova watches a web page.

    python marketing/videos/tools/watched_page.py [--port N]          serve it (a free port on 127.0.0.1 if none)
    python marketing/videos/tools/watched_page.py --switch draft --port N   move a running one to a stage
    python marketing/videos/tools/watched_page.py --check             serve, switch and read it once, then stop

The agency is invented. The page starts as the RFI ("Example Agency (invented) - Topic X: RFI"); `POST /stage?to=draft`
(or --switch draft) makes it the draft RFP, with a new closing date and one changed requirement, and `to=final` the
final RFP. `to=rfi` goes back. It binds 127.0.0.1 only. Its first output line is "Watched page on http://127.0.0.1:N/".
"""
from __future__ import annotations

import argparse
import sys
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

AGENCY = "Example Agency (invented)"
STAGES = {
    "rfi": {
        "title": f"{AGENCY} — Topic X: RFI",
        "kind": "Request for Information",
        "closes": "Responses close 2027-01-15",
        "requirement": "Respondents describe their approach to a lightweight, single-file submission package.",
        "note": "This notice asks for information only. It is not a request for proposals.",
    },
    "draft": {
        "title": f"{AGENCY} — Topic X: Draft RFP",
        "kind": "Draft Request for Proposals",
        "closes": "Comments close 2027-02-26",
        "requirement": "Proposals must include a signed cost workbook and a three-page technical volume.",
        "note": "This draft is released for comment. The final text may differ.",
    },
    "final": {
        "title": f"{AGENCY} — Topic X: RFP",
        "kind": "Request for Proposals",
        "closes": "Proposals close 2027-03-31",
        "requirement": "Proposals must include a signed cost workbook and a three-page technical volume.",
        "note": "This is the final solicitation.",
    },
}


class State:
    stage = "rfi"
    lock = threading.Lock()


def render(stage: str) -> str:
    s = STAGES[stage]
    return (f"<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\"><title>{s['title']}</title></head>"
            f"<body><h1>{s['title']}</h1><h2>{s['kind']}</h2>"
            f"<p>{s['closes']}.</p><h3>Requirement</h3><p>{s['requirement']}</p><p>{s['note']}</p></body></html>")


class Handler(BaseHTTPRequestHandler):
    def _send(self, code: int, body: str, ctype: str = "text/html; charset=utf-8"):
        data = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path.split("?")[0] not in ("/", "/index.html"):
            return self._send(404, "not found", "text/plain")
        with State.lock:
            self._send(200, render(State.stage))

    def do_POST(self):
        path, _, query = self.path.partition("?")
        to = dict(p.partition("=")[::2] for p in query.split("&") if p).get("to", "")
        if path != "/stage" or to not in STAGES:
            return self._send(400, f"POST /stage?to={'|'.join(STAGES)}", "text/plain")
        with State.lock:
            State.stage = to
        self._send(200, to, "text/plain")

    def log_message(self, *a):
        pass


def make(port: int = 0) -> ThreadingHTTPServer:
    State.stage = "rfi"
    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def switch(port: int, to: str):
    req = urllib.request.Request(f"http://127.0.0.1:{port}/stage?to={to}", method="POST")
    with urllib.request.urlopen(req, timeout=10) as r:
        return r.read().decode()


def check() -> int:
    srv = make()
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    get = lambda: urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=10).read().decode()
    try:
        assert "Topic X: RFI" in get() and "2027-01-15" in get(), "starts as the RFI"
        switch(port, "draft")
        page = get()
        assert "Draft RFP" in page and "2027-02-26" in page and "RFI" not in page and "signed cost workbook" in page
        switch(port, "final")
        assert "Topic X: RFP" in get() and "2027-03-31" in get()
        try:
            switch(port, "nonsense")
            raise AssertionError("an unknown stage was accepted")
        except urllib.error.HTTPError as e:
            assert e.code == 400
    finally:
        srv.shutdown()
    print("watched_page: ok")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=0)
    ap.add_argument("--switch", choices=list(STAGES), help="move the one running on --port to this stage, then exit")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args(argv)
    if a.check:
        return check()
    if a.switch:
        if not a.port:
            ap.error("--switch needs --port")
        print(switch(a.port, a.switch))
        return 0
    srv = make(a.port)
    print(f"Watched page on http://127.0.0.1:{srv.server_address[1]}/", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
