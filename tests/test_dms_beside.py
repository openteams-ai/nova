"""Document control's cards beside a page (#770): a screen it ships, whose widgets are lists that actions of its own give. An
organization from before sees the card where it saw the panel, in every screen specification."""
import shutil

import pytest

from builders import org as orgs
from conftest import M
from nova.hub import Invalid
from dmstree import decide, doc, ref, revise_document, space
from nova import list_actions, specifications
from nova import pack as packmod
from test_dms_packages_let_go import BEFORE
from specs import RECORDS, SCREENS, approve, browser_form, draft, offers, send
from test_screen_rows import own_specification
from test_dms_required_fields import dms  # noqa: F401 - a fixture
from test_dms_states_let_go import module_files
from test_dms_templates import docx, para, sdt
from test_module_added_pages import _get

LINE = ("Document", "beside", "dms-document-beside")


EVERY = ("Record", "beside", "dms-beside")   # the open changes, beside the page of a record of any kind


def lines(hub, ref_: str) -> list[tuple]:
    return [(r["type"], r.get("action"), r["screen"]) for r in hub.records.read(*ref_.split("/")).get("screens") or ()]


def old_org(hub, tmp_path, monkeypatch):
    """``hub`` with document control as it was: no screen beside a page, and no action of its own."""
    now = packmod.MODULES_DIR
    shutil.copytree(now, tmp_path / "modules", ignore=shutil.ignore_patterns("__pycache__"))
    module_files(tmp_path / "modules" / "dms", BEFORE)
    for brought in ("screens", "actions"):
        shutil.rmtree(tmp_path / "modules" / "dms" / brought)
    monkeypatch.setattr(packmod, "MODULES_DIR", tmp_path / "modules")
    orgs.build_dms(hub)
    hub.set_roles(M(hub, "rana"), "sam", ["document-author", "agent-sponsor"])
    return now


def upgrade(hub, tmp_path, now) -> None:
    shutil.rmtree(tmp_path / "modules" / "dms")
    shutil.copytree(now / "dms", tmp_path / "modules" / "dms", ignore=shutil.ignore_patterns("__pycache__"))
    owners = [m["id"] for m in hub.members("person") if hub.is_policy_owner(m)]
    hub.approve_module_code(M(hub, owners[0]), "dms")
    hub.upgrade_module(M(hub, owners[-1]), "dms")


def test_an_organization_from_before_has_the_card_after_the_upgrade(hub, tmp_path, monkeypatch):
    now = old_org(hub, tmp_path, monkeypatch)
    draft = ref(doc(hub, "sam", "Brief", space(hub, "Work"), ("Brief.docx", docx(para("Client: ", sdt(1, "client", "Client"))))))
    own = own_specification(hub)   # one a space had of its own before
    assert LINE not in lines(hub, "ScreenSpecification/standard")
    upgrade(hub, tmp_path, now)
    assert LINE in lines(hub, "ScreenSpecification/standard")
    assert EVERY in lines(hub, "ScreenSpecification/standard") and EVERY in lines(hub, own)
    assert hub.screen_for(hub.record_type("Document"), "beside", hub.records.read(*draft.split("/"))).id == "dms-document-beside"
    got = list_actions.worked_out(hub, M(hub, "sam"), "dms.fields-to-fill", draft)
    assert [r["cells"][0] for r in got["rows"]] == ["Client (still shows the template's guidance)"]


def test_who_is_shown_the_revision_in_force_is_not_told_of_the_draft_beside_it(dms):  # noqa: F811
    raw = docx(para("Client: ", sdt(1, "client", "Client")))
    mine = ref(doc(dms, "sam", "Brief", space(dms, "Work"), ("Brief.docx", raw)))
    asked = lambda who: list_actions.worked_out(dms, M(dms, who), "dms.fields-to-fill", mine)["rows"]
    assert asked("sam")
    dms.update_record(M(dms, "sam"), mine, {"status": "review"})
    decide(dms, mine, "approve", "amara", workflow="dms-document")
    assert dms.read_record(M(dms, "liam"), mine)["status"] == "released" and asked("liam") == [] == asked("sam")
    revise_document(dms, mine)
    assert dms.read_record(M(dms, "liam"), mine)["status"] == "released" and dms.at_start(dms.records.read(*mine.split("/")))
    assert asked("sam") and asked("liam") == []


