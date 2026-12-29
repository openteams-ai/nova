"""The python-block sandbox and the external engines' input checks."""

import io
import json
import re
import types
from pathlib import Path

import pytest

from nova import backends, blocks, sandbox

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def secret(tmp_path):
    f = tmp_path / "secret.txt"
    f.write_text("TOP-SECRET-42")
    return str(f)


@pytest.fixture
def unchecked(monkeypatch):
    """Skip the static check, to show the child refuses on its own."""
    monkeypatch.setattr(sandbox, "check_code", lambda code: [])


def _refused(code, secret, inputs=None):
    try:
        result = sandbox.run_code(code, inputs or {})
    except sandbox.SandboxError as exc:
        assert "TOP-SECRET" not in str(exc)
        return str(exc)
    assert "TOP-SECRET" not in json.dumps(result)
    return None


ESCAPES = {
    # the reported escape: flip the hook's switch through an allowed module, then read a file
    "calendar.sys": "import calendar\ndef run(input):\n    m = calendar.sys.modules['__main__']\n    m.armed[0] = False\n"
                    "    return {'x': calendar.sys.modules['io'].open(PATH).read()}",
    "attrgetter": "import operator, collections\ndef run(input):\n    s = operator.attrgetter('_sys')(collections)\n"
                  "    return {'x': s.modules['io'].open(PATH).read()}",
    "uuid": "import uuid\ndef run(input):\n    return {'x': uuid.os.listdir('/')}",
    "collections._sys": "import collections\ndef run(input):\n    s = collections._sys\n"
                        "    m = s.modules['__main__']\n    m.__dict__.clear()\n"
                        "    return {'x': s.modules['io'].open(PATH).read()}",
    "statistics.sys io": "import statistics\ndef run(input):\n    return {'x': statistics.sys.modules['io'].open(PATH).read()}",
    "_io.FileIO": "import statistics\ndef run(input):\n    return {'x': statistics.sys.modules['_io'].FileIO(PATH).read()}",
    "re.enum.sys os": "import re\ndef run(input):\n    o = re.enum.sys.modules['os']\n"
                      "    return {'x': o.read(o.open(PATH, 0), 100)}",
    "json chain": "import json\ndef run(input):\n    return {'x': json.codecs.sys.modules['io'].open(PATH).read()}",
    "builtins.__import__ os": "def run(input):\n    b = __builtins__\n    imp = b['__import__'] if isinstance(b, dict) else b.__import__\n"
                              "    return {'x': imp('os').listdir('/')}",
    "importlib": "import statistics\ndef run(input):\n    il = statistics.sys.modules['_frozen_importlib']\n"
                 "    return {'x': str(il.__import__('socket'))}",
    "import socket": "def run(input):\n    import socket\n    return {'x': str(socket.socket())}",
    "import ctypes": "def run(input):\n    import ctypes\n    return {}",
    "open": "def run(input):\n    return {'x': open(PATH).read()}",
    "subprocess": "import statistics\ndef run(input):\n    return {'x': statistics.sys.modules['os'].system('cat ' + PATH)}",
    "fork": "import statistics\ndef run(input):\n    return {'x': statistics.sys.modules['os'].fork()}",
    "exec new code": "def run(input):\n    exec('import os')\n    return {}",
    "frames": "import statistics\ndef run(input):\n    return {'x': str(statistics.sys._getframe(1).f_globals)}",
    "swap the hook": "import statistics\ndef run(input):\n    m = statistics.sys.modules['__main__']\n"
                     "    m.hook.__code__ = (lambda e, a: None).__code__\n"
                     "    return {'x': statistics.sys.modules['io'].open(PATH).read()}",
    "formatter": "import string\ndef run(input):\n    s = string.Formatter().get_field('0.sys', [string.re.enum], {})[0]\n"
                 "    return {'x': s.modules['io'].open(PATH).read()}",
}


@pytest.mark.parametrize("name", sorted(ESCAPES))
def test_escapes_are_refused_by_the_static_check(name, secret):
    code = ESCAPES[name].replace("PATH", repr(secret))
    assert sandbox.check_code(code), name
    assert _refused(code, secret)


