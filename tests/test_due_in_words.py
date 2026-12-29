"""A step's ``due`` in words (``nova/workflows.py``) and in a BPMN diagram (``nova/bpmn.py``): a duration, or one
placeholder giving a date, moved by a number of days, weeks, months or years, and by a duration; and a wait's
``at`` drawn as a timer on the date. A ``due`` that is neither is refused when a workflow is written."""

import xml.etree.ElementTree as ET

import pytest

from nova import bpmn
from nova import workflows as wfmod

B = f"{{{bpmn.BPMN}}}"


def test_a_due_is_said_as_a_span_or_by_the_date_in_a_field_with_its_shifts():
    words = wfmod.due_words
    assert words("1h") == "in 1 hour" and words("2d") == "in 2 days" and words("1w") == "in 1 week"
    assert words("{{record.due}}") == "by the date in Due"
    assert words("{{record.due_on}}", {"due_on": "Due date"}) == "by the date in Due date"
    assert words("{{record.due_on}} - 2d") == "2 days before the date in Due on"
    assert words("{{record.due}} + 1w") == "1 week after the date in Due"
    # the date itself moved on, as a placeholder may move it (m is a month here, and a duration's m a minute)
    assert words("{{record.given + 2y}}", {"given": "Given on"}) == "by the date in Given on plus 2 years"
    assert words("{{record.given - 1m}} - 1d") == "1 day before the date in Given less 1 month"
    assert words("{{record.given + 1d}}") == "by the date in Given plus 1 day"
    assert words("{{record.given + 3w}} + 30m") == "30 minutes after the date in Given plus 3 weeks"
    assert words("{{run.started}}") == "by run.started"   # not a field of the record: the placeholder as written
    assert words("whenever") == "whenever" and words(None) == ""


def _problems(due):
    src = ('id = "w"\ntitle = "W"\nrecord = "Customer"\n'
           '[start]\nto = "open"\n[[state]]\nid = "open"\n[[state.work]]\nid = "call"\nkind = "task"\n'
           f'due = "{due}"\n[[state.work.fields]]\nname = "note"\ntype = "text"\n'
           '[[edge]]\nid = "called"\nfrom = "open"\nto = "done"\n[[state]]\nid = "done"\nterminal = true\n')
    try:
        wfmod.parse(src)
    except wfmod.DefinitionError as bad:
        return bad.problems
    return []


@pytest.mark.parametrize("due", ["2d", "{{record.due}}", "{{record.due}} - 2d", "{{record.due + 1y}} + 4h"])
def test_a_due_that_is_a_duration_or_a_date_with_a_duration_is_taken(due):
    assert _problems(due) == []


@pytest.mark.parametrize("due", ["soon", "2 days", "{{record.due}} - 2", "d2", "{{record.due}} * 2"])
def test_a_due_that_is_neither_is_refused_in_words_with_the_forms_it_takes(due):
    (problem,) = _problems(due)
    assert problem.startswith("step call: ") and problem.endswith("due is a duration like '30m', '4h', '2d' or '1w', or one placeholder giving a date or a "
                            "time, optionally moved by a duration, e.g. \"{{record.due}} - 2d\""), problem


WAIT = ('id = "remind"\ntitle = "Remind"\nrecord = "Customer"\n'
        '[[input]]\nname = "appointment"\ntype = "datetime"\nrequired = true\n'
        '[start]\nto = "waiting"\n[[state]]\nid = "waiting"\n[[state.work]]\nid = "hold"\ntitle = "Hold"\nkind = "wait"\n'
        'at = "{{input.appointment}} - 1d"\n'
        '[[edge]]\nid = "held"\nfrom = "waiting"\nto = "done"\n[[state]]\nid = "done"\nterminal = true\n')


def test_a_wait_at_a_moment_is_drawn_as_a_timer_on_the_date_and_comes_back_as_written():
    root = ET.fromstring(bpmn.export_bpmn(WAIT))
    event = root.find(f"{B}process/{B}intermediateCatchEvent[@id='hold']")
    timers = event.findall(f"{B}timerEventDefinition")
    assert [t.get("id") for t in timers] == ["At_hold"]
    assert timers[0].find(f"{B}timeDate").text == "{{input.appointment}} - 1d"
    assert event.find(f"{B}conditionalEventDefinition") is None   # a wait for a moment waits on no condition
    again = bpmn.import_bpmn(bpmn.export_bpmn(WAIT))
    assert again.problems == []
    assert wfmod.parse(again.source).step("hold").at == "{{input.appointment}} - 1d"
