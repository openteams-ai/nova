"""Fixes to a record's page found in review of the record-page merge: the Linked panel is built only when its tab is
open (a closed tab has the same count, cheaply), a record it holds that is also linked by hand keeps its Unlink, the edit
form has no header actions or move buttons, and a kind that narrows a move by its label meets the moves it names."""
import re
import traceback
from collections import Counter

import pytest

from conftest import M, tree_org
from dmstree import doc, folder, ref, space
from nova import schema
from nova.web import under_pages
from nova.web.server import App
from test_type_language import PARENT, UNDER, moves_of
from test_web import call, server, token  # noqa: F401 - server is a fixture


@pytest.fixture
def dms(hub):
    tree_org(hub)
    return hub


def _page(server, h, who, r, query=""):
    code, page = call(server, "GET", f"/records/{r}{query}", token(h, who))
    assert code == 200, (r, code)
    return page


def _tab_labels(page: str) -> list[str]:
    return re.findall(r">([^<]+)</a>", page.split('<nav class="tabs"', 1)[1].split("</nav>", 1)[0])


def _tab_panel(page: str) -> str:
    return page.split('class="rec-tab"', 1)[1]


def _count(label: str, labels: list[str]) -> int:
    return int(next(re.search(r"\((\d+)\)", x).group(1) for x in labels if x.startswith(label)))


def test_a_closed_linked_tab_has_its_count_without_the_panel_being_built_and_the_open_tab_lists_as_many(dms, server, monkeypatch):
    h = dms
    monkeypatch.setattr(under_pages, "SHOWN", 5)   # the page lists the first five of what the folder holds: the tab has the rest
    where = folder(h, "sam", "Many", space(h, "Bulk"))
    for n in range(30):
        doc(h, "sam", f"Gloves {n:02}", where)
    asked = Counter()
    for owner, name in ((type(h), "may_unlink"), (App, "_link_state"), (App, "_unlink_form")):
        was = getattr(owner, name)
        monkeypatch.setattr(owner, name, lambda self, *a, _was=was, _n=name, **k: (asked.update([_n]), _was(self, *a, **k))[1])
    page = _page(server, h, "sam", ref(where))                                       # the Details tab
    assert _count("Linked", _tab_labels(page)) == 26 and not asked, dict(asked)      # 25 held and its space: the count, and nothing of the panel
    assert "<h2>Contains</h2>" not in page
    opened = _page(server, h, "sam", ref(where), "?tab=links")
    panel = _tab_panel(opened)
    assert _count("Linked", _tab_labels(opened)) == 26 and "<h2>Linked records</h2>" in panel
    assert len(re.findall(r"<li>", panel.split("<h2>Contains</h2>", 1)[1].split("</ul>", 1)[0])) == 25
    assert asked["_link_state"] >= 25                                                 # the open tab draws each row's state


def test_a_child_is_read_once_for_a_page_that_lists_it_as_contents_or_as_linked(dms, server, monkeypatch):
    h = dms
    monkeypatch.setattr(under_pages, "SHOWN", 2)   # two in its contents, the rest in its Linked tab
    where = folder(h, "sam", "Few", space(h, "Bulk"))
    kids = [ref(doc(h, "sam", f"Gloves {n}", where)) for n in range(5)]
    reads = Counter()
    was = h.records.read

    def counting(rtype, rid, *a, **k):
        names = {f.name for f in traceback.extract_stack()}
        if names & {"under_section", "_links", "_link_state", "record_link", "_seen"}:   # the Contents table and the Linked panel
            reads[f"{rtype}/{rid}"] += 1
        return was(rtype, rid, *a, **k)
    monkeypatch.setattr(h.records, "read", counting)
    _page(server, h, "sam", ref(where), "?tab=links")
    assert all(reads[k] == 1 for k in kids), {k: reads[k] for k in kids}


def test_a_held_record_that_is_also_linked_by_hand_is_in_the_linked_tab_by_that_link_with_its_unlink(dms, server):
    h = dms
    where = folder(h, "sam", "Held", space(h, "Bulk"))
    kept = doc(h, "sam", "Gloves", where)
    other = doc(h, "sam", "Masks", where)
    h.db.links.insert({"_id": f"{ref(kept)}|related|{ref(where)}", "from_ref": ref(kept), "rel": "related",
                       "to_ref": ref(where), "hand": True})
    page = _page(server, h, "sam", ref(where), "?tab=links")
    panel = _tab_panel(page)
    rows = re.findall(r"<li>.*?</li>", panel.split("<h2>Linked records</h2>", 1)[1], re.S)
    mine = [r for r in rows if "Gloves" in r]
    assert len(mine) == 1 and "/unlink" in mine[0] and f'action="/records/{ref(kept)}/unlink"' in mine[0]
    assert panel.count("/unlink") == 1 and "<h2>Contains</h2>" not in panel            # once on the whole tab
    assert "Masks" not in panel and other                                              # held and not linked by hand: the page's contents say it
    assert _count("Linked", _tab_labels(page)) == 2   # its space and the one linked by hand


