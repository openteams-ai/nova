"""A table on a record's page (nova/web/records_pages.py ``_table_html``): a row about a record the reader may not open is left out, since
its words are about that record, and the page says how many. The organization is the neutral yard of ``test_package_folder``."""
import re

from nova import reach as reachmod
from test_package_folder import BINDER, binder, leaf, ref, yard  # noqa: F401 - yard is a fixture
from test_page_of_a_record_that_holds_others import _with, page, put_type

WORK = """[[field]]
name = "work"
label = "Work to do"
type = "table"
[[field.column]]
name = "leaf"
label = "Leaf"
type = "reference"
target = ["Leaf"]
[[field.column]]
name = "about"
label = "About"
type = "string"
[[field.column]]
name = "words"
label = "Words"
type = "text"
"""


def test_a_row_about_a_record_the_reader_may_not_open_is_left_out_and_counted(yard, monkeypatch):  # noqa: F811
    """Undo: keep every row (``rows = every``)."""
    h = yard
    put_type(h, _with(BINDER, WORK), "Binder")
    first = binder(h)
    a, shut = leaf(h, first, "Open leaf"), leaf(h, first, "Shut leaf")
    b = binder(h, "Work list", work=[{"leaf": {"reference": ref(a)}, "words": "Mend the open one."}, {"leaf": {"reference": ref(shut)}, "words": "Mend the shut one."},
                                     {"about": ref(shut), "words": "Named in words."}, {"words": "Sweep the yard."}])
    hidden, real = [ref(shut)], reachmod.Reach.keeps_from

    def keeps(self, rec):
        named = rec if isinstance(rec, str) else f"{(rec or {}).get('resourceType')}/{(rec or {}).get('id')}"
        return ((self.member or {}).get("id") == "finn" and named in hidden) or real(self, rec)
    monkeypatch.setattr(reachmod.Reach, "keeps_from", keeps)
    table = lambda who: re.search(r"<th[^>]*>Work to do</th>(?:</tr><tr[^>]*>)?<td[^>]*>(.*?)</td></tr>(?=<tr[^>]*><th|</table>)", page(h, b, who), re.S).group(1)   # noqa: E731
    every = table("una")
    assert "Shut leaf" in every and "Named in words." in every and "not shown" not in every
    some = table("finn")
    assert "Mend the open one." in some and "Sweep the yard." in some
    assert not any(x in some for x in ("Shut leaf", "Mend the shut one.", "Named in words.", ref(shut)))
    assert "2 rows are about records you may not open, and are not shown." in some
    hidden.append(ref(a))
    h.records.update("Binder", b["id"], {**h.records.read("Binder", b["id"]), "work": [{"leaf": {"reference": ref(a)}, "words": "Mend the open one."}]})
    assert table("finn") == '<p class="muted small">1 row is about a record you may not open, and is not shown.</p>'
