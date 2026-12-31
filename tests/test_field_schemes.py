"""A field that its record type kept in an access list of its own is moved into the permission specifications when Nova opens, where
nobody may then see or change more or less for it (#782, ``nova/field_schemes.py``). The price of a quote here, read by billing (all
invented)."""
import json
import shutil

import pytest

from conftest import M, set_access
from dmstree import in_force, link, ref
from nova import approved, export, field_lines, field_schemes, flows, mcp, mcp_setup, specifications
from nova import pack as packmod
from nova import permission_lines as lines
from nova.hub import Hub, Invalid
from test_by_space import NOVA, quote, two  # noqa: F401 - two is a fixture
from test_kept_in_a_place import QUOTE, places  # noqa: F401 - places is a fixture
from test_module_added_pages import _get

pytestmark = pytest.mark.usefixtures("field_lists_of_old")

BILLING = "group:workshop-billing#member"   # Sam's and Rana's
WHO = ("sam", "rana", "jo", "amara", "billing-agent")


def priced(h, scheme: str = "pay", extra: list = ()) -> None:
    """Quotes have a price kept in the list ``scheme``, which billing is on."""
    if h.db.data_classes.get(scheme) is None:
        h.db.data_classes.insert({"_id": scheme, "id": scheme, "name": "Pay", "module": "", "made_by": ""})
        h.authz.write([(f"scheme:{scheme}", "viewer", BILLING), (f"scheme:{scheme}", "editor", BILLING)])
    in_force(h, {**QUOTE, "field": [*QUOTE["field"], *extra, {"name": "price", "label": "Price", "type": "string", "scheme": scheme}]})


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
    assert field_schemes.said(h) == {("Quote", "price"): "pay"} and field_schemes.moved(h, h.record_type("Quote")) == {"price"}
    both = {"view": ["workshop-billing"], "change": ["workshop-billing"]}
    assert all(price_lines(h, x) == [both] for x in (lines.STANDARD, *lines.said(h)))
    assert answers(h, records, spaces) == was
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
    assert h.read_record(M(h, "jo"), records[1]).get("price") is None   # who is on the old list is not asked any more
    assert not h.allowed(M(h, "jo"), "view", ("scheme", "pay"))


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
    assert field_schemes.said(h) == {} and field_schemes.moved(h, h.record_type("Quote")) == set()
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


FOR_CUSTOMER = {"name": "customer", "label": "Customer", "type": "reference", "target": ["Customer"], "rel": "subject"}


def unrestricted(h) -> str:
    """A customer who has asked for nothing to be withheld."""
    asked = {c["customer"]["reference"] for c in h.records.search("Consent", limit=None)}
    return next(at for at in (f"Customer/{c['id']}" for c in h.records.search("Customer", limit=None)) if at not in asked)


@pytest.fixture
def working(two):  # noqa: F811
    """``(hub, a quote of a customer's with a price, the billing agent's work on it)``: the step reads ``record:pay``, the list itself."""
    h, yard, _ = two
    priced(h, extra=[FOR_CUSTOMER])
    customer = unrestricted(h)
    at = ref(h.create_record(NOVA, "Quote", {"title": "Hers", "owned_by": link(yard), "price": "Walnut", "customer": {"reference": customer}}))
    out = h.propose_workflow(M(h, "jo"), json.dumps({
        "id": "ask", "title": "Ask", "record": "Quote", "trigger": {}, "start": {"to": "asking"},
        "state": [{"id": "asking", "label": "Asking", "work": [{"id": "say", "title": "Say", "kind": "task", "assign_to": "billing-agent", "skill": "workshop-visit-coding",
                                                               "context": ["record:workshop-billing", "record:pay"],
                                                               "fields": [{"name": "note", "type": "string"}]}]},
                  {"id": "done", "label": "Done", "terminal": True}],
        "edge": [{"id": "ok", "from": "asking", "to": "done", "label": "Go on"}]}), "x")
    h.approve_workflow(M(h, "amara"), out["workflow_id"], out["version"])
    set_access(h, "ask", start=["everyone"])
    run = h.engine.start(M(h, "rana"), "ask", record=at)
    item = next(i for i in h.db.items.find({"run_id": run["id"]}) if i["step_id"] == "say")
    return h, customer, item["_id"]


def reaches(h, item: str):
    """What the agent is given at the step, of the records its context reads."""
    try:
        got = h.engine.context(M(h, "billing-agent"), item)
    except Exception as e:   # a step about somebody who has asked may be kept from agents altogether
        return str(e)
    return got["context"].get("withheld"), [(r.get("title"), r.get("price")) for r in got["context"]["record:workshop-billing"]]


