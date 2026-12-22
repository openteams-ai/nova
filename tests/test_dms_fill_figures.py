"""Agents fill figures (dms 69): dms.fill-template and dms.fill-document take ``figures`` ({tag: {kind, source, caption?}}), draw each
source (lib/figures.py, its checks unchanged), put it in the Word picture control with that tag and keep the source on the document, so
a fill that gives the tag again redraws it. A refused source refuses the whole fill and writes nothing. Invented data, on the neutral
test organization; no Collabora is set up for the drawing (the SVG alone goes in), and the fake one only fills text."""
import io
import json
import re
import shutil
import zipfile
from pathlib import Path

import pytest

from conftest import M
from nova import pack as packmod
from nova.integrations import collabora as cool
from test_dms_templates import dms, docx, document_xml, fake, para, release as release_template, sdt, tree  # noqa: F401 - fixtures

ROOT = Path(__file__).resolve().parents[1]
SQUARE = '<svg xmlns="http://www.w3.org/2000/svg" width="120" height="60"><rect width="120" height="60" fill="#369"/><text x="4" y="30">{}</text></svg>'
GANTT = {"type": "gantt", "title": "{}", "tasks": [{"name": "Design", "start": 1, "end": 3}, {"name": "Build", "start": 3, "end": 6}]}


def lib(hub):
    return next(m for m in hub.pack.modules if m.id == "dms").module.lib


def brief() -> bytes:
    return docx(para("Theme: ", sdt(1, "theme", "Theme")), para(sdt(2, "fig_plan", "Plan", "picture", "Insert the plan")),
                para("Figure 1. The plan."), para(sdt(3, "fig_schedule", "Schedule", "picture", "Insert the schedule")))


def draft(hub, data: bytes | None = None) -> str:
    from dmstree import doc, space
    made = doc(hub, "sam", "Project brief (invented)", space(hub, "Work"), ("Brief.docx", data or brief()))
    return f"Document/{made['id']}"


def fill(hub, ref: str, **params):
    run = {"id": "r", "record": ref, "workflow_id": "w", "version": 1, "title": "t"}
    return lib(hub).templates.act_fill_document(hub.engine, run, None, params, hub.engine.automation_actor(run))


def rec(hub, ref: str) -> dict:
    return hub.records.read(*ref.split("/", 1))


def parts(hub, ref: str) -> zipfile.ZipFile:
    data, _ = hub.read_file(M(hub, "sam"), ref, rec(hub, ref)["file"]["blob"])
    return zipfile.ZipFile(io.BytesIO(data))


def svgs(z: zipfile.ZipFile) -> list[str]:
    return [z.read(n).decode() for n in z.namelist() if n.startswith("word/media/") and n.endswith(".svg")]


def controls(hub, ref: str) -> dict:
    wc = lib(hub).word_controls
    return {c.tag: c for c in wc.scan(parts(hub, ref).read("word/document.xml").decode())}


def test_a_fill_with_figures_draws_each_into_its_picture_field_and_keeps_the_sources(tree, fake):
    hub = tree
    fake()
    ref = draft(hub)
    got = fill(hub, ref, values={"theme": "Moving the depot"},
               figures={"fig_plan": {"kind": "svg", "source": SQUARE.format("plan-one"), "caption": "The plan"},
                        "fig_schedule": {"kind": "chart", "source": GANTT | {"title": "Schedule one"}}})
    assert got["left"] == [] and "drew figures fig_plan, fig_schedule" in got["summary"]
    assert any("drew figures fig_plan, fig_schedule" in str(h) for h in hub.record_history(M(hub, "sam"), ref))   # and the document's history says so
    z = parts(hub, ref)
    assert len(svgs(z)) == 2 and any("plan-one" in s for s in svgs(z)) and any("Schedule one" in s for s in svgs(z))
    xml = z.read("word/document.xml").decode()
    for tag in ("fig_plan", "fig_schedule"):
        c = controls(hub, ref)[tag]
        assert "showingPlcHdr" not in c.props and "<w:drawing" in xml[c.inner[0]:c.inner[1]]   # the control holds the figure now
    assert "Figure 1. The plan." in xml                                                         # the template's own caption stays
    now = rec(hub, ref)
    kept = {f["tag"]: f for f in json.loads(now["figures"])}
    assert kept["fig_plan"] == {"tag": "fig_plan", "kind": "svg", "source": SQUARE.format("plan-one"), "caption": "The plan"}
    assert kept["fig_schedule"]["kind"] == "chart" and json.loads(kept["fig_schedule"]["source"])["title"] == "Schedule one"
    assert not lib(hub).package_fields.has_unfilled(hub, now)                                  # the picture fields no longer show their placeholders
    assert "Moving the depot" in document_xml(hub.read_file(M(hub, "sam"), ref, now["file"]["blob"])[0])


def test_figures_alone_fill_a_document_and_a_dot_figure_is_drawn_by_graphviz(tree, fake):
    if not shutil.which("dot"):
        import os
        if os.environ.get("CI"):
            pytest.fail("Graphviz's dot is missing on CI", pytrace=False)
        pytest.skip("Graphviz's dot is not installed here")
    hub = tree
    fake()
    ref = draft(hub)
    fill(hub, ref, figures={"fig_plan": {"kind": "dot", "source": 'digraph { rankdir=LR; sensor -> "edge box" -> archive }'}})
    (svg,) = svgs(parts(hub, ref))
    assert "edge box" in svg and "<script" not in svg
    assert [f["tag"] for f in json.loads(rec(hub, ref)["figures"])] == ["fig_plan"]
    assert lib(hub).package_fields.has_unfilled(hub, rec(hub, ref))   # theme and the schedule are still to fill


