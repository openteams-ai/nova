"""What Nova gives the type checker to read, the checker's limits, and what Nova makes of its words (``nova/typecheck.py``, #597).
No hub, no database and no mypy: what mypy itself finds is in tests/test_typecheck_mypy.py."""
import ast
import subprocess

import pytest

from nova import typecheck

HEAD = """class Record(Protocol):
    title: str
    due: date | None
    tags: list[str]

def run(record: Record, input):
"""
INPUTS = [{"name": "due", "type": "date"}, {"name": "n", "type": "number", "required": True}, {"name": "why", "type": "text", "required": True},
          {"name": "tags", "type": "list"}, {"name": "price", "type": "decimal", "default": "1.00"}, {"name": "ok", "type": "boolean"}]
OUTPUTS = [{"name": "message", "type": "string", "required": True}, {"name": "late", "type": "boolean"}, {"name": "days", "type": "number"}]


def written(source):
    text, before = typecheck._written(source, INPUTS, OUTPUTS)
    ast.parse(text)
    return "\n".join(text.split("\n")[before:])


def test_the_fields_have_the_kinds_nova_reads_whatever_the_code_calls_by_those_names():
    text = written("def date(x):\n    return x\n\nclass Record(Protocol):\n    due: date | None\n    how: Literal['a', 'b']\n    tags: list[str]\n"
                   "\ndef run(record: Record, input):\n    return {}\n")
    assert "    due: (__nova_date__ | None)\n    how: (__nova_Literal__['a', 'b'])\n    tags: (list[str])\n" in text
    assert "def run(record: Record, input: __nova_input__) -> __nova_output__:" in text


def test_a_dict_or_a_list_that_is_kept_holds_whatever_is_put_in_it():
    text = written("def run(input):\n    a, b = {}, []\n    out = {'x': 1}\n    rows = []\n    return {'message': 'a'}\n")
    assert "    out = __nova_dict__({'x': 1})\n    rows = __nova_list__([])\n    return {'message': 'a'}\n" in text


def test_a_comment_sets_nothing_up():
    text = written("# mypy: ignore-errors\n#mypy:plugins=x\ndef run(input):\n    x = 1  # type: ignore\n    return {'message': 'a'}\n")
    assert "mypy:" not in text and "type:" not in text and text.count("#") == 3


@pytest.mark.parametrize("message, kind, words", [
    ('Unsupported operand types for + ("str" and "int")', "operator", "`+` can't take a text and a whole number"),
    ('Unsupported operand types for + ("None" and "int")', "operator", "a value here may be empty: check that first, as in `if x is not None`"),
    ('"Record" has no attribute "titel"', "attr-defined", "`Record` has no field `titel`: the block is given only the fields the class names"),
    ('TypedDict "__nova_input__" has no key "dew"', "typeddict-item", "the block has no input `dew`"),
    ('Missing key "message" for TypedDict "__nova_output__"', "typeddict-item", "the answer lacks the output `message`"),
    ("Missing return statement", "return", "`run` can end without an answer: return the outputs on every way through"),
    ('Need type annotation for "seen"', "var-annotated", None),
    ('Argument 1 to "append" of "list" has incompatible type "str"; expected "int"', "arg-type", None)])
def test_the_checkers_words_become_novas_and_what_would_not_stop_the_code_is_left_out(message, kind, words):
    assert typecheck._told(message, kind, {"n"}, {"Record"}) == words


def test_every_line_stays_where_it_is():
    """Whatever the header of ``run`` looks like, the text the checker reads holds the code from one line on, and still reads."""
    body = "    x = {\n        'é': 1,\n    }\n    return {'message': 'é'}\n"
    for head in (HEAD, "def run(input):\n", "def run(\n    input: dict[\n        str, int],\n) -> dict[\n    str, int\n]:\n",
                 "def run(input, more={'a': 1}) -> dict:  # a: b\n", "import datetime\r\nclass Record(Protocol):\r\n    date: datetime.date; a: list[\r\n  str]\r\n"
                 "\r\ndef run(input, record: Record):\r\n"):
        source = head + body
        text, before = typecheck._written(source, INPUTS, OUTPUTS)
        ast.parse(text)
        lines = text.split("\n")[before:]
        assert lines[source.count("\n") - 1] == "    return {'message': 'é'}" and lines[source.count("\n") - 3] == "        'é': 1,"
        assert "input: __nova_input__" in text and "__nova_output__" in text.split("def run", 1)[1]


# ------------------------------------------------------------------------------------------------ when it can't be made
SIMPLE = "def run(input):\n    return {'message': 1 + 'a'}\n"


def test_where_mypy_is_not_installed_the_check_says_so(monkeypatch):
    monkeypatch.setattr(typecheck, "installed", lambda: False)
    assert typecheck.check(SIMPLE, INPUTS, OUTPUTS) == typecheck.Found(
        unchecked="The types in the code were not checked: the checker (mypy) is not installed on this server.")


def test_the_check_ends_at_its_limits(monkeypatch):
    monkeypatch.setattr(typecheck, "installed", lambda: True)
    typecheck._asked.cache_clear()
    with monkeypatch.context() as slow:
        slow.setattr(typecheck, "TIMEOUT", 0.3)
        slow.setattr(typecheck, "_START", "import time\ntime.sleep(60)\n")
        assert typecheck.check(SIMPLE, INPUTS, OUTPUTS).unchecked.endswith("the checker took more than 0.3 seconds.")
    with monkeypatch.context() as big:
        big.setattr(typecheck, "_START", typecheck._START.split("sys.argv")[0] + "x = bytearray(2 * 2**30)\n")
        assert typecheck.check(SIMPLE, INPUTS, OUTPUTS).unchecked.endswith("the checker stopped before it was done.")
    assert "longer than 64 KiB" in typecheck.check(SIMPLE + "#" * typecheck.MAX_CODE, INPUTS, OUTPUTS).unchecked


def test_the_checker_is_given_nothing_of_the_servers(monkeypatch):
    ran = []

    def run(cmd, **more):
        ran.append((cmd, more))
        return subprocess.CompletedProcess(cmd, 0, "", "")
    monkeypatch.setattr(typecheck, "installed", lambda: True)
    monkeypatch.setattr(typecheck.subprocess, "run", run)
    typecheck._asked.cache_clear()
    typecheck.check(SIMPLE, INPUTS, OUTPUTS)
    (cmd, more), = ran
    assert more["env"] == {} and "-I" in cmd and {"--config-file=", "--no-site-packages", "--cache-dir=/dev/null"} <= set(cmd)
    typecheck._asked.cache_clear()
