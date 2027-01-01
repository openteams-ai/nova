"""An own action's words of why it refuses, where its run has no record yet (``start.makes``): kept and told only when Nova had
given it nothing of any record (#770)."""
import json

import pytest

from conftest import M, give_workflow_to, off_the_list
from nova import actions, asks
from test_own_actions import approved
from test_start_makes import day, runs  # noqa: F401 - day is a fixture

WORDS = "Nobody can keep the writeups: ask an admin."
ONCE = '    print("printed-inside")\n    '
RAISE = f'raise ValueError("{WORDS}")\n'
FIND = 'nova.records.find("Writeup")\n    '
GROUP = 'nova.group(input["params"]["who"] or "NOBODY")\n    '


def opening(before="", after=RAISE, params=None, **over):
    doc = {"id": "open", "title": "Open it", "record": "Writeup", "writes": {"create": ["Writeup"]}, "asks": {"Writeup": ["title"]},
           "groups": ["workshop-technician", "auditor"], "params": [{"name": n, "type": "string"} for n in ("who", "said")],
           "code": "def run(input, nova):\n" + ONCE + before + after}
    return {**doc, **over}


def stopped(hub, action, params=None, who="amara"):
    """What a start by hand of a workflow whose first step runs ``doc`` is told, as everything Nova keeps of the run."""
    approved(hub, json.dumps(action))
    said = ", ".join(f"{k} = {json.dumps(v)}" for k, v in (params or {}).items())
    text = ('id = "own-flow"\ntitle = "Own"\nrecord = "Writeup"\n[trigger]\n[start]\nto = "draft"\nmakes = "open"\n'
            '[[start.do]]\nid = "open"\ntitle = "Open"\naction = "own.open"\nreads = ["Writeup"]\nwrites = ["Writeup"]\n'
            + (f"params = {{ {said} }}\n" if said else "") + '[[state]]\nid = "draft"\nterminal = true\n')
    hub.approve_workflow(M(hub, "amara"), "own-flow", hub.propose_workflow(M(hub, "rana"), text, "own")["version"])
    give_workflow_to(hub, "own-flow", "workshop-technician")
    try:
        told = str(hub.engine.start(M(hub, who), "own-flow").get("steps"))
    except Exception as exc:  # noqa: BLE001 - a start that makes nothing is refused in the step's words
        told = str(exc)
    kept = json.dumps([*hub.db.events.find({}), *hub.db.runs.find({"workflow_id": "own-flow"}), *hub.db.items.find({})], default=str)
    return told, kept


NOBODY, SOMEBODY = "document-author", "workshop-manager"   # (groups of this organization with no one in them, and with one, not amara)


@pytest.fixture(autouse=True)
def apart(monkeypatch):
    """As an action that reads what another access scheme keeps: Nova keeps no words of it where there is no record to ask about."""
    monkeypatch.setattr(actions, "beyond_schemes", lambda hub, a: True)


@pytest.fixture
def answered(monkeypatch):
    """How many each ``nova.group`` of the action held, as it was told."""
    got, real = [], asks.Asks.group

    def group(self, member, id=None):
        out = real(self, member, id)
        got.append(len(out))
        return out
    monkeypatch.setitem(asks.CALLS, "group", group)
    return got


def kept_words(told, kept):
    assert "printed-inside" not in kept, "what it printed is not its refusal"
    assert (WORDS in told) == (WORDS in kept)
    if WORDS not in told:
        assert actions.NOT_SAID in told
    return WORDS in told


def doc(before="", **over):
    return opening(before, groups=["workshop-technician", NOBODY, SOMEBODY], **over)


def test_words_said_before_anything_is_asked_are_kept(day):  # noqa: F811
    assert kept_words(*stopped(day, doc()))


def test_who_set_it_going_is_nothing_of_a_record(day):  # noqa: F811
    assert kept_words(*stopped(day, doc(), params={"who": "{{run.started_by}}"}))


@pytest.mark.parametrize("before", [FIND, 'nova.records.find("Writeup", where={"title": "none such"})\n    ',
                                    'try:\n        nova.records.one("Writeup/writeup-none")\n    except Exception:\n        pass\n    '])
def test_once_records_were_asked_for_also_to_answer_nothing_they_are_not(day, before):  # noqa: F811
    assert not kept_words(*stopped(day, doc(before)))


def test_an_ask_that_answered_an_empty_list_keeps_them(day):  # noqa: F811
    assert not kept_words(*stopped(day, doc('assert nova.records.find("Writeup") == []\n    ')))


def test_a_group_that_holds_nobody_gave_it_nothing(day, answered):  # noqa: F811
    assert kept_words(*stopped(day, doc(f'nova.group("{NOBODY}")\n    ')))
    assert answered == [0]


def test_a_group_with_a_member_gave_it_something(day, answered):  # noqa: F811
    assert not kept_words(*stopped(day, doc(f'nova.group("{SOMEBODY}")\n    ')))
    assert answered == [1]


def test_a_group_whose_members_the_doer_may_not_see_counts_as_given(day, monkeypatch, answered):  # noqa: F811
    (one,) = day.active_holders(SOMEBODY)
    assert one["id"] != "amara"
    off_the_list(day, monkeypatch, day.member_ref_of(one).partition("/")[0], "amara")
    assert not kept_words(*stopped(day, doc(f'nova.group("{SOMEBODY}")\n    ')))
    assert answered == [0]


def test_a_parameter_that_takes_from_the_run_more_than_who_started_it_keeps_them(day):  # noqa: F811
    assert not kept_words(*stopped(day, doc(), params={"said": "{{run.input.said}}"}))


@pytest.mark.parametrize("before, said", [("", True), (FIND, False)])
def test_a_refusal_it_answers_is_kept_by_the_same_rule(day, before, said):  # noqa: F811
    told, kept = stopped(day, doc(before, after=f'return {{"refuse": "{WORDS}"}}\n', refuses=True))
    assert kept_words(told, kept) is said
