"""The submission's page and what is asked as it goes to the agency are screens of their own (#766): shown as when the
type drew them, which ``tests/data/sbir_before_screens/SbirPackage.json`` holds as it was."""
from pathlib import Path

from test_sbir import firm  # noqa: F401 - a fixture

DREW = Path(__file__).parent / "data" / "sbir_before_screens" / "SbirPackage.json"


def test_the_submission_has_the_page_and_the_questions_its_type_drew(firm):  # noqa: F811
    before = firm.draft_type(DREW.read_text())
    rt = firm.record_type("SbirPackage")
    assert rt.screens == {} and rt.shared_screens == {}
    for name in ("view", "submit"):
        assert firm.screen_for(rt, name).tabs == before.own_screen(name).tabs, name
    assert {r["action"]: r["screen"] for r in firm.records.read("ScreenSpecification", "standard")["screens"] if r["type"] == "SbirPackage"} \
        == {"view": "sbir-package-view", "submit": "sbir-package-submit"}
