"""The submission's page and what is asked as it goes to the agency are screens of their own (#766): shown as when the
type drew them, which ``tests/data/sbir_before_screens/SbirPackage.json`` holds as it was."""
from pathlib import Path

from specs import SCREENS

from test_sbir import firm  # noqa: F401 - a fixture

DREW = Path(__file__).parent / "data" / "sbir_before_screens" / "SbirPackage.json"


def test_the_submission_has_the_page_and_the_questions_its_type_drew(firm):  # noqa: F811
    before = firm.draft_type(DREW.read_text())
    rt = firm.record_type("SbirPackage")
    assert rt.screens == {} and rt.shared_screens == {}
    for name in ("view", "submit"):
        assert firm.screen_for(rt, name).tabs == before.own_screen(name).tabs, name
    assert {r["action"]: r["screen"] for r in firm.records.read("ScreenSpecification", "standard")["screens"] if r["type"] == "SbirPackage"} \
        == {"view": "sbir-package-view", "submit": "sbir-package-submit", "beside": "sbir-package-beside"}


def test_a_space_s_own_screen_specification_may_name_the_submission_which_only_a_workflow_makes(firm):  # noqa: F811
    with firm.definitions_read_once():   # as a page reads: with what workflows say of a type, who makes it among it
        assert firm.record_type("SbirPackage").made_by and "SbirPackage" not in firm.kept_in_spaces()
        rows = [r for r in firm.records.read("ScreenSpecification", "standard")["screens"] if r["type"] == "SbirPackage"]
        owner = next(m for m in firm.members("person") if firm.is_policy_owner(m))
        own = firm.create_record(owner, SCREENS, {"name": "Proposal screens", "screens": rows,
                                                  "record_specification": {"reference": "RecordSpecification/standard"}})
    assert [r["screen"] for r in firm.records.read(SCREENS, own["id"])["screens"]] == [r["screen"] for r in rows]
