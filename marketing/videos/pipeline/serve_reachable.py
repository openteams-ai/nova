"""Run `nova` with one named loopback port reachable by the outside-page reader, for a recording only.

    python marketing/videos/pipeline/serve_reachable.py --reach 127.0.0.1:8352 [--state D] serve --dev --port 8340
    python marketing/videos/pipeline/serve_reachable.py --check

The one door is `mcp_client._allow_for_tests("127.0.0.1:<port>")`, entered here for that single port while
`nova.cli.main` runs. There is no environment variable or setting for it: the address rules stay as they are for every
other address and port. Only 127.0.0.1 and one port of the pipeline's own range (hub.PORTS, 8340 to 8399, never one
of hub.NEVER) are accepted. The hook is the one address rule, so that address is open to everything in the process that
fetches (the page reader, web agents' fetches, MCP over HTTP, outside.Service), not to the page reader alone; it holds
only the recording's static stand-in page.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
sys.path.insert(1, str(Path(__file__).resolve().parents[1]))


def parse(argv: list[str]) -> tuple[str, list[str]]:
    if len(argv) < 2 or argv[0] != "--reach":
        raise SystemExit("usage: serve_reachable.py --reach 127.0.0.1:<port> <nova arguments>")
    from pipeline import hub
    m = re.fullmatch(r"127\.0\.0\.1:([1-9]\d{3,4})", argv[1])
    if not m or int(m[1]) not in hub.PORTS or int(m[1]) in hub.NEVER:
        raise SystemExit(f"--reach takes 127.0.0.1:<port>, one port from {hub.PORTS.start} to {hub.PORTS.stop - 1} "
                         f"(never {sorted(hub.NEVER)}), written without leading zeros, not {argv[1]!r}")
    return argv[1], argv[2:]


def check() -> int:
    from nova import cli, internet, mcp_client
    from pipeline import hub
    assert parse(["--reach", "127.0.0.1:8352", "serve"]) == ("127.0.0.1:8352", ["serve"])
    for bad in ("localhost:8352", "10.0.0.1:8352", "127.0.0.1", "127.0.0.1:80", "127.0.0.1:8352,127.0.0.1:8353",
                "127.0.0.1:11434", "127.0.0.1:9980", "127.0.0.1:8080", "127.0.0.1:8200", "127.0.0.1:8310",
                "127.0.0.1:08352", "127.0.0.1:8339", "127.0.0.1:8400"):
        try:
            parse(["--reach", bad])
        except SystemExit:
            continue
        raise AssertionError(f"{bad!r} was accepted")
    assert not internet._TEST_REACHABLE
    hub.PORTS = range(1024, 65536)  # whatever the range, a port that belongs to another service is refused
    try:
        for port in sorted(hub.NEVER):
            try:
                parse(["--reach", f"127.0.0.1:{port}"])
            except SystemExit:
                continue
            raise AssertionError(f"{port} was accepted")
    finally:
        hub.PORTS = range(8340, 8400)
    with mcp_client._allow_for_tests("127.0.0.1:8352"):
        assert internet._TEST_REACHABLE == {("127.0.0.1", 8352)}
    assert not internet._TEST_REACHABLE
    # main() itself, as the hub runs it: with cli.main stood in, only the named port is let through, and a fetch of
    # another port from the same process is refused
    import http.server
    import threading
    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a):
            pass
    servers = [http.server.ThreadingHTTPServer(("127.0.0.1", 0), Quiet) for _ in "ab"]
    for srv in servers:
        threading.Thread(target=srv.serve_forever, daemon=True).start()
    ports = [srv.server_address[1] for srv in servers]
    seen = {}

    def fake(rest):
        seen["reach"] = set(internet._TEST_REACHABLE)
        for port in ports:
            try:
                internet.fetch(f"http://127.0.0.1:{port}/", {})
                seen[port] = "read"
            except internet.Blocked:
                seen[port] = "blocked"
        return 0
    real, hub_ports = cli.main, hub.PORTS
    cli.main = fake
    hub.PORTS = range(1024, 65536)  # the stand-ins here are on ephemeral ports
    try:
        assert main(["--reach", f"127.0.0.1:{ports[0]}", "serve"]) == 0
    finally:
        cli.main, hub.PORTS = real, hub_ports
        for srv in servers:
            srv.shutdown()
            srv.server_close()
    assert seen["reach"] == {("127.0.0.1", ports[0])}, seen
    assert (seen[ports[0]], seen[ports[1]]) == ("read", "blocked"), seen
    assert not internet._TEST_REACHABLE
    print("serve_reachable: ok")
    return 0


def main(argv: list[str]) -> int:
    if argv == ["--check"]:
        return check()
    netloc, rest = parse(argv)
    from nova import cli, mcp_client
    with mcp_client._allow_for_tests(netloc):
        return cli.main(rest) or 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
