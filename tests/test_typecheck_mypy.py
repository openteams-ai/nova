"""What mypy finds in a block's code and what Nova says of it (``nova/typecheck.py``, #597), on which line, and what is not said.
These run mypy, a dependency of the server: without it they fail. What needs none is in tests/test_typecheck.py."""
from pathlib import Path

import pytest

from nova import blocks, typecheck
from nova.sandbox import check_code

INPUTS = [{"name": "due", "type": "date"}, {"name": "n", "type": "number", "required": True}, {"name": "why", "type": "text", "required": True},
          {"name": "tags", "type": "list"}, {"name": "price", "type": "decimal", "default": "1.00"}, {"name": "ok", "type": "boolean"}]
OUTPUTS = [{"name": "message", "type": "string", "required": True}, {"name": "late", "type": "boolean"}, {"name": "days", "type": "number"}]
HEAD = """class Record(Protocol):
    title: str
    due: date | None
    tags: list[str]

def run(record: Record, input):
"""
FIRST = HEAD.count("\n") + 1   # the line the body of ``run`` begins on


def code(body, head=HEAD):
    source = head + "".join(f"    {line}\n" for line in body.split("\n"))
    assert check_code(source) == []
    return source


def said(body, head=HEAD):
    found = typecheck.check(code(body, head), INPUTS, OUTPUTS)
    assert found.unchecked == ""
    return [(line - head.count("\n"), words) for line, words in found.problems]


EMPTY = "a value here may be empty: check that first, as in `if x is not None`"


@pytest.mark.parametrize("body, line, words", [
    ("late = True\nreturn {'message': record.title + 1}", 2, "`+` can't take a text and a whole number"),
    ("return {'message': record.titel}", 1, "`Record` has no field `titel`: the block is given only the fields the class names"),
    ("return {\n    'late': True}", 1, "the answer lacks the output `message`"),
    ("n = input['n']\nx = input['due'] + ' at noon'\nreturn {'message': x}", 2, EMPTY),
    ("return {'message': 'a', 'days': record.due.year}", 1, "this may be empty, and then it has no `year`: check that first, as in `if x is not None`"),
    ("return {'message': input['dew']}", 1, "the block has no input `dew`"), ("return {'message': 'a', 'lte': True}", 1, "the block has no output `lte`"),
    ("return {'message': 'a', 'days': 'three'}", 1, "the output `days` is a number or an amount or nothing, and this is a text"),
    ("return 'a'", 1, "return the outputs, as a dict, not a text"), ("return {'message': tittle}", 1, "`tittle` is not defined"),
    ("if input['n'] > 3:\n    return {'message': 'a'}", 0, "`run` can end without an answer: return the outputs on every way through"),
    ("return {'message': str(int(input['due']))}", 1, EMPTY), ("return {'message': record.title.uper()}", 1, "a text has no `uper` (did you mean `upper`?)")])
def test_what_would_go_wrong_is_said_on_its_line(body, line, words):
    assert said(body) == [(line, words)]


ORDINARY = [
    "if input['due'] is not None:\n    return {'message': input['due'] + '!'}\nreturn {'message': 'none'}",
    "out = {}\nout['message'] = 'a'\nout['late'] = True\nout['days'] = input['n'] / 2\nreturn out",
    "d = {'a': 1}\nd['b'] = 'x'\nrows = []\nrows.append(1)\nrows.append('a')\nreturn {'message': d['b'].upper() + str(rows)}",
    "seen = {}\nfor t in input['tags']:\n    seen[t] = seen.get(t, 0) + 1\nreturn {'message': max(seen, key=seen.get)}",
    "x = 1\nx = 'a'\nreturn {'message': x, 'days': input['price'] * 2, 'late': input['ok']}",
    "best = None\nfor t in record.tags:\n    if best is None or t > best:\n        best = t\nreturn {'message': best or ''}",
    "def line(x):\n    return x + 1\nreturn {'message': f'{line(2)} {record.due:%d}' if record.due else 'a'}",
    "return {'message': record.title, 'days': (record.due - date(2026, 1, 1)).days if record.due else None}",
    "for i in range(input['n']):\n    pass\nreturn {**input, 'message': 'a'}", "return dict(message='a')"]


@pytest.mark.parametrize("body", ORDINARY)
def test_what_python_runs_without_trouble_is_not_said(body):
    assert said(body) == []


def test_a_block_that_takes_only_the_input_is_checked_as_well():
    assert said("return {'message': input['n'] + input['why']}", "def run(input):\n") == [(1, "`+` can't take a whole number and a text")]
    assert said("return {'message': 1 + 'a'}", "def run(input: dict[str,\n        int]) -> dict:\n") == [(1, "`+` can't take a whole number and a text")]


def test_the_fields_have_the_kinds_nova_reads_whatever_the_code_calls_by_those_names():
    head = "def date(x):\n    return x\n\nclass Record(Protocol):\n    due: date\n\ndef run(record: Record, input):\n"
    assert said("return {'message': record.due.yeer}", head) == [(1, "a date has no `yeer`")]


def test_every_python_block_that_ships_passes():
    root, n = Path(__file__).parent.parent, 0
    for path in [*root.glob("modules/*/blocks/*.json"), *root.glob("overlays/*/blocks/*.json"), *root.glob("tests/packs/*/blocks/*.json")]:
        block = blocks.parse(path.read_text())
        if block.runtime == "python":
            assert blocks.types(block) == typecheck.Found(), path
            n += 1
    assert n


# ------------------------------------------------------------------------------------------------ the text is only read
def test_the_code_is_never_run():
    source = "raise SystemExit('run!')\nwhile True:\n    pass\n\ndef run(input):\n    return {'message': 'a'}\n"
    assert typecheck.check(source, INPUTS, OUTPUTS) == typecheck.Found()


def test_nothing_in_the_text_sets_the_check_up():
    wrong = "x = 'a' + 1  # type: ignore\nreturn {'message': 'a'}"
    for first in ("# mypy: ignore-errors\n", "#mypy:ignore-errors\n", "# type: ignore\n", "# mypy: plugins=evil\n"):
        assert [w for _, w in typecheck.check(first + code(wrong), INPUTS, OUTPUTS).problems] == ["`+` can't take a text and a whole number"]
