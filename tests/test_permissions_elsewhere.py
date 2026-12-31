"""What follows another permission specification is said where people look (#682): on a type's Access tab, and on a space's page to a policy
owner, when nobody is shown some of what it holds (all invented)."""
import re

from conftest import M
from nova import permission_lines as lines
from test_by_space import NOVA, link, quote, ref, space, specification, two  # noqa: F401 - two is a fixture
from test_kept_in_a_place import places  # noqa: F401 - places is a fixture
from test_module_added_pages import _get
from test_permission_pages import draft, section

STANDARD = f'href="/records/{lines.STANDARD}"'


def test_the_type_s_page_lists_each_permission_specification_with_a_line_for_it(two):  # noqa: F811
    h = two[0]
    specification(h, "Narrow", Quote=None)
    unapproved = draft(h, name="Not yet approved")
    page = _get(h, "rana", "/define/types/Quote")
    listed = re.search(r'<ul class="plain permission-naming">(.*?)</ul>', page, re.S).group(1)
    assert STANDARD in listed and "Shed" in listed and "Narrow" not in listed and f'href="/records/{unapproved}"' not in listed


def test_a_reader_who_may_open_none_of_them_is_told_that_some_say_it(two, monkeypatch):  # noqa: F811
    h = two[0]
    may = h.may
    monkeypatch.setattr(h, "may", lambda who, act, ref, *a, **kw: not str(ref).startswith(f"{lines.TYPE}/") and may(who, act, ref, *a, **kw))
    page = _get(h, "rana", "/define/types/Quote")
    assert "said by permission specifications you may not open." in page and "permission-naming" not in page and "Shed" not in page


def test_a_policy_owner_is_told_how_many_records_nobody_is_shown(two):  # noqa: F811
    h, yard, _ = two
    narrow = space(h, "The attic", specification(h, "Narrow", Quote=None))
    inner = ref(h.create_record(NOVA, "DocumentFolder", {"title": "Boxes", "owned_by": link(narrow)}))
    says = "shown to nobody"
    assert says not in _get(h, "rana", f"/records/{narrow}")   # none there yet
    for n, at in enumerate((narrow, inner, inner)):
        h.create_record(NOVA, "Quote", {"title": f"Zephyr {n}", "owned_by": link(at)})
    quote(h, "sam", yard, "In the yard")
    page = _get(h, "rana", f"/records/{narrow}")
    assert "3 quotes here are shown to nobody, because Narrow lets nobody view quotes." in page and "Zephyr" not in page
    first = next(r["id"] for r in h.records.search("Quote", limit=None) if r["title"] == "Zephyr 0")
    h.records.set_deleted("Quote", first, {"at": "2026-12-01T09:00:00+00:00", "by": "rana", "why": "not wanted"})
    assert "2 quotes here are" in _get(h, "rana", f"/records/{narrow}")
    assert says not in _get(h, "rana", f"/records/{yard}")
    h.set_roles(M(h, "rana"), "jo", [*M(h, "jo")["roles"], "document-author"])
    assert says not in _get(h, "jo", f"/records/{narrow}")   # for who may change it