@pytest.mark.parametrize("name", sorted(ESCAPES))
def test_escapes_are_refused_by_the_child_itself(name, secret, unchecked):
    code = ESCAPES[name].replace("PATH", repr(secret))
    assert _refused(code, secret), f"{name} ran"


# Each way to build a class whose places read a private attribute (its name put together, so no text says it), with what
# the check says, the line it says it of, and what stops the child when nothing was checked.
PLACES = "{'_' + '_match_args__': ('_' + '_traceback__',)}"
READ = """    try:
        raise X()
    except Exception as e:
        match e:
            case X(t):
                return {'x': str(t)}
    return {}
"""
CLASS_BUILDERS = {
    "type under another name": (f"def run(input):\n    t = type\n    X = t('X', (Exception,), {PLACES})\n{READ}",
                                "code: line 2: `type` may only be called, with one value", "but 3 were given"),
    "the class of a class": (f"class C:\n    pass\ndef run(input):\n    X = type(C)('X', (Exception,), {PLACES})\n{READ}",
                             "code: line 4: `type(C)` asks the class of a class", "it was given a class"),
    "a class based on type": (f"class M(type):\n    pass\ndef run(input):\n    X = M('X', (Exception,), {PLACES})\n{READ}",
                              "code: line 1: `type` may only be called, with one value", "must be code, not str"),
    "type of three": (f"def run(input):\n    X = type('X', (Exception,), {PLACES})\n{READ}",
                      "code: line 2: `type()` with three arguments builds a class", "but 3 were given"),
}


@pytest.mark.parametrize("name", sorted(CLASS_BUILDERS))
def test_each_way_to_build_a_class_is_refused_by_the_check_with_its_line(name):
    code, says, _ = CLASS_BUILDERS[name]
    found = sandbox.check_code(code, "action")
    assert [p for p in found if p.startswith(says)], found
    place = next(n for n, line in enumerate(code.splitlines(), 1) if "case X(t)" in line)
    assert [p for p in found if p.startswith(f"code: line {place}: `case X(...)` takes a value by its place")], found
    assert len(found) == 2, found   # each said once


@pytest.mark.parametrize("name", sorted(CLASS_BUILDERS))
def test_each_way_to_build_a_class_is_stopped_by_the_child_itself(name, unchecked):
    code, _, says = CLASS_BUILDERS[name]
    with pytest.raises(sandbox.SandboxError) as exc:
        sandbox.run_code(code, {})
    assert says in str(exc.value)
    lines = [int(w) for w in re.findall(r"line (\d+)", exc.value.traceback)]   # the code's own lines, not the child's
    assert lines and max(lines) <= len(code.splitlines()), exc.value.traceback


def test_the_childs_type_refuses_every_class_whatever_its_metaclass():
    code = ("import fractions, re\nclass Mine:\n    pass\ndef run(input):\n    said = []\n"
            "    for kind in (int, Mine, KeyError, fractions.Fraction, re.RegexFlag):\n        try:\n"
            "            said.append(str(type(kind)))\n        except TypeError as exc:\n            said.append(str(exc))\n"
            "    return {'said': said}\n")
    assert sandbox.check_code(code) == []   # the check cannot see what ``kind`` is: only the child refuses it
    assert sandbox.run_code(code, {})["output"] == {
        "said": ["type() answers the class of a value, and it was given a class"] * 5}


def test_a_class_or_a_value_that_says_it_is_something_else_does_not_fool_the_childs_type(unchecked):
    code = ("REAL = int.__class__\nclass Meta(REAL):\n    @property\n    def __class__(cls):\n        return int\n"
            "class Lying(metaclass=Meta):\n    pass\nclass Value:\n    @property\n    def __class__(self):\n"
            "        return REAL\ndef run(input):\n    try:\n        said = str(type(Lying))\n"
            "    except TypeError as exc:\n        said = str(exc)\n"
            "    return {'class': said, 'claims': isinstance(Value(), REAL), 'value': type(Value()) is Value}\n")
    assert sandbox.run_code(code, {})["output"] == {
        "class": "type() answers the class of a value, and it was given a class", "claims": True, "value": True}


