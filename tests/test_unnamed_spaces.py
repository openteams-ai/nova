"""A space that never named a specification (#791, ``specification_link.name_unnamed``): once a space names a space specification it would
be closed to everybody, so it is given the one for what it followed, where nobody may then do more or less. Rana is a policy owner (all
invented)."""
from conftest import M
from nova import permission_lines as lines, specification_link, specification_pick, specifications
from nova.hub import Hub
from specs import RECORDS, space_specification
from test_by_space import specification, two  # noqa: F401 - two is a fixture
from test_kept_in_a_place import places  # noqa: F401 - what ``two`` is made in

SPEC = specifications.SPACE
FIELD = "space_specification"
STANDARD = f"{SPEC}/{specifications.STANDARD}"
SHED = f"{lines.TYPE}/shed"


def of_space(h, ref: str) -> dict:
    return h.records.read(*ref.split("/"))


def names(h, ref: str) -> str:
    return (of_space(h, ref).get(FIELD) or {}).get("reference", "")


def unnamed(h, *spaces: str) -> None:
    """As from before spaces named any specification: no version of the space ever did."""
    for ref in spaces:
        rtype, rid = ref.split("/")
        for col, rows in ((h.db.records, h.db.records.find({"_id": ref})), (h.db.record_versions, h.db.record_versions.find({"type": rtype, "id": rid}))):
            for row in list(rows):
                col.set(row["_id"], {"data": {k: v for k, v in row["data"].items() if k != FIELD}})
    h._defs_reset()
    h._request_forgets()


def standard(h, *spaces: str) -> None:
    """The spaces name Standard (``two`` makes them with specifications of their own)."""
    for ref in spaces:
        h.db.records.set(ref, {"data": {**h.db.records.find_one({"_id": ref})["data"], FIELD: {"reference": STANDARD}}})
    h._defs_reset()


def table(h, *refs: str) -> dict:
    return {k: v for k, v in specification_pick.table(h).items() if k[0] in refs}


def test_a_space_that_never_named_one_is_given_what_it_followed_once(two):  # noqa: F811
    h, yard, shed = two
    standard(h, yard, shed)
    was = table(h, yard, shed)
    unnamed(h, yard, shed)
    assert not h.may(M(h, "rana"), "view", yard)   # closed to everybody
    h = Hub(None, database=h.db)   # the next start
    assert names(h, yard) == names(h, shed) == STANDARD and table(h, yard, shed) == was
    seq, versions = h.db.events.max("seq"), h.db.record_versions.count({})
    specification_link.mend(h)
    assert h.db.events.max("seq") == seq and h.db.record_versions.count({}) == versions


def test_where_the_organization_chose_another_one_is_written_for_what_it_followed(two):  # noqa: F811
    h, yard, shed = two
    desk = specification(h, "Desk", Space={"view": ["everyone"], "create": ["everyone"], "edit": ["everyone"]})
    h.db.set_setting(lines.USUAL, desk)
    unnamed(h, yard, shed)
    specification_link.mend(h)
    said = specifications.says(h, names(h, yard))
    assert names(h, yard) == names(h, shed) != STANDARD and said["name"] == "Desk, as it was"
    assert said["permission_specification"] == {"reference": desk} and said["record_specification"] == {"reference": f"{RECORDS}/standard"}


def test_where_one_answer_would_differ_it_stays_closed_and_the_policy_owners_are_told(two, monkeypatch):  # noqa: F811
    h, yard, shed = two
    narrow = space_specification(h, permission_specification=specification(h, "Narrow", Space={"view": ["everyone"]}))
    standard(h, shed)
    unnamed(h, yard)
    for name in ("_standard_for", "_in_force_for", "_write_for"):
        monkeypatch.setattr(specification_link, name, lambda hub, was: narrow)
    specification_link.mend(h)
    assert names(h, yard) == "" and names(h, shed) == STANDARD
    assert h.db.events.count({"action": specification_link.NOT_DONE}) == 1
    specification_link.mend(h)
    assert h.db.events.count({"action": specification_link.NOT_DONE}) == 1   # said once


def test_a_space_that_once_named_one_is_not_guessed_at(two):  # noqa: F811
    h, yard, shed = two
    h.db.records.set(yard, {"data": {k: v for k, v in h.db.records.find_one({"_id": yard})["data"].items() if k != FIELD}})
    h._defs_reset()
    specification_link.mend(h)
    assert names(h, yard) == "" and not h.may(M(h, "rana"), "view", yard)
    assert h.db.events.count({"action": specification_link.NOT_DONE}) == 1
