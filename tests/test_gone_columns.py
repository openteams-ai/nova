"""A column taken out of a table has no readers of its own, but what the rows still hold under it can keep a row from somebody: a
reference to a record under a limit does, as it did while the column was there (all invented). So does a reference field that has gone."""
from conftest import M
from dmstree import in_force, link
from test_limits_everywhere import SLIP, limited, yard  # noqa: F401 - yard is a fixture

BARE = {**SLIP, "field": [{"name": "name", "required": True}, {"name": "words", "type": "markdown"},
                          {"name": "lines", "type": "table", "column": [{"name": "said"}]}]}


def _told(hub, who: str, slip: str) -> dict:
    got = hub.read_record(M(hub, who), slip)
    return {k: got.get(k) for k in ("about", "also", "lines")}


def test_a_record_under_a_limit_stays_unnamed_by_what_has_left_the_type(yard):  # noqa: F811
    limited(yard)
    hub, slip = yard.hub, yard.at["about"]
    jo, sam = _told(hub, "jo", slip), _told(hub, "sam", slip)
    assert jo["about"] is None and len(jo["lines"]) < len(sam["lines"])
    in_force(hub, BARE)
    assert _told(hub, "jo", slip) == jo and _told(hub, "sam", slip) == sam


def test_a_version_that_cannot_be_read_stops_no_record_from_opening(yard):  # noqa: F811
    limited(yard)
    hub, slip = yard.hub, yard.at["about"]
    in_force(hub, BARE)
    hub.db.type_versions.set("Slip@1", {"source": "{ not a definition"})
    hub._defs_reset()
    assert _told(hub, "sam", slip)["lines"] and _told(hub, "jo", slip)["about"] is None
