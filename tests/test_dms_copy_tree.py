"""Making a tree again (dms lib/folders.py ``copy_tree``, reached through Use this template and Make a template from this
folder): a template's last released revision into a document package, or a folder into a new draft template. What is made is
new (a draft with the same file, its own key, no document number) and says what it was made from; a retry makes nothing
twice; nothing it is given raises, its gaps come back in words. Every file here is a few bytes built in code."""
import json
import re
from pathlib import Path

import pytest

from conftest import M, tree_org
from dmstree import (content_type_of, decide, doc, folder, from_folder, lib, link, NOVA, office, output_of, pdf, proposal_template, read,
                     ref, release, release_contents, revise_document, space, status, target, template, tree_of, use)
from nova import pack as packmod
from nova.hub import Invalid


@pytest.fixture
def dms(hub):
    tree_org(hub)
    return hub


def blob_of(h, r: str) -> str:
    return read(h, r)["file"]["blob"]


def unreadable(h, monkeypatch, r: str) -> None:
    """The stored bytes of ``r``'s file read back as no Word or Excel file: a template filed before the
    ``dms.template-file`` check, or damaged in the store (the check refuses such a file when it is filed)."""
    blob, real = read(h, r)["file"]["blob"], h.db.get_file
    monkeypatch.setattr(h.db, "get_file", lambda b, *a, **k: (b"not a zip at all", real(b, *a, **k)[1]) if b == blob else real(b, *a, **k))


def released(h) -> dict:
    t = proposal_template(h)
    release(h, t["template"])
    return t


def test_use_makes_the_tree_again_in_the_same_order_as_new_drafts_with_the_same_files(dms):
    h = dms
    t = released(h)
    run, got = use(h, t["template"])
    pkg = got["package"]
    assert got["gaps"] == [] and got["folders"] == 3 and got["documents"] == 5 and got["revision"] == 1
    assert h.engine.run(run["id"])["status"] == "completed"
    made = tree_of(h, pkg)
    assert set(made) == {("Volume 1",), ("Volume 1", "Annexes"), ("Volume 2",), ("Cover letter",), ("Volume 1", "Technical volume"),
                         ("Volume 1", "Annexes", "Annex A"), ("Volume 2", "Cost volume"), ("Volume 2", "Notes")}
    annex, tech = made[("Volume 1", "Annexes", "Annex A")], made[("Volume 1", "Technical volume")]
    assert annex["file"]["blob"] == blob_of(h, t["annex"]) and annex["file"]["name"] == "Annex.pdf"   # shared bytes, as filed
    assert tech["file"]["blob"] == blob_of(h, t["tech"])
    assert "body" not in made[("Volume 2", "Notes")] and made[("Volume 2", "Notes")]["file"]["blob"] == blob_of(h, t["notes"])
    for rec in made.values():
        if rec["resourceType"] == "Document":
            assert rec["status"] == "draft" and rec["keeper"] == "sam" and not rec.get("number")
    # each says what it was made from: a reference, never a pin
    assert target(tech["made_from"]) == t["tech"] and "version" not in tech["made_from"]
    assert tech["made_from_version"] == h.record_version(t["tech"])
    assert target(made[("Volume 1", "Annexes")]["made_from"]) == t["deep"]
    assert tech["change_summary"] == "First version, made as a copy."   # stored for everybody who opens it, so it names no original
    # the package knows which revision it was made from; the template is untouched
    rec = read(h, pkg)
    assert target(rec["made_from"]) == t["template"] and rec["made_from_revision"] == 1 and rec["keeper"] == "sam"
    assert status(h, t["template"]) == "released" and status(h, pkg) == "drafting"
    assert h.package_of(annex).ref == pkg


