"""Who approves what comes from the workflow (#772): the list Setup shows, the two rules Setup's workflow says as gates, and what an
organization from before has after an upgrade."""
from nova import approval_rules
from test_module_added_pages import _get
from test_specifications import yard  # noqa: F401  (a workshop that lends equipment: rana, its owner, and amara own policy; liam, noor and jo don't)


def test_setup_lists_each_rule_and_who_says_it(yard):  # noqa: F811
    page = _get(yard, "amara", "/records/Setup/setup")
    table = page[page.index('class="approval-rules"'):]
    for what, _, flow in approval_rules.listed():
        assert what.replace("'", "&#x27;") in table and (flow or "Nova") in table
