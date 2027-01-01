"""A column taken out of a table has no readers of its own, but what the rows still hold under it can keep a row from somebody: a
reference to a record under a limit does, as it did while the column was there (all invented). So does a reference field that has gone."""
import pytest

from conftest import M
from dmstree import in_force, link
from nova.hub import Invalid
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


def test_where_no_version_that_can_be_read_names_the_column_what_it_refers_to_is_still_asked(yard):  # noqa: F811
    limited(yard)
    hub, slip = yard.hub, yard.at["about"]
    opened = {"item": link(yard.at["doc"]), "said": "Open to all"}
    yard.by("sam", "update_record", slip, {"lines": [*_told(hub, "sam", slip)["lines"], opened]})
    sam = _told(hub, "sam", slip)["lines"]
    in_force(hub, BARE)
    for row in hub.db.type_versions.find({"type_id": "Slip"}):
        if '"item"' in row["source"]:
            hub.db.type_versions.set(f"Slip@{row['version']}", {"source": "{ not a definition"})
    hub._defs_reset()
    # which column only linked and which said what the row is about is not known: a row naming such a record either way is left out
    assert _told(hub, "jo", slip)["lines"] == [opened] and _told(hub, "sam", slip)["lines"] == sam


# ---------------------------------------------------------------------------------------------------- saved
def _held(hub, slip: str) -> list:
    return hub.records.read(*slip.split("/", 1))["lines"]


def _gone(hub, yard_, *columns):
    """The Slip type without these columns of its lines."""
    kept = [c for c in SLIP["field"][4]["column"] if c["name"] not in columns]
    in_force(hub, {**SLIP, "field": [*SLIP["field"][:4], {**SLIP["field"][4], "column": kept}, *SLIP["field"][5:]]})


def test_a_record_whose_rows_hold_a_column_that_has_gone_is_saved_and_the_rows_keep_it(yard):  # noqa: F811
    limited(yard)
    hub, slip = yard.hub, yard.at["about"]
    before = _held(hub, slip)
    _gone(hub, yard, "item", "see")
    yard.by("sam", "update_record", slip, {"name": "By Sam"})   # another field
    assert _held(hub, slip) == before
    said = [{"said": x["said"]} for x in before]
    yard.by("sam", "update_record", slip, {"lines": said})   # as a form sends them
    assert _held(hub, slip) == before
    yard.by("sam", "update_record", slip, {"lines": [*said, {"said": "New"}]})
    assert _held(hub, slip) == [*before, {"said": "New"}]
    yard.by("sam", "update_record", slip, {"lines": [{"said": "New"}, *reversed(said)]})   # moved
    assert _held(hub, slip) == [{"said": "New"}, *reversed(before)]
    yard.by("sam", "update_record", slip, {"lines": [*said[1:]]})   # taken out
    assert _held(hub, slip) == before[1:]
    told = hub.read_record(M(hub, "sam"), slip)["lines"]
    yard.by("sam", "update_record", slip, {"lines": told})   # as a tool sends back what it read
    with pytest.raises(Invalid) as exc:
        yard.by("sam", "update_record", slip, {"lines": [*told, {"said": "More", "item": link(yard.at["doc"])}]})
    assert "item is not a column" in str(exc.value.problems or exc.value)


def test_who_is_not_shown_a_cell_neither_loses_it_nor_learns_it_by_saving(yard):  # noqa: F811
    limited(yard)
    hub, slip = yard.hub, yard.at["about"]
    before = _held(hub, slip)
    _gone(hub, yard, "item", "see")
    told = hub.read_record(M(hub, "jo"), slip)["lines"]
    assert len(told) < len(before)
    yard.by("jo", "update_record", slip, {"lines": [{"said": x["said"]} for x in told]})
    assert _held(hub, slip) == before
    hidden = next(k for x in before for k in ("item", "see") if k in x and x[k] != (told[0] if told else {}).get(k))
    right = next(x[hidden] for x in before if hidden in x)
    said = []
    for guess in (right, link(yard.at["doc"] + "x")):   # the value that is there, and one that is not: refused alike
        with pytest.raises(Invalid) as exc:
            yard.by("jo", "update_record", slip, {"lines": [{"said": told[0]["said"], "see": guess}]})
        said.append((str(exc.value), exc.value.problems))
    assert said[0] == said[1] and _held(hub, slip) == before
