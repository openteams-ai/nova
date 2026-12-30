"""Who may do what, said with a tag for each group (#774): the dialog of a line sends what its boxes did, so the record saved is the same, and
a group its reader may not open is counted and never named. Asked for over the site's own handler, with no browser."""
import json
import re

import pytest

from nova import permission_lines as lines
from nova.web.server import App
from specs import browser_form, send
from test_by_space import DESK
from test_kept_in_a_place import places  # noqa: F401 - places is a fixture
from test_module_added_pages import _get
from test_permission_pages import approve, at, draft, line_of, says, section

BILLING = "workshop-billing"


@pytest.fixture
def h(places):  # noqa: F811
    return places[0]


def written(h, *own: dict) -> str:
    """A draft whose first lines are these, written over the API."""
    spec = draft(h)
    named = {t for x in own for t in x["types"]}
    rest = [{**x, "types": [t for t in x["types"] if t not in named]} for x in says(h, spec)]
    h.update_record(h.member("rana"), spec, {"lines": [*own, *(x for x in rest if x["types"])]})
    return spec


def version(h, spec: str):
    return h.records.read(*spec.split("/"))["meta"]["versionId"]


def tags(page: str, t: str, act: str) -> str:
    """What stands beside ``act`` on the line about the type."""
    line = next(x for x in re.findall(r'<li class="spec-may"[^>]*>.*?</dl>', page, re.S) if t in re.search(r"<h3>(.*?)</h3>", x).group(1))
    return re.search(rf"<dt>{act}</dt><dd>(.*?)</dd>", line, re.S).group(1)


def words(html: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).strip()


def test_a_line_sent_as_its_dialog_came_leaves_the_record_as_it_was(h):
    spec = written(h, {"types": ["Quote"], "view": [BILLING, *DESK], "edit": DESK}, {"types": ["Space"], "view": ["everyone"], "limit": "edit", "comment": [BILLING]})
    before, was = json.dumps(says(h, spec)), version(h, spec)
    for n in range(len(says(h, spec))):
        send(h, "rana", at(spec), browser_form(h, "rana", f"{at(spec)}?n={n}"))
        assert json.dumps(says(h, spec)) == before, n
    assert version(h, spec) == was                      # and nothing is written in its history


def test_groups_and_types_added_and_taken_out_are_saved_as_the_boxes_saved_them(h):
    spec = written(h, {"types": ["Quote"], "view": [BILLING], "create": [BILLING], "edit": DESK})
    form = browser_form(h, "rana", f"{at(spec)}?n=0")
    send(h, "rana", at(spec), {**form, "view": [*DESK, BILLING], "create": [], "delete": [BILLING]})
    assert says(h, spec)[0] == {"types": ["Quote"], "view": [BILLING, *DESK], "create": [], "edit": DESK, "delete": [BILLING]}
    form = browser_form(h, "rana", f"{at(spec)}?n=0")
    send(h, "rana", at(spec), {**{k: v for k, v in form.items() if k != "comment_by_view"}, "comment": DESK, "limit": [BILLING]})
    assert says(h, spec)[0]["comment"] == DESK and says(h, spec)[0]["limit"] == [BILLING]
    send(h, "rana", at(spec), {**browser_form(h, "rana", f"{at(spec)}?n=0"), "comment_by_view": "1", "types": ["Quote", "Space"]})
    first, *others = says(h, spec)
    assert first["comment"] == "view" and first["types"] == ["Quote", "Space"] and not any("Space" in x["types"] for x in others)   # said once
    send(h, "rana", at(spec), {**browser_form(h, "rana", at(spec)), "types": ["Space"], "view": DESK})
    assert says(h, spec)[-1] == {"types": ["Space"], "view": DESK, "create": [], "edit": [], "move": [], "comment": "view", "delete": []}
    send(h, "rana", at(spec), {**browser_form(h, "rana", f"{at(spec)}?n=0"), "remove": "1"})
    assert line_of(h, spec, "Space") == len(says(h, spec)) - 1 and not any("Quote" in x["types"] for x in says(h, spec))


def test_a_group_the_reader_may_not_open_is_counted_not_named_and_stays(h, monkeypatch):
    spec = written(h, {"types": ["Quote"], "view": [BILLING, *DESK], "edit": [BILLING]})
    before = json.dumps(says(h, spec))
    name = h.group_names()[BILLING]
    assert name in tags(_get(h, "rana", f"/records/{spec}"), "Quote", "View") and name in _get(h, "rana", f"{at(spec)}?n=0")
    real = App._shut_group
    monkeypatch.setattr(App, "_shut_group", lambda self, me, gid: gid == BILLING or real(self, me, gid))
    page, dialog = _get(h, "rana", f"/records/{spec}"), _get(h, "rana", f"{at(spec)}?n=0")
    seen = tags(page, "Quote", "View")
    assert "1 group you may not open" in words(seen) and h.group_names()[DESK[0]] in seen and words(tags(page, "Quote", "Edit")) == "1 group you may not open"
    assert not any(x in y for x in (name, BILLING) for y in (section(page, "who-may"), dialog)) and dialog.count("1 group you may not open: kept as said.") == 2
    send(h, "rana", at(spec), browser_form(h, "rana", f"{at(spec)}?n=0"))
    assert json.dumps(says(h, spec)) == before
    send(h, "rana", at(spec), {**browser_form(h, "rana", f"{at(spec)}?n=0"), "view": []})
    assert says(h, spec)[0]["view"] == [BILLING]