def test_the_edit_form_has_no_edit_button_no_menu_and_no_move_buttons(dms, server):
    h = dms
    d = ref(doc(h, "sam", "Gloves", space(h, "Policies"), keeper="sam"))
    plain = _page(server, h, "sam", d)
    assert "?edit=1" in plain and "to=" in plain.split('<nav class="tabs"', 1)[0]     # read: Edit and moves are there
    page = _page(server, h, "sam", d, "?edit=1")
    assert 'class="card stack editing"' in page
    assert "?edit=1" not in page and 'aria-label="More actions"' not in page and "/follow" not in page
    assert 'class="wf-strip"' not in page or "?to=" not in page.split('class="wf-strip"', 1)[1]
    assert "/move?" not in page and 'class="btn primary"' not in page.split('class="card stack editing"', 1)[0]


STATES = ('[[field]]\nname = "status"\ntype = "choice"\nchoices = ["open", "review", "shut", "gone"]\n'
          '[lifecycle]\nfield = "status"\ninitial = "open"\n')


def _parent(moves: str) -> schema.RecordType:
    head = PARENT.split('[[field]]\nname = "status"', 1)[0]
    return schema.parse(head + STATES + moves)


def _kind(parent: schema.RecordType, rows: str) -> schema.RecordType:
    return schema.parse(UNDER + f"[lifecycle]\ntransition = [{rows}]\n", parent=parent)


SPLIT_MOVES = ('[[lifecycle.transition]]\nfrom = ["open"]\nto = "gone"\nlabel = "Retire"\n'
               '[[lifecycle.transition]]\nfrom = ["review"]\nto = "gone"\nlabel = "Retire"\n'
               '[[lifecycle.transition]]\nfrom = ["open"]\nto = "review"\nlabel = "Send for review"\n')


def test_a_row_naming_both_halves_of_a_split_move_by_its_states_loads_and_narrows_both():
    parent = _parent(SPLIT_MOVES)
    rt = _kind(parent, '{ label = "Retire", from = ["open", "review"] }')
    assert [m for m in moves_of(rt) if m[0] == "Retire"] == [("Retire", ["open"], "gone", "anyone"),
                                                              ("Retire", ["review"], "gone", "anyone")]
    one = _kind(parent, '{ label = "Retire", from = ["review"] }')                  # one half: the other is not this kind's
    assert [m for m in moves_of(one) if m[0] == "Retire"] == [("Retire", ["review"], "gone", "anyone")]
    with pytest.raises(Exception) as e:                                              # a state no half is made from
        _kind(parent, '{ label = "Retire", from = ["open", "shut"] }')
    assert any("from is some of the states" in p for p in e.value.problems)


def test_a_row_dropping_a_split_move_with_no_from_drops_every_half_of_it():
    parent = _parent(SPLIT_MOVES)
    rt = _kind(parent, '{ label = "Retire", drop = true }')
    assert [m[0] for m in moves_of(rt)] == ["Send for review"]


def test_two_unlabelled_moves_into_one_state_are_not_both_met_by_a_row_that_names_one_with_from():
    parent = _parent('[[lifecycle.transition]]\nfrom = ["open"]\nto = "shut"\n'
                     '[[lifecycle.transition]]\nfrom = ["review"]\nto = "shut"\n'
                     '[[lifecycle.transition]]\nfrom = ["open"]\nto = "review"\nlabel = "Send for review"\n')
    name = schema.state_words("shut")
    plain = {m[1][0]: m for m in moves_of(parent) if m[2] == "shut"}
    assert set(plain) == {"open", "review"}
    narrowed = _kind(parent, f'{{ label = "{name}", from = ["open"] }}')
    into = {m[1][0] for m in moves_of(narrowed) if m[2] == "shut"}
    assert into == {"open", "review"}                                                  # the review move is as it was
    both = _kind(parent, f'{{ label = "{name}", drop = true }}')                       # a row with no from still meets both
    assert not [m for m in moves_of(both) if m[2] == "shut"]


def test_a_move_s_own_label_is_met_before_a_derived_name_of_a_move_without_one():
    word = schema.state_words("gone")
    parent = _parent(f'[[lifecycle.transition]]\nfrom = ["open"]\nto = "gone"\nlabel = "{word}"\n'
                     '[[lifecycle.transition]]\nfrom = ["review"]\nto = "gone"\n')
    rt = _kind(parent, f'{{ label = "{word}", drop = true }}')
    assert [m[1] for m in moves_of(rt) if m[2] == "gone"] == [["review"]]       # the labelled one is the one dropped
