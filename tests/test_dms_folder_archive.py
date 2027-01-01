"""A document folder is a draft, active or archived (#768): nothing happens to what it holds, it stays in the tree marked so, it counts
in nothing above it, and it is removed from any of the three as before. Invented names."""
import pytest

from conftest import M, tree_org
from dmstree import doc, folder, read, ref, space
from nova import approved, permission_lines as pl
from nova.hub import Denied, Invalid
from nova.web import outline


@pytest.fixture
def dms(hub):
    tree_org(hub)
    return hub


def move(h, r: str, to: str, who: str = "sam"):
    return h.move_record(M(h, who), r, to, comment="why")


def dot(h, r: str) -> str:
    rec = read(h, r)
    rt = h.type_for(h.record_type("DocumentFolder"), rec)
    return outline._dot(Pages(h), rec, rt)


class Pages:
    """The one thing the tree's dot asks of the pages."""

    def __init__(self, h):
        self.h = h

    def _state_loz(self, st, rt):
        return f'<span class="loz x">{rt.state_label(st)}</span>'


def test_a_folder_is_archived_and_brought_back_with_what_it_holds_untouched(dms):
    h = dms
    where = space(h)
    f = folder(h, "sam", "Working", where)
    d = ref(doc(h, "sam", "Technical volume", f))
    f, held = ref(f), read(h, d)
    assert dot(h, f) == ""                                   # active is where it begins: nothing to say
    move(h, f, "draft")
    assert "Draft" in dot(h, f)
    move(h, f, "archived")
    assert read(h, f)["status"] == "archived" and read(h, d) == held
    assert "Archived" in dot(h, f) and f in {n["ref"] for top in h.outline(M(h, "rana"), "Space") for n in walk(top)}
    move(h, f, "active")
    assert read(h, f)["status"] == "active" and read(h, d) == held


def walk(node):
    yield node
    for k in node["kids"]:
        yield from walk(k)


@pytest.mark.parametrize("state", ["draft", "archived"])
def test_an_empty_folder_is_removed_from_a_draft_or_the_archive_and_a_full_one_is_not(dms, state):
    h = dms
    where = space(h)
    empty, full = ref(folder(h, "sam", "Empty", where)), folder(h, "sam", "Full", where)
    doc(h, "sam", "Technical volume", full)
    full = ref(full)
    for f in (empty, full):
        move(h, f, state)
    with pytest.raises((Denied, Invalid), match="still holds"):
        move(h, full, "removed")
    move(h, empty, "removed")
    assert read(h, empty)["status"] == "removed"


def test_a_folder_counts_in_nothing_above_it(dms):
    h = dms
    where = space(h)
    top = folder(h, "sam", "Top", where)
    low = ref(folder(h, "sam", "Low", top))
    for state in ("active", "draft", "archived"):
        if read(h, low)["status"] != state:
            move(h, low, state)
        assert not h.open_under(ref(top)), state


def test_the_upgrade_names_a_specification_whose_move_and_edit_lists_differ_and_changes_none(dms):
    h = dms
    before = pl.in_force(h, pl.STANDARD)
    run = lambda: next(x for x in rerun(h) if x["upgrade"] == "dms-87-folder-ways")["specifications_where_move_is_not_edit"]  # noqa: E731
    assert run() == ""
    lines = [dict(x) for x in before]
    for x in lines:
        if "DocumentFolder" in x["types"]:
            x["move"] = ["document-controller"]
    approved.put_again(h, pl.STANDARD, {"lines": lines}, "said")
    with h._definitions_change():
        pass
    told = pl.in_force(h, pl.STANDARD)
    assert run() == pl.STANDARD and pl.in_force(h, pl.STANDARD) == told


def rerun(h):
    done = h.db.get_setting("pack_upgrades_done") or []
    h.db.set_setting("pack_upgrades_done", [u for u in done if u != "dms-87-folder-ways"])
    return h.run_pack_upgrades()
