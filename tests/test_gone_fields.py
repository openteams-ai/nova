"""A record may still hold a value under a field its type no longer has: one an edit took out. It is read by nobody who couldn't
read it while the field was there (all invented). One that left with a connector or a module: ``test_gone_fields_parts.py``."""
from conftest import M
import json
from types import SimpleNamespace

from dmstree import in_force
from nova import approved, field_lines, mcp, specifications, visibility
from nova import permission_lines as lines
from test_by_space import two  # noqa: F401 - two is a fixture
from test_field_lines import priced  # noqa: F401 - priced is a fixture
from test_kept_in_a_place import QUOTE, places  # noqa: F401 - places is a fixture
from test_module_added_pages import _get


def _price(h, who: str, at: str):
    return h.read_record(M(h, who), at).get("price")


def test_a_limited_field_that_an_edit_takes_out_is_read_as_it_was(priced):  # noqa: F811
    h, a, b = priced
    before = {(who, at): _price(h, who, at) for who, at in (("sam", a), ("sam", b), ("jo", b), ("rana", a))}
    assert list(before.values()) == [4111, None, 7222, 4111]
    in_force(h, QUOTE)
    assert "price" not in {f["name"] for f in h.record_type("Quote").fields}
    assert {(who, at): _price(h, who, at) for who, at in before} == before


def test_it_stays_unread_through_search_the_pages_exports_and_a_chats_tools(priced):  # noqa: F811
    h, a, b = priced
    in_force(h, QUOTE)
    rid = b.partition("/")[2]
    for _ in range(2):   # as indexed before the field went, and again once the record is saved without it
        assert not h.search_records(M(h, "sam"), "Quote", text="7222")
        assert [r["id"] for r in h.search_records(M(h, "jo"), "Quote", text="7222")] == [rid]
        h.update_record(M(h, "jo"), b, {"title": "Zephyr in the annex, revised"})
    assert h.search_records(M(h, "sam"), "Quote", text="Zephyr")
    for who, sees in (("sam", False), ("jo", True)):
        me = M(h, who)
        told = [_get(h, who, f"/records/{b}"), _get(h, who, f"/records/{b}?tab=history"), _get(h, who, "/records/Quote"),
                _get(h, who, f"/api/records/{b}"), _get(h, who, "/records/Quote?q=Zephyr"),
                _get(h, who, "/api/records/Quote/$export?format=csv")] if who == "sam" else [_get(h, who, f"/api/records/{b}")]
        told += [json.dumps(mcp._run(h, "core", me, "read", "Quote", {"id": rid}, 0, "mcp"), default=str)]   # a chat's read_record
        assert ["7222" in x or "7,222" in x for x in told] == [sees] * len(told), [x[:300] for x in told]


def test_a_run_that_still_reads_it_keeps_what_it_takes_from_it(priced):  # noqa: F811
    h = priced[0]
    wf = SimpleNamespace(record="Quote", event=None, steps=[], shape=None, new_record={}, on_cancel=[], id="sum", inputs=[{"name": "amount", "default": "{{record.price}}"}])
    before = visibility.input_classes(h, wf)
    assert before == {"amount": {"field:Quote.price"}}
    in_force(h, QUOTE)
    assert visibility.input_classes(h, wf) == before


def test_whoever_approves_the_edit_and_the_line_taken_out_is_told(priced):  # noqa: F811
    h = priced[0]
    said = "Fewer people read Price than read its records. What records hold in it stays read by them alone."
    version = h.propose("type", M(h, "rana"), json.dumps(QUOTE))["version"]
    assert said in h.impact("type", "Quote", version)
    h.approve(M(h, "amara"), "type", "Quote", version)
    annex = f"{lines.TYPE}/annex"
    kept = specifications.says(h, annex)["lines"]
    assert not field_lines.left_open(h, annex, kept)
    without = [{k: v for k, v in x.items() if k != "fields"} for x in kept]
    assert field_lines.left_open(h, annex, without) == [
        "Price of quotes: the type no longer has this field and records still hold what was in it. Without its line, whoever reads them "
        "reads that too."]


def test_where_the_version_that_had_it_cannot_be_read_it_stays_closed(priced):  # noqa: F811
    h, _, b = priced
    in_force(h, QUOTE)
    h.db.records.set(b, {"data.discount": 55})   # held under a field no readable version has
    for row in h.db.type_versions.find({"type_id": "Quote"}):
        if "price" in row["source"]:
            h.db.type_versions.set(f"Quote@{row['version']}", {"source": "{ not a definition"})
    h._defs_reset()
    told = {who: h.read_record(M(h, who), b) for who in ("sam", "jo")}
    assert [told["sam"].get("price"), told["sam"].get("discount")] == [None, None]
    assert [told["jo"].get("price"), told["jo"].get("discount")] == [7222, 55]
    annex = f"{lines.TYPE}/annex"
    without = [{k: v for k, v in x.items() if k != "fields"} for x in specifications.says(h, annex)["lines"]]
    approved.put_again(h, annex, {"lines": without}, "the limit goes")
    h._defs_reset()
    assert h.read_record(M(h, "jo"), b).get("discount") is None   # nobody is limited from anything now: in doubt, closed