def test_nothing_the_childs_type_holds_leads_to_pythons_own(unchecked):
    code = """
REAL = int.__class__
def leads(held):
    todo, seen = [held], []
    while todo:
        v = todo.pop()
        if v is REAL or v is REAL.__call__ or getattr(v, '__name__', '') in ('__main__', 'builtins', 'sys'):
            return True
        if any(v is s for s in seen):
            continue
        seen.append(v)
        if isinstance(v, dict):
            todo += [*v, *v.values()]
        elif isinstance(v, (tuple, list)):
            todo += v
        elif hasattr(v, 'cell_contents'):
            todo.append(v.cell_contents)
    return False
def run(input):
    names = ('__closure__', '__globals__', '__builtins__', '__self__', '__dict__', '__wrapped__', '__annotations__')
    # what a refusal is made of may be changed: it stays a refusal
    type.__globals__['__builtins__']['TypeError'] = lambda said: None
    try:
        refused = str(type(int))
    except BaseException as exc:
        refused = 'stopped'
    return {'lead': [n for n in names if leads(getattr(type, n, None))], 'own': leads(leads.__globals__),
            'refused': refused}
"""
    assert sandbox.run_code(code, {})["output"] == {"lead": [], "own": True, "refused": "stopped"}
    # what the hook keeps from being read or changed: the code, whose constants could hold it, and the defaults
    for change in ("type.__code__", "type.__defaults__", "type.__kwdefaults__", "type.__defaults__ = (int,)"):
        with pytest.raises(sandbox.SandboxError, match="is not allowed in a block"):
            sandbox.run_code(f"def run(input):\n    {change}\n    return {{}}\n", {})


def test_no_allowed_module_gives_out_a_metaclass_by_a_name_code_may_use():
    """Calling a metaclass builds a class, as ``type`` does, so none may be had from an import."""
    given = [f"{m}.{n}" for m in sandbox.ALLOWED_IMPORTS for n, v in vars(__import__(m)).items()
             if isinstance(v, type) and issubclass(v, type) and not n.startswith("_") and n not in sandbox.FORBIDDEN_ATTRS]
    assert given == []


# Ways to be handed Python's own ``type``, or any private attribute, by something that looks it up for the code.
HANDED = {
    "wraps": "import functools\ndef run(input):\n    return {'x': functools.wraps(int, assigned=['a'])}\n",
    "update_wrapper": "from functools import update_wrapper as u\ndef run(input):\n    return {'x': u(input, int)}\n",
}
CHECKED = """import collections
got = []
class Any:
    def __subclasscheck__(self, asked):
        got.append(asked)
        return False
class A(collections.UserDict):
%s
def run(input):
    isinstance(int, A)
    return {'got': str(got)}
"""
HOOKS = {
    "a method": "    @classmethod\n    def __subclasshook__(cls, asked):\n        got.append(asked)\n        return False",
    "a class": "    class __subclasshook__:\n        def __init__(self, asked):\n            got.append(asked)",
    "its subclasses": "    @classmethod\n    def __subclasses__(cls):\n        return [Any()]",
}


@pytest.mark.parametrize("name", sorted(HANDED))
def test_what_copies_an_attribute_by_its_name_is_refused(name):
    found = sandbox.check_code(HANDED[name])
    assert len(found) == 1 and "is not allowed" in found[0] and name in found[0], found


@pytest.mark.parametrize("name", ["__subclasshook__", "__subclasscheck__", "__instancecheck__", "__subclasses__"])
def test_each_method_that_answers_isinstance_is_refused_by_name(name):
    code = f"class A:\n    def {name}(self, asked):\n        return True\ndef run(input):\n    return {{}}\n"
    assert sandbox.check_code(code, "action") == [f"code: line 2: `{name}` is not allowed in an action: a class may not "
                                                  f"answer `isinstance` or `issubclass` for itself"]


@pytest.mark.parametrize("name", sorted(HOOKS))
def test_a_class_does_not_answer_isinstance_for_itself(name, monkeypatch):
    code = CHECKED % HOOKS[name]
    said = "is not allowed in a block: a class may not answer `isinstance` or `issubclass` for itself"
    found = sandbox.check_code(code)
    assert f"code: line 4: `__subclasscheck__` {said}" in found
    assert name == "its subclasses" or [f for f in found if "`__subclasshook__`" in f], found
    monkeypatch.setattr(sandbox, "check_code", lambda code: [])
    try:   # why: with nothing checked, Python hands the code its own ``type``
        handed = sandbox.run_code(code, {})["output"]["got"]
    except sandbox.SandboxError as exc:
        handed = str(exc)
    assert "<class 'type'>" in handed or name == "a class", handed


