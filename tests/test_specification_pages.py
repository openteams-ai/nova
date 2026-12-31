"""Specifications in the browser (#577, phase 5): a space's page says what it is set up by, a specification's page lists the spaces that use
it, and both are made, approved and changed there. The pages are asked for over the site's own handler, with no browser."""
import re

import pytest

import specs
from conftest import M, private, say_access
from nova import approved, specifications
from specs import RECORDS, SCREENS, WORKFLOWS, approve, change, draft, follows, offers, space, browser_form, send
from test_by_space import specification
from test_carried_workflow import POST, carried
from test_module_added_pages import _get, _post
from test_spaces_follow import lend
from test_web import passphrase


@pytest.fixture
def yard(hub):
    return specs.lending(hub)


def section(page: str, name: str) -> str:
    return re.search(rf'<section class="children {name}".*?</section>', page, re.S).group(0)


def sent(hub, who: str, path: str, **fields) -> str:
    """Where the site sends the browser after a form that was taken."""
    code, head, said = _post(hub, who, path, **fields)
    assert code == 303, re.sub(r"<[^>]+>", " ", said[said.find('role="alert"'):][:600])
    return {k.lower(): v for k, v in dict(head).items()}["location"]


# ------------------------------------------------------------------------------------------------ what the pages say
def test_a_space_says_what_it_is_set_up_by_and_a_specification_which_spaces_use_it(yard):
    loans = approve(yard, draft(yard, RECORDS, name="Loans", types=offers("EquipmentLoan")))
    home, shed = space(yard), space(yard, "Shed", record_specification=loans)
    lent = specs.written_for(yard, loans)
    said = section(_get(yard, "amara", f"/records/{shed}"), "specifications")
    assert "Only the types listed. Types: Equipment loan" in said and "Workflow specification:</b> None" in said
    assert f'href="/records/{loans}"' in said and f'href="/records/{lent}"' in said
    used = section(_get(yard, "amara", f"/records/{loans}"), "spaces-using")
    assert "It sets up 1 space." in used and f'href="/records/{shed}"' in used and home not in used
    standard = section(_get(yard, "amara", f"/records/{RECORDS}/standard"), "spaces-using")
    assert "Records in no space follow it too" in standard and home in standard
    change(yard, loans, types=offers("EquipmentLoan", "Sketch"))   # the space goes on with what was approved
    assert "Sketch" not in section(_get(yard, "amara", f"/records/{shed}"), "specifications")


def test_a_space_whose_lists_keep_the_reader_out_is_counted_and_not_named_and_one_that_is_limited_is_not_told_of(yard):
    managers = {a: ["workshop-manager"] for a in ("view", "create", "edit", "move", "delete")}
    shed = space(yard, "Shed", permission_specification=specification(yard, "Managers' spaces", Space=managers))
    private(yard, space(yard, "Boiler room"), ["rana"])
    used = section(_get(yard, "amara", f"/records/{RECORDS}/standard"), "spaces-using")
    assert "It sets up 1 space you may not open." in used and "Shed" not in used and shed not in used and "Boiler room" not in used
    assert "Shed" in section(_get(yard, "rana", f"/records/{RECORDS}/standard"), "spaces-using")


def test_what_a_specification_says_is_for_who_may_open_it(yard):
    shed = space(yard, "Shed")
    said = lambda who: section(_get(yard, who, f"/records/{shed}"), "specifications")   # noqa: E731
    assert "Every type a space may hold" in said("noor")
    only = {k: ["workshop-manager"] for k in ("view", "create", "edit", "delete", "move")}
    say_access(yard, specifications.SCHEME, only)
    assert "Record specification you may not open" in said("noor") and "Every type" not in said("noor")
    # the names of those two alone are for everybody: which the space picks, and who may do what in it
    assert said("noor").count("Standard") == 2 and "Permission specification:</b> Standard" in said("noor") and "Space specification:</b> Standard" in said("noor")
    assert "Every type a space may hold" in said("rana")


