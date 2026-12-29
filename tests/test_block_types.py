"""A block whose types do not hold is not proposed or approved, and one in force keeps running (``nova/typecheck.py``, #597).
What mypy would answer is written here: what it finds itself is in tests/test_typecheck_mypy.py."""
import json
import subprocess
from pathlib import Path

import pytest
from conftest import M
from test_core_is_neutral import yard  # noqa: F401 - the boatyard, built once
from test_web import token

from nova import typecheck
from nova.hub import Invalid
from nova.web.server import App

WRONG = "def run(input):\n    n = input['n']\n    return {'message': n + 'a'}\n"
SAID = "code: line 3: `+` can't take a whole number and a text"


def block(code):
    return json.dumps({"id": "count", "title": "Count", "runtime": "python", "code": code,
                       "input": [{"name": "n", "type": "number", "required": True}], "output": [{"name": "message", "type": "string"}]})


@pytest.fixture
def boat(yard, monkeypatch):  # noqa: F811
    def answer(folder):
        lines = (Path(folder) / "block.py").read_text().split("\n")
        said = [f'block.py:{n}: error: Unsupported operand types for + ("int" and "str")  [operator]' for n, x in enumerate(lines, 1) if "n + 'a'" in x]
        return subprocess.CompletedProcess([], 1 if said else 0, "\n".join(said), "")
    monkeypatch.setattr(typecheck, "installed", lambda: True)
    monkeypatch.setattr(typecheck, "_run", answer)
    typecheck._asked.cache_clear()
    yield yard[0]
    typecheck._asked.cache_clear()


def unchecked(monkeypatch):
    monkeypatch.setattr(typecheck, "installed", lambda: False)


def test_a_block_whose_types_do_not_hold_is_neither_proposed_nor_approved(boat, monkeypatch):
    with pytest.raises(Invalid) as e:
        boat.propose_block(M(boat, "una"), block(WRONG))
    assert e.value.problems == [SAID]
    with monkeypatch.context() as before:   # proposed where mypy is not installed: nothing holds it up, and the approver is told
        unchecked(before)
        assert boat.propose_block(M(boat, "una"), block(WRONG))["version"] == 1
        assert any("were not checked" in n for n in boat.block_impact("count", 1))
    assert f"It can't be approved as it is: {SAID}." in boat.block_impact("count", 1)
    with pytest.raises(Invalid) as e:
        boat.approve_block(M(boat, "finn"), "count", 1)
    assert e.value.problems == [SAID]


def test_a_block_in_force_keeps_running_and_its_page_says_what_was_found(boat, monkeypatch):
    with monkeypatch.context() as before:
        unchecked(before)
        boat.propose_block(M(boat, "una"), block(WRONG))
        boat.approve_block(M(boat, "finn"), "count", 1)
    assert boat.block("count")[0].code == WRONG
    app = App(boat, dev=False)
    ask = lambda verb, path, body=b"": app.respond(verb, path, {"authorization": f"Bearer {token(boat, 'una')}",  # noqa: E731
                                                                "content-type": "application/json"}, body)[2].decode()
    page = ask("GET", "/blocks/count")
    assert "A version in force keeps running" in page and "Line 3: `+` can&#x27;t take a whole number and a text" in page
    got = json.loads(ask("POST", "/api/blocks/check", json.dumps({"source": block(WRONG)}).encode()))
    assert got == {"ok": False, "problems": [SAID], "marks": [{"line": 3, "message": SAID}], "note": ""}
    unchecked(monkeypatch)
    got = json.loads(ask("POST", "/api/blocks/check", json.dumps({"source": block(WRONG)}).encode()))
    assert got["ok"] and got["problems"] == [] and "is not installed on this server" in got["note"]
