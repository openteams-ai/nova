"""A document of a package intentionally left blank (dms 84): the mark with its reason, who and when; what a package no longer
asks of a marked document; that its file says only that it is left blank (dms 86), and is the form again after; how it is said to whoever approves the package; the release; and
taking the mark off. Every file is a few invented bytes built in code."""
import io
import re
import zipfile

import pytest

from conftest import M
from dmstree import decide, doc, read, ref, release, release_contents, space, status, template, cards, folder
from nova.hub import Denied, Invalid
from test_dms_templates import docx, para
from test_dms_required_fields import dlib, dms, docs_of, file_of, fill, made, refusal, send  # noqa: F401 - dms is a fixture
from test_module_workflows import open_run, runs
from test_web import call, server, token  # noqa: F401 - server is a fixture

WHY = "No partner takes part, so no letter is needed."
ONLY = "Intentionally left blank"   # all that the file of a marked document says


def blank(h, doc_ref: str, who: str = "sam", reason: str = WHY):
    return h.engine.start(M(h, who), "dms-leave-blank", inputs={"reason": reason}, record=doc_ref)


def needed(h, doc_ref: str, who: str = "sam"):
    return h.engine.start(M(h, who), "dms-needed-after-all", record=doc_ref)


def by_run(h, ref_: str, data: dict) -> None:
    """Write what only a workflow writes, as one does."""
    run = {"id": "run-made", "workflow_id": "an-edge", "version": 1, "title": "An edge", "record": ref_, "started_by": "sam"}
    h.update_record(h.engine.automation_actor(run), ref_, data, run_id=run["id"])


def says(h, r: str) -> str:
    """Every word in the file of a document, the header and footer included."""
    z = zipfile.ZipFile(io.BytesIO(file_of(h, r)))
    return " ".join(re.sub(r"<[^>]+>", " ", " ".join(z.read(n).decode() for n in z.namelist() if re.match(r"word/(document|header|footer|comments)", n))).split())


def words_of(exc) -> str:
    return " ".join([str(exc.value), *getattr(exc.value, "problems", [])])


def parts(h, **more) -> tuple[str, str, str]:
    """``(the package, its Cover letter, its Costs)``: three fields to fill in each, every one of them required."""
    pkg = made(h, **more)
    got = docs_of(h, pkg)
    return pkg, got["Cover letter"][0], got["Costs"][0]


def test_a_person_marks_a_document_with_a_reason_and_the_package_asks_nothing_more_of_it(dms):
    h = dms
    pkg, cover, costs = parts(h)
    before = file_of(h, cover)
    assert "Cover letter" in refusal(h, pkg)
    blank(h, cover)
    got = read(h, cover)
    assert got["blank_because"] == WHY and got["blank_by"] == "sam" and got["blank_on"] and got["status"] == "draft"
    assert h.title(got) == "Cover letter (intentionally left blank)" and got["title"] == "Cover letter"
    assert h.title({**got, "number": "FRM-1"}) == "FRM-1 Cover letter (intentionally left blank)"      # its number is still said first
    page = file_of(h, cover)
    assert page != before and says(h, cover) == ONLY                          # nothing of the form, and not the reason
    said = refusal(h, pkg)
    assert "Cover letter" not in said and "Costs" in said and "3 fields in 1 document " in said
    pf = dlib(h).package_fields
    assert [d["title"] for d in pf.unfilled_fields(h, pkg)] == ["Costs"]
    chunk = pf.next_to_fill(h, pkg)
    assert chunk["document"] == costs and chunk["left"] == 3 and chunk["documents_left"] == 1
    fill(h, pkg, {"client": "Acme (invented)", "theme": "Moving the depot", "lead": "Sam", "rate": 120, "start": "2027-01-04"}, mark=True)
    run = {"id": "r", "workflow_id": "an-edge", "version": 1, "title": "An edge", "record": pkg, "started_by": "sam"}   # nor by a script that names the document itself
    assert pf.fill_document(h, h.engine.automation_actor(run), cover, read(h, cover), {"client": "Acme (invented)"}, run_id="r") is None
    assert file_of(h, cover) == page
    assert pf.next_to_fill(h, pkg) is None
    send(h, pkg)
    assert status(h, pkg) == "review"


