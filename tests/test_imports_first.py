"""Any of the ways in can be the first thing a program imports: no circle among Nova's modules depends on which was imported before."""
import subprocess
import sys
from pathlib import Path

FIRST = ("nova.hub", "nova.engine", "nova.mcp", "nova.web.server", "nova.cli", "nova.approved")


def test_each_way_in_imports_first_in_a_fresh_process():
    root = Path(__file__).resolve().parents[1]
    running = {name: subprocess.Popen([sys.executable, "-c", f"import {name}"], cwd=root, stderr=subprocess.PIPE, text=True) for name in FIRST}
    failed = {name: said[-600:] for name, p in running.items() if (said := p.communicate(timeout=60)[1]) is not None and p.returncode}
    assert not failed, failed