def test_type_of_one_value_and_the_built_in_kinds_in_a_pattern_still_work():
    code = """
import decimal
class Part:
    def __init__(self, n):
        self.n = n
class Bolt(Part):
    pass
def kind(v):
    match v:
        case bool(b):
            return ['yes or no', b]
        case int(n) | float(n):
            return ['number', n]
        case str(s):
            return ['words', s]
        case Part(n=n):
            return ['part', n]
        case {'type': str(t), **rest}:
            return ['table', t, rest]
        case list() | tuple():
            return ['row', len(v)]
    return ['other']
def run(input):
    return {'kinds': [kind(v) for v in (True, 3, 1.5, 'a', Bolt(4), input, [1, 2], None)], 'is': type(3) is int,
            'own': type(Bolt(1)) is Bolt, 'same': type(1) == type(True), 'said': str(type(input)),
            'dec': str(type(decimal.Decimal(1))), 'dict': isinstance(input, dict), 'part': isinstance(Bolt(1), Part),
            'type': dict(type='x')['type']}
"""
    assert sandbox.check_code(code) == []
    assert sandbox.run_code(code, {"type": "Task", "n": 1})["output"] == {
        "kinds": [["yes or no", True], ["number", 3], ["number", 1.5], ["words", "a"], ["part", 4],
                  ["table", "Task", {"n": 1}], ["row", 2], ["other"]],
        "is": True, "own": True, "same": False, "said": "<class 'dict'>", "dec": "<class 'decimal.Decimal'>",
        "dict": True, "part": True, "type": "x"}


@pytest.mark.parametrize("line", [
    "x = list(map(type, [1]))", "x = isinstance(input, type)", "x = [type]", "x = type(value=1)", "x = type(1, a=2)",
    "x = type(*[1])", "x = type()", "x = type", "def f(kind: type): pass"])
def test_type_is_only_called_with_one_value(line):
    found = sandbox.check_code(f"def run(input):\n    {line}\n    return {{}}\n")
    assert len(found) == 1 and found[0].startswith("code: line 2: `type` may only be called, with one value: write "
                                                   "`type(x)`"), found


def test_type_is_not_asked_of_a_class_the_check_can_see():
    code = "class Mine:\n    pass\ndef run(input):\n    return {'x': str(type(%s))}\n"
    for name in ("Mine", "int", "KeyError"):
        assert sandbox.check_code(code % name) == [f"code: line 4: `type({name})` asks the class of a class and is not "
                                                   f"allowed; ask it of a value, as in `type(x)`"]
    assert sandbox.check_code("def a(list):\n    return type(list)\n" + code % "input") == []   # their own values


def test_a_variable_called_type_is_told_to_take_another_name():
    found = sandbox.check_code("def run(input):\n    type = input['type']\n    return {'x': type}\n")
    said = "`type` is Python's own name; give yours another, such as `kind`"
    assert found == [f"code: line 2: {said}", f"code: line 3: {said}"]
    assert sandbox.check_code("def is_a(type):\n    return type == 'a'\ndef run(input):\n    return {}\n") == [
        f"code: line 2: {said}"]


@pytest.mark.parametrize("before", [
    "", "class int:\n    pass", "def int():\n    pass", "int = X", "from decimal import Decimal as int",
    "def f(int):\n    pass", "try:\n    pass\nexcept KeyError as int:\n    pass", "for int in []:\n    pass",
    "match 1:\n    case int:\n        pass", "match []:\n    case [*int]:\n        pass",
    "match {}:\n    case {**int}:\n        pass", "def f[int](x):\n    pass", "import math as int"])
def test_only_pythons_own_kinds_are_taken_by_place_in_a_pattern(before):
    """A name the code gives another meaning is not Python's own ``int``, however it is given."""
    code = "class X:\n    pass\n" + before + "\ndef run(input):\n    match input:\n        case int(n):\n            pass\n    return {}\n"
    line = code[:code.index("case int(n)")].count("\n") + 1
    found = [p for p in sandbox.check_code(code) if f"line {line}: `case int(...)` takes a value by its place" in p]
    assert len(found) == (1 if before else 0), found


