"""What is under a record, on its page (#551): how far the work on every level below it is, and the records right under it in their
order, each opening in place; what the reader may not open is left out, and said to be. On the yard kept in basins (tests/yardspace.py)
and, for what only documents have, on document control."""
import contextlib
import html as htmllib
import json
import re
import threading
from http.server import ThreadingHTTPServer

import pytest

from chrome_helper import chrome_tab
from conftest import M, tree_org
from dmstree import proposal_template, ref, release
from nova import schema
from nova import under as undermod
from nova.web import under_pages
from nova.web.server import App, make_handler
from test_assignee import in_force
from test_dms_revision import _released_then_revised
from test_store_batch import Trips
from test_view_numbers import _customers, _lockbox
from test_web import call, token
from test_workflow_editor_in_browser import ALT, Driven
from yardspace import CHORE, FAULT, _kind, basins, make


WORK = {**CHORE, "due": "due", "lifecycle": {**CHORE["lifecycle"], "terminal": ["done"]}}   # a chore is over once it is done, and has a day


@pytest.fixture
def yard(monkeypatch, tmp_path):
    hub, ids = basins(monkeypatch, tmp_path)
    approve(hub, WORK)
    return hub, ids


def approve(hub, doc: dict) -> None:
    """A type the yard adds, or a new version of one it has."""
    hub.approve(hub.member("finn"), "type", doc["id"], hub.propose("type", hub.member("una"), json.dumps(doc), "for this test")["version"])


