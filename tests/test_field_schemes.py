"""A field that its record type kept in an access list of its own is moved into the permission specifications when Nova opens, where
nobody may then see or change more or less for it (#782, ``nova/field_schemes.py``). The price of a quote here, read by billing (all
invented)."""
import json

import pytest

from conftest import M
from dmstree import in_force, link, ref
from nova import approved, export, field_lines, field_schemes, mcp, mcp_setup, specifications
from nova import permission_lines as lines
from nova.hub import Hub
from test_by_space import NOVA, quote, two  # noqa: F401 - two is a fixture
from test_kept_in_a_place import QUOTE, places  # noqa: F401 - places is a fixture
from test_module_added_pages import _get

BILLING = "group:workshop-billing#member"   # Sam's and Rana's
WHO = ("sam", "rana", "jo", "amara", "billing-agent")


def priced(h, scheme: str = "pay") -> None:
    """Quotes have a price kept in the list ``scheme``, which billing is on."""
    if h.db.data_classes.get(scheme) is None:
        h.db.data_classes.insert({"_id": scheme, "id": scheme, "name": "Pay", "module": "", "made_by": ""})
        h.authz.write([(f"scheme:{scheme}", "viewer", BILLING), (f"scheme:{scheme}", "editor", BILLING)])
    in_force(h, {**QUOTE, "field": [*QUOTE["field"], {"name": "price", "label": "Price", "type": "string", "scheme": scheme}]})


def did(do):
    try:
        return do()
    except Exception as e:   # what is refused, by its kind: the same refusal before and after
        return type(e).__name__


def column(header: list, rows: list) -> list | None:
    """The price column of an export, or None where there is none."""
    return sorted(str(r[header.index("Price")]) for r in rows) if "Price" in header else None


def answers(h, records: list[str], spaces: list[str]) -> dict:
    """What each of them meets of the price, at each kind of reader and writer."""
    rt, out = h.record_type("Quote"), {}
    for who in WHO:
        m = M(h, who)
        out[who, "list"] = did(lambda: sorted(str(r.get("price")) for r in h.search_records(m, "Quote")))
        out[who, "search"] = did(lambda: h.count_records(m, "Quote", text="Walnut"))
        out[who, "export"] = did(lambda: column(*export.list_table(h, m, rt, h.search_records(m, "Quote"))))
        out[who, "chat"] = did(lambda: "Walnut" in json.dumps(mcp.call_tool(h, "core", m, "query_records", {"query": "type = Quote"})))
        for at in records:
            out[who, at, "read"] = did(lambda: h.read_record(m, at).get("price"))
            out[who, at, "history"] = did(lambda: "Walnut" in json.dumps(h.record_history(m, at)))
            out[who, at, "comment"] = bool(h.may(m, "comment", at))
            out[who, at, "change"] = did(lambda: h.update_record(m, at, {"price": "Walnut"}) and "changed")
        for n, at in enumerate(spaces):
            out[who, n, "create"] = did(lambda: h.create_record(m, "Quote", {"title": "New", "owned_by": link(at), "price": "Larch"}) and "made")
            for r in h.records.search("Quote", limit=None):   # (taken away again: the next one asks of the same records)
                if r["title"] == "New":
                    h.records.set_deleted("Quote", r["id"], {"at": "2026-12-01T09:00:00+00:00", "by": "rana", "why": "a try"})
    return out


@pytest.fixture
def old(two):  # noqa: F811
    """``(hub, a quote in the yard, one in the shed, the two spaces)``: the yard follows Standard, the shed a specification of its own."""
    h, yard, shed = two
    priced(h)
    records = [ref(h.create_record(NOVA, "Quote", {"title": f"In the {n}", "owned_by": link(at), "price": "Walnut"}))
               for n, at in (("yard", yard), ("shed", shed))]
    return h, records, [yard, shed]


def price_lines(h, ref_: str) -> list:
    return [x["fields"]["Quote"]["price"] for x in specifications.says(h, ref_)["lines"] if "Quote" in (x.get("fields") or {})]


def test_nobody_sees_or_changes_more_or_less_once_it_is_moved(old):
    h, records, spaces = old
    was = answers(h, records, spaces)
    assert was["sam", records[0], "read"] == "Walnut" and was["jo", records[1], "read"] is None   # Jo is on neither list
    h.keep_groups()
    assert field_schemes.said(h) == {("Quote", "price"): "pay"} and h.record_type("Quote").classed_fields == []
    both = {"view": ["workshop-billing"], "change": ["workshop-billing"]}
    assert all(price_lines(h, x) == [both] for x in (lines.STANDARD, *lines.said(h)))
    assert answers(h, records, spaces) == was
    cls = field_lines.class_of("Quote", "price")   # what withheld the list's records, or gave them to a step, goes on doing it
    assert cls in h.with_copies(["pay"]) and field_schemes.classes_of(h, "pay", "Quote") == {cls}
    events = h.db.events.count()
    Hub(None, database=h.db)
    assert h.db.events.count() == events