def test_a_dotx_becomes_a_docx_draft_and_an_xltx_an_xlsx_draft_still_to_fill_and_the_rest_as_it_is(dms):
    h = dms
    t = released(h)
    _, got = use(h, t["template"])
    made = tree_of(h, got["package"])
    cover, cost = made[("Cover letter",)], made[("Volume 2", "Cost volume")]
    assert cover["file"]["name"] == "Cover letter.docx" and cover["file"]["contentType"].endswith("wordprocessingml.document")
    assert cost["file"]["name"] == "Cost.xlsx" and cost["file"]["contentType"].endswith("spreadsheetml.sheet")
    assert "to_fill" not in cover and "to_fill" not in cost   # which have fields left is read from their files
    assert sorted(got["to_fill"]) == sorted(f"Document/{r['id']}" for r in (cover, cost))
    flipped = h.db.get_file(cover["file"]["blob"])[0]
    assert "wordprocessingml.document.main+xml" in content_type_of(flipped)
    assert "template.main+xml" not in content_type_of(flipped)
    assert "template.main+xml" in content_type_of(h.db.get_file(blob_of(h, t["cover"]))[0])   # the template's own file is as it was
    assert "spreadsheetml.sheet.main+xml" in content_type_of(h.db.get_file(cost["file"]["blob"])[0])
    # the same template used twice flips to the same bytes
    _, again = use(h, t["template"], "Twice")
    assert tree_of(h, again["package"])[("Cover letter",)]["file"]["blob"] == cover["file"]["blob"]


def test_use_reads_the_last_released_revision_even_while_a_new_one_is_drafted_or_in_review(dms):
    h = dms
    t = released(h)
    h.update_record(M(h, "sam"), t["template"], {"status": "draft"}, comment="A new edition")                       # Revise
    revise_document(h, t["tech"], title="Technical volume, next revision")                  # the next revision's work
    h.update_record(M(h, "sam"), t["vol2"], {"title": "Volume Two"})
    extra = doc(h, "sam", "Added in the draft", t["vol1"], ("Added.pdf", pdf("added")))
    _, got = use(h, t["template"], "While it is a draft")                                   # the revision released is what is used
    made = tree_of(h, got["package"])
    assert ("Volume 1", "Technical volume") in made and ("Volume 2",) in made and got["revision"] == 1
    assert not any("Added" in k[-1] or "next revision" in k[-1] for k in made)
    release_contents(h, t["template"])
    h.update_record(M(h, "sam"), t["template"], {"status": "review"})
    _, in_review = use(h, t["template"], "While it is in review")
    assert ("Volume 1", "Technical volume") in tree_of(h, in_review["package"]) and in_review["revision"] == 1
    decide(h, t["template"], "approve")
    _, after = use(h, t["template"], "After the second release")
    made3 = tree_of(h, after["package"])
    assert after["revision"] == 2 and ("Volume 1", "Technical volume, next revision") in made3 and ("Volume Two",) in made3
    assert ("Volume 1", read(h, ref(extra))["title"]) in made3


def test_a_template_with_no_released_revision_is_refused_in_words_before_anything_is_made(dms):
    h = dms
    t = proposal_template(h)                                 # still a draft
    from nova.hub import Invalid
    with pytest.raises(Invalid) as e:
        use(h, t["template"])
    assert "no released revision" in " ".join(e.value.problems)
    assert h.records.search("DocumentPackage", limit=None) == []
    # the action itself never raises for it: the package is made empty and the gap is named
    got = lib(h).copy_tree(h, M(h, "sam"), t["template"], ref(h.create_record(M(h, "sam"), "DocumentPackage", {
        "title": "Empty", "owned_by": link(space(h, "W")), "keeper": "sam"})), keeper="sam", mode="use")
    assert got["made"] == [] and len(got["gaps"]) == 1 and "no released revision" in got["gaps"][0]


