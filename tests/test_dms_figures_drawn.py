"""Whoever approves a document, or a package of them, is told which figures Nova drew for the revision they decide on, above the
decision: read from the file as it is and from the file last released, with nothing kept on a record. And a revision draws a figure
again from the source its file kept. Invented documents; the drawing needs no Collabora (the SVG alone goes in)."""
from conftest import M, item_for
from dmstree import decide, doc, package, ref, space
from test_dms_fill_figures import GANTT, alone, brief, caption, data_of, draft, fill, figure_under, lib, rich, svg_fig, svgs, xml_of
from test_dms_templates import docx, fake, para, tree  # noqa: F401 - fixtures
from test_module_workflows import open_run
from test_web import call, server, token  # noqa: F401 - server is a fixture

CHART = {"kind": "chart", "source": GANTT | {"title": "Plan"}, "caption": "The schedule"}


def told(hub, who: str, ref_: str, workflow: str = "dms-document") -> list[str]:
    """What the approval of ``ref_`` tells ``who`` above the decision."""
    return hub.engine.warnings(M(hub, who), open_run(hub, workflow, ref_), hub.workflow(workflow)[0].step("approve"))


def send(hub, ref_: str, who: str = "sam") -> str:
    hub.update_record(M(hub, who), ref_, {"status": "review"})
    return ref_


def approve(hub, ref_: str) -> None:
    decide(hub, ref_, "approve", "amara", workflow="dms-document")


def words_only() -> bytes:
    """A brief whose fields all hold words, so nothing is left to fill."""
    return docx(para(alone(2, "approach", "By road.", guidance=False)), rich(3, "schedule", "Six weeks.", guidance=False), para("The end."))


def revise(hub, ref_: str) -> None:
    hub.move_record(M(hub, "rana"), ref_, "draft", {"revision_reason": "Change the plan"}, assign={"dms-document/revise": "sam"})


def test_the_approval_says_each_figure_drawn_by_its_caption_what_it_is_and_its_field(tree, fake):
    """Undo: leave the figures out of what the approval is told, and this fails."""
    hub = tree
    fake()
    ref_ = draft(hub, words_only())
    fill(hub, ref_, figures={"approach": svg_fig("one", "The route"), "schedule": CHART})
    send(hub, ref_)
    assert told(hub, "amara", ref_) == [
        "Nova drew 2 figures in it for this revision. Look at each in the document before you decide:",
        "Figure 1. The route (a drawing under Approach)", "Figure 2. The schedule (a chart under Schedule)"]


def test_the_next_revision_says_only_the_figures_drawn_for_it_and_which_were_drawn_again(tree, fake):
    """Undo: list every figure of the file, or compare with nothing, and the figure already approved is listed again."""
    hub = tree
    fake()
    ref_ = draft(hub, words_only())
    fill(hub, ref_, figures={"approach": svg_fig("one", "The route")})
    send(hub, ref_)
    approve(hub, ref_)
    revise(hub, ref_)
    fill(hub, ref_, figures={"schedule": CHART})
    send(hub, ref_)
    assert told(hub, "amara", ref_)[1:] == ["Figure 2. The schedule (a chart under Schedule)"]
    decide(hub, ref_, "return", "amara", "Draw it too.", workflow="dms-document")
    fill(hub, ref_, figures={"approach": svg_fig("two", "The new route")})
    send(hub, ref_, "rana")   # returned, it is with whoever opened the revision
    assert told(hub, "amara", ref_)[1:] == ["Figure 1. The new route (a drawing under Approach, drawn again)",
                                            "Figure 2. The schedule (a chart under Schedule)"]
    approve(hub, ref_)
    revise(hub, ref_)
    fill(hub, ref_, values={"schedule": "Eight weeks."})                   # words only: its figure goes, the other is the one approved
    send(hub, ref_)
    assert told(hub, "amara", ref_) == []


def test_a_caption_a_person_changed_is_said_as_it_reads_and_a_picture_they_deleted_is_not(tree, fake):
    """Undo: say the words of the source kept in the file, or list what it keeps, and this fails."""
    hub = tree
    fake()
    ref_ = draft(hub, words_only())
    fill(hub, ref_, figures={"approach": svg_fig("one", "The route"), "schedule": svg_fig("two", "The weeks")})
    data = data_of(hub, ref_)
    gone, said = figure_under(hub, data, "approach")
    xml = xml_of(data).replace(gone + said, "").replace("The weeks", "Weeks &amp; days")
    changed = lib(hub).office_flip.rewrite(data, {"word/document.xml": xml.encode()})
    hub.update_record(M(hub, "sam"), ref_, {"file": hub.add_file(M(hub, "sam"), "Document", changed, "Brief.docx", "application/zip")})
    assert [f["tag"] for f in lib(hub).word_figures.drawn(changed)] == ["schedule"]
    assert told(hub, "amara", send(hub, ref_))[1:] == ["Figure 2. Weeks & days (a drawing under Schedule)"]
    bare = lib(hub).office_flip.rewrite(changed, {"word/document.xml": xml.replace(figure_under(hub, changed, "schedule")[1], "").encode()})
    assert [f["caption"] for f in lib(hub).word_figures.drawn(bare)] == [""]