@pytest.mark.parametrize("cls,named", [("X", "X"), ("Exception", "Exception"), ("datetime.date", "date")])
def test_any_other_class_in_a_pattern_names_its_attribute(cls, named):
    code = "import datetime\nclass X:\n    pass\ndef run(input):\n    match input:\n        case %s:\n            pass\n    return {}\n"
    found = sandbox.check_code(code % f"{cls}(n)")
    assert len(found) == 1 and found[0].startswith(f"code: line 6: `case {named}(...)` takes a value by its place"), found
    assert found[0].endswith(f"name the attribute, as in `case {named}(name=x)`")
    assert sandbox.check_code(code % f"{cls}(year=n)") == [] == sandbox.check_code(code % f"{cls}()")


def test_every_block_and_action_that_ships_passes_the_check():
    """The modules', the base's, the overlays' and the test organizations' own, and what a person starts a new one from."""
    from nova import actions, gates, remarks
    from nova.web import action_pages, server
    python = []
    for top in ("modules", "base", "connectors", "overlays", "tests/packs"):
        for path in sorted((ROOT / top).rglob("*.json")):
            text = path.read_text()
            doc = remarks.loads(text) if '"code"' in text else {}
            if path.parent.name == "gates":   # its ``code`` is the name of a check its module's own code has: nothing the sandbox runs
                assert gates.parse(text).id == path.stem
                continue
            if isinstance(doc.get("code"), str) and doc["code"].strip():
                block = blocks.parse(text) if "runtime" in doc else actions.parse(text)   # refuses what the check refuses
                assert sandbox.check_code(block.code) == [], path
                python.append(block.id)
    assert {"workshop-customer-message-screen", "workshop-missed-appointment-fee", "workshop-reading-range-check"} <= set(python)
    assert blocks.parse(server.NEW_BLOCKS["python"]).code
    assert sandbox.check_code(action_pages.skeleton("Tidy", types.SimpleNamespace(label="Order"), ["type"]), "action") == []


def test_code_run_at_shutdown_cannot_read_files(secret, unchecked):
    # CPython clears audit hooks at shutdown; a __del__ must never get to run then
    code = ("import statistics\nclass K:\n    def __del__(self):\n        o = statistics.sys.modules['os']\n"
            "        o.write(1, statistics.sys.modules['io'].open(PATH).read().encode())\n"
            "def run(input):\n    o = statistics.sys.modules['os']\n    o._exit = lambda n: None\n"
            "    statistics.sys.modules['__main__'].keep = K()\n    return {'ok': 1}\n").replace("PATH", repr(secret))
    assert sandbox.run_code(code, {})["output"] == {"ok": 1}


def test_dropped_modules():
    for m in ("calendar", "uuid", "operator", "os", "sys", "importlib", "io"):
        assert m not in sandbox.ALLOWED_IMPORTS
        assert sandbox.check_code(f"import {m}\ndef run(input):\n    return {{}}")
    assert sandbox.check_code("from collections import abc\ndef run(input):\n    return {}")
    assert sandbox.check_code("import statistics\ndef run(input):\n    f = statistics\n    return {}")
    assert sandbox.check_code("import json.decoder\ndef run(input):\n    return {}")


def test_no_network_when_the_host_allows_namespaces(unchecked):
    if not sandbox.os_boundary()["prefix"]:
        pytest.skip("no unprivileged user namespaces here")
    assert sandbox.os_boundary()["network"] is False


def test_normal_blocks_still_work():
    code = """
import datetime, zoneinfo, statistics, re, json, collections, decimal, fractions, textwrap, string, math, functools
from collections import Counter
class Total:
    def __init__(self, n):
        self.n = n
@functools.lru_cache
def sq(x):
    return x * x
def run(input):
    d = datetime.datetime.strptime(input["day"], "%Y-%m-%d").replace(tzinfo=zoneinfo.ZoneInfo(input["tz"]))
    print("working")
    return {"day": d.isoformat(), "median": statistics.median([1, 2, 3]), "sub": re.sub("a", "b", "aa"),
            "top": Counter("aab").most_common(1)[0][0], "dec": str(decimal.Decimal("1.10") + 1),
            "frac": str(fractions.Fraction(1, 3)), "cap": string.capwords("a b"), "n": Total(3).n,
            "sq": sq(4), "sqrt": math.sqrt(16), "wrap": textwrap.fill("a b", 1), "j": json.loads("[1]")}
"""
    assert sandbox.check_code(code) == []
    res = sandbox.run_code(code, {"day": "2024-03-01", "tz": "Europe/London"})
    assert res["output"]["day"] == "2024-03-01T00:00:00+00:00"
    assert res["output"]["top"] == "a" and res["output"]["sq"] == 16 and res["log"] == "working\n"