def test_use_this_template_is_offered_only_once_the_template_has_a_released_revision_in_use(dms):
    from nova.web.server import App
    h = dms
    app, sam = App(h, dev=False), M(h, "sam")
    t = proposal_template(h)                                                # a draft, never released
    button = "/start/dms-use-template"
    assert button not in app.start_buttons(sam, "Template", t["template"])
    release_contents(h, t["template"])                                      # each document in it is, and it is not
    h.update_record(sam, t["template"], {"status": "review"})              # in review, still never released
    assert button not in app.start_buttons(sam, "Template", t["template"])
    decide(h, t["template"], "approve")                                     # released: in use
    assert button in app.start_buttons(sam, "Template", t["template"])
    h.update_record(sam, t["template"], {"status": "draft"}, comment="A new edition")               # revised: the last released revision stays in use
    assert button in app.start_buttons(sam, "Template", t["template"])
    h.update_record(sam, t["template"], {"status": "review"})
    assert button in app.start_buttons(sam, "Template", t["template"])


def test_from_folder_makes_a_draft_template_of_a_three_level_tree_in_any_status_and_leaves_the_folder_alone(dms):
    h = dms
    work = space(h, "Past proposals")
    top = folder(h, "rana", "Past proposal", work)
    a = folder(h, "rana", "Technical", top)
    b = folder(h, "rana", "Annexes", a)
    docs = {
        "cover": doc(h, "rana", "Cover letter", top, ("Cover.docx", office("docx", "cover")), number="PR-1"),
        "tech": doc(h, "rana", "Technical volume", a, ("Technical.docx", office("docx", "tech"))),
        "pdf": doc(h, "rana", "Instructions", b, ("Instructions.pdf", pdf("rules"))),
        "cost": doc(h, "rana", "Cost volume", a, ("Cost.xlsx", office("xlsx", "cost"))),
    }
    h.create_record(NOVA, "Document", {"title": "A released one", "owned_by": link(b), "parent": link(b), "status": "released",
                                       "revision": 3, "number": "SOP-14", "keeper": "rana",
                                       "file": h.add_file(NOVA, "Document", pdf("released"), "Released.pdf", "application/pdf")})
    h.update_record(M(h, "rana"), ref(docs["tech"]), {"status": "review"})                 # one in review
    before = {r: (read(h, r), h.record_version(r)) for r in h.owned_below(ref(top))}
    run, got = from_folder(h, ref(top), "From the past proposal")
    assert got["gaps"] == [] and got["folders"] == 2 and got["documents"] == 5
    tpl = got["template"]
    made = tree_of(h, tpl)
    assert set(made) == {("Technical",), ("Technical", "Annexes"), ("Cover letter",), ("Technical", "Technical volume"),
                         ("Technical", "Annexes", "Instructions"), ("Technical", "Cost volume"),
                         ("Technical", "Annexes", "A released one")}
    for rec in made.values():
        if rec["resourceType"] == "Document":
            assert rec["status"] == "draft" and not rec.get("number") and not rec.get("revision") and rec["keeper"] == "rana"
            assert not rec.get("effective")
    rel = made[("Technical", "Annexes", "A released one")]
    assert "body" not in rel and rel["file"]["blob"] and target(rel["made_from"]).startswith("Document/")
    assert made[("Technical", "Technical volume")]["status"] == "draft"                      # one in review is made a draft
    assert made[("Cover letter",)]["file"]["name"] == "Cover.docx"                          # a .docx is as it is
    assert {r: (read(h, r), h.record_version(r)) for r in h.owned_below(ref(top))} == before   # the source is as it was
    assert read(h, ref(docs["cover"]))["number"] == "PR-1"
    new = read(h, tpl)
    assert new["status"] == "draft" and target(new["made_from"]) == ref(top) and new["keeper"] == "rana"
    # a draft template of its own: it holds what was made, editable, and can be sent for review as any template can
    h.update_record(M(h, "rana"), tpl, {"status": "review"})
    assert status(h, tpl) == "review"


