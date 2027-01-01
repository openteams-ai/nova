"""The list of tools a person's chat is sent, in the test organization with document control and SBIR (#790): one search, read,
delete and move for all types make it at least a quarter shorter than with those four for every type."""
import json

import pytest

from nova import mcp
from test_sbir import firm, firm_of  # noqa: F401 - the fixture

pytestmark = pytest.mark.usefixtures("at_a_page")


def size(ts: list[dict]) -> int:
    return len(json.dumps(ts, default=str))


@pytest.mark.parametrize("who", ["sophie", "priya", "chloe"])
def test_the_list_is_a_quarter_shorter_than_with_four_tools_for_every_type(firm, who):  # noqa: F811
    member = firm.member(who)
    every = [sid["id"] for sid in mcp.servers(firm) if sid["id"] != "setup" and not sid.get("unavailable")]
    whole = mcp.all_tools(firm, member, {sid: {} for sid in every})
    now = mcp.listed(whole)
    # the same list as it would be with the four of every type, and without the general ones
    before = mcp.listed([{k: v for k, v in t.items() if k != "_unlisted"} for t in whole if t["_call"][0] != "general"])
    print(who, "before", len(before), size(before), "after", len(now), size(now))
    assert size(now) <= 0.75 * size(before), (len(before), size(before), len(now), size(now))
    assert {"all__search_records", "all__read_record", "all__move_record"} <= {t["name"] for t in now}
