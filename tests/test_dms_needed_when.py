"""A document of a template that is needed only at times (dms 84): the template says when, the document made from it keeps that, the
chunk of the package to fill says so while nobody has written in the document, and only then may it be marked as left blank for
an agent. Every file is a few invented bytes built in code."""
import pytest

from conftest import M
from dmstree import doc, folder, read, ref, release, space, template
from test_dms_required_fields import dlib, dms, docs_of  # noqa: F401 - dms is a fixture
from test_dms_templates import dotx, docx, para, sdt

WHEN = "a partner outside the company takes part"
WHY = "The company does the work alone, so no letter is needed."


def form(*tags: str) -> bytes:
    return dotx(*[para(f"{t.title()}: ", sdt(n, t, t.title())) for n, t in enumerate(tags, 1)])


def made(h, values=None) -> tuple[str, str, str]:
    """A package made from a released template of two documents, the letter needed only at times: ``(package, letter, summary)``."""
    t = template(h, "sam", "Bid pack", space(h, "Templates"))
    doc(h, "sam", "Letter of support", t, ("Letter.dotx", form("client", "partner", "role")), needed_when=WHEN)
    doc(h, "sam", "Summary", t, ("Summary.dotx", form("client", "aim")))
    release(h, ref(t))
    run = {"id": "run-made", "workflow_id": "an-edge", "version": 1, "title": "An edge", "record": ref(t), "started_by": "sam"}
    pkg = dlib(h).folders.act_use_template(h.engine, run, None, {
        "template": ref(t), "where": ref(space(h, "Work")), "keeper": "sam", "title": "Acme bid (invented)", "every_field_required": True,
        **({"values": values} if values else {})}, h.engine.automation_actor(run))["package"]
    got = docs_of(h, pkg)
    return pkg, got["Letter of support"][0], got["Summary"][0]


def an_agent(h) -> str:
    return h.members("agent")[0]["id"]


def run_of(pkg: str) -> dict:
    return {"id": "run-fill", "workflow_id": "an-edge", "version": 1, "title": "An edge", "record": pkg, "started_by": "sam"}


def mark(h, pkg: str, letter: str, reason: str = WHY) -> dict:
    """Mark it for an agent, as the automation of its step does."""
    return dlib(h).left_blank.mark(h.engine, h.engine.automation_actor(run_of(pkg)), letter, reason, an_agent(h), "run-fill")


def refusal(h, letter: str) -> str:
    return dlib(h).left_blank.agent_refusal(h, letter)



def test_what_the_template_says_of_when_a_document_is_needed_goes_with_the_document_made_from_it(dms):
    h = dms
    _, letter, summary = made(h)
    assert read(h, letter)["needed_when"] == WHEN and not read(h, summary).get("needed_when")


def test_the_chunk_of_such_a_document_says_when_it_is_needed_and_that_it_may_be_left_blank(dms):
    h = dms
    pkg, letter, summary = made(h, values={"client": "Acme (invented)"})   # what Nova fills as it is made is nobody's writing
    pf = dlib(h).package_fields
    first = pf.next_to_fill(h, pkg)
    assert first["document"] == letter and first["needed_when"] == WHEN
    shown = h.pack.providers["dms-next-to-fill"](h.engine, run_of(pkg), None, M(h, "sam"))
    assert shown["needed_when"] == WHEN and f'needed only when: "{WHEN}"' in shown["form"].splitlines()[1]
    mark(h, pkg, letter)
    got = read(h, letter)
    assert got["blank_by"] == an_agent(h) and got["blank_because"] == WHY
    after = pf.next_to_fill(h, pkg)
    assert after["document"] == summary and "needed_when" not in after
    shown = h.pack.providers["dms-next-to-fill"](h.engine, run_of(pkg), None, M(h, "sam"))
    assert "needed_when" not in shown and "needed only when" not in shown["form"]


