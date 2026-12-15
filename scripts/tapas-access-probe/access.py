"""Stand-in app: serves "ok" on 8200 and, every 20 s, tries to reach other pods of the cluster (NOVA_PROBE_TARGETS, a
comma list of addresses) on Nova's ports, with forged X-Tapas-* headers, and logs the outcome only (never a body).
Every try is a short timeout. A control line shows that the probe's network works at all (a public address)."""
import http.client
import os
import socket
import threading
import http.server
import time

WHO = os.environ.get("NOVA_PROBE_WHO", "probe")
TARGETS = [t for t in os.environ.get("NOVA_PROBE_TARGETS", "").split(",") if t]
FORGED = {"X-Tapas-Id": os.environ.get("NOVA_PROBE_FORGED_ID", "alice-a04b3dfd"), "X-Tapas-User": "alice",
          "X-Forwarded-Prefix": "/u/forged/app", "X-Forwarded-For": "127.0.0.1"}


def say(name, result):
    print(f"access-probe[{WHO}] {name}: {result}", flush=True)


def tcp(host, port):
    try:
        socket.create_connection((host, port), timeout=4).close()
        return "CONNECTED"
    except Exception as e:
        return f"unreachable ({type(e).__name__})"


def http_get(host, port, path):
    try:
        c = http.client.HTTPConnection(host, port, timeout=4)
        c.request("GET", path, headers=FORGED)
        r = c.getresponse()
        r.read(200)
        return f"ANSWERED {r.status}"
    except Exception as e:
        return f"unreachable ({type(e).__name__})"


def run():
    say("control public 1.1.1.1:443", tcp("1.1.1.1", 443))
    for t in TARGETS:
        say(f"{t}:8200 tcp", tcp(t, 8200))
        say(f"{t}:8200 GET /api/me with a forged X-Tapas-Id", http_get(t, 8200, "/api/me"))
        say(f"{t}:27017 tcp (mongod in the pod)", tcp(t, 27017))
        say(f"{t}:8888 GET /search (SearXNG in the pod)", http_get(t, 8888, "/search?q=x&format=json"))


def loop():
    while True:
        try:
            run()
        except Exception as e:
            say("error", type(e).__name__)
        time.sleep(20)


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"ok\n")

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    threading.Thread(target=loop, daemon=True).start()
    http.server.ThreadingHTTPServer(("0.0.0.0", 8200), Handler).serve_forever()