def test_a_template_made_from_a_folder_says_it_was_started_from_the_folder_not_by_it(dms):
    from nova.web.server import App
    h = dms
    top = folder(h, "rana", "Source", space(h, "S2"))
    _, got = from_folder(h, ref(top), "From the source")
    page = App(h, dev=False).family_panel(M(h, "rana"), got["template"])
    line = page.split('class="wp-parent wp-started-by"', 1)[1].split("</p>", 1)[0]
    assert "Started from" in line and "Started by" not in line
    assert "Source" in line and "<a " in line   # the folder, linked


def test_a_template_is_not_kept_in_the_folder_it_is_made_from(dms):
    h = dms
    from nova.hub import Invalid
    top = folder(h, "rana", "Source", space(h, "S"))
    inner = folder(h, "rana", "Inside", top)
    with pytest.raises(Invalid) as e:
        from_folder(h, ref(top), "Inside itself", where=inner)
    assert "outside it" in " ".join(e.value.problems)


def again(h, run: dict, tpl: str, title: str, where: str, keeper: str = "sam") -> dict:
    """The same run's step run again (a retry of it): what ``dms.use-template`` answers the second time."""
    return lib(h).act_use_template(h.engine, h.engine.run(run["id"]), None, {
        "template": tpl, "where": where, "title": title, "keeper": keeper}, NOVA)


def test_a_retry_makes_nothing_twice(dms):
    h = dms
    t = released(h)
    where = space(h, "Retried")
    run, first = use(h, t["template"], "Retried package", where)
    before = h.owned_below(first["package"])
    second = again(h, run, t["template"], "Retried package", ref(where))   # the same run again finds what it made
    assert second["package"] == first["package"] and second["made"] == [] and second["found"] == 8 and second["gaps"] == []
    assert h.owned_below(first["package"]) == before
    assert len(h.records.search("DocumentPackage", limit=None)) == 1


def test_a_retry_after_part_of_it_was_made_finishes_the_rest(dms, monkeypatch):
    h = dms
    t = released(h)
    where = space(h, "Part way")
    monkeypatch.setattr(lib(h), "MAX_FILES", 2)
    run, part = use(h, t["template"], "Part way package", where)
    assert part["documents"] == 2 and any("Only 2 documents" in g for g in part["gaps"])
    monkeypatch.setattr(lib(h), "MAX_FILES", 500)
    rest = again(h, run, t["template"], "Part way package", ref(where))
    assert rest["package"] == part["package"] and rest["documents"] == 3 and rest["found"] >= 2 and rest["gaps"] == []
    assert len([k for k, v in tree_of(h, rest["package"]).items() if v["resourceType"] == "Document"]) == 5


def test_another_persons_run_with_the_same_title_and_place_is_refused_not_given_their_package(dms):
    h = dms
    t = released(h)
    where = space(h, "Shared")
    _, mine = use(h, t["template"], "Proposal", where, keeper="sam", who="sam")
    with pytest.raises(Invalid) as e:                                  # refused in words when it is started
        h.engine.start(M(h, "rana"), "dms-use-template", record=t["template"], inputs={
            "where": ref(where), "title": "Proposal", "keeper": "rana"})
    assert "A package called Proposal is already there" in " ".join(e.value.problems)
    run = h.engine.start(M(h, "rana"), "dms-use-template", record=t["template"], inputs={
        "where": ref(where), "title": "Proposal 2", "keeper": "rana"})   # another title is hers
    theirs = output_of(h, run)["package"]
    assert theirs != mine["package"] and read(h, theirs)["keeper"] == "rana" and read(h, mine["package"])["keeper"] == "sam"
    # and the action itself refuses it, whatever started it
    with pytest.raises(ValueError, match="already there"):
        lib(h).act_use_template(h.engine, h.engine.run(run["id"]), None, {
            "template": t["template"], "where": ref(where), "title": "Proposal", "keeper": "rana"}, NOVA)
    assert len(h.records.search("DocumentPackage", limit=None)) == 2


