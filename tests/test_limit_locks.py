"""A lock stands beside a record in a list, the tree, a board and what a search finds, where a limit on seeing it begins (#682): one question of
the store for what a page lists and one for the left panel, and words for a screen reader. What is kept in it carries none of its own under it: that has said it."""
import re

import pytest

from conftest import M, tree_org
from dmstree import doc, folder, ref, space
from nova import views
from nova.limits import SEE, LimitsMixin
from nova.web.server import App
from panel_lines import panel_of
from test_limits import may_limit
from test_record_head import ask, words
from yardspace import basins, view_of

pytestmark = pytest.mark.usefixtures("at_a_page")   # who limits a record does it on a page of Nova's

LOCK = 'class="row-lock"'


def locked(page) -> list[str]:
    """What stands before each lock: the words of the link or the card it is beside."""
    out = []
    for before in page.split(LOCK)[:-1]:
        before = re.sub(r"</span>\s*<span $|<span $", "", before)
        out.append(words(re.split(r"<(?:a|b)\b", before)[-1].partition(">")[2]))
    return out


@pytest.fixture()
def asked(monkeypatch):
    """How many records each question of the store about limits was for."""
    out, real = [], LimitsMixin.limits_told_of
    monkeypatch.setattr(LimitsMixin, "limits_told_of", lambda self, me, recs, **k: (out.append(len(recs)), real(self, me, recs, **k))[1])
    return out


@pytest.fixture()
def tree(hub):
    """A space with two folders, one of them limited to two people, and what they hold."""
    tree_org(hub)
    website = ref(space(hub, "Website"))
    contracts, plans = ref(folder(hub, "rana", "Contracts", website)), ref(folder(hub, "rana", "Plans", website))
    leases = ref(folder(hub, "rana", "Leases", contracts))
    lease, sketch = ref(doc(hub, "rana", "Lease", leases)), ref(doc(hub, "rana", "Sketch", plans))
    may_limit(hub, "Document", "document-controller")
    hub.set_limit(M(hub, "rana"), contracts, SEE, ["rana", "sam"])
    return website, contracts, leases, lease, sketch


def test_the_tree_has_a_lock_where_a_limit_begins(hub, tree, asked):
    website, contracts, leases, lease, _ = tree
    page = ask(hub, "GET", "/records/Space", who="rana")[2].split("<main", 1)[1].split('class="otree', 1)[1].split("</main>", 1)[0]
    assert locked(page) == ["DFOLD-2 Contracts"] and len(asked) == 2   # the outline, and the left panel beside it
    assert "Limited" in words(page.split(LOCK, 1)[1].split("</a>", 1)[0])   # said to a screen reader
    hub.set_limit(M(hub, "rana"), lease, SEE, ["rana"])   # one further down begins there
    page = ask(hub, "GET", f"/records/{lease}", who="rana")[2]   # the left panel is open down to it
    assert locked(panel_of(page)) == ["DFOLD-2 Contracts", "DOC-2 Lease"]


def test_the_contents_of_a_record_have_a_lock_where_a_limit_begins_and_none_where_its_own_page_says_it(hub, tree, asked):
    website, contracts, leases, lease, _ = tree
    contents = lambda at: ask(hub, "GET", f"/records/{at}", who="rana")[2].split("id='under'", 1)[1].split("</section>", 1)[0]  # noqa: E731
    assert locked(contents(website)) == ["Contracts"]
    assert locked(contents(contracts)) == []   # (its title says it)
    hub.set_limit(M(hub, "rana"), leases, SEE, ["rana"])
    assert locked(contents(contracts)) == ["Leases"]


