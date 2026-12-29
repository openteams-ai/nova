"""A board over records of any type (``nova/any_record.py``): to do, in progress and done, each card in the column its own
type puts its state in (``RecordType.progress``), showing its real status and making its own type's moves (part of #510)."""
import html as htmllib
import json
import re

import pytest

from conftest import UNTIL_JS
from nova import schema
from nova import views as viewmod
from nova.workflows import DefinitionError
from test_board_columns import _FETCHES, _in_chrome
from test_going_round import _sent_back
from yardspace import CHORE, FAULT, NOTE, basins, html, make, shown, view_of

WORK = "record.type in ['Chore', 'Fault', 'Claim']"


@pytest.fixture
def yard(monkeypatch, tmp_path):
    return basins(monkeypatch, tmp_path)


def _board(hub, who, **w):
    return shown(hub, who, **{"kind": "board", "where": WORK, **w})


def _cards(d) -> dict:
    return {c: sorted(r["name"] for r in rows) for c, rows in d["groups"].items()}


def _card(page: str, ref: str) -> dict:
    """A card as it is drawn: its words, its moves, and which of them each column makes."""
    tag, rest = re.search(rf'<div class="tile[^>]*data-card="{ref}"[^>]*>', page), page.split(f'data-card="{ref}"', 1)[1]
    said = {k: json.loads(htmllib.unescape(re.search(rf'data-{k}="([^"]*)"', tag.group(0)).group(1))) for k in ("moves", "cols")}
    return {**said, "words": re.sub(r"<[^>]+>", " ", rest.split("</a>", 1)[0].split(">", 1)[1])}


def _type(doc, **lifecycle):
    return schema.parse(json.dumps({**doc, "lifecycle": {**doc["lifecycle"], **lifecycle}}))


# ------------------------------------------------------------------------------------------ which status goes where
@pytest.mark.parametrize("more, columns", [
    ({}, {"todo": ["reported", None], "doing": ["mending", "checking"], "done": ["closed", "dropped"]}),
    ({"final": ["closed"], "gone": ["dropped"]}, {"todo": ["reported"], "doing": ["mending", "checking"], "done": ["closed", "dropped"]}),
    ({"in_use": "checking"}, {"todo": ["reported"], "doing": ["mending"], "done": ["checking", "closed", "dropped"]}),
    ({"progress": {"mending": "todo", "closed": "doing"}}, {"todo": ["reported", "mending"], "doing": ["checking", "closed"], "done": ["dropped"]}),
    ({"progress": {"reported": "doing"}, "final": ["closed"]}, {"todo": [None], "doing": ["reported", "mending"], "done": ["closed"]}),
])
def test_a_status_is_to_do_in_progress_or_done_as_its_type_says_or_by_what_it_is(more, columns):
    rt = _type(FAULT, **more)
    assert {c: [st for st in sts if rt.progress(st) == c] for c, sts in columns.items()} == columns


def test_a_state_its_type_marks_finished_is_done():
    assert _type(CHORE).progress("done") == "doing"   # a move leaves it, and nothing says the work is over there
    assert _type(CHORE, terminal=["done"]).progress("done") == "done"


@pytest.mark.parametrize("progress, words", [
    ({"lost": "done"}, "lifecycle.progress: 'lost' is not one of its states"),
    ({"done": "over"}, "lifecycle.progress: done is 'over', not one of todo, doing, done"),
    (["done"], "lifecycle.progress: a table of state = todo | doing | done"),
])
def test_a_column_that_is_none_is_refused(progress, words):
    with pytest.raises(DefinitionError) as no:
        _type(CHORE, progress=progress)
    assert words in str(no.value)


def test_a_type_under_another_says_a_column_beside_its_parents():
    parent = _type(CHORE, progress={"done": "done", "doing": "todo"})
    out, wrong = schema._lifecycle_narrowed(parent, {"initial": "todo", "progress": {"done": "done", "doing": "todo"}}, {"progress": {"doing": "doing"}})
    assert not wrong and out["progress"] == {"done": "done", "doing": "doing"}
    assert schema._narrows_lifecycle({"progress": {"doing": "doing"}})


# ------------------------------------------------------------------------------------------ the board
def _finishing(hub):
    """The yard's types as they say which states are done."""
    for doc, more in ((CHORE, {"progress": {"done": "done"}}), (FAULT, {"final": ["closed"], "gone": ["dropped"]})):
        hub.approve(hub.member("finn"), "type", doc["id"], hub.propose("type", hub.member("una"), json.dumps(
            {**doc, "lifecycle": {**doc["lifecycle"], **more}}), "which states are done")["version"])


