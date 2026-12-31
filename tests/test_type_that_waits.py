"""A record type that waits for its first approval is called by its label wherever it is listed, never by the pattern that names its
records (``title``). The organization is invented."""
import html
import json
import re
from urllib.parse import urlencode

import pytest

from nova import permission_lines as lines
from nova.web.server import App
from test_module_added_pages import _at, _get
from test_type_lines import yard  # noqa: F401 - yard is a fixture

BERTH = ('{"id": "Berth", "key": "BRTH", "label": "Berth", "plural": "Berths", "title": "{skipper}", "extends": "Record",'
         ' "field": [{"name": "skipper", "type": "string", "required": true}]}')


def propose(hub, **chosen) -> None:
    """Rana proposes the type on the page that makes one, saying who may do what (``view=``, ``create=``: a group)."""
    empty = json.dumps({a: [] for a in lines.SUGGESTED}, sort_keys=True)
    sent = [("source", BERTH), ("note", "Berths"), ("line.new.was", empty), *((f"line.new.{a}", g) for a, g in chosen.items())]
    code, _, said = App(hub, dev=True).handle("POST", "/define/types/propose",
                                              _at(hub, "rana", **{"content-type": "application/x-www-form-urlencoded"}), urlencode(sent).encode())
    assert code == 303, re.sub(r"<[^>]+>|\s+", " ", said.decode().split("<main", 1)[-1])[:600]


def test_it_is_called_by_its_label_beside_its_page_and_in_what_its_approver_is_told(yard):  # noqa: F811
    propose(yard)
    page = _get(yard, "amara", "/define/types/Berth")
    assert '<span class="set-t">Berth</span>' in page and '<span class="set-t">{skipper}</span>' not in page
    work = _get(yard, "amara", "/")
    assert "Berth" in work and "{skipper}" not in work
    assert yard._definition_name("type", "Berth", BERTH) == "Berth"


@pytest.mark.parametrize("chosen, warned", [
    ({}, "Nobody may see or make its records until"),
    ({"view": "everyone"}, "Nobody may make its records until"),
    ({"create": "document-controller"}, "Nobody may see its records until"),
    ({"view": "everyone", "create": "document-controller"}, None),
])
def test_it_warns_only_of_what_the_proposal_gives_nobody(yard, chosen, warned):  # noqa: F811
    propose(yard, **chosen)
    page = html.unescape(_get(yard, "amara", "/define/types/Berth"))
    said = re.findall(r"Nobody may [\w ]+ its records until", re.sub(r"<[^>]+>", "", page[page.find("Before you approve"):]))
    assert said == ([warned] if warned else [])