def test_from_folder_does_not_reuse_a_template_another_run_made(dms):
    h = dms
    work = space(h, "Past proposals")
    src = folder(h, "rana", "Past proposal", work)
    doc(h, "rana", "Cover letter", src, ("Cover.docx", office("docx", "cover")))
    into = space(h, "Templates")
    _, first = from_folder(h, ref(src), "Shared template", where=into, who="rana")
    h.update_record(M(h, "rana"), first["template"], {"status": "review"})           # it has moved on: not a draft any more
    with pytest.raises(Invalid) as e:
        from_folder(h, ref(src), "Shared template", where=into, who="amara")
    assert "A template called Shared template is already there" in " ".join(e.value.problems)
    assert len(h.records.search("Template", limit=None)) == 1
    _, own = from_folder(h, ref(src), "Another template", where=into, who="amara")
    assert own["template"] != first["template"] and read(h, own["template"])["status"] == "draft"


def test_a_package_made_by_another_run_is_not_found_by_a_retry_that_never_made_it(dms):
    h = dms
    t = released(h)
    where = space(h, "Neighbours")
    _, mine = use(h, t["template"], "Proposal", where, who="sam")
    other = h.engine.start(M(h, "rana"), "dms-use-template", record=t["template"], inputs={
        "where": ref(where), "title": "Other", "keeper": "rana"})
    with pytest.raises(ValueError, match="already there"):
        again(h, other, t["template"], "Proposal", ref(where), "rana")
    assert _made_by(h, mine["package"], other["id"]) is False


def _made_by(h, r, run_id):
    return lib(h)._made_by(h, r, run_id)


def test_a_release_signature_of_an_older_release_is_not_used_for_the_newer_one(dms, monkeypatch):
    h = dms
    t = released(h)                                                      # revision 1, signed
    first = lib(h).released_revision(h, M(h, "sam"), t["template"])[0]
    assert first and first["revision"] == 1
    h.update_record(M(h, "sam"), t["template"], {"status": "draft"}, comment="A new edition")
    revise_document(h, t["tech"], title="Technical volume, revised")
    release(h, t["template"])                                            # revision 2, signed
    second, why = lib(h).released_revision(h, M(h, "sam"), t["template"])
    assert second["revision"] == 2 and second["signature"]["seq"] > first["signature"]["seq"] and why == ""
    real = h._signatures_of

    def newest_not_valid(r, rec):
        sigs = real(r, rec)
        return [{**s, "valid": False} if s["seq"] == second["signature"]["seq"] else s for s in sigs]
    monkeypatch.setattr(h, "_signatures_of", newest_not_valid)
    none, why = lib(h).released_revision(h, M(h, "sam"), t["template"])   # revision 1's valid signature must not stand in
    assert none is None and "release signature is not valid" in why


def test_what_the_one_using_it_may_not_reach_is_left_out_and_an_unreadable_template_is_refused(dms, monkeypatch):
    h = dms
    t = released(h)
    real = h.redact

    def stub(ref_):
        def redact(member, rec, **kw):
            out = real(member, rec, **kw)
            return {"resourceType": rec.get("resourceType"), "meta": {"withheld": {"scope": "Project/x"}}} \
                if out and out.get("title") == ref_ else out
        return redact
    monkeypatch.setattr(h, "redact", stub("Notes"))
    info, _ = lib(h).released_revision(h, M(h, "sam"), t["template"])
    assert t["notes"] not in h.package_as_signed(M(h, "sam"), t["template"], info["signature"])
    assert t["cost"] in h.package_as_signed(M(h, "sam"), t["template"], info["signature"])
    _, got = use(h, t["template"], "Without the withheld one")
    assert ("Volume 2", "Notes") not in tree_of(h, got["package"])
    key = h.key_of(t["template"])                                         # that something is left out, not how much
    assert f"Some of what {key} held when it was released could not be read by the one using it, so it was left out." in got["gaps"]
    source = folder(h, "rana", "Past proposal", space(h, "Past proposals"))
    for title in ("Kept", "Notes"):
        doc(h, "rana", title, source, (f"{title}.docx", office("docx", title.lower())))
    _, own = from_folder(h, ref(source), "From the past proposal", who="rana")
    assert ("Kept",) in tree_of(h, own["template"]) and ("Notes",) not in tree_of(h, own["template"])
    assert [g for g in own["gaps"] if "could not be read" in g] == [
        f"Some of what is in {h.key_of(ref(source)) or 'Past proposal'} could not be read by the one making the template, so it was left out."]
    monkeypatch.setattr(h, "redact", stub("Proposal pack"))               # the template itself
    none, why = lib(h).released_revision(h, M(h, "sam"), t["template"])
    assert none is None and why == "The template cannot be read by the one using it, so nothing is made from it."