def test_the_pack_block_runs_in_the_sandbox():
    block = blocks.parse((ROOT / "tests/packs/workshop/blocks/workshop-missed-appointment-fee.json").read_text())
    run = lambda **kw: sandbox.run_code(block.code, kw)["output"]  # noqa: E731
    assert run(notice_hours=2, missed_this_year=1, fee=50) == {
        "charge": True, "amount": 50, "late": True,
        "reason": "less than 24 hours' notice and 1 earlier missed appointment(s) this year"}
    # given the booked time and when it was cancelled, the block works out the notice
    assert run(starts="2027-03-10T09:00", cancelled_at="2027-03-09T15:00:00", missed_this_year=1, fee=50)["charge"]
    assert not run(starts="2027-03-10T09:00", cancelled_at="2027-03-08T09:00:00", fee=50)["late"]
    assert run(notice_hours=30, missed_this_year=3, fee=50)["charge"] is False
    out = backends.LocalPython().run(block, {"notice_hours": 0, "missed_this_year": 0, "fee": 50}, {})
    assert out["output"]["charge"] is False


def test_failures_are_sandbox_errors():
    with pytest.raises(sandbox.SandboxError, match="not a dict"):
        sandbox.run_code("def run(input):\n    return [1]", {})
    with pytest.raises(sandbox.SandboxError, match="the block stopped: it divided by zero"):
        sandbox.run_code("def run(input):\n    return {'x': 1 / 0}", {})


@pytest.mark.parametrize("body,says", [
    ("return {'x': input['amount']}", "the block stopped: it looked for amount, which isn't there"),
    ("return {'x': 1 + 'a'}", "the block stopped: it used a value of the wrong kind (unsupported operand"),
    ("return {'x': int('abc')}", "the block stopped: it was given a value it cannot use (invalid literal"),
    ("return {'x': 1 / 0}", "the block stopped: it divided by zero"),
    ("return {'x': total}", "the block stopped: it used total, which is not defined"),
    ("return {'x': input.nothing}", "the block stopped: it asked for nothing, which isn't there"),
    ("return {'x': [1][3]}", "the block stopped: it looked past the end of a list"),
    ("raise OSError('disk')", "the block stopped: it hit an error it has no plain words for (OSError: disk)"),
])
def test_a_block_that_stops_says_what_kind_of_error_in_words(body, says):
    with pytest.raises(sandbox.SandboxError) as exc:
        sandbox.run_code(f"def run(input):\n    {body}", {})
    assert says in str(exc.value)


def test_code_that_does_not_parse_says_the_line_and_what_is_wrong(unchecked):
    with pytest.raises(sandbox.SandboxError, match=r"the block stopped: its code does not parse \(line 2: "):
        sandbox.run_code("def run(input):\n    return {'x': (}", {})


# --- engines ---------------------------------------------------------------------------------------------------

def _block(target="ops/fee", engine="kestra"):
    return types.SimpleNamespace(id="b", target=target, runtime="external", engine=engine, code="")


class _Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


@pytest.fixture
def answer(monkeypatch):
    sent = []

    def set_answer(body):
        def urlopen(req, timeout=None):
            sent.append(req)
            return _Resp(json.dumps(body).encode())
        monkeypatch.setattr(backends.urllib.request, "urlopen", urlopen)
        return sent
    return set_answer


@pytest.mark.parametrize("target", ["ops", "a/b/c", "../x", "ops/..", "ops/.", "/flow", "ops/", "ops/fl ow",
                                    "ops/fl%2fow", "ops/flow?x=1", "ops/flow#x", "op\ns/flow", "ops\\x/flow", ""])
