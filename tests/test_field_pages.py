"""The page of a permission specification says which fields fewer people read or change, takes a limit on a draft, and tells whoever approves
it which fields open to more people, by name (#782; all invented)."""
import re

import pytest

from dmstree import in_force
from nova import field_lines
from nova import permission_lines as lines
from nova import specifications
from test_by_space import DESK, space, two  # noqa: F401 - two is a fixture
from test_field_lines import BILLING, PRICED, SAID, narrowed
from test_kept_in_a_place import places  # noqa: F401 - places is a fixture
from test_module_added_pages import _get
from test_permission_pages import draft, post, section


@pytest.fixture
def priced(two):  # noqa: F811
    h = two[0]
    in_force(h, PRICED)
    space(h, "The annex", narrowed(h, "Annex", {"price": SAID}))
    return h


def test_the_page_says_the_fields_and_what_another_one_limits(priced):
    h = priced
    said = section(_get(h, "rana", f"/records/{lines.TYPE}/annex"), "who-may")
    assert "Fields fewer people read or change" in said and "Price" in said and "Read" in said and "Front desk" in said
    other = section(_get(h, "rana", f"/records/{lines.TYPE}/shed"), "who-may")
    assert "Fields fewer people read or change" not in other and "Annex limits Price of quotes; this one doesn't." in other


def test_a_limit_is_said_on_a_draft_and_taken_off(priced):
    h = priced
    ref = draft(h, name="Loft")
    rid = ref.partition("/")[2]
    n = next(i for i, x in enumerate(h.records.read(*ref.split("/"))["lines"]) if "Quote" in x["types"])
    form = _get(h, "rana", f"/settings/permissions/{rid}/field?n={n}")
    assert 'value="Quote.price"' in form and "Quote.owned_by" not in form
    assert post(h, "rana", f"/settings/permissions/{rid}/field", n=str(n), field="Quote.price", view=DESK, change_as="1")[0] == 303
    assert h.records.read(*ref.split("/"))["lines"][n]["fields"] == {"Quote": {"price": {"view": DESK}}}
    assert "whoever may edit it and read this field" in section(_get(h, "rana", f"/records/{ref}"), "who-may")
    assert post(h, "rana", f"/settings/permissions/{rid}/field", n=str(n), was="Quote.price", field="Quote.price", remove="1")[0] == 303
    assert "fields" not in h.records.read(*ref.split("/"))["lines"][n]


def test_whoever_approves_is_told_which_fields_open_to_more_people(priced):
    h = priced
    was = (specifications.says(h, f"{lines.TYPE}/annex") or {})["lines"]
    now = [{**x, "fields": {"Quote": {"price": {"view": [*DESK, BILLING], "change": DESK}}}} if "fields" in x else x for x in was]
    got = {(act, name, rt.id): (gains, loses) for act, name, gains, loses, rt in field_lines.compare(h, was, now)}
    assert set(got) == {("view", "price", "Quote")}
    gains, loses = got["view", "price", "Quote"]
    assert "sam" in gains and "jo" not in gains and not loses
    # a space that goes back to Standard, where nothing is said of the price
    annexed = next(f"Space/{r['id']}" for r in h.records.search("Space", limit=None) if r["name"] == "The annex")
    said = _get(h, "rana", f"/settings/permissions/of/{annexed}")
    assert "Read the field Price of quotes:" in re.sub(r"<[^>]+>", "", said)
    assert "Sam" in re.sub(r"<[^>]+>", "", said).split("Read the field Price of quotes:")[1]
