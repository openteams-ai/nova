"""Package limits (dms 58): a document package may say how much its documents may hold (``limits``: words in a field or under
a heading, pages of a document, the font, its size and the margins). It is not sent for review, approved or released while a
document is over one, and the refusal names each document and field or heading. The pages come from a PDF the office editor
makes: here a stand-in makes one of a known number of pages. Every file is a few invented bytes built in code."""
import io

import pytest

from conftest import M, snapshot_onto
from dmstree import build_dms, doc, package, read, ref, space, status
from nova.hub import Invalid
from test_dms_required_fields import bid_template, dlib, send
from test_dms_templates import PLACEHOLDER, docx, para, sdt


@pytest.fixture
def dms(hub):
    snapshot_onto(hub, "dmstree:dms", build_dms, modules=["dms"])
    return hub


def filled(tag: str, alias: str, words: str) -> str:
    return (f'<w:sdt><w:sdtPr><w:alias w:val="{alias}"/><w:tag w:val="{tag}"/><w:id w:val="9"/><w:text/></w:sdtPr>'
            f'<w:sdtContent><w:r><w:t>{words}</w:t></w:r></w:sdtContent></w:sdt>')


def heading(text: str, level: int = 1) -> str:
    return f'<w:p><w:pPr><w:pStyle w:val="Heading{level}"/></w:pPr><w:r><w:t>{text}</w:t></w:r></w:p>'


def run(text: str, font: str | None = None, half: int | None = None) -> str:
    rpr = (f'<w:rFonts w:ascii="{font}"/>' if font else "") + (f'<w:sz w:val="{half}"/>' if half else "")
    return f"<w:p><w:r>{f'<w:rPr>{rpr}</w:rPr>' if rpr else ''}<w:t>{text}</w:t></w:r></w:p>"


def margins(inches: float) -> str:
    t = int(inches * 1440)
    return f'<w:sectPr><w:pgMar w:top="{t}" w:right="{t}" w:bottom="{t}" w:left="{t}"/></w:sectPr>'


STYLES = ('<?xml version="1.0"?><w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
          '<w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="{font}"/><w:sz w:val="{half}"/></w:rPr></w:rPrDefault></w:docDefaults>'
          '</w:styles>')


def pkg_with(h, limits: dict, *files: tuple[str, bytes]) -> str:
    p = package(h, "Bid", space(h, "Work"), "sam")
    for title, raw in files:
        doc(h, "sam", title, p, (f"{title}.docx", raw))
    rec = read(h, ref(p))
    h.records.update("DocumentPackage", rec["id"], {**rec, "limits": limits})
    return ref(p)


def refused(h, pkg: str) -> str:
    with pytest.raises(Invalid) as e:
        send(h, pkg)
    assert status(h, pkg) == "drafting"
    return " ".join([str(e.value), *getattr(e.value, "problems", [])])


def words(n: int) -> str:
    return " ".join(["word"] * n)


