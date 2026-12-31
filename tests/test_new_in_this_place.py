"""Creating a record of a type with others under it, from a place: only the types the person may make in that place are offered. Policies
are documents; in the yard whoever makes documents makes them, in the den only the front desk does (invented)."""
import urllib.parse

from dmstree import folder, in_force
from test_by_space import DESK, all_of, below, places, space, specification, two  # noqa: F401 - fixtures
from test_module_added_pages import _get

POLICY = {"id": "Policy", "extends": "Document", "key": "POL", "label": "Policy", "plural": "Policies"}


def offered(hub, who: str, at: str) -> tuple[bool, bool]:
    """Whether the page asks which type, and offers a policy."""
    page = _get(hub, who, f"/records/Document/new?owned_by={urllib.parse.quote(at, safe='')}")
    kinds = page.partition('id="kinds"')[2].partition("</ul>")[0]   # (the left panel has its own **+**)
    return "Which type of" in page, 'href="/records/Policy/new?' in kinds


def test_a_type_that_somebody_makes_only_elsewhere_is_not_offered_here(two):  # noqa: F811
    hub, yard, _ = two
    in_force(hub, POLICY)
    den = space(hub, "The den", specification(hub, "Den", Policy=all_of(DESK)))
    folder(hub, "sam", "Plans of the den", den)
    assert offered(hub, "sam", yard) == offered(hub, "sam", below(hub, yard)) == (True, True)
    assert offered(hub, "sam", den) == offered(hub, "sam", below(hub, den)) == (False, False)   # one is left: its form at once
    assert offered(hub, "sam", "Space/none") == (True, True)   # a place that is not there, or that they may not open, is not told