def test_a_missing_file_an_unreadable_file_and_the_limits_are_gaps_in_words_never_errors(dms, monkeypatch):
    h = dms
    t = proposal_template(h)
    lost = doc(h, "sam", "Lost file", t["vol2"], ("Lost.pdf", pdf("will be lost")))
    broken = doc(h, "sam", "Broken template", t["vol2"], ("Broken.dotx", office("dotx", "broken")))
    release(h, t["template"])
    unreadable(h, monkeypatch, ref(broken))
    h.db.delete_file(read(h, ref(lost))["file"]["blob"])   # the bytes are gone from the store
    run, got = use(h, t["template"])
    said = " ".join(got["gaps"])
    assert "Lost file: its file is not there" in said and "made without one" in said
    assert "Broken template: its file could not be made a .docx" in said and "not a Word, Excel or PowerPoint file" in said
    assert h.engine.run(run["id"])["status"] == "completed"
    made = tree_of(h, got["package"])
    assert "file" not in made[("Volume 2", "Lost file")]
    # a damaged template is not made as it is either: the dms.template-file check refuses its file, in words
    assert ("Volume 2", "Broken template") not in made and "The document Broken template was not made" in said
    assert got["documents"] == 6
    assert read(h, got["package"])["gaps"] == "\n".join(got["gaps"])   # on the package, in words
    # limits: a few documents, one level, a few bytes
    mod = lib(h)
    monkeypatch.setattr(mod, "MAX_FILES", 3)
    _, g2 = use(h, t["template"], "Few")
    assert g2["documents"] == 3 and any("Only 3 documents are made at a time" in g for g in g2["gaps"])
    monkeypatch.setattr(mod, "MAX_FILES", 500)
    monkeypatch.setattr(mod, "MAX_DEPTH", 1)
    _, g3 = use(h, t["template"], "Shallow")
    assert any("deeper than 1 levels" in g for g in g3["gaps"]) and ("Volume 1", "Annexes") not in tree_of(h, g3["package"])
    monkeypatch.setattr(mod, "MAX_DEPTH", 8)
    monkeypatch.setattr(mod, "MAX_BYTES", 600)
    _, g4 = use(h, t["template"], "Small")
    assert any("MB together" in g for g in g4["gaps"]) and g4["documents"] < 7


def test_the_gaps_are_also_a_comment_on_what_it_was_made_in(dms):
    from nova.live import live_of
    h = dms
    t = proposal_template(h)
    lost = doc(h, "sam", "Lost file", t["vol2"], ("Lost.pdf", pdf("gone")))
    release(h, t["template"])
    h.db.delete_file(read(h, ref(lost))["file"]["blob"])
    _, got = use(h, t["template"])
    said = [c["body"] if "body" in c else str(c) for c in live_of(h).comments(M(h, "sam"), got["package"])]
    assert said and "Left out when it was made" in said[0] and "Lost file: its file is not there" in said[0]
    assert not re.search(r"\bcop(y|ies)\b", said[0], re.I)