def test_a_field_over_its_words_is_refused_by_title_and_goes_once_cut(dms):
    h = dms
    pkg = pkg_with(h, {"fields": {"summary": 5}}, ("Plan", docx(para("Summary: ", filled("summary", "Summary", words(8))),
                                                               para("Other: ", filled("other", "Other", words(50))),
                                                               para("Todo: ", sdt(2, "todo", "Todo")))))
    said = refused(h, pkg)
    assert "over its limits" in said and "Summary in " in said and "has 8 words, 3 more than the 5" in said
    assert "Plan" in said and "Other" not in said and "Todo" not in said          # an unfilled field is not counted
    doc_rec = next(d for _, d in dlib(h).package_fields.package_documents(h, pkg))
    h.update_record(M(h, "sam"), ref(doc_rec), {**doc_rec, "file": h.add_file(
        M(h, "sam"), "Document", docx(para("Summary: ", filled("summary", "Summary", words(5)))), "Plan.docx",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document")})
    send(h, pkg)
    assert status(h, pkg) == "review"


def test_the_words_under_a_heading_are_counted_to_the_next_heading_of_the_same_or_higher_level(dms):
    h = dms
    body = (heading("I. Technical Approach") + para(words(6)) + heading("1.1 Detail", 2) + para(words(6)) + para(filled("x", "X", words(3)))
            + heading("II. Schedule") + para(words(40)))
    pkg = pkg_with(h, {"sections": {"technical  approach": 12}}, ("Plan", docx(body)))
    said = refused(h, pkg)
    assert "The section I. Technical Approach in " in said and "has 15 words, 3 more than the 12" in said and "Schedule" not in said
    wc = dlib(h).package_fields.section_words(docx(body))
    assert wc["detail"][1] == 9 and wc["schedule"][1] == 40


def test_pages_over_are_refused_and_collabora_absent_is_a_note_only(dms, monkeypatch):
    from pypdf import PdfWriter

    from nova.integrations import convert as converter
    h = dms
    pkg = pkg_with(h, {"pages": {"plan": 3}}, ("Plan", docx(para("Words"))))
    for var in ("NOVA_COLLABORA_URL", "NOVA_COLLABORA_CONVERT_URL", "NOVA_COLLABORA_DISCOVERY_URL"):
        monkeypatch.delenv(var, raising=False)
    problems, notes = dlib(h).package_fields.limit_problems(h, read(h, pkg), M(h, "sam"))
    assert problems == [] and len(notes) == 1 and notes[0].startswith("pages not checked: ")
    send(h, pkg)                                                       # nothing refused for pages that could not be counted
    assert status(h, pkg) == "review"

    def pdf_of(n: int):
        def convert(data, ext, to, url=None, timeout=None):
            w = PdfWriter()
            for _ in range(n):
                w.add_blank_page(width=612, height=792)
            b = io.BytesIO()
            w.write(b)
            return b.getvalue()
        return convert
    monkeypatch.setattr(converter, "convert_url", lambda: "http://office.invalid")
    pkg2 = pkg_with(h, {"pages": {"Plan": 3}}, ("Plan", docx(para("Words"))))
    monkeypatch.setattr(converter, "convert", pdf_of(5))
    said = refused(h, pkg2)
    assert "is 5 pages, 2 more than the 3" in said and " Plan " in said + " "
    monkeypatch.setattr(converter, "convert", pdf_of(3))
    send(h, pkg2)
    assert status(h, pkg2) == "review"
    monkeypatch.setattr(converter, "convert", lambda *a, **k: None)     # a conversion that fails: a note, not a refusal
    assert dlib(h).package_fields.limit_problems(h, read(h, pkg2))[0] == []


FMT = {"font": "Times New Roman", "size": 12, "margins_in": 1}
GOOD = dict(extra={"word/styles.xml": STYLES.format(font="Times New Roman", half=24)})


def test_wrong_font_size_and_narrow_margins_are_each_refused_and_a_compliant_file_passes(dms):
    h = dms
    ok = docx(run("Fine", "Times New Roman", 24), para("Plain"), margins(1), **GOOD)
    pkg = pkg_with(h, {"format": FMT}, ("Plan", ok))
    assert dlib(h).package_fields.limit_problems(h, read(h, pkg)) == ([], [])
    for bad, expect in ((docx(run("Odd", "Arial"), margins(1), **GOOD), "1 run of text in Arial, not Times New Roman"),
                        (docx(run("Small", None, 20), margins(1), **GOOD), "1 run of text at 10 point, smaller than the 12 point minimum"),
                        (docx(run("Fine"), margins(0.5), **GOOD), "margins narrower than 1 inch (top 0.50 inch"),
                        (docx(run("Fine"), margins(1), extra={"word/styles.xml": STYLES.format(font="Arial", half=24)}),
                         "is set in Arial, not Times New Roman"),
                        (docx(run("Fine"), margins(1), extra={"word/styles.xml": STYLES.format(font="Times New Roman", half=22)}),
                         "is set at 11 point, smaller than the 12 point minimum")):
        pkg = pkg_with(h, {"format": FMT}, ("Plan", bad))
        said = refused(h, pkg)
        assert expect in said and " Plan " in said + " ", (expect, said)
    send(h, pkg_with(h, {"format": FMT}, ("Plan", ok)))


def test_size_is_a_minimum_and_size_max_a_maximum_in_half_points(dms):
    h = dms
    pf = dlib(h).package_fields
    styles = lambda half: {"word/styles.xml": STYLES.format(font="Arial", half=half)}   # noqa: E731
    low = {"format": {"size": 10}}
    for ok in (docx(run("Big", None, 22), extra=styles(22)), docx(run("Exact", None, 20), extra=styles(20)),
               docx(run("Half", None, 21), extra=styles(24))):
        assert pf.limit_problems(h, read(h, pkg_with(h, low, ("Plan", ok)))) == ([], [])
    for bad, expect in ((docx(run("Small", None, 18), extra=styles(22)), "1 run of text at 9 point, smaller than the 10 point minimum"),
                        (docx(run("Fine", None, 22), extra=styles(18)), "is set at 9 point, smaller than the 10 point minimum"),
                        (docx(run("Half", None, 19), extra=styles(22)), "at 9.5 point, smaller than the 10 point minimum")):
        assert expect in refused(h, pkg_with(h, low, ("Plan", bad)))
    both = {"format": {"size": 10, "size_max": 12.5}}
    assert pf.limit_problems(h, read(h, pkg_with(h, both, ("Plan", docx(run("In", None, 25), extra=styles(20)))))) == ([], [])
    for bad, expect in ((docx(run("Big", None, 26), extra=styles(24)), "1 run of text at 13 point, larger than the 12.5 point most"),
                        (docx(run("Fine", None, 22), extra=styles(28)), "is set at 14 point, larger than the 12.5 point most")):
        assert expect in refused(h, pkg_with(h, both, ("Plan", bad)))
    assert pf.check_limits({"format": {"size": 12, "size_max": 12}}) == {"format": {"size": 12, "size_max": 12}}
    with pytest.raises(ValueError, match="size_max .* is below size"):
        pf.check_limits({"format": {"size": 12, "size_max": 11.5}})
    with pytest.raises(ValueError, match="size_max is a number above zero"):
        pf.check_limits({"format": {"size_max": 0}})


def test_a_limits_that_is_not_in_shape_is_refused_in_words_when_the_package_is_made(dms):
    h = dms
    pf = dlib(h).package_fields
    assert pf.check_limits("") == {} and pf.check_limits({"fields": {"a": 3}, "format": {"size": 12}}) == {"fields": {"a": 3}, "format": {"size": 12}}
    for bad, words_ in (({"words": {}}, "no part called words"), ({"fields": {"a": 0}}, "needs a whole number of words"),
                        ({"pages": {"Plan": "many"}}, "needs a whole number of pages"), ({"sections": [1]}, "keyed by a heading"),
                        ({"format": {"colour": "red"}}, "font, size, size_max and margins_in"), ({"format": {"size": -1}}, "above zero"),
                        ("not json", "JSON object")):
        with pytest.raises(ValueError, match=words_):
            pf.check_limits(bad)
    tpl = bid_template(h)
    where = ref(space(h, "Work"))
    r = {"id": "run-lim", "workflow_id": "an-edge", "version": 1, "title": "An edge", "record": tpl, "started_by": "sam"}
    actor = h.engine.automation_actor(r)
    params = {"template": tpl, "where": where, "keeper": "sam", "title": "Limited"}
    with pytest.raises(ValueError, match="no part called words"):
        dlib(h).folders.act_use_template(h.engine, r, None, {**params, "limits": {"words": {}}}, actor)
    out = dlib(h).folders.act_use_template(h.engine, r, None, {**params, "limits": {"fields": {"client": 40}}}, actor)
    assert read(h, out["package"])["limits"] == {"fields": {"client": 40}}
    with pytest.raises(ValueError, match="making the package sets it"):
        dlib(h).folders._own_fields(h, "DocumentPackage", {"limits": {}})


def test_the_warnings_show_the_limits_and_the_notes(dms, monkeypatch):
    h = dms
    for var in ("NOVA_COLLABORA_URL", "NOVA_COLLABORA_CONVERT_URL", "NOVA_COLLABORA_DISCOVERY_URL"):
        monkeypatch.delenv(var, raising=False)
    pkg = pkg_with(h, {"fields": {"summary": 2}, "pages": {"Plan": 1}}, ("Plan", docx(para(filled("summary", "Summary", words(4))))))
    said = h.pack.providers["dms-package-left"](h.engine, {"record": pkg}, None, M(h, "sam"))
    assert any("over its limits" in x for x in said) and any(x.startswith("pages not checked") for x in said)
    assert any("Summary" in x and "4 words" in x for x in said)