@contextlib.contextmanager
def served(hub, dev=False):
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(App(hub, dev=dev)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{httpd.server_port}"
    finally:
        httpd.shutdown()
        httpd.server_close()


def page(hub, who, r, query="") -> str:
    with served(hub) as base:
        code, got = call(base, "GET", f"/records/{r}{query}", token(hub, who))
    assert code == 200, (r, code)
    return got


def section(got: str) -> str:
    found = re.findall(r"<section class='children[^']*' id='under'.*?</section>", got, re.S)
    assert len(found) == 1, len(found)
    return found[0]


def words(piece: str) -> str:
    piece = re.sub(r'<span class="(?:visually-hidden|vh)">, (?:change|move) [^<]*</span>', "", piece)   # (what a link that changes the value adds to it)
    return " ".join(htmllib.unescape(re.sub(r"<[^>]+>", " ", piece)).split())


def rows(got: str) -> list[list[str]]:
    """Each row of the section, a cell at a time, in words."""
    body = section(got).split("<tbody", 1)[1]
    return [[words(c) for c in re.findall(r"<td.*?</td>", tr, re.S)] for tr in re.findall(r"<tr.*?</tr>", body, re.S)]


def heads(got: str) -> list[str]:
    return re.findall(r'role="columnheader">([^<]+)</th>', section(got))


def named(hub, ids, refs) -> set[str]:
    return {n for n, r in ids.items() if r in refs}


# ------------------------------------------------------------------------------------------------ the walk
def test_the_work_at_every_level_below_is_counted_by_how_far_it_is(yard):
    hub, ids = yard
    got = hub.under(hub.member("una"), ids["Harbour"])
    # Sweep the slip and the claim are to do, Paint the bollards and Bent cleat in progress; a locker and a note have no states
    assert got.progress == {"todo": 2, "doing": 2, "done": 0} and got.deep and not got.hidden
    assert named(hub, ids, got.kids[ids["Harbour"]]) == {"Shelf", "Sweep the slip"}
    assert named(hub, ids, got.kids[ids["Shelf"]]) == {"Paint the bollards", "Bent cleat", "Settle the scrape", "Tide table"}
    hub.move_record(hub.member("una"), ids["Paint the bollards"], "done")
    assert hub.under(hub.member("una"), ids["Harbour"]).progress == {"todo": 2, "doing": 1, "done": 1}
    assert not hub.under(hub.member("una"), ids["Sweep the slip"]).refs


def test_a_type_whose_work_is_never_done_is_not_counted(monkeypatch, tmp_path):
    hub, ids = basins(monkeypatch, tmp_path)   # no state of a chore is marked as its end there: a count of them would never be whole
    assert hub.under(hub.member("una"), ids["Harbour"]).progress == {"todo": 1, "doing": 1, "done": 0}


def test_work_that_was_never_done_is_no_part_of_how_far_it_is(yard):
    hub, ids = yard
    una, dock = hub.member("una"), ids["Dry dock"]
    loose = make(hub, "Fault", "Loose plank", dock)
    before = hub.under(una, dock).progress
    hub.move_record(una, loose, "dropped", comment="Seen twice.")
    assert hub.under(una, dock).progress == {**before, "todo": before["todo"] - 1, "done": before["done"] + 1}
    approve(hub, {**FAULT, "lifecycle": {**FAULT["lifecycle"], "uncounted": ["dropped"]}})
    got = hub.under(una, dock)
    assert loose in got.refs and got.progress == {**before, "todo": before["todo"] - 1}


@pytest.mark.parametrize("said", ["dropped", ["lost"], [3]])
def test_a_state_it_has_not_got_is_refused(said):
    with pytest.raises(schema.DefinitionError) as no:
        schema.parse(json.dumps({**FAULT, "lifecycle": {**FAULT["lifecycle"], "uncounted": said}}))
    assert [p for p in no.value.problems if p.startswith("lifecycle.uncounted: a list of its states")]


def test_what_the_reader_may_not_open_is_left_out_with_what_is_in_it_and_only_of_a_type_they_do_not_read_is_it_said(yard):
    hub, ids = yard
    approve(hub, _kind("Crate", "Crate", key="CRT", owner=("Basin", "Locker"), members={"field": "people", "restricted": "private"},
                       fields=[{"name": "people", "type": "member", "list": True}, {"name": "private", "type": "boolean"}]))
    approve(hub, {**WORK, "owner": ["Basin", "Locker", "Crate"]})
    crate = make(hub, "Crate", "Finn's crate", ids["Dry dock"], who="finn", people=["finn"], private=True)
    inside = make(hub, "Chore", "Wax the oars", crate, who="finn")
    finn, una = (hub.under(hub.member(w), ids["Dry dock"]) for w in ("finn", "una"))
    assert {crate, inside} <= finn.refs and finn.progress["todo"] == 2 and not finn.hidden
    assert una.refs == {ids["Prop the hull"]} and una.progress == {"todo": 1, "doing": 0, "done": 0} and not una.hidden
    # of a type of a scheme they do not read it is said that there is some
    kit = hub.under(hub.member("kit"), ids["Harbour"])
    assert ids["Settle the scrape"] not in kit.refs and kit.progress == {"todo": 1, "doing": 2, "done": 0} and kit.hidden


def test_a_record_put_aside_is_not_there_and_not_said_to_be_kept_from_anyone(yard):
    hub, ids = yard
    una = hub.member("una")
    approve(hub, {**FAULT, "lifecycle": {**FAULT["lifecycle"], "gone": ["dropped"]}})
    loose = make(hub, "Fault", "Loose plank", ids["Harbour"])
    assert loose in hub.under(una, ids["Harbour"]).refs
    hub.move_record(una, loose, "dropped", comment="Seen twice.")   # by a state that puts it aside, and by deleting it
    hub.delete_record(una, ids["Sweep the slip"], "Done by the tide")
    got = hub.under(una, ids["Harbour"])
    assert not {loose, ids["Sweep the slip"]} & got.refs and got.progress == {"todo": 1, "doing": 2, "done": 0} and not got.hidden


def test_a_record_with_a_parent_is_under_that_one_and_not_again_under_its_owner(yard):
    hub, ids = yard
    approve(hub, {**_kind("Leaf", "Leaf", key="LEF", owner=("Basin",), fields=[{"name": "up", "label": "Under", "type": "reference", "target": ["Leaf"]}]),
                  "parent": "up"})
    top = make(hub, "Leaf", "Tides", ids["Dry dock"])
    low = make(hub, "Leaf", "Spring tides", ids["Dry dock"], up={"reference": top})
    got = hub.under(hub.member("una"), ids["Dry dock"])
    assert set(got.kids[ids["Dry dock"]]) == {top, ids["Prop the hull"]} and got.kids[top] == [low]
    own = page(hub, "una", top)   # rows of its own type alone: the type is not said again on each
    assert heads(own) == ["Name", "Status"] and [(r[0].split(" ", 1)[1], r[1]) for r in rows(own)] == [("Spring tides", "Active")]


def test_past_the_most_it_reads_it_does_not_say_how_far_the_work_is(yard, monkeypatch):
    hub, ids = yard
    monkeypatch.setattr(undermod, "MAX_UNDER", 4)
    got = hub.under(hub.member("una"), ids["Harbour"])
    assert got.progress is None and got.kids[ids["Harbour"]]
    said = words(section(page(hub, "una", ids["Harbour"])))
    assert "There is too much under this to say how far it is." in said and " done" not in said and "Sweep the slip" in said


def test_nothing_under_a_record_is_found_out_with_one_query_and_with_none_where_nothing_may_be(yard, monkeypatch):
    hub, ids = yard
    una, empty = hub.member("una"), make(hub, "Locker", "Spare", ids["Harbour"])
    assert not hub.under(una, empty).refs   # (what is worked out of the types is kept from here on)
    trips = Trips(monkeypatch)
    asked = lambda ref: (hub.under(una, ref).refs, [x for x in trips.log if x[1] in ("links", "records")], trips.log.clear())[:2]
    assert asked(empty) == (set(), [("find", "links")])
    assert asked(ids["Bent cleat"]) == (set(), [])   # nothing is kept in a fault


def test_a_state_a_restriction_withholds_from_the_reader_is_not_counted(hub):
    in_force(hub, {"id": "Bench", "label": "Bench", "key": "BNC", "scheme": "workshop-visits", "title": "{name}", "field": [{"name": "name", "required": True}]})
    in_force(hub, {"id": "Fitting", "label": "Fitting", "key": "FIT", "scheme": "workshop-visits", "title": "{name}", "owner": "Bench",
                   "field": [{"name": "name", "required": True}, {"name": "customer", "type": "reference", "target": ["Customer"], "rel": "subject"},
                             {"name": "status", "type": "choice", "choices": ["open", "shut"]}],
                   "lifecycle": {"field": "status", "initial": "open", "terminal": ["shut"], "transition": [{"from": ["open"], "to": "shut", "label": "Shut it"}]}})
    amara, (one, two) = M(hub, "amara"), _customers(hub)
    bench = f"Bench/{hub.create_record(amara, 'Bench', {'name': 'By the window'})['id']}"
    for name, customer in (("First", one), ("Second", two)):
        hub.create_record(amara, "Fitting", {"name": name, "customer": {"reference": customer}, "owned_by": bench})
    _lockbox(hub, one, withhold_classes=["workshop-visits"], allow_members=[{"reference": "Practitioner/amara"}])
    assert hub.under(amara, bench).progress["todo"] == 2
    assert hub.under(M(hub, "liam"), bench).progress["todo"] == 1
    got = page(hub, "liam", bench)   # its row says what it is, and neither its name nor where it is
    assert "First" not in section(got) and "Withheld" in section(got) and "Second" in section(got)


def test_documents_count_by_what_their_page_shows_and_a_templates_own_do_not(hub):
    tree_org(hub)
    t = proposal_template(hub)
    assert hub.under(M(hub, "sam"), t["template"]).total == 0 and hub.under(M(hub, "sam"), t["template"]).refs   # a pattern's documents are nobody's work
    assert hub.under(M(hub, "sam"), t["vol1"]).total == 0                                                       # from a folder in it too
    d, _, _ = _released_then_revised(hub)   # released, and a draft of the next revision is open: it is still released
    space = hub.direct_owner(hub.records.read(*(d if isinstance(d, str) else ref(d)).split("/", 1)))
    assert hub.under(M(hub, "sam"), space).progress["done"] == 1


# ------------------------------------------------------------------------------------------------ the page
def test_the_page_says_how_far_it_is_and_lists_what_is_right_under_it_in_order(yard, frozen_clock):
    hub, ids = yard
    make(hub, "Chore", "Coil the ropes", ids["Harbour"], due="2026-12-01")
    got = page(hub, "una", ids["Harbour"])
    assert "<b>0 of 5 done</b>, 2 in progress, 3 to do, at every level" in section(got)
    assert re.search(r'<i class="doing" style="flex-grow:2"></i><i class="todo" style="flex-grow:3"></i>', got) and 'class="done"' not in section(got)
    assert heads(got) == ["Name", "Type", "Status", "Assignee", "Due"]
    key = lambda n: hub.key_of(ids[n])  # noqa: E731
    una = hub.member("una")["name"]
    lines = [[re.sub(r"^[A-Z]{2} ", "", c) if i == 3 else c for i, c in enumerate(r)] for r in rows(got)]   # (the initials of their picture)
    assert [r[0].split(" ", 1)[1] for r in lines] == ["Coil the ropes", "Shelf", "Sweep the slip"]
    assert lines[2] == [f"{key('Sweep the slip')} Sweep the slip", "Chore", "To do", una, "2026-12-10"]
    assert lines[0][4] == "2026-12-01 Overdue" and lines[1][1:] == ["Locker", "Active", "", ""]
    # said once: not again among what links to it, nor in its Linked tab
    assert got.count(">Sweep the slip</a>") == 1 and "?tab=links" not in got
    linked = page(hub, "una", ids["Harbour"], "?tab=links")
    assert linked.count(">Sweep the slip</a>") == 1 and "Contains" not in linked


def test_a_row_opens_to_what_is_under_it_by_its_link_alone_and_the_address_keeps_it(yard):
    hub, ids = yard
    shelf = ids["Shelf"]
    shut = page(hub, "una", ids["Harbour"])
    fold = re.search(r'<a class="under-fold" href="([^"]+)" data-under="' + shelf + r'" aria-expanded="false" aria-label="What is under Shelf">', shut)
    assert fold and htmllib.unescape(fold.group(1)).endswith(f"?open={shelf}#under") and shut.count('class="under-fold"') == 1
    assert "Bent cleat" not in section(shut)
    opened = page(hub, "una", ids["Harbour"], f"?open={shelf}")
    assert [r[0] for r in rows(opened)] == [
        f"{hub.key_of(shelf)} Shelf", *(f"Under Shelf: {hub.key_of(ids[n])} {n}" for n in ("Bent cleat", "Paint the bollards", "Settle the scrape", "Tide table")),
        f"{hub.key_of(ids['Sweep the slip'])} Sweep the slip"]
    assert 'aria-expanded="true"' in opened and f'href="{under_link(opened)}"' in opened and "open=" not in under_link(opened)
    # nothing that is not under it opens, whatever the address says
    assert "Prop the hull" not in page(hub, "una", ids["Harbour"], f"?open={ids['Dry dock']}")


def names(got: str) -> list[str]:
    return [r[0].split(" ", 1)[1] for r in rows(got)]


def test_the_rows_are_in_the_order_somebody_put_them_in_and_only_who_may_edit_one_drags_it(yard):
    hub, ids = yard
    una, claim, tide = hub.member("una"), ids["Settle the scrape"], ids["Tide table"]
    assert names(page(hub, "una", ids["Shelf"])) == ["Bent cleat", "Paint the bollards", "Settle the scrape", "Tide table"]
    hub.place(una, tide, ids["Shelf"], before=ids["Bent cleat"])
    got = page(hub, "una", ids["Shelf"])
    assert names(got) == ["Tide table", "Bent cleat", "Paint the bollards", "Settle the scrape"] and names(page(hub, "bo", ids["Shelf"])) == names(got)
    dragged = lambda got: set(re.findall(r'data-place="([^"]+)" draggable="true"', section(got)))  # noqa: E731
    assert dragged(got) == hub.under(una, ids["Shelf"]).refs and dragged(page(hub, "bo", ids["Shelf"])) == dragged(got) - {claim}   # bo edits no claim
    # opened in place, they are put in order on their own record's page
    assert dragged(page(hub, "una", ids["Harbour"], f"?open={ids['Shelf']}")) == {ids["Shelf"], ids["Sweep the slip"]}
    assert not dragged(page(hub, "una", ids["Dry dock"]))   # one alone has no order


def test_what_a_package_keeps_as_it_is_is_not_put_in_order(hub):
    tree_org(hub)
    t = proposal_template(hub)["template"]
    drags = lambda: section(page(hub, "rana", t)).count('draggable="true"')  # noqa: E731
    assert drags() > 1
    release(hub, t)
    assert drags() == 0 and len(hub.under(M(hub, "rana"), t).kids[t]) > 1


def under_link(got: str) -> str:
    return re.search(r'<a class="under-fold" href="([^"]+)"', got).group(1)


def test_the_page_says_once_that_some_is_kept_from_the_reader_and_not_how_much(yard):
    hub, ids = yard
    note = "Some records are kept from you and are not shown."
    kit = page(hub, "kit", ids["Shelf"])
    assert kit.count(note) == 1 and "Settle the scrape" not in kit and "0 of 2 done" in section(kit)
    assert page(hub, "kit", ids["Harbour"]).count(note) == 1 and note not in page(hub, "una", ids["Shelf"])   # also when it is a level further down
    for n in ("Paint the bollards", "Bent cleat", "Tide table"):
        hub.delete_record(hub.member("una"), ids[n], "Not needed")
    assert "id='under'" not in page(hub, "kit", ids["Shelf"]) and page(hub, "kit", ids["Shelf"]).count(note) == 1   # nothing they may open: only that


def test_a_long_list_shows_the_first_ones_and_the_rest_are_in_the_linked_tab(yard, monkeypatch):
    hub, ids = yard
    monkeypatch.setattr(under_pages, "SHOWN", 2)
    got = page(hub, "una", ids["Shelf"], "?tab=links")
    assert [r[0].split(" ", 1)[1] for r in rows(got)] == ["Bent cleat", "Paint the bollards"]
    assert "The first 2 of 4. The rest are in the Linked tab." in section(got)
    contains = got.split("<h2>Contains</h2>", 1)[1].split("</ul>", 1)[0]
    assert "Settle the scrape" in contains and "Tide table" in contains and "Bent cleat" not in contains


def test_one_may_be_added_of_each_kind_that_is_there_and_that_the_reader_may_make(yard):
    hub, ids = yard
    got = section(page(hub, "una", ids["Shelf"]))
    box = got.split('<form method="post" action="/records/', 1)[1].split("</form>", 1)[0]
    assert re.findall(r'<option value="(\w+)">([^<]+)<', box) == [("Chore", "Chore"), ("Fault", "Fault"), ("Claim", "Scrape claim"), ("YardNote", "Yard note")]
    assert f'name="_in" value="{ids["Shelf"]}"' in box and got.index("</table>") < got.index("data-aip=") and "under this one" not in got
    # one whose title is picked or made of several values is made by its form, from the page's one "Add"
    approve(hub, {**FAULT, "title": "{cause} {name}"})
    got = page(hub, "una", ids["Shelf"])
    assert '<option value="Fault">' not in got and re.findall(r'href="/records/(\w+)/new\?owned_by=([^"]+)" data-modal>Add fault<', got) == [
        ("Fault", ids["Shelf"])]
    bo = section(page(hub, "bo", ids["Shelf"]))   # who may make chores and no claims
    assert '<option value="Chore">' in bo and '<option value="Claim">' not in bo


# ------------------------------------------------------------------------------------------------ in the browser
@contextlib.contextmanager
def opened(hub, path, window=(1280, 900)):
    with served(hub, dev=True) as base, chrome_tab(f"{base}{path}", cookie=("nova_as", "una"), window=window) as (chrome, tab, _):
        yield Driven(chrome, tab)


@pytest.mark.integration   # a browser
def test_a_row_opens_in_place_with_the_keyboard_and_the_page_stays(yard):
    hub, ids = yard
    fold = json.dumps(f'a[data-under="{ids["Shelf"]}"]')
    with opened(hub, f"/records/{ids['Harbour']}") as d:
        d.run(f"window.stayed = true; document.querySelector({fold}).focus()")
        d.key("Enter")
        d.until("document.querySelectorAll('#under tbody tr').length === 6")
        assert d.run("[window.stayed, document.activeElement.dataset.under, document.activeElement.getAttribute('aria-expanded'), "
                     "new URLSearchParams(location.search).get('open')]") == [True, ids["Shelf"], "true", ids["Shelf"]]
        d.key("Enter")
        d.until("document.querySelectorAll('#under tbody tr').length === 2")
        assert d.run("[window.stayed, new URLSearchParams(location.search).get('open')]") == [True, None]


@pytest.mark.integration   # a browser
def test_a_title_and_enter_at_the_end_adds_one_there_and_the_bar_and_the_list_follow(yard):
    hub, ids = yard
    with opened(hub, f"/records/{ids['Harbour']}?open={ids['Shelf']}") as d:
        d.run("window.stayed = true; const box = document.querySelector('#under form.aip'); box.elements._kind.value = 'Chore'; box.querySelector('input[type=text]').focus()")
        d.call("Input.insertText", text="Coil the ropes")
        d.key("Enter")
        d.until("[...document.querySelectorAll('#under tbody td.t a')].some((a) => a.textContent === 'Coil the ropes')")
        assert d.run("[window.stayed, document.querySelector('#under .under-far b').textContent, document.querySelectorAll('#under tbody tr').length, "
                     "document.activeElement.closest('form.aip') !== null]") == [True, "0 of 5 done", 7, True]
    made = next(r for r in hub.records.search("Chore", limit=None) if r["name"] == "Coil the ropes")
    assert hub.direct_owner(made) == ids["Harbour"]


def order(hub, at: str) -> list[str]:
    una = hub.member("una")
    return [r["name"] for r in hub.in_order(hub.records.read_many(list(hub.under(una, at).kids[at])).values(), hub.folders_first)]


def listed(first: str) -> str:
    """Holds once the row ``first`` leads the list, as the server drew it."""
    return (f"document.querySelector('#under tbody tr td.t a[aria-keyshortcuts]').textContent === {json.dumps(first)} && !document.querySelector('#under .pending')")


@pytest.mark.integration   # a browser
def test_a_row_is_put_in_order_by_keyboard_and_by_dragging_it(yard):
    hub, ids = yard
    row = lambda n: f'#under tr[data-place="{ids[n]}"]'  # noqa: E731
    with opened(hub, f"/records/{ids['Shelf']}") as d:
        d.run(f"window.stayed = true; document.querySelector('{row('Bent cleat')} a[aria-keyshortcuts]').focus()")
        d.key("ArrowDown", ALT)
        d.until(listed("Paint the bollards"))
        assert order(hub, ids["Shelf"]) == ["Paint the bollards", "Bent cleat", "Settle the scrape", "Tide table"]
        d.until("document.activeElement.textContent === 'Bent cleat'")
        x, y = d.at(f"{row('Tide table')} td.t", 0.9)
        d.call("Input.setInterceptDrags", enabled=True)
        d.mouse("mouseMoved", x, y)
        d.mouse("mousePressed", x, y)
        for i in range(1, 5):   # far enough for the browser to start a drag of its own
            d.mouse("mouseMoved", x + 4 * i, y - 3 * i, held=True)
        data = d.chrome.event("Input.dragIntercepted")["data"]
        x, y = d.at(row("Paint the bollards"), 0.5, 0.2)
        for kind in ("dragEnter", "dragOver", "drop"):
            d.call("Input.dispatchDragEvent", type=kind, x=x, y=y, data=data)
        d.mouse("mouseReleased", x, y)
        d.until(listed("Tide table"))
        assert order(hub, ids["Shelf"]) == ["Tide table", "Paint the bollards", "Bent cleat", "Settle the scrape"] and d.run("window.stayed")
        # between two that someone has put aside since: it stays, the page says why, and the list is as it is now
        for n in ("Paint the bollards", "Bent cleat"):
            hub.delete_record(hub.member("una"), ids[n], "Not needed")
        d.run(f"document.querySelector('{row('Tide table')} a[aria-keyshortcuts]').focus()")
        d.key("ArrowDown", ALT)
        d.until("document.querySelector('dialog[open] [role=alert]')?.textContent.includes('no longer there') && document.querySelectorAll('#under tbody tr').length === 2")
        assert d.run("[...document.querySelectorAll('#under tbody td.t a[aria-keyshortcuts]')].map((a) => a.textContent).join()") == "Tide table,Settle the scrape"


@pytest.mark.integration   # a browser
def test_at_a_phones_width_the_rows_fit_with_no_sideways_scroll(yard):
    hub, ids = yard
    with opened(hub, f"/records/{ids['Harbour']}?open={ids['Shelf']}", window=(390, 800)) as d:
        assert d.run("document.documentElement.scrollWidth - document.documentElement.clientWidth") == 0
        assert d.run("(() => { const w = document.querySelector('#under .tablewrap'); return w.scrollWidth - w.clientWidth; })()") == 0
        assert d.run("Math.min(...[...document.querySelectorAll('#under td.t')].map((c) => c.clientWidth))") > 250   # a name has the line to itself
