"""What an action that shows a step is told of the step, and how its parts may be named (#770)."""
import pytest

from conftest import M, set_access  # noqa: F401
from nova import limits
from test_context_action import looking, made, showing, started, view  # noqa: F401
from test_own_actions import approved

pytestmark = pytest.mark.usefixtures("field_lists_of_old")

CODE = """def run(input):
    return {'sections': [{'title': 'Parts', 'parts': [{'title': 'First', 'text': input['step'], 'ref': %r}]}]}
"""


def parts(made, ref):
    hub, refs = made
    approved(hub, showing(code=CODE % ref, asks={}, reads=[]))
    return view(hub, started(hub, refs), "amara")["action:own.show"]


def test_it_is_told_which_step_it_shows_and_a_part_may_say_which_round_it_is(made):
    assert parts(made, "again: a-1")["parts"] == [{"title": "First", "text": "look", "ref": "again: a-1", "section": "Parts"}]


@pytest.mark.parametrize("ref", ["leave this out", "Again: a-1", "a: b: c", "again: two words"])
def test_a_part_s_name_takes_no_other_words(made, ref):
    got = parts(made, ref)
    assert got["parts"] == [] and "could not be worked out" in got["not_shown"]


FINDING = """def run(input, nova):
    return {'sections': [{'title': 'Slips', 'text': ', '.join(sorted(r['fields']['title'] for r in nova.records.find('Slip')))}]}
"""


@pytest.mark.parametrize("leaves, seen", [(True, "Slip"), (False, "Closer, Slip")])
def test_an_ask_that_leaves_out_leaves_out_while_showing_too(made, leaves, seen):
    """A record kept closer than the one the step is about: its reader may open it, and its words could not be written there."""
    hub, refs = made
    closer = f"Slip/{hub.create_record(M(hub, 'amara'), 'Slip', {'title': 'Closer'})['id']}"
    hub.write_limit(limits.NOVA, closer, limits.SEE, [M(hub, "amara")["id"]], [])
    approved(hub, showing(code=FINDING, asks={"Slip": {"fields": ["title"], "leaves_out": leaves}}, reads=["note"]))
    assert view(hub, started(hub, refs), "amara")["action:own.show"]["sections"] == [{"title": "Slips", "text": seen}]
