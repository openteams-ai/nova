"""The SBIR module's record types say what their records hold; where one stands is said by its workflow (#768)."""
from test_types_say_no_states import that_say_states

# these two still list states, with rules by state that a workflow cannot say yet; one leaves this list when its workflow says its states
STILL = {"sbir/SbirBatch", "sbir/SbirPackage"}
FACTS = {"sbir/SbirTemplate.phase"}   # the agency's phase: a fact about the template


def test_no_other_type_of_the_module_says_where_a_record_stands():
    found = that_say_states("sbir", FACTS)
    assert set(found) == STILL, found