def test_who_approves_one_sees_the_spaces_it_changes_and_what_it_changes(yard):
    flows = draft(yard, WORKFLOWS, name="Lending", workflows=follows(EquipmentLoan="equipment-loan"))
    yard.move_record(M(yard, "liam"), flows, approved.REVIEW)
    first = _get(yard, "amara", f"/records/{flows}/move?to={approved.IN_FORCE}")
    assert "No space uses it yet." in first and "What it does" in first and "In a space the same holds as by Standard." in first
    yard.approve_record(M(yard, "amara"), flows, approved.IN_FORCE)
    shed = space(yard, "Shed", workflow_specification=flows)
    change(yard, flows, workflows=follows(EquipmentLoan=POST))
    yard.move_record(M(yard, "liam"), flows, approved.REVIEW)
    over = _get(yard, "amara", f"/records/{flows}/move?to={approved.IN_FORCE}")
    assert "It sets up 1 space." in over and f'href="/records/{shed}"' in over
    assert "<b>Equipment loans:</b> a new one follows <b>Lend by post</b> instead of <b>Lend equipment</b>." in over


def test_the_settings_lead_to_them_and_the_lines_hold_any_kind(yard):
    page = _get(yard, "rana", "/settings")
    kinds = [k for k, kind in specifications.KINDS.items() if not kind.kept and k not in specifications.REPLACED]
    assert all(f'href="/records/{k}"' in page for k in set(specifications.KINDS) - set(specifications.REPLACED))
    for kind in kinds:   # Nova's own of each kind says something, with no words of its own on the page
        assert specifications.in_words(yard, kind, specifications.says(yard, f"{kind}/standard"))[0].startswith(
            "It names the types a space holds" if kind == specifications.SPACE else "Every type")


# ------------------------------------------------------------------------------------------------ made and changed there
def test_one_is_written_approved_chosen_for_two_spaces_and_changed_for_both_in_the_browser(yard):
    """The issue's own test: two spaces share a specification, and one change of it, once approved, changes both."""
    hub = yard

    def row(path: str, wf: str) -> dict:
        """What the form sends, with the loans' workflow chosen."""
        fields = browser_form(hub, "liam", path)
        at = next(k.removesuffix(".type") for k, v in fields.items() if k.startswith("workflows.") and k.endswith(".type") and v == ["EquipmentLoan"])
        return {**fields, f"{at}.workflow": wf}
    assert f'value="{POST}"' in _get(hub, "liam", f"/records/{WORKFLOWS}/new")   # offered
    at = send(hub, "liam", f"/records/{WORKFLOWS}", {**row(f"/records/{WORKFLOWS}/new", POST), "name": "By post"})
    flows = at.removeprefix("/records/").partition("?")[0]
    assert hub.records.read(*flows.split("/"))["workflows"] == follows(EquipmentLoan=POST)

    def moved(who: str, to: str, **more) -> None:
        now = hub.records.read(*flows.split("/"))
        sent(hub, who, f"/records/{flows}/move", to=to, _version=str(now["meta"]["versionId"]), _screen="1", **more)

    def signed() -> None:
        moved("amara", approved.IN_FORCE, _sign_ok="1", passphrase=words, _seen=hub._record_digest(hub.records.read(*flows.split("/"))))
    words = passphrase(hub, "amara")
    moved("liam", approved.REVIEW)
    signed()
    standard = f"{specifications.SPACE}/{specifications.STANDARD}"
    both = approve(hub, draft(hub, specifications.SPACE, "rana", record_specification={"reference": f"{RECORDS}/standard"},
                              permission_specification={"reference": f"{specifications.PERMISSIONS}/standard"},
                              workflow_specification={"reference": flows}), "amara", "rana")
    homes = []
    for name in ("Yard", "Shed"):
        page = _get(hub, "rana", "/records/Space/new")
        assert re.search(rf'name="space_specification" value="{standard}"[^>]* checked', page)   # Standard is chosen already
        homes.append(sent(hub, "rana", "/records/Space", name=name, space_specification=both).removeprefix("/records/"))
    assert [carried(hub, lend(hub, h)) for h in homes] == [POST] * 2
    moved("liam", approved.DRAFT)
    send(hub, "liam", f"/records/{flows}/edit", {**row(f"/records/{flows}?edit=1", "equipment-loan"), "name": "By hand"})
    assert [carried(hub, lend(hub, h, "Rope")) for h in homes] == [POST] * 2   # not before it is approved
    sent(hub, "liam", f"/records/{flows}/records-there", records="leave")   # what becomes of the loans that are there
    moved("liam", approved.REVIEW)
    signed()
    assert [carried(hub, lend(hub, h, "Saw")) for h in homes] == ["equipment-loan"] * 2


def test_a_space_is_refused_in_the_browser_without_one(yard):
    code, _, said = _post(yard, "rana", "/records/Space", name="Shed")
    wrong = said[said.find('role="alert"'):].partition("</ul>")[0]
    assert code == 422 and "Space specification" in wrong, wrong
