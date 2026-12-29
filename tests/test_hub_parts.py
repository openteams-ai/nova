"""The hub is made of parts (``nova/hub.py``: ``class Hub(CatalogMixin, ...)``), each a file of its own, and they share one set of names."""
from collections import defaultdict

from nova.hub import Hub


def test_no_two_parts_of_the_hub_define_the_same_name():
    """Python takes the first part that has a name: a second one, written elsewhere for something else, never runs."""
    has = defaultdict(list)
    for part in Hub.__mro__[1:-1]:
        for name in vars(part):
            if not name.startswith("__"):
                has[name].append(part.__name__)
    assert {name: parts for name, parts in has.items() if len(parts) > 1} == {}
