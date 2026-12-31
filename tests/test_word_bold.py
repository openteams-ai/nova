"""``**words**`` in an answer are bold in the Word file (dms 122), and are no marks anywhere else. Words from a fact or a record
are written as they stand."""
import re
from pathlib import Path

import pytest

from nova import pack as packmod
from test_dms_pptx_fill import deck, shape
from test_dms_templates import PLACEHOLDER, docx, document_xml, fake, para, sdt, sdt_block  # noqa: F401 - fake is a fixture
from test_dms_xlsx_fill import S1, book, cell

ANSWER = "Ana Roy leads **Cedar Labs** for **$5,000**."
PLAIN = "Ana Roy leads Cedar Labs for $5,000."


@pytest.fixture(scope="module")
def lib():
    return packmod._load_module(Path(__file__).resolve().parents[1] / "modules" / "dms", "dms").lib


def runs(xml: str) -> list[tuple[str, bool]]:
    """Each run that has words, and whether it is bold."""
    out = []
    for run in re.findall(r"<w:r(?:\s[^>]*)?>(.*?)</w:r>", xml, re.S):
        if words := "".join(re.findall(r"<w:t(?:\s[^>]*)?>([^<]*)</w:t>", run)):
            out.append((words, "<w:b/>" in run))
    return out


def bold(xml: str) -> list[str]:
    return [w for w, strong in runs(xml) if strong]


def fill(lib, data: bytes, values: dict, **kw) -> bytes:
    return lib.package_fields.fill_file(data, "docx", values, bold=True, **kw)[0]


BLOCK = sdt_block(1, "scope", "Scope")
INLINE = para("Lead: ", sdt(2, "lead", "Lead", "rich"))


@pytest.mark.parametrize("part, tag", [(BLOCK, "scope"), (INLINE, "lead")])
def test_marked_words_are_bold_in_the_look_of_the_field(lib, part, tag):
    out = fill(lib, docx(part), {tag: ANSWER})
    xml = document_xml(out)
    assert bold(xml) == ["Cedar Labs", "$5,000"] and "**" not in xml and "ContentControlPlaceholder" not in xml
    assert xml.count("<w:b/><w:bCs/>") == 2
    assert lib.package_fields.held_words(out, "docx") == {tag: PLAIN}


def test_each_line_of_a_list_takes_its_own_bold_and_the_paragraphs_style(lib):
    out = fill(lib, docx(BLOCK), {"scope": "**First** point\nSecond **point**\n**Third"})
    xml = document_xml(out)
    assert bold(xml) == ["First", "point"] and xml.count('<w:pStyle w:val="BodyText"/>') == 3 and "**Third" in xml


def test_a_field_collabora_wrote_back_as_plain_text_takes_bold(lib):
    was = (f'<w:p><w:sdt><w:sdtPr><w:tag w:val="scope"/><w:text/></w:sdtPr><w:sdtContent><w:r>{PLACEHOLDER}<w:t>Say it</w:t></w:r>'
           '</w:sdtContent></w:sdt></w:p>')
    c = lib.word_controls.scan(was)[0]
    xml = lib.word_controls.fill_one(was, c, ANSWER, bold=True)
    assert bold(xml) == ["Cedar Labs", "$5,000"] and "<w:text/>" not in xml


def test_a_plain_text_field_shows_the_words_without_the_marks(lib):
    out = fill(lib, docx(para(sdt(1, "owner", "Owner"))), {"owner": ANSWER})
    assert runs(document_xml(out)) == [(PLAIN, False)]


@pytest.mark.parametrize("typed, plain", [("**Cedar Labs**", "Cedar Labs"), ("(**Cedar**)", "(Cedar)"), ("**Cedar**'s", "Cedar's"),
                                          ("first/**second**, “**third**”", "first/second, “third”"), ("a\n**b**\tc", "a\nb\tc")])
def test_marks_open_where_a_word_begins(lib, typed, plain):
    assert lib.word_controls.plain_words(typed) == plain


@pytest.mark.parametrize("typed", ["2 ** 3", "**", "a ** b", "a ** b ** c", "** spaced **", "***three***", "**one\ntwo**",
                                   "x**2 + y**2", "(a)**2 + (b)**2", "f(**given, **more)"])
def test_any_other_asterisk_stays_as_typed(lib, typed):
    assert lib.word_controls.plain_words(typed) == typed
    assert bold(document_xml(fill(lib, docx(BLOCK), {"scope": typed}))) == []