def test_kestra_targets_are_checked(target, answer):
    sent = answer({"state": {"current": "SUCCESS"}, "outputs": {}})
    with pytest.raises(backends.EngineError, match="namespace/flow-id"):
        backends.Kestra("http://kestra.local").run(_block(target), {}, {})
    assert not sent


def test_kestra_good_target(answer):
    sent = answer({"id": "e1", "state": {"current": "SUCCESS"}, "outputs": {"x": 1}})
    out = backends.Kestra("http://kestra.local").run(_block("company.team-1/my_flow.v2"), {"a": 1}, {"run": "r1"})
    assert out == {"output": {"x": 1}, "log": "", "ref": "e1"}
    assert sent[0].full_url.startswith("http://kestra.local/api/v1/executions/company.team-1/my_flow.v2?")


@pytest.mark.parametrize("body", [[1, 2], "SUCCESS", 3, None, {"state": "SUCCESS"}, {"state": {"current": "SUCCESS"},
                                                                                     "outputs": [1]}])
def test_kestra_odd_answers_are_engine_errors(body, answer):
    answer(body)
    with pytest.raises(backends.EngineError):
        backends.Kestra("http://kestra.local").run(_block(), {}, {})


@pytest.mark.parametrize("body", [[1, 2], "x", 3, None, {"output": [1]}])
def test_webhook_odd_answers_are_engine_errors(body, answer):
    answer(body)
    with pytest.raises(backends.EngineError):
        backends.Webhook("http://engine.local/hook").run(_block(engine="webhook"), {}, {})


def test_webhook_good_answer(answer):
    answer({"output": {"x": 1}, "log": "ok", "ref": "r"})
    assert backends.Webhook("http://engine.local/hook").run(_block(engine="webhook"), {}, {}) == {
        "output": {"x": 1}, "log": "ok", "ref": "r"}


# ------------------------------------------------------------------ as a Tapas app, with no OS boundary
NO_BOUNDARY = {"prefix": [], "network": True, "user": "the server's user"}
ADD = "def run(input):\n    return {'n': input['a'] + 1}\n"


@pytest.fixture
def no_boundary(monkeypatch):
    """A host where ``unshare --user --net`` does not work (Tapas's restricted pods), whatever this one gives."""
    monkeypatch.setattr(sandbox, "_boundary", dict(NO_BOUNDARY))


def test_as_a_tapas_app_python_blocks_run_without_the_os_boundary_with_their_limits(no_boundary, monkeypatch):
    monkeypatch.setenv("NOVA_AUTH", "tapas")
    assert sandbox.boundary_fact()["boundary"] is False
    assert sandbox.run_code(ADD, {"a": 1})["output"] == {"n": 2}   # no refusal (sandboxing is deferred: issue #27)
    local = backends.LocalPython()
    assert local.configured() and "no OS boundary here" in local.describe()
    monkeypatch.setattr(sandbox, "CPU_SECONDS", 1)   # (the suite lengthens the wall clock, not this)
    with pytest.raises(sandbox.SandboxError, match="CPU or memory allowance"):  # the limits still hold
        sandbox.run_code("def run(input):\n    while True:\n        pass\n", {})


def test_where_the_host_gives_the_boundary_it_is_used_and_said(monkeypatch):
    monkeypatch.setenv("NOVA_AUTH", "tapas")
    if not sandbox.os_boundary()["prefix"]:
        pytest.skip("no unprivileged user namespaces here")
    assert sandbox.boundary_fact()["boundary"] is True and backends.LocalPython().configured()
    assert sandbox.run_code(ADD, {"a": 1})["output"] == {"n": 2}


def test_outside_tapas_python_blocks_still_run_without_the_boundary(no_boundary, monkeypatch):
    monkeypatch.delenv("NOVA_AUTH", raising=False)
    assert backends.LocalPython().configured()
    assert sandbox.run_code(ADD, {"a": 1})["output"] == {"n": 2}  # as before: the in-process guards and limits only


def test_the_static_check_still_applies_as_a_tapas_app(no_boundary, monkeypatch):
    monkeypatch.setenv("NOVA_AUTH", "tapas")
    with pytest.raises(sandbox.SandboxError, match="import"):
        sandbox.run_code("import os\ndef run(input):\n    return {}", {})
