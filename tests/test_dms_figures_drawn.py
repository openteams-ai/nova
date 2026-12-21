"""The approval lists the figures drawn in this revision (dms 74): a fill that draws a figure records its tag, kind and caption on the
document (``figures_drawn``); the provider ``dms-figures-drawn``, a context of the approval of a document and of a package, lists them;
releasing clears them. Invented documents; the drawing needs no Collabora (the SVG alone goes in)."""
import json

from conftest import M, item_for
from dmstree import decide, doc, package, read, ref, space, status
from test_dms_fill_figures import brief, draft, fill, rec, SQUARE  # noqa: F401 - draft is built on the tree fixture
from test_dms_templates import docx, fake, para, sdt, tree  # noqa: F401 - fixtures
from test_module_workflows import open_run

LISTED = "Figures drawn in this revision"


def given(hub, who: str, ref_: str, wf: str) -> dict:
    """What the approval of ``ref_`` shows ``who``, from its context: the data the dialog reads."""
    return hub.engine.context(M(hub, who), item_for(hub, open_run(hub, wf, ref_), "approve"))["context"].get("provider:dms-figures-drawn")


def test_a_fill_records_each_figure_it_drew_and_the_approval_lists_them_by_tag_kind_and_caption(tree, fake):
    """Undo: do not write figures_drawn in act_fill_document, or leave the provider out of the approve step's context, and this fails."""
    h = tree
    fake()
    d = draft(h)
    fill(h, d, figures={"fig_plan": {"kind": "svg", "source": SQUARE.format("one"), "caption": "The plan"},
                        "fig_schedule": {"kind": "chart", "source": {"type": "gantt", "title": "S", "tasks": [{"name": "A", "start": 1, "end": 2}]}}})
    assert json.loads(rec(h, d)["figures_drawn"]) == [{"tag": "fig_plan", "kind": "svg", "caption": "The plan"},
                                                     {"tag": "fig_schedule", "kind": "chart"}]
    h.update_record(M(h, "sam"), d, {"status": "review"})
    assert given(h, "amara", d, "dms-document") == {LISTED: ["fig_plan (svg): The plan", "fig_schedule (chart)"]}


def test_a_figure_drawn_again_in_the_same_revision_is_listed_once_and_one_drawn_later_is_added(tree, fake):
    """Undo: append instead of replacing by tag and the figure is listed twice."""
    h = tree
    fake()
    d = draft(h)
    fill(h, d, figures={"fig_plan": {"kind": "svg", "source": SQUARE.format("one"), "caption": "First"}})
    fill(h, d, figures={"fig_plan": {"kind": "svg", "source": SQUARE.format("two"), "caption": "Second"},
                        "fig_schedule": {"kind": "svg", "source": SQUARE.format("three")}})
    assert [(f["tag"], f.get("caption")) for f in json.loads(rec(h, d)["figures_drawn"])] == [("fig_plan", "Second"), ("fig_schedule", None)]


def test_releasing_clears_the_figures_drawn_so_the_next_revision_lists_only_its_own(tree, fake):
    """Undo: leave figures_drawn out of the approve edge's publish write and this fails."""
    h = tree
    fake()
    d = draft(h)
    fill(h, d, figures={"fig_plan": {"kind": "svg", "source": SQUARE.format("one")}})
    h.update_record(M(h, "sam"), d, {"status": "review"})
    decide(h, d, "approve", "amara", workflow="dms-document")
    assert status(h, d) == "released" and rec(h, d)["figures_drawn"] == ""
    h.move_record(M(h, "rana"), d, "draft", {"revision_reason": "Change the plan"}, assign={"dms-document/revise": "sam"})
    fill(h, d, figures={"fig_schedule": {"kind": "svg", "source": SQUARE.format("two")}})
    h.move_record(M(h, "sam"), d, "review", {"change_summary": "New schedule"})
    assert given(h, "amara", d, "dms-document") == {LISTED: ["fig_schedule (svg)"]}


def test_nothing_is_listed_when_no_figure_was_drawn(tree):
    """Undo: list an empty figures_drawn as a line and this fails."""
    h = tree
    d = draft(h)
    h.update_record(M(h, "sam"), d, {"status": "review"})
    assert not rec(h, d).get("figures_drawn") and given(h, "amara", d, "dms-document") == {}


def test_a_packages_approval_lists_each_document_s_figures_by_its_name_and_releasing_the_package_clears_them(tree, fake):
    """Undo: leave figures_drawn out of pack.publish, or the provider out of the package's approve step, and this fails."""
    h = tree
    fake()
    pkg = package(h, "Plan pack (invented)", space(h, "Work"))
    drawn = ref(doc(h, "sam", "Plan brief (invented)", pkg, ("Brief.docx", brief())))
    quiet = ref(doc(h, "sam", "Cover note (invented)", pkg, ("Note.docx", docx(para("Note: ", sdt(1, "note", "Note"))))))
    fill(h, drawn, figures={"fig_plan": {"kind": "svg", "source": SQUARE.format("one"), "caption": "The plan"}})
    h.update_record(M(h, "sam"), ref(pkg), {"status": "review"})
    listed = given(h, "amara", ref(pkg), "dms-package")
    assert list(listed.values()) == [["fig_plan (svg): The plan"]] and "Plan brief" in next(iter(listed)) and quiet not in str(listed)
    decide(h, ref(pkg), "approve", "amara", workflow="dms-package")
    assert status(h, ref(pkg)) == "released" and rec(h, drawn)["figures_drawn"] == ""
