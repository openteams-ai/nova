"""Types under the core's ``Page`` share one tree, whatever their scheme: the tree, a record's children and
ancestors, the second column, ``[[Title]]`` links, searches and counts run across the kinds, and a reader who lacks a kind's
scheme finds that kind nowhere (no row, no gap, no count, no link).

Two kinds of page on the neutral organization (a boatyard): a Notice, in the berths class, and a Bulletin, in the yard-work
class. Bo reads both; the berth holders' portal reads yard work only."""

import re
from unittest import mock

import pytest

from conftest import snapshot_hub
from nova import records
from nova.hub import Denied
from nova.panel import Here
from nova.web.server import App
from test_core_is_neutral import NEUTRAL

NOTICE = '''
id = "Notice"
extends = "Page"
key = "NTC"
scheme = "berths"
label = "Notice"
plural = "Notices"
[navigator]
tops = "Notebooks"
hide = ["archived"]
[[field]]
name = "parent"
label = "Under"
type = "reference"
target = ["Notice"]
rel = "parent"
[[field]]
name = "status"
type = "choice"
choices = ["draft", "archived"]
[lifecycle]
field = "status"
initial = "draft"
[[lifecycle.transition]]
from = ["draft"]
to = "archived"
[[lifecycle.transition]]
from = ["archived"]
to = "draft"
'''
BULLETIN = '''
id = "Bulletin"
extends = "Page"
key = "BUL"
scheme = "yardwork"
label = "Bulletin"
plural = "Bulletins"
[navigator]
hide = ["old"]
[[field]]
name = "parent"
label = "Under"
type = "reference"
target = ["Notice", "Bulletin"]
rel = "up"
[[field]]
name = "status"
type = "choice"
choices = ["open", "old"]
[lifecycle]
terminal = ["old"]
field = "status"
initial = "open"
[[lifecycle.transition]]
from = ["open"]
to = "old"
'''


def _build(h):
    h.install(NEUTRAL)
    una, finn = h.member("una"), h.member("finn")
    for src in (NOTICE, BULLETIN):
        tid = "Notice" if src is NOTICE else "Bulletin"
        h.approve(finn, "type", tid, h.propose("type", una, src, "pages")["version"])
    ref = lambda r: {"reference": f"{r['resourceType']}/{r['id']}"}  # noqa: E731
    mk = lambda t, title, up=None, body="", **more: h.create_record(  # noqa: E731
        una, t, {"title": title, "body": body, **({"parent": ref(up)} if up else {}), **more})
    out = {}
    home = mk("Notice", "Handbook")
    rules = mk("Notice", "Mooring rules", home, "See [[Haul-out schedule]] and [[Crane day]].")
    gone = mk("Notice", "Old rules", home)
    h.move_record(una, f"Notice/{gone['id']}", "archived")
    crane_n = mk("Notice", "Crane day", home)
    sched = mk("Bulletin", "Haul-out schedule", home, "Read [[Mooring rules]] and [[Crane day]] and [[Tide table 0]].")
    crane_b = mk("Bulletin", "Crane day", sched)
    past = mk("Bulletin", "Past bulletin", sched)
    h.move_record(una, f"Bulletin/{past['id']}", "old")
    for n, r in (("home", home), ("rules", rules), ("gone", gone), ("crane_n", crane_n), ("sched", sched),
                 ("crane_b", crane_b), ("past", past)):
        out[n] = f"{r['resourceType']}/{r['id']}"
    # two pages of another kind with one title, made in turn: the oldest is found, though its ref sorts after. Ids sort
    # in the order made (nova.ids), so the first is given the later of two ids, and the second the earlier
    later, earlier = sorted((records.new_id(), records.new_id()), reverse=True)
    given, real = [later, earlier], records.new_id
    with mock.patch("nova.records.new_id", lambda: given.pop(0) if given else real()):
        first, second = mk("Bulletin", "Tide table 0", home), mk("Bulletin", "Tide table 0", home)
    assert not given and first["id"] == later and second["id"] == earlier
    out["tide"] = [f"Bulletin/{first['id']}", f"Bulletin/{second['id']}", "Tide table 0"]
    return out


@pytest.fixture
def pages(monkeypatch):
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    return snapshot_hub("pagetree", NEUTRAL, _build, result=True)