def test_what_is_between_the_marks_is_escaped(lib):
    xml = document_xml(fill(lib, docx(BLOCK), {"scope": "**<b>&**"}))
    assert bold(xml) == ["&lt;b&gt;&amp;"]


def test_without_the_callers_say_so_a_value_is_written_as_it_stands(lib):
    out = lib.package_fields.fill_file(docx(BLOCK), "docx", {"scope": ANSWER})[0]
    assert runs(document_xml(out)) == [(ANSWER, False)]


@pytest.mark.parametrize("part, tag", [(BLOCK, "scope"), (INLINE, "lead")])
@pytest.mark.parametrize("answer", ["**Cedar Labs**", "**Cedar Labs** of Halifax", "Led by **Ana Roy**"])
def test_filled_again_it_is_the_same_file_and_other_words_take_no_bold_from_it(lib, part, tag, answer):
    once = fill(lib, docx(part), {tag: answer})
    assert fill(lib, once, {tag: answer}, over={tag}) == once
    assert bold(document_xml(fill(lib, once, {tag: "Plain words"}, over={tag}))) == []
    # an editor may drop what was said on the run: words beside the bold ones give the look then
    saved = lib.office_flip.rewrite(once, {"word/document.xml": re.sub(r' w:rsidRPr="\w+"', "", document_xml(once)).encode()})
    if answer != "**Cedar Labs**":   # bold from end to end: nothing beside it says the look
        assert bold(document_xml(fill(lib, saved, {tag: "Plain words"}, over={tag}))) == []


def test_a_field_whose_look_is_bold_says_bold_once_and_keeps_it(lib):
    part = sdt_block(1, "scope", "Scope").replace(PLACEHOLDER, '<w:rPr><w:rFonts w:ascii="Arial"/><w:b/><w:i/></w:rPr>')
    once = fill(lib, docx(part), {"scope": "**All** of it"})
    xml = document_xml(once)
    assert '<w:rFonts w:ascii="Arial"/><w:b/><w:bCs/><w:i/>' in xml and xml.count("<w:b/>") == 2
    assert bold(document_xml(fill(lib, once, {"scope": "Again"}, over={"scope"}))) == ["Again"]


def test_a_sheet_and_a_slide_show_no_marks(lib):
    sheet = lib.package_fields.fill_file(book(), "xlsx", {"client": "**Cedar Labs**"}, bold=True)[0]
    assert "Cedar Labs" in lib.package_fields.held_words(sheet, "xlsx")["client"] and "**" not in cell(sheet, S1, "B2")
    slides = lib.package_fields.fill_file(deck([shape("fill_client")]), "pptx",
                                          {"client": "**Cedar Labs**"}, bold=True)[0]
    assert lib.package_fields.held_words(slides, "pptx") == {"client": "Cedar Labs"}


def test_collabora_is_not_given_the_marks(lib, fake):
    fake()
    template = docx(BLOCK, para("Owner: ", sdt(2, "owner", "Owner")))
    out = lib.templates.fill_template(template, "docx", {"scope": "**Ana Roy** leads", "owner": "Sam"}, bold=True)
    xml = document_xml(out)
    assert bold(xml) == ["Ana Roy"] and "**" not in xml and "Sam" in xml


def test_marks_use_up_no_limit(lib):
    for limit in ({"characters": len(PLAIN)}, {"words": len(PLAIN.split())}):
        definition = {"tag": "scope", "kind": "narrative", "limit": limit}
        assert lib.field_definitions.value_problems(definition, ANSWER) == []
        assert lib.field_definitions.value_problems(definition, ANSWER + " More.") != []


def test_an_answer_that_says_what_the_field_holds_writes_nothing(lib):
    held = lib.package_fields.held_words(fill(lib, docx(BLOCK), {"scope": ANSWER}), "docx")
    assert lib.templates._changed({"scope": ANSWER}, held, None) == ({}, [])


def test_the_form_of_a_word_file_says_once_that_marks_make_words_bold_and_a_sheets_does_not(lib, fake):
    fake()
    template = docx(para("Owner: ", sdt(2, "owner", "Owner")), BLOCK)
    helps = [s["help"] for s in lib.templates.read_fields(template, "docx")["form"]]
    assert [h.count(lib.templates.BOLD_SAID) for h in helps] == [1, 0]
    assert all(lib.templates.BOLD_SAID not in s["help"] for s in lib.templates.read_sheet_fields(book())["form"])