def test_a_types_list_and_what_a_search_finds_have_a_lock_beside_every_limited_record(hub, tree, asked):
    page = ask(hub, "GET", "/records/Document?as=list", who="rana")[2]
    page = page.split('class="tablewrap"', 1)[1].split("</table>", 1)[0]
    assert locked(page) == ["Lease"] and "Sketch" in page and len(asked) == 2   # the list, and the left panel beside it
    asked.clear()
    page = ask(hub, "GET", "/search?q=lease", who="rana")[2].split("<main", 1)[1]
    assert sorted(locked(page)) == ["Lease", "Leases"] and len(asked) == 2
    page = ask(hub, "GET", "/search/suggest?q=lease", who="rana")[2]   # (no page: the list alone)
    assert sorted(locked(page)) == ["Lease", "Leases"] and len(asked) == 3
    assert locked(ask(hub, "GET", "/search?q=sketch", who="rana")[2].split("<main", 1)[1]) == []


@pytest.fixture()
def yard(monkeypatch, tmp_path):
    hub, ids = basins(monkeypatch, tmp_path)
    may_limit(hub, "Locker", *hub.roles_of("una"))
    return hub, ids


@pytest.mark.parametrize("widget", [
    {"kind": "table", "columns": ["title"]}, {"kind": "list", "columns": ["title"]}, {"kind": "board"},
    {"kind": "table", "type": "Chore", "columns": ["name", "status"]}, {"kind": "board", "type": "Chore", "group_by": "status"},
    {"kind": "list", "type": "Chore", "columns": ["name"], "order": "rank"}, {"kind": "board", "type": "Chore", "group_by": "status", "lanes": "due"},
    {"kind": "calendar", "type": "Chore", "date": "due", "columns": ["name"]},
], ids=lambda w: f"{w['kind']}-{w.get('type', 'any')}{'-lanes' if 'lanes' in w else ''}{'-rank' if 'order' in w else ''}")
def test_a_view_has_a_lock_beside_each_limited_record_however_it_is_drawn(yard, widget, asked):
    hub, ids = yard
    una = M(hub, "una")
    hub.set_limit(una, ids["Shelf"], SEE, ["una"])
    app = App(hub, dev=False)
    app._local.me = una
    where = {} if widget.get("type") else {"where": "record.type in ['Chore', 'Fault', 'Claim']"}
    limited = {"Paint the bollards"} if widget.get("type") else {"Paint the bollards", "Bent cleat", "Settle the scrape"}

    v, wrong = view_of(hub, {**widget, **where})
    assert not wrong, wrong
    page = app.view_widgets({"me": una, "query": {}, "path": "/views/t"}, una, v)
    said = {next(n for n in ids if n in x) for x in locked(page)}
    assert said == limited and len(asked) == 1 and "Sweep the slip" in page


def test_a_view_of_a_limited_record_has_none_beside_what_is_kept_in_it(yard, asked):
    hub, ids = yard
    una, app = M(hub, "una"), App(hub, dev=False)
    hub.set_limit(una, ids["Shelf"], SEE, ["una"])
    app._local.me = una
    v, wrong = view_of(hub, {"where": "record.place under of", "columns": ["title"]}, of="Locker")
    assert not wrong, wrong
    draw = lambda: app.view_widgets({"me": una, "query": {}, "path": "/views/t"}, una, v, ctx=views.context(hub, una, v, ids["Shelf"]))  # noqa: E731
    page = draw()
    assert "Bent cleat" in page and LOCK not in page   # its page has said it
    hub.set_limit(una, ids["Bent cleat"], SEE, ["una"])
    app._local.limits = None   # (another request)
    page = draw()
    assert len(locked(page)) == 1 and "Bent cleat" in locked(page)[0]


def test_a_tree_widget_has_a_lock_where_a_limit_begins(hub, tree, asked):
    website, contracts, leases, lease, _ = tree
    rana, app = M(hub, "rana"), App(hub, dev=False)
    app._local.me = rana
    v, wrong = view_of(hub, {"kind": "tree", "type": "DocumentFolder"})
    assert not wrong, wrong
    page = app.view_widgets({"me": rana, "query": {}, "path": "/views/t"}, rana, v)
    assert locked(page) == ["Contracts"] and "Leases" in page and len(asked) == 1


def test_with_nothing_on_a_page_nothing_is_asked(yard, asked):
    hub, ids = yard
    App(hub, dev=False).limits_on(M(hub, "una"), [])
    assert not asked
