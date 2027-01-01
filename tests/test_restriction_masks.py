"""What a customer's directive withholds of a whole type, said once for a reader (``Restrictions.masks_for``, which a
view's numbers read): the customers whose records of the type are withheld whole, each record withheld by name, and
each field the directive withholds by its class. Nothing for the one it allows, for the hub's own automation, or
for a type that is not the directive's own; and nothing at all while no directive is in force."""

import pytest

from conftest import M
from nova.hub import Invalid
from test_rules import _file_of_ellen, _lockbox as _lock

NOTHING = {"subjects": set(), "records": set(), "fields": {}}


def _lockbox(hub, ref, **data):
    try:
        return _lock(hub, ref, **data)
    except Invalid as bad:
        raise AssertionError(bad.problems) from None


def _no_directive_in_force(hub):
    for c in hub.records.search("Consent", limit=None):
        if c.get("status") == "active":
            hub.update_record(M(hub, "rana"), f"Consent/{c['id']}", {"status": "withdrawn"})
    hub.restrictions.reset()
    assert not hub.restrictions.any()


def test_a_directive_lifted_or_put_back_is_no_less_finished_so_nobody_is_asked_why(hub):
    """From one state in which the work on a record is finished to another, nothing is pulled back. An order in force that ends is the same."""
    rana = M(hub, "rana")
    ref = f"Consent/{_lockbox(hub, _file_of_ellen(hub), withhold_types=['Reading'])['id']}"
    for to in ("withdrawn", "active"):
        (way,) = [m for m in hub.transition_screen(rana, ref)["may"] if m["to"] == to]
        assert way["why"] is False
        hub.move_record(rana, ref, to)
        moved = max(hub.db.events.find({"action": "record.transitioned", "subject": ref}), key=lambda x: x["seq"])
        assert moved["data"]["to"] == to and not moved["data"].get("pulled_back")
    order = hub.record_type("PartsOrder")
    assert [to for to in ("completed", "stopped", "on-hold") if order.pulls_back("active", to)] == []


def test_a_reader_is_told_nothing_is_withheld_while_no_directive_is_in_force(hub):
    _no_directive_in_force(hub)
    for rtype in ("Visit", "Reading", "Customer", "Consent"):
        assert hub.restrictions.masks_for(M(hub, "liam"), hub.record_type(rtype)) == NOTHING


def test_what_a_directive_withholds_of_a_type_is_said_once_for_everyone_it_does_not_allow(hub):
    _no_directive_in_force(hub)
    amara, liam = M(hub, "amara"), M(hub, "liam")
    ref = _file_of_ellen(hub)
    visit = hub.records.search("Visit", subject=ref, limit=1)[0]
    visit_ref = f"Visit/{visit['id']}"
    masks = lambda who, rtype: hub.restrictions.masks_for(who, hub.record_type(rtype))  # noqa: E731
    # a directive that names a class a type holds only some of its fields in, and one record by name
    _lockbox(hub, ref, withhold_classes=["workshop-service"], withhold_records=[{"reference": visit_ref}])
    hub.restrictions.reset()
    got = masks(liam, "Visit")
    assert got["subjects"] == set()                                                       # the visits are not of that class
    assert got["records"] == {f"{visit_ref}|{ref}"}                                       # but that one is, by name
    assert "fault" in got["fields"] and all(s == {ref} for s in got["fields"].values())
    assert masks(liam, "Reading") == {"subjects": {ref}, "records": set(), "fields": {}}  # the service class, whole
    # a directive withholding a whole class, from all but one
    _lockbox(hub, ref, withhold_classes=["workshop-visits"], allow_members=[{"reference": "Practitioner/amara"}])
    hub.restrictions.reset()
    assert masks(liam, "Visit")["subjects"] == {ref}                                      # all of that customer's visits
    assert masks(liam, "Visit")["records"] == {f"{visit_ref}|{ref}"}                      # (the first directive still holds)
    assert masks(amara, "Visit")["subjects"] == set()      # the one the second lets in is let past it, not the first
    assert masks(amara, "Reading")["subjects"] == {ref}
    assert masks({"id": "meter-feed", "kind": "automation"}, "Visit") == NOTHING          # the hub's own work
    assert hub.restrictions.masks_for(liam, None) == NOTHING                              # no type, no mask
    # a directive that withholds the very class the directives are kept in still hides no directive
    _lockbox(hub, ref, withhold_classes=["workshop-privacy"])
    hub.restrictions.reset()
    assert masks(liam, "Consent") == NOTHING                                              # a directive is no one's secret
    assert masks(liam, "Reading")["subjects"] == {ref}


def test_a_directive_lifted_in_a_change_that_is_undone_goes_on_withholding(hub):
    """What a thread reads in a transaction that lifts a directive is so only there: once it is undone they are read anew, at once."""
    _no_directive_in_force(hub)
    amara, rana, ref = M(hub, "amara"), M(hub, "rana"), _file_of_ellen(hub)
    consent = f"Consent/{_lockbox(hub, ref, withhold_types=['Reading'])['id']}"
    withheld = lambda: hub.restrictions.masks_for(amara, hub.record_type("Reading"))["subjects"]  # noqa: E731
    assert withheld() == {ref}
    with pytest.raises(LookupError), hub.db:
        hub.move_record(rana, consent, "withdrawn")
        assert withheld() == set()
        raise LookupError
    assert withheld() == {ref}