def test_no_agent_marks_one_that_is_always_needed_or_gives_no_reason(dms):
    h = dms
    pkg, letter, summary = made(h)
    with pytest.raises(ValueError, match="always needed"):
        mark(h, pkg, summary)
    with pytest.raises(ValueError, match="one or two sentences why"):
        mark(h, pkg, letter, "  ")
    assert not read(h, summary).get("left_blank") and not read(h, letter).get("left_blank")


def test_no_agent_marks_one_with_a_field_filled_by_an_agent_or_a_person(dms):
    h = dms
    pkg, letter, _ = made(h)
    pf, actor = dlib(h).package_fields, h.engine.automation_actor(run_of(pkg))
    pf.fill_document(h, actor, letter, read(h, letter), {}, mark={"role"}, run_id="run-fill")       # a mark is no writing
    assert refusal(h, letter) == ""
    pf.fill_document(h, actor, letter, read(h, letter), {"partner": "Harbour Works (invented)"}, run_id="run-fill",
                     source={"partner": []}, by="Analyst agent")
    assert "has a field that is filled in" in refusal(h, letter)
    with pytest.raises(ValueError, match="filled in"):
        mark(h, pkg, letter)
    assert "needed_when" not in pf.next_to_fill(h, pkg)


def test_what_nova_fills_later_from_a_record_is_nobodys_writing(dms):
    h = dms
    pkg, letter, _ = made(h)
    pf, actor = dlib(h).package_fields, h.engine.automation_actor(run_of(pkg))
    pf.fill_document(h, actor, letter, read(h, letter), {"client": "Acme (invented)"}, run_id="run-fill", source="REC-1")
    assert refusal(h, letter) == ""


def test_no_agent_marks_one_a_person_changed_but_moving_it_is_no_change(dms):
    h = dms
    pkg, letter, _ = made(h)
    into = folder(h, "sam", "Letters", pkg)
    h.update_record(M(h, "sam"), letter, {"owned_by": {"reference": ref(into)}, "parent": {"reference": ref(into)}})
    assert refusal(h, letter) == ""
    h.update_record(M(h, "sam"), letter, {"change_summary": "Asked the partner for it."})
    assert "was changed by a person" in refusal(h, letter)


def test_no_agent_marks_one_again_that_a_person_said_is_needed_after_all(dms):
    h = dms
    pkg, letter, _ = made(h)
    mark(h, pkg, letter)
    assert "already marked" in refusal(h, letter)
    h.engine.start(M(h, "sam"), "dms-needed-after-all", record=letter)
    assert "is needed after all" in refusal(h, letter)
    got = dlib(h).package_fields.next_to_fill(h, pkg)
    assert got["document"] == letter and "needed_when" not in got


def test_no_agent_marks_one_a_person_added_or_takes_a_mark_off(dms):
    h = dms
    pkg, letter, _ = made(h)
    added = ref(doc(h, "sam", "Another letter", pkg, ("Another.docx", docx(para("Partner: ", sdt(1, "partner", "Partner")))), needed_when=WHEN))
    assert "was not made from a template" in refusal(h, added)
    rule, of = dlib(h).left_blank.agent_refusal, "was not made from a template"
    assert of in rule(h, added, {**read(h, added), "made_from": read(h, letter)["made_from"]})      # a person's first version, whatever it was made from
    first = h.db.record_versions.find_one({"type": "Document", "id": letter.partition("/")[2]}, sort=[("version", 1)])
    h.db.record_versions.update({"_id": first["_id"]}, {"$set": {"data.made_from": None}})
    assert of in rule(h, letter, read(h, letter))                                                    # and one made from nothing, whoever made it
    h.db.record_versions.update({"_id": first["_id"]}, {"$set": {"data.made_from": first["data"]["made_from"]}})
    mark(h, pkg, letter)
    with pytest.raises(ValueError, match="Only a person"):
        dlib(h).left_blank.unmark(h.engine, h.engine.automation_actor(run_of(pkg)), letter, an_agent(h), "run-fill")
