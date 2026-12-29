"""What a record must have for a block to be used on it (``nova/protocols.py``, #597): read from the code's text, one answer to
"does this type fit", and the few values the code is given. No hub and no database; the sandbox is the real one."""
import json
import re

import pytest

from nova import blocks, protocols, sandbox, schema
from nova.workflows import DefinitionError

HEAD = "class Record(Protocol):\n    title: str\n    due: date | None\n\ndef run(record: Record, input):\n"


def rtype(*fields, tid="Task", scheme="work"):
    return schema.parse_all({tid: json.dumps({"id": tid, "label": tid, "scheme": scheme, "field": list(fields)})})[tid]


def f(name, typ="string", **more):
    return {"name": name, "type": typ, **more}


def asks(*lines):
    """The protocol of a class with these lines."""
    got, said = protocols.read("class Record(Protocol):\n" + "".join(f"    {x}\n" for x in lines) + "\ndef run(record: Record, input):\n    return {}\n")
    assert said == []
    return got


# ------------------------------------------------------------------------------------------------ read from the text
def test_the_class_is_read_from_the_text_and_the_code_is_never_run():
    got, said = protocols.read(HEAD + "    return {}\n\nraise SystemExit('run!')\n")
    assert said == [] and [(w.name, w.kind, w.optional, w.line) for w in got.fields] == [("title", "str", False, 2), ("due", "date", True, 3)]
    assert (got.name, got.first, got.alone) == ("Record", True, False)


@pytest.mark.parametrize("line, kind, optional, many, choices", [
    ("x: str", "str", False, False, ()), ("x: None | int", "int", True, False, ()), ("x: list[Decimal]", "Decimal", False, True, ()),
    ("x: list[date] | None", "date", True, True, ()), ("x: Literal['low', 'high']", "Literal", False, False, ("low", "high")),
    ("x: datetime.date", "date", False, False, ()), ("x: datetime", "datetime", False, False, ()), ("x: float", "float", False, False, ()),
    ("x: bool", "bool", False, False, ())])
def test_how_a_field_is_written(line, kind, optional, many, choices):
    (w,) = asks(line).fields
    assert (w.kind, w.optional, w.many, w.choices) == (kind, optional, many, choices)


@pytest.mark.parametrize("line, said", [
    ("x: dict", "line 2: `x: dict` is no kind a record's field has here"), ("x: str | int", "line 2: `x: str | int` is no kind"),
    ("x: list", "line 2: `x: list` is no kind"), ("x: Literal[1]", "line 2: `x: Literal[1]` is no kind"),
    ("x: str = 'a'", "line 2: `x` is given a value"), ("def x(self): pass", "line 2: Record holds only the fields it needs"),
    ("pass", "line 1: Record names no field")])
def test_a_class_that_can_not_be_a_protocol_is_refused_on_its_line(line, said):
    got, problems = protocols.read(f"class Record(Protocol):\n    {line}\n\ndef run(record: Record, input):\n    return {{}}\n")
    assert got is None and len(problems) == 1 and problems[0].startswith(f"code: {said}")


def test_run_takes_one_record_and_the_input_in_either_order():
    body = "class Record(Protocol):\n    x: str\n\ndef run({}):\n    return {{}}\n"
    assert protocols.read(body.format("input, record: Record"))[0].first is False
    assert protocols.read(body.format("record: Record"))[0].alone is True
    assert "are two" in protocols.read(body.format("a: Record, b: Record"))[1][0]
    assert "`run` takes a record and the input" in protocols.read(body.format("a: Record, input, more"))[1][0]


def test_a_block_written_before_takes_no_record():
    for code in ("def run(input):\n    return {}\n", "class Protocol:\n    pass\nclass R(Protocol):\n    x: str\ndef run(input: R):\n    return {}\n"):
        assert protocols.read(code) == (None, [])
        assert protocols.provided(code) == []


def test_a_name_the_code_gives_a_meaning_of_its_own_is_its_own():
    code = ("import datetime\nclass Record(Protocol):\n    due: date\n\ndef year(date):\n    return date.year\n\n"
            "def run(record: Record, input):\n    return {'y': year(record.due), 'late': record.due < date(2026, 4, 1), 'min': datetime.MINYEAR}\n")
    assert sandbox.run_code(code, {}, record={"due": "2026-03-04"})["output"] == {"y": 2026, "late": True, "min": 1}


def test_only_protocol_and_literal_are_taken_from_typing():
    assert sandbox.check_code("from typing import Protocol, Literal\n" + HEAD + "    return {}\n") == []
    for line, name in (("from typing import Any", "Any"), ("from typing import Protocol as P", "Protocol as P"), ("from typing import *", "*")):
        said = sandbox.check_code(f"{line}\ndef run(input):\n    return {{}}\n")
        assert len(said) == 1 and said[0].startswith(f"code: line 1: `from typing import {name}` is not allowed")
    assert "`import typing` is not allowed" in sandbox.check_code("import typing\ndef run(input):\n    return {}\n")[0]


