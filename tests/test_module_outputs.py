"""Every action that is Python in a module's package says what it gives back, and no step of a shipped workflow reads more of one than
that: an organization's own version gives back what is said (nova/replaced.py, #769)."""
import json
import re

import pytest

from nova import pack as packmod

MODULES = sorted(p.parent.name for p in packmod.MODULES_DIR.glob("*/pack.py"))
FOR_EACH = {"each", "passed_over"}   # the engine's own, of a step done once for each item


def _dicts(x):
    if isinstance(x, dict):
        yield x
        x = list(x.values())
    if isinstance(x, list):
        for v in x:
            yield from _dicts(v)


def _words(x):
    if isinstance(x, dict):
        x = [v for k, v in x.items() if k != "remark"]
    if isinstance(x, list):
        for v in x:
            yield from _words(v)
    elif isinstance(x, str):
        yield x


def _read(workflow: dict, actions) -> set:
    """``{(action, key)}``: what ``workflow`` reads of the steps that name one of ``actions``, and the record the run is made about."""
    steps, each = {}, set()
    for d in _dicts(workflow):
        if d.get("action") in actions and "id" in d:
            steps.setdefault(d["id"], set()).add(d["action"])
            each |= {d["id"]} if d.get("for_each") else set()
    read = {(a, "reference") for d in _dicts(workflow) if isinstance(d.get("makes"), str) for a in steps.get(d["makes"], ())}
    for words in _words(workflow):
        for sid, named in steps.items():
            for key in re.findall(rf"(?<![\w.-]){re.escape(sid)}\.([A-Za-z_]\w*)", words):
                if not (sid in each and key in FOR_EACH):
                    read |= {(a, key) for a in named}
    return read


@pytest.fixture(scope="module")
def packs():
    return {m: packmod.load_module(str(packmod.MODULES_DIR / m)) for m in MODULES}


@pytest.mark.parametrize("mid", MODULES)
def test_every_python_action_of_a_module_says_what_it_gives(packs, mid):
    assert sorted(set(packs[mid].actions) - set(packs[mid].action_outputs)) == []
    assert [a for a, out in packs[mid].action_outputs.items() if not out] == []   # (each of them gives at least its words)


def test_a_shipped_workflow_reads_of_a_modules_action_only_what_it_says_it_gives(packs):
    says = {a: {f["name"] for f in out} for p in packs.values() for a, out in p.action_outputs.items()}
    read = set()
    for path in packmod.MODULES_DIR.glob("*/workflows/*.json"):
        read |= _read(json.loads(path.read_text()), says)
    assert sorted((a, k) for a, k in read if k not in says[a]) == []
    # (the scan finds what is read: a word in braces, a form taken whole, and the record a run is made about)
    assert {("sbir.use-template", "found"), ("dms.template-fields", "form"), ("sbir.open-batch", "reference")} <= read