def titles(rows):
    return [(d, r["title"]) for d, r in rows]


def test_the_types_under_page_share_one_tree_whatever_their_class(pages):
    h, ids = pages
    assert h.tree_types("Notice") == ["Notice", "Bulletin"] and h.tree_types("Bulletin") == ["Bulletin", "Notice"]
    assert h.class_of("Notice") == "berths" and h.class_of("Bulletin") == "yardwork"
    assert h.record_type("Notice").layout == "page" and h.record_type("Bulletin").layout == "page"
    bo = h.member("bo")
    want = [(0, "Handbook"), (1, "Crane day"), (1, "Haul-out schedule"), (2, "Crane day"), (2, "Past bulletin"),
            (1, "Mooring rules"), (1, "Old rules")]
    got = [t for t in titles(h.tree(bo, "Notice")) if not t[1].startswith("Tide table")]
    assert got == want
    assert titles(h.tree(bo, "Bulletin")) == titles(h.tree(bo, "Notice"))      # opened from either
    assert [r["title"] for r in h.children(bo, ids["home"]) if not r["title"].startswith("Tide table")] == \
        ["Crane day", "Haul-out schedule", "Mooring rules", "Old rules"]
    assert [r["title"] for r in h.children(bo, ids["sched"])] == ["Crane day", "Past bulletin"]
    assert [r["title"] for r in h.ancestors(bo, ids["crane_b"])] == ["Handbook", "Haul-out schedule"]


def test_a_reader_who_lacks_a_kind_s_class_sees_that_kind_nowhere(pages):
    h, ids = pages
    portal = h.member("dock-portal")
    assert h.may_read(portal, "Bulletin") and not h.may_read(portal, "Notice")
    # the tree: only the bulletins, the top one where its parent would be; nothing says a notice is there
    got = titles(h.tree(portal, "Bulletin"))
    assert (0, "Haul-out schedule") in got and (1, "Crane day") in got and not any("rules" in t for _, t in got)
    assert h.tree(portal, "Notice") == [] and h.children(portal, ids["home"]) == []
    assert [r["title"] for r in h.children(portal, ids["sched"])] == ["Crane day", "Past bulletin"]
    assert [r["title"] for r in h.ancestors(portal, ids["crane_b"])] == ["Haul-out schedule"]  # the way up ends there
    assert h.ancestors(portal, ids["rules"]) == []
    # the navigator: the tops are the notices', which they may not read, so there is none
    assert h.navigator(portal, "Bulletin", ids["crane_b"]) is None and h.navigator(portal, "Notice") is None
    # no space holds either kind, so each has a line under "Not in a space" in the left panel: for the portal the bulletins' alone
    kinds = lambda who: {n.type for _, rows in h.panel(who, Here(ref=ids["crane_b"])).elsewhere.parts for n in rows}  # noqa: E731
    assert {"Notice", "Bulletin"} <= kinds(h.member("bo")) and "Bulletin" in kinds(portal) and "Notice" not in kinds(portal)
    # a key names nothing for them, as a key nothing has does
    notice_key = h.key_of(ids["home"])
    assert h.find_key(portal, notice_key) is None and h.find_key(h.member("bo"), notice_key)["ref"] == ids["home"]
    # what links to a page is listed on it only if they may read the page that links: the notice names the schedule
    assert {"rel": "mentions", "ref": ids["rules"], "hand": False} in h.linked(h.member("bo"), ids["sched"])
    assert ids["rules"] not in [x["ref"] for x in h.linked(portal, ids["sched"])]


def test_the_navigator_takes_its_tops_from_the_one_type_that_gives_them_and_each_kind_hides_its_own_states(pages):
    h, ids = pages
    bo = h.member("bo")
    for opened_from in ("Notice", "Bulletin"):
        nav = h.navigator(bo, opened_from, ids["crane_b"])
        assert nav["label"] == "Notebooks" and nav["type"] == "Notice"
        assert [r["title"] for r in nav["tops"]] == ["Handbook"]
        under = [r["title"] for _, r in nav["tree"]]
        assert "Old rules" not in under and "Past bulletin" not in under          # each hid its own archived or old
        assert "Mooring rules" in under and "Haul-out schedule" in under
    # an open page that is in a hidden state, and those above it, are kept
    nav = h.navigator(bo, "Bulletin", ids["past"])
    assert "Past bulletin" in [r["title"] for _, r in nav["tree"]]
    nav = h.navigator(bo, "Notice", ids["gone"])
    assert "Old rules" in [r["title"] for _, r in nav["tree"]]
    # the hide of one kind is not applied to another: a notice called archived by the bulletin's list stays
    assert "old" not in h.record_type("Notice").navigator["hide"]