@pytest.mark.parametrize("withheld", [False, True], ids=["read", "a restriction names the list"])
def test_the_same_words_reach_an_agent_and_the_same_are_withheld(working, withheld):
    h, customer, item = working
    if withheld:
        h.create_record(M(h, "rana"), "Consent", {"customer": {"reference": customer}, "status": "active", "received": "2026-11-01",
                                                  "request": "Keep what I am charged to yourselves.", "withhold_classes": ["pay"]})
    was = reaches(h, item)
    assert ("Walnut" in str(was)) is not withheld, was
    assert ("withheld from agents" in str(was)) is withheld, was
    h.keep_groups()
    assert field_schemes.moved(h, h.record_type("Quote")) == {"price"}
    h.restrictions.reset()
    assert reaches(h, item) == was

@pytest.mark.parametrize("withheld", [False, True], ids=["read", "a restriction names the list"])
def test_a_restriction_withholds_the_same_wherever_the_price_is_met(two, withheld):  # noqa: F811
    h, yard, shed = two
    priced(h, extra=[FOR_CUSTOMER])
    customer = unrestricted(h)
    records = [ref(h.create_record(NOVA, "Quote", {"title": f"In the {n}", "owned_by": link(at), "price": "Walnut",
                                                   "customer": {"reference": customer}})) for n, at in (("yard", yard), ("shed", shed))]
    if withheld:
        h.create_record(M(h, "rana"), "Consent", {"customer": {"reference": customer}, "status": "active", "received": "2026-11-01",
                                                  "request": "Keep what I am charged to yourselves.", "withhold_classes": ["pay"]})

    h.save_view(M(h, "amara"), json.dumps({"id": "prices", "title": "Prices", "widget": [
        {"kind": "table", "title": "Prices", "type": "Quote", "columns": ["title", "price"]}]}))

    def met():
        h.restrictions.reset()
        pages = {(who, path): did(lambda: "Walnut" in _get(h, who, path)) for who in WHO if who != "billing-agent"
                 for path in ("/views/prices", "/records/Quote", "/records/Quote?columns=title,price", *(f"/records/{at}" for at in records),
                              *(f"/records/{at}?tab=history" for at in records))}
        return answers(h, records, [yard, shed]), pages

    was = met()
    assert (was[0]["sam", records[0], "read"] == "Walnut") is not withheld
    assert was[1]["sam", f"/records/{records[0]}"] is not withheld
    assert was[1]["sam", "/views/prices"] is not withheld
    h.keep_groups()
    assert field_schemes.moved(h, h.record_type("Quote")) == {"price"}
    assert met() == was


def test_what_may_flow_into_the_price_is_as_before(old):
    h = old[0]

    def said():
        rt = h.record_type("Quote")
        return {ref_: flows.readers(h, rt, ref_, ["price"]) for ref_ in (lines.STANDARD, *lines.said(h))}

    was = said()
    h.keep_groups()
    assert said() == was


def test_a_file_and_a_message_that_leave_are_read_by_the_same_as_before(old):
    h, records, _ = old
    sent = h.add_file(M(h, "sam"), "Quote", b"%PDF-1.4 a price", "price.pdf", "application/pdf")

    def met():
        classes = {f["data_class"] for f in h.message_files(sent)} | {"pay"}
        return classes, {who: [bool(h.reads_class(M(h, who), c, records[n])) for c in sorted(classes) for n in (0, 1)]
                         + [bool(h.reads_class(M(h, who), c)) for c in sorted(classes)] for who in WHO}

    was = met()
    assert was[0] == {"workshop-billing", "pay"}   # a file goes by its record's list, never by a field's
    h.keep_groups()
    assert met() == was



def test_a_type_no_specification_names_keeps_its_list_and_so_do_the_others_in_it(old):
    h = old[0]
    mine = {k: v for k, v in QUOTE.items() if k != "scheme"}   # made here with no list anybody is on: no line is written for it
    in_force(h, {**mine, "id": "Tender", "key": "TND", "label": "Tender", "plural": "Tenders",
                 "field": [*QUOTE["field"], {"name": "price", "label": "Price", "type": "string", "scheme": "pay"}]})
    assert all(lines.by_type_of(specifications.says(h, x)["lines"])(h.record_type("Tender")) is None for x in (lines.STANDARD, *lines.said(h)))
    moved, _, kept = field_schemes.plan(h)
    assert not moved and "no permission specification has a line for tenders" in kept[("Tender", "price")]
    assert kept[("Quote", "price")] == "another field in the same list stays in it"


def draft_of(h, name: str, fields: dict | None = None) -> str:
    """A specification somebody is writing that was never in force: whoever follows it may view quotes, the front desk too."""
    line = {"types": ["Quote"], "view": ["workshop-billing", "workshop-front-desk"], **({"fields": {"Quote": fields}} if fields else {})}
    rest = [{**{k: v for k, v in x.items() if k != "fields"}, "types": [t for t in x["types"] if t != "Quote"]} for x in lines.copy_of(h, lines.STANDARD)]
    try:   # Standard's lines, but for its own of quotes, which says no field
        return ref(h.create_record(M(h, "rana"), lines.TYPE, {"name": name, **lines.standard_link(h), "lines": [*(x for x in rest if x["types"]), line]}))
    except Exception as e:
        raise AssertionError(e.problems) from None