def test_a_figure_filled_into_a_new_document_from_a_template_keeps_its_source_there(dms, fake):
    hub = dms
    fake()
    tpl = release_template(hub, "Brief template (invented)", brief())
    sam = M(hub, "sam")
    run = {"id": "r", "record": tpl, "workflow_id": "w", "version": 1, "title": "t"}
    got = lib(hub).templates.act_fill(hub.engine, run, None, {"template": tpl, "title": "Depot brief (invented)", "keeper": "sam",
                                                                 "values": {"theme": "Depot"},
                                                                 "figures": json.dumps({"fig_schedule": {"kind": "chart", "source": json.dumps(GANTT | {"title": "From template"})}})},
                                      hub.engine.automation_actor(run))
    assert "drew figure fig_schedule" in got["summary"]
    made = rec(hub, got["reference"])
    data, _ = hub.read_file(sam, got["reference"], made["file"]["blob"])
    z = zipfile.ZipFile(io.BytesIO(data))
    assert any("From template" in z.read(n).decode() for n in z.namelist() if n.endswith(".svg"))
    assert json.loads(made["figures"])[0]["tag"] == "fig_schedule" and made["made_from"]


REFUSED = [
    ("an unknown kind", {"fig_plan": {"kind": "photo", "source": "x"}}, "Figure fig_plan: A figure's kind must be one of dot, chart, svg"),
    ("a tag the document does not have", {"fig_nowhere": {"kind": "svg", "source": SQUARE.format("x")}}, "Figure fig_nowhere: the document has no control tagged 'fig_nowhere'"),
    ("a tag that is a text field", {"theme": {"kind": "svg", "source": SQUARE.format("x")}}, "Figure theme: the control tagged 'theme' is a"),
    ("an SVG that declares an entity", {"fig_plan": {"kind": "svg", "source": '<!DOCTYPE svg [<!ENTITY a "b">]><svg xmlns="http://www.w3.org/2000/svg"/>'}}, "Figure fig_plan:"),
    ("an SVG over the size limit", {"fig_plan": {"kind": "svg", "source": SQUARE.format("x" * 2_100_000)}}, "Figure fig_plan:"),
    ("a DOT that reads a file", {"fig_plan": {"kind": "dot", "source": 'digraph { a [image="/etc/hostname"] }'}}, "Figure fig_plan:"),
    ("a chart that cannot be drawn", {"fig_schedule": {"kind": "chart", "source": {"type": "gantt", "tasks": []}}}, "Figure fig_schedule: A Gantt chart needs"),
    ("a figure that is not an object", {"fig_plan": "digraph {}"}, "Figure fig_plan: give {kind, source, caption}"),
]


@pytest.mark.parametrize("why,figures,words", REFUSED, ids=[r[0] for r in REFUSED])
def test_a_refused_source_refuses_the_whole_fill_in_words_and_writes_nothing(tree, fake, why, figures, words):
    hub = tree
    fake()
    ref = draft(hub)
    before = rec(hub, ref)
    good = {"fig_schedule": {"kind": "chart", "source": GANTT | {"title": "Good one"}}} if "fig_schedule" not in figures else {}
    with pytest.raises(ValueError) as e:
        fill(hub, ref, values={"theme": "Depot"}, figures={**good, **figures})
    assert words in str(e.value)
    after = rec(hub, ref)
    assert after["file"]["blob"] == before["file"]["blob"] and not after.get("figures")     # the good figure beside it was not written either


def test_figures_that_are_not_a_json_object_are_refused_in_words(tree, fake):
    hub = tree
    fake()
    ref = draft(hub)
    with pytest.raises(ValueError, match="The figures are a JSON object keyed by each picture field's tag"):
        fill(hub, ref, figures="not json at all")
    with pytest.raises(ValueError, match="not a list"):
        fill(hub, ref, figures="[1]")


def test_a_revision_gives_the_tag_again_and_the_figure_is_redrawn_from_the_new_source(tree, fake):
    hub = tree
    fake()
    ref = draft(hub)
    fill(hub, ref, figures={"fig_plan": {"kind": "svg", "source": SQUARE.format("first draft")}})
    v1 = rec(hub, ref)
    fill(hub, ref, figures={"fig_plan": {"kind": "svg", "source": SQUARE.format("second draft")}, "fig_schedule": {"kind": "chart", "source": GANTT | {"title": "Later"}}})
    v2 = rec(hub, ref)
    assert v2["file"]["blob"] != v1["file"]["blob"]
    kept = json.loads(v2["figures"])
    assert [f["tag"] for f in kept] == ["fig_plan", "fig_schedule"] and "second draft" in kept[0]["source"]   # one source for a tag, the latest
    z = parts(hub, ref)
    xml = z.read("word/document.xml").decode()
    c = controls(hub, ref)["fig_plan"]
    used = re.search(r'r:embed="([^"]+)"', xml[c.inner[0]:c.inner[1]]) or re.search(r'asvg:svgBlip r:embed="([^"]+)"', xml[c.inner[0]:c.inner[1]])
    assert used
    rels = z.read("word/_rels/document.xml.rels").decode()
    shown = [z.read("word/" + t).decode() for i, t in re.findall(r'Id="(rId\d+)"[^>]*Target="([^"]+\.svg)"', rels) if i in xml[c.inner[0]:c.inner[1]]]
    assert shown and all("second draft" in s and "first draft" not in s for s in shown)       # the control now draws the new source
