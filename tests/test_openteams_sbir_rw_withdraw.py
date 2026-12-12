"""A withdrawn SBIR submission (re-walk fixes): everyone who should hear of it is told, the reason is shown once, the package and its open
work are closed, and a submission's own SME never controls its documents.

The helpers and the two submissions (Ethan's and Chloe's, filled by the stand-in analyst, waiting in drafting) are the submission tests'."""
import pytest

from conftest import snapshot_onto
from test_openteams_sbir import AGENT, firm, read  # noqa: F401  (the fixture and helpers shared with the other SBIR tests)
from test_openteams_sbir_submission import (  # noqa: F401
    CONTROL, MANAGE, STAGES, WF, WHY, NOON, _build, decide, member_ref, stage, told_about, to_stage, withdraw,
)


@pytest.fixture
def fielded(firm):
    """Two submissions of a released template with fields, filled by the analyst agent, each waiting in drafting for its SME."""
    refs = snapshot_onto(firm, "openteams:rw-withdraw-fielded", _build(True))
    firm.engine._now = NOON
    return refs


# ============================================================================================= who is told of a withdrawal
@pytest.mark.parametrize("where", STAGES)
def test_a_withdrawal_tells_the_lead_and_every_active_manager_once_and_no_agent_at_every_stage(fielded, firm, where):
    firm.authz.write([("group:sbir-manager", "member", member_ref(AGENT)), ("group:sbir-manager", "member", member_ref("jacob"))])
    firm.db.members.set("jacob", {"status": "inactive"})          # an inactive manager is not told
    ref = to_stage(firm, fielded["DEMO-C01-01"], where)
    assert not told_about(firm, ref, "withdrawn")
    withdraw(firm, ref, WHY)
    told = told_about(firm, ref, "withdrawn")
    assert sorted(told) == ["daniel", "priya", "sophie"]
    assert all(len(words) == 1 and WHY in words[0] for words in told.values())
    assert not firm.db.items.find_one({"kind": "notice", "assignee": AGENT})


# ================================================================================================ the reason is shown once
def _page(firm, ref, who="priya"):
    from nova.web.server import App
    return str(App(firm, dev=False).page_record({"me": firm.member(who), "query": {}, "path": f"/records/{ref}"}, *ref.split("/", 1)))


@pytest.mark.parametrize("where", ["drafting", "review", "controller", "released"])
def test_a_withdrawn_submission_shows_its_reason_once_on_its_page(fielded, firm, where):
    """The edges write the reason in two fields (the submission's own and the package's); Details showed both, "Why withdraw it" and
    "Why it was withdrawn". The page says it once, whether it was withdrawn before release (the package is withdrawn) or after."""
    ref = to_stage(firm, fielded["DEMO-C01-01"], where)
    withdraw(firm, ref, WHY)
    page = _page(firm, ref)
    assert page.count("Why it was withdrawn") == 1 and "Why withdraw it" not in page
    assert page.count(WHY) >= 1
    assert read(firm, ref)["withdrawn_reason"] == WHY      # the one the page shows is kept for every way of withdrawing


def test_the_package_s_own_why_withdraw_it_is_kept_off_the_submission_and_still_written(fielded, firm):
    field = firm.record_type("SbirPackage").field("withdrawn_because")
    assert field["show"] is False and field["label"] == "Why withdraw it"      # narrowed, not renamed or dropped: the package's action writes it