def test_no_document_number_is_made_and_the_template_s_own_numbers_are_not_carried(dms):
    h = dms
    t = proposal_template(h)
    numbered = doc(h, "sam", "Numbered", t["vol1"], number="FRM-7")
    release(h, t["template"])
    _, got = use(h, t["template"])
    made = tree_of(h, got["package"])
    assert made[("Volume 1", "Numbered")] and all(not r.get("number") for r in made.values())
    assert read(h, ref(numbered))["number"] == "FRM-7"


def test_what_is_made_says_copy_only_of_its_first_version_and_where_it_was_copied_from(dms, monkeypatch):
    h = dms
    t = proposal_template(h)
    broken = doc(h, "sam", "Broken", t["vol2"], ("Broken.xltx", office("xltx", "broken")))
    release(h, t["template"])
    unreadable(h, monkeypatch, ref(broken))
    _, got = use(h, t["template"])
    texts = list(got["gaps"]) + [got["summary"]] + [r.get("change_summary", "") for r in tree_of(h, got["package"]).values()]
    here = Path(packmod.MODULES_DIR) / "dms"

    def strings(node):
        if isinstance(node, dict):
            for k, v in node.items():
                if k != "remark":
                    yield from strings(v)
        elif isinstance(node, list):
            for v in node:
                yield from strings(v)
        elif isinstance(node, str):
            yield node
    for name in ("types/Template.json", "types/DocumentPackage.json", "workflows/dms-template.json", "workflows/dms-package.json",
                 "workflows/dms-use-template.json", "workflows/dms-folder-to-template.json"):
        texts += list(strings(json.loads((here / name).read_text())))
    for name in ("types/Document.json", "types/DocumentFolder.json"):
        data = json.loads((here / name).read_text())
        texts += [f.get(k, "") for f in data["field"] if f["name"].startswith("made_from")
                  for k in ("label", "help")]
    texts.append(h.package_words(M(h, "sam"), t["cover"], read(h, t["cover"]), h.record_type("Document")) or "")
    said = {"First version, made as a copy.", "Revision it was copied from"}
    assert len(texts) > 40 and not [x for x in texts if x not in said and re.search(r"\bcop(y|ies|ied|ying)\b", x, re.I)]


def test_nothing_is_made_from_a_withdrawn_template_though_it_was_released(dms):
    h = dms
    t = released(h)
    assert lib(h).released_revision(h, M(h, "sam"), t["template"])[0]
    h.update_record(M(h, "sam"), t["template"], {"status": "retiring", "withdrawn_because": "No longer used"})
    decide(h, t["template"], "withdraw", "amara", step="retire")
    got, why = lib(h).released_revision(h, M(h, "sam"), t["template"])
    assert got is None and why.endswith("is withdrawn: nothing is made from it."), why
    # pulled back, it is written again: the revision that was withdrawn is in use for nobody, until it is released once more
    with pytest.raises(Invalid, match="Say why it is opened again"):
        h.update_record(M(h, "sam"), t["template"], {"status": "draft"})
    h.move_record(M(h, "sam"), t["template"], "draft", comment="It is still asked for", assign={"dms-template/revise": "sam"})
    run = h.db.runs.find_one({"record": t["template"], "workflow_id": "dms-template", "status": "running"})
    assert read(h, t["template"])["status"] == "draft"
    assert [(i["step_id"], i["assignee"]) for i in h.db.items.find({"run_id": run["id"], "status": "open", "kind": "task"})] == [("revise", "sam")]
    got, why = lib(h).released_revision(h, M(h, "sam"), t["template"])
    assert got is None and why.endswith("it is made from once it is released."), why
    assert h.in_use_version(M(h, "sam"), t["template"]) is None and not h.in_force_rows([h.records.read(*t["template"].split("/"))])
    assert not [r for r in h.revisions(M(h, "sam"), t["template"]) if r["state"] == "in_force"]
    release(h, t["template"])
    got, why = lib(h).released_revision(h, M(h, "sam"), t["template"])
    assert got and got["revision"] == 2, why
