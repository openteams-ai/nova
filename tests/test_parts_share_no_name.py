"""``Hub`` and the web ``App`` are put together from parts (``nova/hub.py``, ``nova/web/server.py``): each part is a class of its own
file, and all their methods are one object's. A name two parts give is one method, the first part's, and the other part then calls
what it did not write: two branches that each add one merge without a conflict, so this says it."""

import pytest

from nova.hub import Hub
from nova.web.server import App


@pytest.mark.parametrize("whole", [Hub, App])
def test_no_two_parts_give_the_same_name(whole):
    given: dict[str, list[str]] = {}
    for part in whole.__mro__[:-1]:   # (all but object)
        for name, what in vars(part).items():
            if not name.startswith("__") and (callable(what) or isinstance(what, (property, classmethod, staticmethod))):
                given.setdefault(name, []).append(part.__name__)
    assert len(given) > 500 and {n: parts for n, parts in given.items() if len(parts) > 1} == {}