def test_it_comes_after_what_is_still_to_fill_and_is_empty_when_none_was_drawn(tree, fake):
    hub = tree
    fake()
    ref_ = draft(hub, brief())
    send(hub, ref_)
    (only,) = told(hub, "amara", ref_)
    assert "still has fields to fill" in only
    decide(hub, ref_, "return", "amara", "Draw it too.", workflow="dms-document")
    fill(hub, ref_, figures={"approach": svg_fig("one", "The route")})
    send(hub, ref_)
    left, head, line = told(hub, "amara", ref_)
    assert left == only and head.startswith("Nova drew 1 figure in it") and line.startswith("Figure 1. The route")


def test_a_package_s_approval_names_the_document_of_each_figure_and_none_the_member_may_not_read(tree, fake, monkeypatch):
    """Undo: do not ask who may read the document, and its caption is told to someone it is kept from."""
    hub = tree
    fake()
    pkg = ref(package(hub, "Plan pack (invented)", space(hub, "Work")))
    one = ref(doc(hub, "sam", "Route plan (invented)", pkg, ("Route.docx", words_only())))
    two = ref(doc(hub, "sam", "Quiet note (invented)", pkg, ("Note.docx", words_only())))
    fill(hub, one, figures={"approach": svg_fig("one", "The route")})
    send(hub, pkg)
    head, line = told(hub, "amara", pkg, "dms-package")
    assert head == "Nova drew 1 figure in its documents for this revision. Look at it in its document before you decide:"
    assert line == f"{hub.key_of(one)} Route plan (invented): Figure 1. The route (a drawing under Approach)" and hub.key_of(two) not in line
    run = {"id": "r", "workflow_id": "an-edge", "version": 1, "title": "An edge", "record": pkg, "started_by": "sam"}
    alone_ = hub.pack.providers["dms-figures-drawn"]
    assert alone_(hub.engine, run, None, M(hub, "amara")) == [head, line]          # those lines alone, for a workflow of one's own
    assert alone_(hub.engine, {**run, "record": None}, None, M(hub, "amara")) == []
    monkeypatch.setattr(lib(hub).folders, "may_read_record", lambda hub_, member, ref_, rec: ref_ != one)
    assert told(hub, "amara", pkg, "dms-package") == []


def test_the_decision_s_dialog_shows_them_above_the_decision(tree, fake, server):  # noqa: F811
    hub = tree
    fake()
    ref_ = draft(hub, words_only())
    fill(hub, ref_, figures={"approach": svg_fig("one", "The route")})
    send(hub, ref_)
    item = item_for(hub, open_run(hub, "dms-document", ref_), "approve")
    code, page = call(server, "GET", f"/items/{item}/decide?outcome=approve", token(hub, "amara"))
    assert code == 200 and "Figure 1. The route (a drawing under Approach)" in page


def test_a_revision_draws_a_figure_again_from_the_source_its_file_kept(tree, fake):
    """Undo: do not give back the source and there is nothing to change but the picture."""
    hub = tree
    fake()
    ref_ = draft(hub, words_only())
    fill(hub, ref_, figures={"approach": svg_fig("one", "The route"), "schedule": CHART})
    send(hub, ref_)
    approve(hub, ref_)
    revise(hub, ref_)
    run = {"id": "r", "record": ref_, "workflow_id": "w", "version": 1, "title": "t"}
    fields = lambda: lib(hub).templates.act_document_fields(hub.engine, run, None, {}, None)   # noqa: E731
    held = fields()["figures"]
    assert set(held) == {"approach", "schedule"} and held["approach"] == svg_fig("one", "The route")
    new = {**held["approach"], "source": held["approach"]["source"].replace(">one<", ">two<")}
    fill(hub, ref_, figures={"approach": new})
    data = data_of(hub, ref_)
    assert fields()["figures"] == {**held, "approach": new} and caption(hub, data, "approach") == "Figure 1. The route"
    assert len(svgs(data)) == 2 and sum(">two<" in s for s in svgs(data)) == 1 and not any(">one<" in s for s in svgs(data))
    fill(hub, ref_, values={"approach": "By rail.", "schedule": "Nine weeks."})
    assert "figures" not in fields()