def page(h, path, who="una") -> str:
    code, _, body = App(h, dev=True).handle("GET", path, {"cookie": f"nova_as={who}"}, b"")
    assert code == 200, path
    return body.decode()


def test_the_page_of_a_type_no_space_holds_is_its_record_pages_layout_with_the_content_pane_empty(pages):
    h, ids = pages
    landing, record = page(h, "/records/Notice"), page(h, f"/records/{ids['home']}")
    nav = lambda text: re.search(r'<nav class="subnav"[^>]* id="subnav">.*?</nav>', text, re.S)[0]   # noqa: E731
    bar = lambda text: re.search(r'<div class="ot-bar">.*?</div>\s*<ul', nav(text), re.S)[0]   # noqa: E731
    main = landing[landing.index('<main id="main"'):]
    for text in (landing, record):   # the second column with its handle and its hide button, and the same tree in it
        assert 'class="shell has-subnav"' in text and 'data-col="nav"' in text and "HAS_NAV=true" in text and "Haul-out schedule" in nav(text)
        assert "Expand all" in bar(text) and "Collapse all" in bar(text) and 'aria-label="Notebooks and pages"' in nav(text)
        seps = re.findall(r'<div class="col-resizer"[^>]*>', text)
        assert [re.search(r'aria-label="([^"]+)"', x)[1] for x in seps] == ["Resize the sidebar", "Resize the navigator"]
        assert all('role="separator"' in x and 'aria-orientation="vertical"' in x and 'tabindex="0"' in x and all(f"aria-value{k}=" in x for k in ("now", "min", "max")) for x in seps)
    # an open page's "+ New" offers what goes in it; with none open there is no such menu, and the button is in the content
    assert '<li class="nav-head">In Handbook</li>' in bar(record) and "nav-new" not in bar(landing)
    assert "New notice</a>" in main and main.count("/records/Notice/new") == 1
    assert not re.search(r'<details data-id="[^"]*" open', nav(landing)) and f'<details data-id="{ids["home"]}" open>' in nav(record)
    assert "Pick something in the tree" in main and "<table" not in main
    assert '<p class="muted tree-pick-folded">Open Navigator to pick one.</p>' in main   # said where it is, folded away
    assert 'href="/records/Notice?as=list"' in main and "<table" in page(h, "/records/Notice?as=list")
    assert "Notices" in re.search(r"<h1>(.*?)</h1>", main)[1]   # the landing is titled, in view


def test_a_title_link_finds_a_page_of_any_kind_its_own_kind_first_then_the_oldest(pages):
    h, ids = pages
    bulletin, notice = h.record_type("Bulletin"), h.record_type("Notice")
    assert h.mention_ref(notice, "Haul-out schedule") == ids["sched"]          # another kind's
    assert h.mention_ref(bulletin, "Mooring rules") == ids["rules"]
    assert h.mention_ref(bulletin, "Crane day") == ids["crane_b"]              # its own kind first
    assert h.mention_ref(notice, "Crane day") == ids["crane_n"]
    older, newer, title = ids["tide"]
    assert h.mention_ref(notice, title) == older and older > newer             # not by the ref: by when it was made
    assert h.mention_ref(bulletin, title) == older
    # the links made from the text
    assert ("mentions", ids["sched"]) in h.mention_links(notice, h.records.read(*ids["rules"].split("/")))
    # a type outside the base is not in it: a link to a page by title finds only pages
    assert h.mention_ref(None, "Mooring rules") is None