# ------------------------------------------------------------------------------------------------ does a type fit
KINDS = {"str": {"string", "text", "markdown", "choice", "member"}, "int": {"number"}, "float": {"number"}, "Decimal": {"decimal"},
         "bool": {"boolean"}, "date": {"date"}, "datetime": {"datetime"}, "Literal['a']": {"choice"}}


@pytest.mark.parametrize("written", sorted(KINDS))
def test_each_kind_is_the_kinds_of_field_it_says(written):
    for typ in ("string", "text", "markdown", "number", "decimal", "boolean", "date", "datetime", "choice", "member", "list", "object"):
        more = {"choices": ["a", "b"]} if typ == "choice" else {"scale": 2} if typ == "decimal" else {}
        said = protocols.lacks(asks(f"x: {written}"), rtype(f("x", typ, required=True, **more)))
        assert (said == []) == (typ in KINDS[written]), typ
        assert said == [] or said[0].startswith("'x' is ")


def test_two_types_with_nothing_in_common_fit_by_what_they_have():
    want = asks("title: str", "due: date | None")
    assert protocols.lacks(want, rtype(f("title", required=True), f("due", "date"), tid="Boat")) == []
    assert protocols.lacks(want, rtype(f("title", "choice", choices=["a"], required=True), f("due", "date", required=True), f("x"), tid="Letter")) == []


def test_what_a_type_lacks_is_said_by_the_fields_name():
    want = asks("title: str", "due: date", "size: Literal['s', 'l']", "tags: list[str]", "urgent: bool")
    rt = rtype(f("title"), f("size", "choice", choices=["s", "m"], required=True), f("tags", required=True), f("urgent", "boolean"))
    assert protocols.lacks(want, rt) == [
        "'title' may be empty on a task: say so in the block (`title: str | None`), or make it required there",
        "a task has no field 'due'", "'size' is never l on a task (it is one of s, m)",
        "'tags' is a short text on a task, and the block takes a list, each a text"]
    assert protocols.lacks(asks("tags: list[str]"), rtype(f("tags", "list"))) == []        # an empty list is a list


def test_a_field_kept_from_who_asks_is_said_as_one_that_is_not_there():
    rt = rtype(f("title", required=True), f("pay", "number"), f("pay_text"))
    for hidden, line in (("pay", "int"), ("pay", "str"), ("pay_text", "str | None")):   # of the right kind, of another, one that would fit
        said = protocols.lacks(asks(f"{hidden}: {line}"), rt, sees=lambda x: x["name"] == "title")
        nothing = protocols.lacks(asks(f"wage: {line}"), rt, sees=lambda x: x["name"] == "title")
        assert said == [nothing[0].replace("'wage'", f"'{hidden}'")] and len(nothing) == 1


# ------------------------------------------------------------------------------------------------ what the code is given
def test_the_code_is_given_the_fields_it_names_and_nothing_else():
    rt = rtype(f("title", required=True), f("due", "date"), f("cost", "decimal", scale=2), f("at", "datetime"), f("tags", "list"),
               f("urgent", "boolean"), f("n", "number"), f("pay", "string"))
    rec = {"title": "Hull", "due": "2026-03-04", "cost": "12.50", "at": "2026-03-04T09:30", "tags": ["a", "", "b"], "n": 3.0, "pay": "kept"}
    want = asks("title: str", "due: date | None", "cost: Decimal | None", "at: datetime | None", "tags: list[str]", "urgent: bool", "n: int | None")
    given = protocols.values(want, rt, rec)
    assert set(given) == {"title", "due", "cost", "at", "tags", "urgent", "n"} and given["urgent"] is False and given["tags"] == ["a", "b"]
    code = ("class Record(Protocol):\n    title: str\n    due: date | None\n    cost: Decimal | None\n    at: datetime | None\n    tags: list[str]\n"
            "    urgent: bool\n    n: int | None\n\ndef run(record: Record, input):\n"
            "    return {'said': str(record), 'late': record.due < date(2026, 4, 1),\n"
            "            'more': record.cost + Decimal('0.50'), 'hour': record.at.hour, 'by': input['by']}\n")
    # (whoever calls with more than it names, the code is still given only that)
    out = sandbox.run_code(code, {"by": "bo"}, record={**given, "pay": "kept"})["output"]
    assert "kept" not in out["said"] and "pay" not in out["said"] and out["said"].startswith("namespace(title='Hull', due=datetime.date(2026, 3, 4)")
    assert (out["late"], str(out["more"]), out["hour"], out["by"]) == (True, "13.00", 9, "bo")


def test_a_record_that_does_not_hold_what_its_type_promises_stops_the_block_in_words_that_quote_nothing():
    rt = rtype(f("title", required=True), f("size", "choice", choices=["s", "l", "zebra"], required=True), f("n", "number", required=True),
               f("tags", "list"))
    with pytest.raises(ValueError) as e:
        protocols.values(asks("title: str", "size: Literal['s', 'l']", "n: int", "tags: list[str]"), rt,
                         {"size": "zebra", "n": 1.5, "tags": [{"text": "finch"}]})
    assert str(e.value) == ("it can't be used on this record: 'title' is empty, and the block says it never is; 'size' is not one of s, l; "
                            "'n' is not a whole number; 'tags' is not a list, each a text")