def test_records_of_several_types_share_three_columns_each_with_its_own_status(yard):
    hub, ids = yard
    _finishing(hub)
    hub.move_record(hub.member("una"), ids["Prop the hull"], "doing")
    hub.move_record(hub.member("una"), ids["Prop the hull"], "done")
    d = _board(hub, "una")
    assert _cards(d) == {"todo": ["Settle the scrape", "Sweep the slip"], "doing": ["Bent cleat", "Paint the bollards"], "done": ["Prop the hull"]}
    page = html(hub, "una", d)
    assert re.findall(r'<span class="col-name">([^<]+)</span><span class="n">(\d+)</span>', page) == [("To do", "2"), ("In progress", "2"), ("Done", "1")]
    assert "Fault · Being checked" in _card(page, ids["Bent cleat"])["words"]
    assert "Chore · Under way" in _card(page, ids["Paint the bollards"])["words"]
    page = html(hub, "una", _board(hub, "una", columns=["title", "place"]))   # its own columns, and still those two
    assert "LKR-1 Shelf · Fault · Being checked" in _card(page, ids["Bent cleat"])["words"]


def test_a_card_at_a_stop_only_its_workflow_has_says_the_stop(hub):
    ref, _ = _sent_back(hub)
    d = _board(hub, "amara", where="record.type == 'Writeup'")
    row = next(r for r in d["groups"]["todo"] if f"Writeup/{r['id']}" == ref)
    assert d["value"](row, "state") == "Being drafted · Being polished"   # as its page says it: its status is only "draft"


def test_each_card_makes_its_own_types_moves(yard):
    hub, ids = yard
    _finishing(hub)
    page = html(hub, "una", _board(hub, "una"))
    chore, fault = _card(page, ids["Paint the bollards"]), _card(page, ids["Bent cleat"])
    assert set(chore["moves"]) == {"done", "todo"} and chore["cols"] == {"todo": ["todo"], "doing": [], "done": ["done"]}
    assert chore["moves"]["done"]["how"] == "post"
    assert set(fault["moves"]) == {"closed"} and fault["cols"] == {"todo": [], "doing": [], "done": ["closed"]}
    assert fault["moves"]["closed"]["how"] == "screen"   # its own move asks for the cause, on its own screen
    assert f'action="/records/{ids["Bent cleat"]}/move"' in page and f'action="/records/{ids["Paint the bollards"]}/move"' in page


def test_a_card_dropped_on_done_is_never_given_up(yard):
    """What was never done and what is put aside are in Done, and a card gets there by its own list of moves alone: whoever drops it on
    the column says that it is done."""
    hub, ids = yard
    leak = {**CHORE, "id": "Leak", "label": "Leak", "key": "LEK", "field": [f for f in CHORE["field"] if f["name"] != "status"] + [
        {"name": "status", "type": "choice", "choices": ["found", "plugging", "plugged", "left", "scrapped"]}],
        "lifecycle": {"field": "status", "initial": "found", "terminal": ["plugged", "left", "scrapped"], "uncounted": ["left"], "gone": ["scrapped"],
                      "transition": [{"from": ["found"], "to": "plugging"}, {"from": ["plugging"], "to": "plugged"},
                                     {"from": ["found", "plugging"], "to": "left"}, {"from": ["found", "plugging"], "to": "scrapped"}]}}
    hub.approve(hub.member("finn"), "type", "Leak", hub.propose("type", hub.member("una"), json.dumps(leak), "leaks")["version"])
    found, under_way = make(hub, "Leak", "Bow seam", ids["Harbour"]), make(hub, "Leak", "Stern seam", ids["Harbour"])
    hub.move_record(hub.member("una"), under_way, "plugging")
    page = html(hub, "una", _board(hub, "una", where="record.type == 'Leak'"))
    assert set(_card(page, found)["moves"]) == {"plugging", "left", "scrapped"} and _card(page, found)["cols"] == {"todo": [], "doing": ["plugging"], "done": []}
    assert _card(page, under_way)["cols"]["done"] == ["plugged"]


def test_a_card_the_viewer_may_only_read_has_no_moves(yard):
    hub, ids = yard
    page = html(hub, "una", _board(hub, "una"), live=False)
    assert "data-moves" not in page and f'href="/records/{ids["Bent cleat"]}"' in page