def send(h, at: str) -> None:
    try:
        h.move_record(M(h, "rana"), at, approved.REVIEW)
    except Exception as e:
        raise AssertionError(e.problems) from None


def test_one_that_was_never_in_force_says_it_too_and_approving_it_opens_nothing(old):
    h, records, spaces = old
    at, other = draft_of(h, "Lean"), draft_of(h, "Open desk", {"price": {"view": ["workshop-front-desk"]}})
    authors = h.revision_authors(at)
    h.keep_groups()
    said = h.records.read(*at.split("/"))
    assert said[approved.STATUS] == approved.DRAFT and h.revision_authors(at) == authors
    assert said["lines"][-1]["fields"]["Quote"]["price"] == {"view": ["workshop-billing"], "change": ["workshop-billing"]}
    assert h.records.read(*other.split("/"))["lines"][-1]["fields"]["Quote"]["price"] == {"view": ["workshop-front-desk"]}   # its words stay
    send(h, at)
    h.approve_record(M(h, "amara"), at, approved.IN_FORCE)
    assert field_lines.open_to(h, M(h, "sam"), h.record_type("Quote"), "price", where=field_lines.Under(at))
    assert not field_lines.open_to(h, M(h, "jo"), h.record_type("Quote"), "price", where=field_lines.Under(at))


def test_one_that_leaves_a_limit_out_is_told_to_its_writer_and_its_approver(old):
    h = old[0]
    h.keep_groups()
    at = draft_of(h, "Lean")
    words = "Price of quotes: here everybody who may view quotes reads it. Standard: only Billing"
    assert words in _get(h, "rana", f"/records/{at}")
    assert words in "; ".join(specifications.in_words(h, lines.TYPE, h.records.read(*at.split("/"))))
    said = {"id": "new", "name": "Leaner", **lines.standard_link(h), "lines": [{"types": ["Quote"], "view": ["workshop-billing", "workshop-front-desk"]}]}
    out = mcp.call_tool(h, "setup", M(h, "rana"), "propose_change", {"kind": "permission-specification", "id": "new", "text": json.dumps(said)})
    assert "in person" in json.dumps(out), out   # who may do what is written by a person: a chat has no proposal of one to answer
    send(h, at)
    assert words in _get(h, "amara", f"/records/{at}")
    begun = lines.copy_of(h, lines.STANDARD)   # what the form and "copy" start with
    assert field_lines.left_open(h, at, begun) == []


def test_no_field_is_given_a_list_of_its_own_any_more(old, monkeypatch):
    h = old[0]
    monkeypatch.undo()   # (this file's others are about lists made before)
    priced(h)   # the list the type has in force already is said again as it was
    again = {**QUOTE, "field": [*QUOTE["field"], {"name": "price", "label": "Price", "type": "string", "scheme": "pay"},
                                {"name": "cost", "label": "Cost", "type": "string", "scheme": "pay"}]}
    with pytest.raises(Invalid) as refused:
        h.propose("type", M(h, "rana"), json.dumps(again), "")
    assert [p for p in refused.value.problems if p.startswith("field cost: who may read or change one field is said in a permission")]
    assert len(refused.value.problems) == 1


def test_no_module_puts_one_there_either(old, monkeypatch, tmp_path):
    h = old[0]
    monkeypatch.undo()
    mine = tmp_path / "modules"
    shutil.copytree(packmod.MODULES_DIR, mine)
    (mine / "bids" / "types").mkdir(parents=True)
    (mine / "bids" / "module.json").write_text(json.dumps({"module": {"id": "bids", "name": "Bids", "version": "1", "summary": "What is bid.",
                                                                      "requires_core": "1.21"}}))
    (mine / "bids" / "types" / "Bid.json").write_text(json.dumps({"id": "Bid", "key": "BID", "label": "Bid", "plural": "Bids", "title": "{title}", "field": [
        {"name": "title", "required": True}, {"name": "price", "label": "Price", "type": "string", "scheme": "pay"}]}))
    monkeypatch.setattr(packmod, "MODULES_DIR", mine)
    for does, who in ((h.approve_module_code, "amara"), (h.install_module, "rana")):   # as it is reviewed, and as it is put in
        with pytest.raises(Invalid) as refused:
            does(M(h, who), "bids")
        assert "Bid: the field price is given the list 'pay'" in refused.value.problems[0] and "permission specification" in refused.value.problems[0]
    assert h.record_type("Bid") is None and "bids" not in h.installed_modules()
