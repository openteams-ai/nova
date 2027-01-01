"""The SBIR module's record types say what their records hold; where one stands is said by its workflow (#768)."""
from test_types_say_no_states import that_say_states

# None says where a record stands; one would join this set only with rules by state that a workflow cannot say yet.
STILL: set[str] = set()
FACTS = {"sbir/SbirTemplate.phase"}   # the agency's phase: a fact about the template


def test_no_other_type_of_the_module_says_where_a_record_stands():
    found = that_say_states("sbir", FACTS)
    assert set(found) == STILL, found
