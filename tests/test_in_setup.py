"""A record that no space holds is in Setup (``Hub.types_in_no_space``): found there, and by Setup's rules no more than before."""
import re
from types import SimpleNamespace

import pytest

from conftest import M, tree_org
from nova import query
from nova.hub import NotFound
from nova.panel import Here
from nova.setup_space import SETUP_REF
from nova.web.server import App
from test_module_added_pages import _get
from yard_world import approved

OWN = ('id = "Mooring"\nlabel = "Mooring"\nplural = "Moorings"\nkey = "MOOR"\nscheme = "documents"\nextends = "Record"\ntitle = "{name}"\n'
       '{owner}[[field]]\nname = "name"\ntype = "string"\n')


@pytest.fixture
def hub(hub):
    tree_org(hub)
    approved(hub, OWN.replace("{owner}", ""))
    hub._create_member(M(hub, "rana"), {"id": "emily", "kind": "person", "name": "Emily Tremblay", "roles": []})
    return hub


def records(hub, who: str) -> list[str]:
    """The lines under "Records" in Setup, in the panel of ``who``."""
    [setup] = [n for n in hub.panel(M(hub, who), Here(ref=SETUP_REF)).spaces if n.id == SETUP_REF]
    return [hub.record_type(n.type).plural for text, rows in setup.parts if text == "Records" for n in rows]


def watched(hub) -> str:
    rec = hub.create_record(M(hub, "rana"), "WatchedPage", {"title": "Harbour notices", "address": "https://example.org/notices", "watcher": "rana"})
    return f"WatchedPage/{rec['id']}"


def test_what_no_space_holds_is_under_records_in_setup_and_nothing_is_left_outside(hub):
    assert records(hub, "rana") == ["Customers", "Moorings", "Training records", "Watched pages"]
    assert {"Mooring", "TrainingRecord", "WatchedPage"} <= set(hub.types_found_in_setup())
    drawn = hub.panel(M(hub, "rana"))
    assert {n.id.partition("/")[0] for n in drawn.spaces} <= {"Setup", *hub.space_types()} and drawn.spaces[0].id == SETUP_REF
    assert hub.panel_part(M(hub, "rana"), "-") is None and hub.panel_part(M(hub, "rana"), "-#Mooring") is None
    hub.panel_fold(M(hub, "rana"), opened=["-", "-#Mooring"])   # an old line is dropped
    assert hub.panel_kept(M(hub, "rana"))["open"] == []


def test_a_reader_is_shown_only_the_types_they_may_read(hub):
    may = [t for t in ("Customer", "Mooring", "TrainingRecord", "WatchedPage") if hub.may_read(M(hub, "emily"), t)]
    assert records(hub, "emily") == [hub.record_type(t).plural for t in may] and len(may) < 4


def test_they_go_by_the_rules_they_did(hub):
    for t in ("Mooring", "TrainingRecord", "WatchedPage"):
        assert t not in hub.types_not_automated() and not hub.ruled_by_setup(f"{t}/x")
        assert hub.automation_refusal(hub.record_type(t), M(hub, "rana"), "run-1") is None
        assert hub.setup_use_problems(SimpleNamespace(record=t, event=f"record.updated:{t}", for_each=t, steps=[], on_cancel=[])) == []
    assert hub.setup_use_problems(SimpleNamespace(record="TypeDefinition", event="", for_each="", steps=[], on_cancel=[]))
    rec = hub.records.read(*watched(hub).split("/"))   # saved, and nothing waits for an approval
    assert rec["title"] == "Harbour notices" and hub.found_where(rec) == SETUP_REF


def test_under_setup_finds_them_and_their_page_leads_back_there(hub):
    ref = watched(hub)
    found = lambda text: {f"{r['resourceType']}/{r['id']}" for r in query.run(hub, M(hub, "rana"), text, limit=500).rows}   # noqa: E731
    assert ref in found('under "Setup"') and ref in found('type = WatchedPage AND under "Setup"')
    page = _get(hub, "rana", f"/records/{ref}")
    path = re.search(r'<nav class="crumbs" aria-label="Where it is kept">.*?</nav>', page, re.S)[0]
    assert re.findall(r'href="([^"]+)"', path)[:2] == [f"/records/{SETUP_REF}", "/records/WatchedPage"]


def test_setup_s_page_lists_them_with_how_many_and_the_way_to_make_one(hub):
    watched(hub)
    page = _get(hub, "rana", f"/records/{SETUP_REF}")
    section = page.split('id="records-h"', 1)[1].split("</section>", 1)[0]
    assert re.search(r'href="/records/WatchedPage">Watched pages</a></th><td class="num">1</td>', section)
    assert 'href="/records/Mooring/new"' in section
    assert 'Who may do what with records kept in no space is said by <a href="/records/PermissionSpecification/standard">Standard</a>.' in section


def test_a_type_that_is_given_a_space_leaves_setup(hub):
    approved(hub, OWN.replace("{owner}", 'owner = ["Space"]\n'))
    assert "Mooring" not in hub.types_found_in_setup() and records(hub, "rana") == ["Customers", "Training records", "Watched pages"]


def test_the_page_of_one_opens_where_its_type_has_no_name_and_nothing_is_listed_beside_it(hub):
    approved(hub, 'id = "Sounding"\nlabel = "Sounding"\nplural = "Soundings"\nkey = "SOUND"\nscheme = "documents"\nextends = "Record"\n'
                  'title = "At {depth}"\n[[field]]\nname = "depth"\ntype = "string"\n')
    ref = f"Sounding/{hub.create_record(M(hub, 'rana'), 'Sounding', {'depth': '4 m'})['id']}"
    for path in (f"/records/{ref}", "/records/Sounding", f"/records/{watched(hub)}"):
        page = _get(hub, "rana", path)
        assert "Something went wrong" not in page and 'data-cols="settings"' not in page


def test_a_type_with_an_address_of_its_own_leads_back_to_setup_from_its_list_and_its_page(hub):
    [own] = [s for s in App(hub, dev=True).subjects if s["type"] in hub.types_in_no_space()][:1]
    at = f"/{own['path']}"
    one = f"{at}/{hub.db.records.find_one({'type': own['type']})['data']['id']}"
    for path in (at, one):
        way = re.search(r'<div class="crumbs">(.*?)</div>', _get(hub, "rana", path), re.S)[1]
        assert re.findall(r'href="([^"]+)"', way) == [f"/records/{SETUP_REF}", *([at] if path == one else [])], path