def test_the_card_s_action_is_asked_for_on_a_draft_alone(dms):  # noqa: F811
    mine = ref(doc(dms, "sam", "Brief", space(dms, "Work"), ("Brief.docx", docx(para("Client: ", sdt(1, "client", "Client"))))))
    asked = lambda who: "dms.fields-to-fill" in _get(dms, who, f"/records/{mine}")
    assert asked("sam")
    dms.update_record(M(dms, "sam"), mine, {"status": "review"})
    assert not asked("sam")
    decide(dms, mine, "approve", "amara", workflow="dms-document")
    assert not asked("sam") and not asked("liam")
    revise_document(dms, mine)
    assert asked("sam") and not asked("liam")   # the draft of the next revision is nothing to who is shown the one in force


def edit(hub, ref_: str, slot_of: tuple, screen: str) -> None:
    """The specification's own form, with the screen of one line chosen anew, sent as a browser sends it."""
    fields = browser_form(hub, "liam", f"/records/{ref_}?edit=1")
    at = next(k for k, v in fields.items() if k.endswith(".action") and v == [slot_of[1]]
              and fields[k.replace(".action", ".type")] == [slot_of[0]]).removesuffix(".action")
    send(hub, "liam", f"/records/{ref_}/edit", {**fields, f"{at}.screen": screen})


def test_the_line_of_every_record_can_be_kept_and_taken_out_of_any_screen_specification(dms):  # noqa: F811
    own = own_specification(dms)
    approved_lines = [{"type": "Record", "action": "beside", "screen": "dms-beside"}, {"type": "Document", "action": "beside", "screen": "dms-document-beside"}]
    dms.move_record(M(dms, "liam"), own, "draft")
    assert "Every record" in _get(dms, "liam", f"/records/{own}?edit=1")
    dms.update_record(M(dms, "liam"), own, {"screens": approved_lines})
    approve(dms, own)
    assert "Every record" in _get(dms, "liam", f"/records/{own}")
    assert any("Every record" in x for x in specifications.in_words(dms, own.split("/")[0], dms.records.read(*own.split("/"))))
    dms.move_record(M(dms, "liam"), own, "draft")
    edit(dms, own, LINE[:2], "")
    approve(dms, own)
    assert lines(dms, own) == [EVERY]
    dms.move_record(M(dms, "liam"), own, "draft")
    edit(dms, own, EVERY[:2], "")   # a person takes it out
    approve(dms, own)
    dms.keep_own_types()   # what a start does
    assert lines(dms, own) == []
    dms.move_record(M(dms, "liam"), own, "draft")
    edit(dms, own, EVERY[:2], "dms-beside")   # and puts it back
    approve(dms, own)
    assert lines(dms, own) == [EVERY]


def test_the_line_of_every_record_is_one_of_a_specification_that_lists_its_types(dms):  # noqa: F811
    records = approve(dms, draft(dms, RECORDS, name="Only documents", offers="listed", types=offers("Document")))
    ref_ = approve(dms, draft(dms, SCREENS, name="Only documents", record_specification={"reference": records},
                              screens=[{"type": "Record", "action": "beside", "screen": "dms-beside"}]))
    assert lines(dms, ref_) == [EVERY]


def test_the_line_of_every_record_takes_only_a_screen_for_any_record_beside_its_page(dms):  # noqa: F811
    own = own_specification(dms)
    dms.move_record(M(dms, "liam"), own, "draft")
    for row in ({"action": "view", "screen": "dms-beside"}, {"action": "beside", "screen": "dms-document-beside"}):
        with pytest.raises(Invalid) as no:
            dms.update_record(M(dms, "liam"), own, {"screens": [{"type": "Record", **row}]})
            dms.move_record(M(dms, "liam"), own, "review")
        assert "Every record: only beside its page" in "; ".join(no.value.problems)


@pytest.mark.integration   # a browser
def test_in_a_browser_the_card_shows_once_it_has_rows_and_is_gone_with_none(dms):  # noqa: F811
    from test_type_form_in_browser import opened
    where = space(dms, "Work")
    left = ref(doc(dms, "sam", "Brief", where, ("Brief.docx", docx(para("Client: ", sdt(1, "client", "Client"))))))
    none = ref(doc(dms, "sam", "Notes", where, ("Notes.docx", docx(para("Only words, no fields.")))))
    seen = '[...document.querySelectorAll(".rec-cards h2")].filter(h => h.offsetParent).map(h => h.textContent)'
    with opened(dms) as page:
        page.go(f"/records/{left}", "sam")
        page.until(f'{seen}.includes("Fields still to fill")')
        assert page.run('document.querySelector(".rec-cards").textContent.includes("Client (still shows")')
        page.go(f"/records/{none}")
        page.until('!document.querySelector("[data-listed]")')
        assert page.run(f'!{seen}.includes("Fields still to fill")')
        assert page.run("document.documentElement.scrollWidth <= window.innerWidth")
