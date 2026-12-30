"""An overlay may name who may limit the records of a scheme: ``access.schemes.<id>.limit`` (core contract 1.233, #682). Left out, nobody may, as before.
The yard of tests/test_shipped_records.py: Lee and Kai are leads and own policy, Ada works in it (all invented)."""
import json

import pytest

from conftest import M, say_access
from nova import acting
from nova.hub import Hub
from nova.limits import SEE
from test_shipped_records import modules, the_yard, write  # noqa: F401 - modules: a fixture

LEADS, HANDS = ["yard-lead"], ["yard-hand"]


def say(folder, **lists) -> None:
    """The overlay's lists for the yard's scheme, with these said of it (None: left out)."""
    doc = json.loads((folder / "pack.json").read_text())
    now = doc["access"]["schemes"]["yard-data"]
    doc["access"]["schemes"]["yard-data"] = {a: gs for a, gs in {**now, **lists}.items() if gs is not None}
    write(folder / "pack.json", doc)


def yard(tmp_path, **lists):
    folder = the_yard(tmp_path)
    say(folder, **lists)
    h = Hub(tmp_path / "state", pack=str(folder))
    h.install(str(folder))
    return h, folder


def upgraded(h) -> None:
    h.review_pack(M(h, "lee"))
    h.upgrade_pack(M(h, "kai"))


def on(h) -> list[str]:
    return h.scheme_lists("yard-data")["limit"]


def test_an_overlay_names_who_may_limit_a_schemes_records(tmp_path, modules):  # noqa: F811
    h, folder = yard(tmp_path, limit=LEADS)
    made = h.create_record(M(h, "lee"), "Checklist", {"name": "Before the tide"})
    r = f"Checklist/{made['id']}"
    assert on(h) == LEADS and h.may(M(h, "lee"), "limit", r) and not h.may(M(h, "ada"), "limit", r)
    with acting.at_a_page(M(h, "lee")):
        h.set_limit(M(h, "lee"), r, SEE, people=["lee"])
    assert h.kept_from(M(h, "ada"), r) and not any("limit" in w for w in h.access_warnings())
    say(folder, limit=[*LEADS, *HANDS])   # Ada is on it then, and edits none: it is the other list that is asked too
    upgraded(h)
    assert on(h) == sorted([*LEADS, *HANDS]) and not h.may(M(h, "ada"), "limit", "Checklist")
    say(folder, limit=None)   # and what the overlay no longer says is taken away
    upgraded(h)
    assert on(h) == [] and not h.may(M(h, "lee"), "limit", "Checklist")


def test_one_that_says_nothing_of_it_lets_nobody_and_a_list_changed_here_stays(tmp_path, modules):  # noqa: F811
    h, folder = yard(tmp_path)
    assert on(h) == [] and not any("limit" in w for w in h.access_warnings()) and "limit" not in h.pack.access["schemes"]["yard-data"]
    say_access(h, "yard-data", {"limit": LEADS}, by="lee", approver="kai")
    say(folder, limit=HANDS, view=[*LEADS, *HANDS, "everyone"])
    upgraded(h)
    held = h.scheme_lists(h.lists_or_none("Checklist"))   # the line was changed here, so it stands whole
    assert held["limit"] == LEADS and h.scheme_lists("yard-data")["limit"] == sorted(HANDS)


def test_a_limit_list_for_spaces_says_nothing_and_nova_says_so(tmp_path, modules, monkeypatch):  # noqa: F811
    h, _ = yard(tmp_path, limit=LEADS)
    monkeypatch.setattr("nova.permission_lines.space_types", lambda hub: frozenset({"Checklist"}))
    assert [w for w in h.access_warnings() if "limit" in w] == ["The access lists name who may limit Yard records, and that is no list. Whoever may edit it."]


@pytest.mark.parametrize("said, why", [("yard-lead", "a list of group ids"), (["nobody-knows"], "there is no group 'nobody-knows'")])
def test_what_is_no_list_of_groups_is_refused(tmp_path, modules, said, why):  # noqa: F811
    folder = the_yard(tmp_path)
    say(folder, limit=said)
    with pytest.raises(ValueError, match=why):
        Hub(tmp_path / "state", pack=str(folder)).install(str(folder))