def test_code_that_takes_a_record_is_not_run_without_one():
    with pytest.raises(sandbox.SandboxError, match="takes a record, and was given none"):
        sandbox.run_code(HEAD + "    return {}\n", {})


# ------------------------------------------------------------------------------------------------ in a block's definition
def block(runtime="python", **more):
    return json.dumps({"id": "due-line", "title": "Due line", "runtime": runtime, "output": [{"name": "message", "type": "string"}], **more})


def refused(source):
    with pytest.raises(DefinitionError) as e:
        blocks.parse(source)
    return e.value.problems


def test_a_python_block_says_it_in_its_code():
    b = blocks.parse(block(code=HEAD + "    return {'message': record.title}\n"))
    assert b.protocol.names == ["title", "due"]
    assert blocks.parse(block(code="def run(input):\n    return {'message': 'a'}\n")).protocol is None
    assert "in its code" in refused(block(code="def run(input):\n    return {}\n", record=[{"name": "title"}]))[0]
    assert "takes the record alone" in refused(block(code=HEAD.replace(", input", "") + "    return {}\n", input=[{"name": "n", "type": "number"}]))[0]


def test_an_action_is_not_given_a_record_this_way():
    from nova import actions
    with pytest.raises(DefinitionError) as e:
        actions.parse(json.dumps({"id": "tidy", "title": "Tidy", "record": "Task", "code": HEAD + "    return {}\n"}))
    assert "code: an action is given the record's fields it lists in `reads`, in `input`: write `def run(input):`" in e.value.problems


def test_a_block_without_code_lists_the_same_fields():
    record = [{"name": "title", "type": "string", "required": True}, {"name": "due", "type": "date"}]
    b = blocks.parse(block("prompt", prompt="Say when {{record.title}} is due.", record=record))
    assert [(w.name, w.kind, w.optional) for w in b.protocol.fields] == [("title", "str", False), ("due", "date", True)]
    assert blocks.render_prompt(b, {}, set()) == "Say when [title: see block-record.title in the context] is due."
    assert "{{record.pay}} is not one of the block's inputs" in refused(block("prompt", prompt="{{record.pay}}", record=record))[0]
    assert "can't ask a record for a reference" in refused(block("prompt", prompt="a", record=[{"name": "who", "type": "reference"}]))[-1]
    outside = dict(engine="webhook", target="x", record=record)
    assert blocks.parse(block("external", **outside)).protocol.names == ["title", "due"]
    assert "give the input another name" in refused(block("external", input=[{"name": "record", "type": "text"}], **outside))[0]


def test_an_engine_underneath_is_sent_the_named_fields_beside_the_inputs():
    from nova import backends
    assert backends.with_record({"n": 1}, {"record": {"title": "Hull"}}) == {"n": 1, "record": {"title": "Hull"}}
    assert backends.with_record({"n": 1}, {"run": "r"}) == {"n": 1}


# ------------------------------------------------------------------------------------------------ written into the class
def test_a_picked_field_is_written_as_the_type_has_it_and_the_type_then_fits():
    rt = rtype(f("title", required=True), f("due", "date"), f("n", "number"), f("price", "decimal", scale=2, required=True), f("done", "boolean"),
               f("level", "choice", choices=["low", "high"], required=True), f("tags", "list"), f("who", "member"), f("class"),
               f("about", "reference", target=["Task"]), f("scan", "attachment"))
    lines = {x["name"]: w.written for x in rt.fields if (w := protocols.offered(x))}
    assert lines == {"title": "title: str", "due": "due: date | None", "n": "n: float | None", "price": "price: Decimal", "done": "done: bool",
                     "level": "level: Literal['low', 'high']", "tags": "tags: list[str]", "who": "who: str | None"}
    code = "import json\r\n\r\ndef run(input):  # é\r\n    return {}\r\n"
    for x in rt.fields:
        if w := protocols.offered(x):
            code, line = protocols.with_field(code, w)
            assert code.split("\n")[line - 1] == "    " + w.written
    assert code.startswith("import json\n\nclass Record(Protocol):\n    title: str\n    due: date | None\n")
    assert code.endswith("    who: str | None\n\n\ndef run(record: Record, input):  # é\n    return {}\n")
    got, said = protocols.read(code)
    assert said == [] and got.names == list(lines) and protocols.lacks(got, rt) == []


@pytest.mark.parametrize("code, said", [
    ("def run(input:\n", "the code does not parse"), ("x = 1\n", "no `def run(input):` yet"), (HEAD + "    return {}\n", "names 'due' already, on line 3"),
    ("def run(input):\n    record = 1\n    return {}\n", "write the class yourself"), ("def run():\n    return {}\n", "write the class yourself"),
    ("class Record(Protocol): x: str\ndef run(record: Record, input):\n    return {}\n", "a line for each field")])
def test_code_a_field_can_not_be_written_into_is_left_alone_and_says_why(code, said):
    with pytest.raises(ValueError, match=re.escape(said)):
        protocols.with_field(code, protocols.Want("due", "date"))
