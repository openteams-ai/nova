"""The research list of an agent that settles its own open questions (core contract 1.13, ``nova/settle.py``): its
parts are pure functions of the markdown task list an agent wrote (``items``, ``unsettled``, ``part``, ``nudge``), and
``settle`` is a profile key that is true or left out. What the module does with a list is tested directly; a step that works in
parts uses it on a note of the scratchpad (``in_parts.settle``: tests/test_step_parts.py)."""

import pytest

from nova import settle

AGENT = "service-admin-agent"
NUDGED = "(Your research list still has questions open:"


# ----------------------------------------------------------------------------------------------------------- the list
def test_a_research_list_is_the_task_lines_of_what_the_agent_wrote_and_nothing_else():
    got = settle.items("Plan.\n- [ ] one\n  * [x] two\n3. [-] three: no source\n- [] not a task\n- plain bullet\n"
                       "- [X] four\n-[ ] glued\n")
    assert got == [{"text": "one", "state": "open"}, {"text": "two", "state": "settled"},
                   {"text": "three: no source", "state": "dropped"}, {"text": "four", "state": "settled"}]
    assert settle.items("") == [] and settle.items(None) == [] and settle.items("Just words.") == []
    assert settle.unsettled(got) == ["one"] and settle.unsettled(None) == []
    assert settle.part(got) == {"kind": "research", "items": got} and settle.part([]) is None
    long = settle.items("\n".join(f"- [ ] q{i}" for i in range(settle.MAX_ITEMS + 10)))
    assert len(long) == settle.MAX_ITEMS
    assert len(settle.items("- [ ] " + "w" * 1000)[0]["text"]) == settle.MAX_TEXT


def test_the_nudge_names_only_the_questions_still_open():
    found = settle.items("- [x] What does the spec say?\n- [ ] Does the code agree?\n- [-] Who owns it? Not readable.")
    note = settle.nudge(settle.unsettled(found))
    assert note.startswith(NUDGED) and "- [ ] Does the code agree?" in note
    assert "What does the spec say?" not in note and "Who owns it?" not in note
    assert settle.LINE.match("- [-] a question") and not settle.LINE.match("- [] not a task")


# -------------------------------------------------------------------------------------------------------- the profile
def test_settle_is_a_profile_key_that_is_true_or_left_out_and_turning_it_on_is_a_change_for_a_second_owner(hub):
    from nova.hub import Invalid
    cur = hub._check_profile({**hub.member(AGENT)["profile"]}, AGENT)
    assert "settle" not in cur
    on = hub._check_profile({**cur, "settle": True}, AGENT)
    assert on["settle"] is True and "settle" not in hub._check_profile({**on, "settle": False}, AGENT)
    with pytest.raises(Invalid, match="settle is true, or left out"):
        hub._check_profile({**cur, "settle": "yes"}, AGENT)
    assert hub.profile_reduction(on, on) and not hub.profile_reduction(on, cur) and hub.profile_reduction(cur, on)