def test_what_the_viewer_may_not_read_is_on_no_column_and_in_no_number(yard):
    hub, _ = yard
    una, kit = _board(hub, "una"), _board(hub, "kit")
    assert una["counts"] == {"todo": 3, "doing": 2, "done": 0}   # (the hull is still to be propped)
    assert kit["counts"]["todo"] == una["counts"]["todo"] - 1 and "Settle the scrape" not in str(_cards(kit))
    said = html(hub, "kit", kit)
    assert "crape" not in said and "Not shown" not in said and kit["note"] is None
    assert "Count the silver" not in str(_cards(una))   # out of her reach


def test_a_column_says_how_many_it_holds_and_draws_the_first_of_them(yard):
    hub, ids = yard
    for n in range(4):
        make(hub, "Chore", f"Coil line {n}", ids["Harbour"])
    d = _board(hub, "una", limit=2)
    assert d["counts"]["todo"] == 7 and len(d["groups"]["todo"]) == 2
    page = html(hub, "una", d)
    assert '<span class="col-rest-n">2 of 7</span> shown.' in page and "Open as a list" not in page


def test_a_record_with_no_status_is_on_no_column(yard):
    hub, _ = yard
    d = _board(hub, "una", where="record.type in ['YardNote', 'Chore']")
    assert NOTE["id"] not in {r["resourceType"] for rows in d["groups"].values() for r in rows} and d["total"] == sum(d["counts"].values()) == 3


@pytest.mark.parametrize("more, words", [
    ({"group_by": "state"}, "group_by reads the fields of one type"), ({"lanes": "place"}, "lanes reads the fields of one type"),
    ({"column": [{"label": "All", "states": ["todo"]}]}, "column reads the fields of one type"),
    ({"quick": [{"label": "Mine", "where": "record.cause == 'rot'"}]}, "quick filter 1: where: a record of any type is asked by"),
])
def test_what_such_a_board_cannot_say_is_refused(yard, more, words):
    hub, _ = yard
    _, wrong = view_of(hub, {"kind": "board", "where": WORK, **more})
    assert any(words in x for x in wrong), wrong


def test_a_chip_narrows_every_column(yard):
    hub, _ = yard
    w = {"quick": [{"label": "Faults", "where": "record.type == 'Fault'"}]}
    v, wrong = view_of(hub, {"kind": "board", "where": WORK, **w})
    assert not wrong
    assert _cards(viewmod.compute(hub, hub.member("una"), v, None, {1: [0]})[0]) == {"todo": [], "doing": ["Bent cleat"], "done": []}


# ------------------------------------------------------------------------------------------ in a browser
@pytest.mark.integration   # a browser
def test_a_drop_on_a_column_makes_the_cards_own_move_into_it(yard):
    """Two cards dropped on Done: a chore posts its move to done, a fault opens the screen its move to closed asks on."""
    hub, ids = yard
    _finishing(hub)
    page = html(hub, "una", _board(hub, "una"))
    script = _FETCHES + UNTIL_JS + """
    const out = [], done = document.querySelector('.col[data-col="done"]');
    const drop = async (ref) => {
      const card = document.querySelector(`[data-card="${ref}"]`), dt = new DataTransfer(), n = fetched.length;
      card.dispatchEvent(new DragEvent("dragstart", { bubbles: true, dataTransfer: dt }));
      await until(() => done.classList.contains("drop-ok"), "the column to be marked as one the card may be dropped on");
      const todo = document.querySelector('.col[data-col="todo"]').classList.contains("drop-ok");
      done.dispatchEvent(new DragEvent("drop", { bubbles: true, cancelable: true, dataTransfer: dt }));
      await until(() => fetched.length > n, "the drop to ask or to post");
      out.push([todo, ...fetched[n]]);
    };
    (async () => { await drop("%s"); await drop("%s"); })().catch((e) => out.push("ERR " + e.message))
      .then(() => { document.getElementById("out").textContent = JSON.stringify(out); });
    """ % (ids["Paint the bollards"], ids["Bent cleat"])
    chore, fault = _in_chrome(page, script)
    assert chore[:2] == [True, "POST"] and chore[2].endswith(f"/records/{ids['Paint the bollards']}/move") and chore[3] == "done"
    assert fault[:2] == [False, "GET"] and f"/records/{ids['Bent cleat']}/move?" in fault[2] and "to=closed" in fault[2]