def test_a_record_in_no_space_is_read_and_changed_as_before(old):
    h = old[0]
    plain = {k: v for k, v in QUOTE.items() if k != "owner"}
    in_force(h, {**plain, "id": "Slip", "key": "SLP", "label": "Slip", "plural": "Slips",
                 "field": [{"name": "title", "required": True}, *QUOTE["field"][2:], {"name": "price", "label": "Price", "type": "string", "scheme": "pay"}]})
    at = ref(h.create_record(NOVA, "Slip", {"title": "Loose", "price": "Walnut"}))

    def clear():
        for r in h.records.search("Slip", limit=None):
            if r["title"] == "New":
                h.records.set_deleted("Slip", r["id"], {"at": "2026-12-01T09:00:00+00:00", "by": "rana", "why": "a try"})

    def met():
        clear()
        return {who: (did(lambda: h.read_record(M(h, who), at).get("price")), did(lambda: column(*export.list_table(
            h, M(h, who), h.record_type("Slip"), h.search_records(M(h, who), "Slip")))), did(lambda: h.count_records(M(h, who), "Slip", text="Walnut")),
            did(lambda: h.update_record(M(h, who), at, {"price": "Walnut"}) and "changed"),
            did(lambda: h.create_record(M(h, who), "Slip", {"title": "New", "price": "Larch"}) and "made")) for who in WHO}
    was = met()
    assert was["sam"][0] == "Walnut" and was["jo"][0] != "Walnut"
    h.keep_groups()
    assert field_schemes.said(h)[("Slip", "price")] == "pay" and met() == was


def test_the_specification_is_what_counts_from_then_on(old):
    h, records, _ = old
    h.keep_groups()
    h.authz.write([("scheme:pay", "viewer", "group:workshop-front-desk#member")])
    assert h.read_record(M(h, "jo"), records[1]).get("price") is None   # the old list is not asked for the field any more


def test_a_version_that_waits_says_it_too(old):
    h = old[0]
    h.move_record(M(h, "rana"), lines.STANDARD, approved.DRAFT)
    h.keep_groups()
    waits = h.records.read(*lines.STANDARD.split("/"))
    assert waits[approved.STATUS] == approved.DRAFT
    assert any((x.get("fields") or {}).get("Quote", {}).get("price") for x in waits["lines"])


@pytest.mark.parametrize("on_it, why", [(("scheme:pay", "viewer", "member:jo"), "on the list by name"),
                                        (None, "already limits it with other groups")], ids=["a person alone", "another limit"])
def test_one_that_would_differ_is_read_as_before_and_standard_says_why(old, on_it, why, caplog):
    h, records, spaces = old
    if on_it:
        h.authz.write([on_it])
    else:
        h.db.set_setting(field_schemes.KEPT, {})
        r, = approved.put(h, [(lines.TYPE, "other", {"name": "Other", "lines": [
            {"types": ["Quote"], "view": ["workshop-front-desk"], "fields": {"Quote": {"price": {"view": ["workshop-front-desk"]}}}}]})])
        with h._definitions_change():
            pass
        assert r
    was = answers(h, records, spaces)
    h.keep_groups()
    assert field_schemes.said(h) == {} and [f["name"] for f in h.record_type("Quote").classed_fields] == ["price"]
    assert answers(h, records, spaces) == was and why in caplog.text
    assert why in _get(h, "rana", f"/records/{lines.STANDARD}")


def test_a_list_that_also_guards_records_keeps_the_field(old):
    h = old[0]
    priced(h, "workshop-billing")
    h.keep_groups()
    assert field_schemes.said(h) == {} and "guards whole records" in next(iter(field_schemes.plan(h)[2].values()))


def test_no_page_and_no_chat_offers_a_field_a_list_of_its_own(old):
    h = old[0]
    page = _get(h, "rana", "/define/types/Quote/edit")   # the type's form, its field cards in it
    assert 'id="type-builder"' in page and "scheme = " not in page and "Who may read or change one field is said in" in page
    shape = mcp_setup._read(h, M(h, "rana"), {"kind": "type"})
    assert "scheme" not in json.dumps(shape["shape"]["properties"]["field"])
