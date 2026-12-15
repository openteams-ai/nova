"""Run `nova` with one named loopback port reachable by the outside-page reader, for a recording only.

    python marketing/videos/pipeline/serve_reachable.py --reach 127.0.0.1:8352 [--state D] serve --dev --port 8340
    python marketing/videos/pipeline/serve_reachable.py --check

The one door is `mcp_client._allow_for_tests("127.0.0.1:<port>")`, entered here for that single port while
`nova.cli.main` runs. There is no environment variable or setting for it: the address rules stay as they are for every
other address and port. Only 127.0.0.1 and one port are accepted.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))


def parse(argv: list[str]) -> tuple[str, list[str]]:
    if len(argv) < 2 or argv[0] != "--reach":
        raise SystemExit("usage: serve_reachable.py --reach 127.0.0.1:<port> <nova arguments>")
    m = re.fullmatch(r"127\.0\.0\.1:(\d{2,5})", argv[1])
    if not m or not 1024 <= int(m[1]) <= 65535:
        raise SystemExit(f"--reach takes 127.0.0.1:<port> (one loopback port, 1024 or more), not {argv[1]!r}")
    return argv[1], argv[2:]


def check() -> int:
    from nova import internet, mcp_client
    assert parse(["--reach", "127.0.0.1:8352", "serve"]) == ("127.0.0.1:8352", ["serve"])
    for bad in ("localhost:8352", "10.0.0.1:8352", "127.0.0.1", "127.0.0.1:80", "127.0.0.1:8352,127.0.0.1:8353"):
        try:
            parse(["--reach", bad])
        except SystemExit:
            continue
        raise AssertionError(f"{bad!r} was accepted")
    assert not internet._TEST_REACHABLE
    with mcp_client._allow_for_tests("127.0.0.1:8352"):
        assert internet._TEST_REACHABLE == {("127.0.0.1", 8352)}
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