def test_what_was_filled_in_before_the_mark_is_not_in_the_digest_and_no_limit_is_held_against_it(dms):
    h = dms
    pkg, cover, _ = parts(h, values={"theme": "Moving the depot to the harbour"})
    by_run(h, pkg, {"limits": {"fields": {"theme": 2}}})
    pf = dlib(h).package_fields
    assert "harbour" in pf.package_digest(h, pkg) and pf.limit_problems(h, read(h, pkg))[0]
    blank(h, cover)                                                           # a person may mark one that holds words
    assert "harbour" not in pf.package_digest(h, pkg) and pf.limit_problems(h, read(h, pkg)) == ([], [])


def test_a_document_written_in_while_the_mark_is_on_is_not_sent_on_and_undoing_it_brings_the_fields_back(dms):
    h = dms
    pkg, cover, costs = parts(h)
    blank(h, cover)
    sam = M(h, "sam")
    other = h.add_file(sam, "Document", file_of(h, costs), "Other.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    was = read(h, cover)["file"]
    h.update_record(sam, cover, {"file": other})   # saved, and refused when it is sent on
    with pytest.raises(Invalid) as e:
        h.update_record(sam, cover, {"status": "review"})
    assert "intentionally left blank, so nothing is written in it" in words_of(e)
    h.update_record(sam, cover, {"file": was})
    h.update_record(sam, cover, {"change_summary": "Looked at."})             # the rest of the record is its own
    with pytest.raises(Invalid) as e:
        h.engine.start(sam, "dms-document-fill", record=cover)
    assert "its fields are not asked for" in words_of(e)
    needed(h, cover)
    got = read(h, cover)
    assert not got.get("left_blank") and not got.get("blank_because") and not got.get("blank_by") and not got.get("blank_on")
    assert h.title(got) == "Cover letter" and "Cover letter" in refusal(h, pkg)
    assert dlib(h).package_fields.next_to_fill(h, pkg)["left"] == 6
    h.update_record(sam, cover, {"file": other})


def test_a_workbook_left_blank_is_the_same_one_line_page_and_its_form_comes_back_with_what_was_written_in_it(dms):
    h = dms
    pkg, cover, costs = parts(h)
    fill(h, pkg, {"client": "Acme (invented)", "rate": 120})
    held = {r: (read(h, r)["file"], file_of(h, r)) for r in (cover, costs)}
    for r in (cover, costs):
        blank(h, r)
        assert says(h, r) == ONLY and read(h, r)["file"]["name"].endswith(".docx")
        h.update_record(M(h, "sam"), r, {"change_summary": "Looked at while it is blank."})   # a version between the mark and its end
        needed(h, r)
        assert (read(h, r)["file"], file_of(h, r)) == held[r]                 # the very file, its name and kind too
        blank(h, r)
        assert says(h, r) == ONLY
        needed(h, r)
        assert file_of(h, r) == held[r][1]


def test_a_document_whose_form_is_not_kept_is_needed_after_all_and_says_that_it_wants_a_file(dms):
    h = dms
    _, cover, _ = parts(h)
    blank(h, cover)
    rtype, rid = cover.split("/")
    for v in h.db.record_versions.find({"type": rtype, "id": rid}):
        if not v["data"].get("left_blank"):
            h.db.record_versions.delete({"_id": v["_id"]})
    run = {"id": "r", "workflow_id": "an-edge", "version": 1, "title": "An edge", "record": cover, "started_by": "sam"}
    got = dlib(h).left_blank.unmark(h.engine, h.engine.automation_actor(run), cover, "sam", "r")
    assert "attach the file it needs" in got["summary"] and not read(h, cover).get("left_blank") and says(h, cover) == ONLY


def test_a_mark_needs_a_short_reason_a_draft_of_a_package_being_drafted_and_someone_who_may_write_it(dms):
    h = dms
    pkg, cover, costs = parts(h)
    for reason, why in (("", "Why it is not needed"), ("x" * 401, "400")):
        with pytest.raises(Invalid) as e:
            blank(h, cover, reason=reason)
        assert why in words_of(e)
    reader = next(m["id"] for m in h.members("person") if not h.may_write(m, "Document"))
    with pytest.raises(Denied):
        blank(h, cover, who=reader)
    ctx = {"run": {"record": cover}, "by": {"id": reader, "kind": "person"}}   # an organization may list them to start it: still no
    assert "someone who may write documents" in dlib(h).left_blank.start_guard_mark({"reason": WHY}, ctx, hub=h)[0]
    with pytest.raises(Invalid) as e:
        needed(h, cover)
    assert "left blank" in words_of(e)
    loose = ref(doc(h, "sam", "Loose page", space(h, "Shelf")))
    with pytest.raises(Invalid) as e:
        blank(h, loose)
    assert "is not in a document package" in words_of(e)
    pattern = ref(doc(h, "sam", "Pattern page", template(h, "sam", "Other pack", space(h, "More"))))
    with pytest.raises(Invalid) as e:
        blank(h, pattern)
    assert "is not in a document package" in words_of(e)
    with pytest.raises(Denied):                                               # no form writes the mark
        h.update_record(M(h, "sam"), cover, {"left_blank": "intentionally left blank"})
    blank(h, cover)
    blank(h, costs, reason="The price is asked for elsewhere.")
    send(h, pkg)
    for act in (lambda: needed(h, cover), lambda: blank(h, cover)):           # in review: nothing changes under who decides
        with pytest.raises(Invalid) as e:
            act()
        assert "not being drafted now" in words_of(e)


def test_an_agent_starts_neither(dms):
    h = dms
    _, cover, _ = parts(h)
    guard = dlib(h).left_blank
    ctx = {"run": {"record": cover}, "by": {"id": "an-agent", "kind": "agent"}}
    assert "Only a person" in guard.start_guard_mark({"reason": WHY}, ctx, hub=h)[0]
    blank(h, cover)
    assert "Only a person" in guard.start_guard_unmark({}, ctx, hub=h)[0]


def test_whoever_sends_and_whoever_approves_the_package_is_told_which_are_left_blank_and_why(dms):
    h = dms
    pkg, cover, costs = parts(h)
    blank(h, cover)
    run = {"id": "r", "workflow_id": "an-edge", "version": 1, "title": "An edge", "record": pkg, "started_by": "sam"}
    line = f"{h.key_of(cover)} Cover letter: {WHY} (marked by {M(h, 'sam')['name']} on {read(h, cover)['blank_on']})"
    head = f"1 document of {h.key_of(pkg)} is intentionally left blank and is not part of what is sent:"
    assert h.pack.providers["dms-left-blank"](h.engine, run, None, M(h, "amara")) == [head, line]
    assert h.pack.providers["dms-left-blank"](h.engine, {**run, "record": cover}, None, M(h, "amara")) == []      # it speaks of a package
    for name in ("dms-package-left", "dms-still-to-fill"):
        got = h.pack.providers[name](h.engine, run, None, M(h, "amara"))
        assert got[-2:] == [head, line] and any("Costs" in w for w in got[:-2]), name
    by_run(h, pkg, {"every_field_required": False})   # one that does not require every field: the count is of the others alone
    got = h.pack.providers["dms-still-to-fill"](h.engine, run, None, M(h, "amara"))
    assert got[0].startswith("1 of the 2 documents in ") and got[1:] == [f"{h.key_of(costs)} Costs", head, line]
    by_run(h, pkg, {"every_field_required": True})
    fill(h, pkg, {"client": "Acme (invented)", "rate": 120, "start": "2027-01-04"})
    for name in ("dms-package-left", "dms-still-to-fill"):
        assert h.pack.providers[name](h.engine, run, None, M(h, "amara")) == [head, line], name
    by_run(h, pkg, {"every_field_required": False})
    assert h.pack.providers["dms-still-to-fill"](h.engine, run, None, M(h, "amara")) == [head, line]


def test_it_is_released_with_its_package_as_marked_with_no_yearly_review_and_nobody_asked_to_read_it(dms):
    h = dms
    pkg, cover, costs = parts(h)
    for r in (cover, costs):
        h.update_record(M(h, "sam"), r, {"trainees": ["amara"]})
    blank(h, cover)
    fill(h, pkg, {"client": "Acme (invented)", "rate": 120, "start": "2027-01-04"})
    release_contents(h, pkg)
    send(h, pkg)
    decide(h, pkg, "approve", workflow="dms-package")
    got, other = read(h, cover), read(h, costs)
    assert (got["status"], other["status"]) == ("released", "released") and got["revision"] == 1
    assert says(h, cover) == ONLY and got["left_blank"] and got["blank_because"] == WHY and not got.get("review_by") and other["review_by"]
    asked = [t for t in h.records.search("TrainingRecord", limit=None)]
    assert [str(t["document"]).count(costs.split("/")[1]) for t in asked] == [1]
    out = h.db.runs.get(open_run_id(h, pkg))
    assert "1 of them intentionally left blank and not part of what is sent" in str(out)
    with pytest.raises(Invalid):
        needed(h, cover)
    h.update_record(M(h, "sam"), cover, {"status": "draft", "revision_reason": "It is wanted now"})   # its own again: revised, and needed
    needed(h, cover)
    assert not read(h, cover).get("left_blank") and says(h, cover) != ONLY   # the form is back


def open_run_id(h, pkg: str) -> str:
    return runs(h, "dms-package", pkg)[0]["id"]


def test_the_pages_of_the_document_and_of_the_package_say_it(dms, server):  # noqa: F811
    h = dms
    pkg, cover, costs = parts(h)
    base = server
    page = lambda r, who="sam": call(base, "GET", f"/records/{r}" if not r.startswith("listed") else f"/{r}", token=token(h, who))[1]   # noqa: E731
    start = 'href="/start/dms-leave-blank?record='
    assert start in page(cover) and "dms-needed-after-all" not in page(cover)
    blank(h, cover)
    got = page(cover)
    assert start not in got and 'href="/start/dms-needed-after-all?record=' in got
    assert "Intentionally left blank, not part of what is sent" in cards(h, "sam", cover) and WHY in cards(h, "sam", cover)
    assert "dms.fields-to-fill" not in page(cover) and "dms.fields-to-fill" in page(costs)   # not asked for on one left blank
    got = cards(h, "sam", pkg)
    assert "Intentionally left blank, not part of what is sent" in got and "Cover letter" in got and WHY in got and f'href="/records/{cover}"' in got
    assert "Costs" not in got


def test_the_card_of_a_package_lists_those_of_the_packages_and_folders_in_it(dms):
    h = dms
    pkg, _, costs = parts(h)
    annex = ref(folder(h, "sam", "Annex", pkg))
    extra = ref(doc(h, "sam", "Extra letter", annex, ("Extra.docx", docx(para("Extra")))))
    assert "left blank" not in cards(h, "sam", pkg)
    blank(h, extra)
    got = cards(h, "sam", pkg)
    assert f'href="/records/{extra}"' in got and f'href="/records/{costs}"' not in got


def test_a_reason_is_one_or_two_sentences_whoever_gives_it(dms):
    lb = dlib(dms).left_blank
    assert "one or two sentences" in lb.reason_problem(" ") and "at most 400" in lb.reason_problem("x" * 401) and not lb.reason_problem(WHY)


def test_the_agents_mark_is_refused_for_a_document_that_is_always_needed(dms):
    """No template of this test says when a document is needed, so every one is always needed."""
    h = dms
    _, cover, _ = parts(h)
    assert "is always needed" in dlib(h).left_blank.agent_refusal(h, cover)