def test_a_link_is_shown_only_to_a_reader_of_its_target_in_the_text_and_the_link_box(pages):
    h, ids = pages
    app = App(h, dev=True)
    bo, portal = h.member("bo"), h.member("dock-portal")
    sched = h.records.read(*ids["sched"].split("/"))
    seen = app.markdown_html(sched["body"], sched, bo)
    assert f'href="/records/{ids["rules"]}"' in seen.replace("%2F", "/") or "Mooring rules</a>" in seen
    cut = app.markdown_html(sched["body"], sched, portal)
    assert "Mooring rules" in cut and "mention missing" in cut and ids["rules"].split("/")[1] not in cut
    # a link to a kind they may read is a link
    assert ids["crane_b"].split("/")[1] in cut
    # the link box: the notice is offered to Bo by its title, and to the portal not at all
    got = app.api_link_suggest({"me": bo, "query": {"type": "Bulletin", "q": "mooring"}})["records"]
    assert [r["target"] for r in got if "Mooring" in r["words"]] == ["Mooring rules"]
    assert app.api_link_suggest({"me": portal, "query": {"type": "Bulletin", "q": "mooring"}})["records"] == []
    assert app.api_link_suggest({"me": portal, "query": {"type": "Bulletin", "q": "handbook"}})["records"] == []
    # and the bulletin is offered, by its title, to a notice's text
    got = app.api_link_suggest({"me": bo, "query": {"type": "Notice", "q": "haul-out"}})["records"]
    assert [(r["target"], r["words"]) for r in got] == [("Haul-out schedule", "Haul-out schedule"),
                                                        (h.key_of("UserGroup/dock-office"), "Dock office")]   # and the group whose words say haul-outs
    got = app.api_link_suggest({"me": portal, "query": {"type": "Notice", "q": "haul-out"}})["records"]
    assert [r["target"] for r in got] == ["Haul-out schedule"]


def test_the_link_box_lists_a_title_that_starts_with_the_words_before_other_titles_and_before_a_body(pages):
    h, ids = pages
    app, una = App(h, dev=True), h.member("una")
    home = {"reference": ids["home"]}
    # made after it, so the order they were found in (newest first) is the reverse of the one they are offered in
    h.create_record(una, "Bulletin", {"title": "Crane day notes", "parent": home, "body": "Nothing yet for the haul-out schedule."})
    h.create_record(una, "Bulletin", {"title": "Review of the haul-out schedule", "parent": home, "body": "Dates."})
    got = app.api_link_suggest({"me": h.member("bo"), "query": {"type": "Notice", "q": "haul-out sch"}})["records"]
    assert [r["words"] for r in got] == ["Haul-out schedule", "Review of the haul-out schedule", "Crane day notes"]
    # the record the words name exactly (its key) is first, whatever the titles say
    key = h.records.read(*ids["sched"].split("/"))["meta"]["key"]
    got = app.api_link_suggest({"me": h.member("bo"), "query": {"type": "Notice", "q": key.lower()}})["records"]
    assert got[0]["words"] == "Haul-out schedule" and got[0]["target"] == key


def test_a_search_and_a_count_on_the_base_take_in_only_the_kinds_the_reader_may_read(pages):
    h, ids = pages
    bo, portal = h.member("bo"), h.member("dock-portal")
    kinds = lambda who, **kw: {r["resourceType"] for r in h.search_records(who, "Page", limit=None, **kw)}  # noqa: E731
    assert kinds(bo) == {"Notice", "Bulletin"} and kinds(portal) == {"Bulletin"}
    assert h.count_records(bo, "Page") == len(h.search_records(bo, "Page", limit=None))
    assert h.count_records(portal, "Page") == len(h.search_records(portal, "Page", limit=None)) \
        == h.count_records(portal, "Bulletin") < h.count_records(bo, "Page")
    assert [r["title"] for r in h.search_records(bo, "Page", text="old rules")] == ["Old rules"]
    assert h.search_records(portal, "Page", text="old rules") == [] and h.search_records(portal, "Page", text="Handbook") == []
    # a family's own search is as it was: a type the reader may not read is refused, as before
    with pytest.raises(Denied):
        h.search_records(portal, "Notice")
    assert h.count_records(portal, "Page") != h.count_records(bo, "Page")


def test_a_reader_with_no_kind_at_all_finds_nothing_on_the_base(pages):
    h, _ = pages
    nobody = {"id": "stranger", "name": "Stranger", "kind": "person", "status": "active", "roles": []}
    assert h.search_records(nobody, "Page") == [] and h.count_records(nobody, "Page") == 0
