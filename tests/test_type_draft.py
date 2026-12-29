"""An unsaved change to a record type (issue #449): Form, Preview and Text are three buttons on top of the page it is changed
on, each takes what the page holds along (``post_type_build``), and nothing is lost going back and forth or stored on the way.
The preview is the one an approver reads. Walked on the equipment loan of tests/test_check_together.py."""
import copy
import html
import json
import re

import pytest

from measure_page import _measure
from nova import remarks
from nova.web.definitions_pages import not_for_form
from test_check_together import LOAN, kept, loans
from test_type_changes import _marks
from test_type_form_roundtrip import _Posted
from test_web import call, server, token  # noqa: F401 (server: a fixture)

NOTE = 'so we "know" who has it\'s key'
# as a person writes it: a layout of its own, a remark, keys the form has no control for
WRITTEN = ('{"remark": "Lent from the shed",\n\n   "id": "ToolLoan", "label": "Tool loan & more", "scheme": "workshop-service",\n'
           '  "title": "{item}", "field": [\n{"name": "item",   "label": "Item <kept>", "remark": "what it is", "required": true},'
           '\n{"name": "status", "type": "choice", "choices": ["out", "back"]}],\n'
           ' "lifecycle": {"field": "status", "initial": "out", "terminal": ["back"], "transition": [{"from": ["out"], "to": "back"}]}}')


def posted(page: str) -> dict:
    """What a browser posts for the page's form, whichever of the three it is: its named controls, and those that stand outside
    it and name it (``form=``)."""
    start = page.index('<form method="post" action="/define/types/')
    read = _Posted()
    read.feed(page[start:page.index("</form>", start)] + "".join(re.findall('<input form="type-draft"[^>]*>', page)))
    return read.fields


def build(server, who, form: dict, op: str) -> str:  # noqa: F811
    code, page = call(server, "POST", "/define/types/build", who, form=[(k, v) for k, vs in form.items() for v in vs] + [("op", op)])
    assert code == 200
    return page


def seen_as(page: str) -> str:
    """Which of the three the page is, by the button that says so."""
    now = re.findall(r'<button type="submit" formaction="/define/types/build" formnovalidate name="op" value="(\w+)"( class="on" '
                     r'aria-current="true")?>(\w+)</button>', page)
    assert [(op, words) for op, _, words in now] == [("form", "Form"), ("preview", "Preview"), ("json", "Text")]
    (here,) = [op for op, on, _ in now if on]
    return here


def errors(page: str) -> list[str]:
    return [html.unescape(x) for x in re.findall(r"<li>(.*?)</li>", page.split('role="alert">')[1].split("</ul>")[0])] \
        if 'role="alert">' in page else []


def test_a_draft_goes_round_the_form_the_preview_and_the_text_and_nothing_is_lost(hub, server):  # noqa: F811
    loans(hub)
    jo, before = token(hub, "jo"), kept(hub)
    form = posted(call(server, "GET", "/define/types/EquipmentLoan/edit", jo)[1])
    form.update({"f.1.label": ["Due <back>"], "f.0.help": ['the "tag"\'s number'], "note": [NOTE], "tr.n": ["0"]})
    first = build(server, jo, form, "form")
    assert seen_as(first) == "form" and posted(first)["note"] == [NOTE]
    page = first
    for op in ("preview", "form", "json", "preview", "json", "form"):
        page = build(server, jo, posted(page), op)
        assert seen_as(page) == op and posted(page)["note"] == [NOTE] and errors(page) == []
        assert "<h1>Propose a change: Equipment loan" in page
    assert posted(page) == posted(first) and posted(page)["f.1.label"] == ["Due <back>"]
    assert kept(hub) == before


def test_a_text_comes_back_from_the_preview_as_it_was_written(hub, server):  # noqa: F811
    jo = token(hub, "jo")
    page = build(server, jo, {"source": [WRITTEN], "note": [NOTE]}, "preview")
    assert seen_as(page) == "preview" and posted(page) == {"source": [WRITTEN], "note": [NOTE]}
    assert "Preview: create a tool loan &amp; more" in page and "Item &lt;kept&gt;" in page and "Item <kept>" not in page
    assert "No version is in force: everything in this one is new." in page and "<h1>New record type" in page
    text = build(server, jo, posted(page), "json")
    assert seen_as(text) == "json" and posted(text) == {"source": [WRITTEN], "note": [NOTE]}
    # and by way of the form it says the same, its remarks and what the form has no control for with it
    again = posted(build(server, jo, posted(build(server, jo, posted(text), "form")), "json"))["source"][0]
    assert remarks.raw(again) == remarks.raw(WRITTEN)


def test_the_preview_of_a_draft_marks_what_it_changes_from_the_version_in_force(hub, server):  # noqa: F811
    loans(hub)
    draft = copy.deepcopy(LOAN)
    draft["field"][1]["required"] = True
    draft["field"][0] = {"name": "thing", "label": "Thing", "required": True}
    draft["title"] = "{thing}"
    page = build(server, token(hub, "jo"), {"source": [json.dumps(draft)], "did": ["EquipmentLoan"]}, "preview")
    assert "Compared with v1, the version in force" in page and "Changed: now required" in page
    assert "<h4>Removed fields</h4><ul><li>Item " in page and _marks(page) == {
        "Thing": "New", "Due back": "Changed: now required"}
    assert 'The states of its workflow, <a href="/workflows/equipment-loan">Lend equipment</a>.' in page
    assert hub.definition_versions("type", "EquipmentLoan")[0]["version"] == 1


def test_a_draft_with_problems_lists_them_and_is_drawn_when_it_can_be_read(hub, server):  # noqa: F811
    jo = token(hub, "jo")
    page = build(server, jo, {"source": [json.dumps({**LOAN, "scheme": "nowhere"})]}, "preview")
    assert "there is no scheme 'nowhere'" in "".join(errors(page)) and "Preview: create an equipment loan" in page
    assert "it cannot be shown until then" not in page
    unread = {**LOAN, "field": [{"name": ""}, *LOAN["field"], {"name": "size", "type": "choice"}]}
    page = build(server, jo, posted(build(server, jo, {"source": [json.dumps(unread)]}, "form")), "preview")
    assert "field size: a choice needs choices" in errors(page) and any("field 1: a name is" in p for p in errors(page))
    assert "it cannot be shown until then" in page and "preview-form" not in page
    assert [posted(build(server, jo, posted(page), "form"))[k] for k in ("f.0.name", "f.4.name")] == [[""], ["size"]]


def test_a_text_that_is_not_json_is_kept_as_it_is_in_every_view(hub, server):  # noqa: F811
    jo, broken = token(hub, "jo"), '{"id": "ToolLoan",\n "field": [}'
    page = build(server, jo, {"source": [broken], "note": [NOTE]}, "preview")
    assert "not valid JSON" in errors(page)[0] and posted(page) == {"source": [broken], "note": [NOTE]}
    for op in ("form", "json"):   # there is no form of it: the text comes back, with why
        text = build(server, jo, posted(page), op)
        assert seen_as(text) == "json" and posted(text) == {"source": [broken], "note": [NOTE]}
        assert "not valid JSON" in text


@pytest.mark.parametrize("change, said", [
    ({"field": LOAN["field"][0]}, "field is not a list of tables"),
    ({"field": [{"name": "size", "type": "choice", "choices": "small"}]}, "field size: choices is not a list of words"),
    ({"field": [{"name": "parts", "type": "table", "column": {"name": "part"}}]}, "field parts: column is not a list of tables"),
    ({"lifecycle": [LOAN["lifecycle"]]}, "lifecycle is not one table"),
    ({"lifecycle": {**LOAN["lifecycle"], "locked": "back"}}, "lifecycle.locked is not a list of words"),
    ({"screen": [{"id": "create", "tab": [{"fields": "item"}]}]}, "screen create: fields is not a list of words"),
])
def test_what_the_form_cannot_show_stays_in_the_text(hub, server, change, said):  # noqa: F811
    source = json.dumps({**LOAN, **change})
    page = build(server, token(hub, "jo"), {"source": [source]}, "form")
    assert seen_as(page) == "json" and posted(page)["source"] == [source]
    assert errors(page) == [f"{said}, so the form cannot show it"]


def test_every_type_in_force_can_be_shown_in_the_form(hub):
    loans(hub)
    for tid in hub.record_types():
        for v in hub.definition_versions("type", tid):
            assert not_for_form(remarks.raw(v["source"])) == [], tid


def test_a_draft_is_proposed_from_its_preview(hub, server):  # noqa: F811
    jo = token(hub, "jo")
    page = build(server, jo, {"source": [WRITTEN], "note": [NOTE]}, "preview")
    code, _ = call(server, "POST", "/define/types/propose", jo, form={k: v[0] for k, v in posted(page).items()})
    (row,) = hub.definition_versions("type", "ToolLoan")
    assert code == 303 and (row["status"], row["author"], row["note"]) == ("proposed", "jo", NOTE)


@pytest.mark.parametrize("op, enter", [("form", ">Check</button>"), ("preview", ">Propose</button>"), ("json", ">Propose</button>")])
def test_enter_in_a_box_does_not_leave_the_page_for_another_view(hub, server, op, enter):  # noqa: F811
    """A browser presses the first button of the form a box is in."""
    page = build(server, token(hub, "jo"), {"source": [WRITTEN]}, op)
    first = page.index("<button", page.index('<form method="post" action="/define/types/'))
    button = page[first:page.index("</button>", first) + 9]
    assert button.endswith(enter) and 'aria-hidden="true"' in button and 'tabindex="-1"' in button


READ = """const main = document.querySelector("main"), wide = document.documentElement.clientWidth;
return {page: document.documentElement.scrollWidth,
  out: [...main.querySelectorAll("h1, p, label, legend, button, input:not([type=hidden]), select, textarea, li")]
    .filter((n) => n.getBoundingClientRect().right > wide + 1).map((n) => n.outerHTML.slice(0, 90)),
  views: [...main.querySelectorAll(".ed-tabs button")].map((b) => Math.round(b.getBoundingClientRect().top)),
  unnamed: [...main.querySelectorAll("input:not([type=hidden]), select, textarea")]
    .filter((n) => !(n.labels && n.labels.length) && !n.getAttribute("aria-label") && !n.getAttribute("aria-labelledby")).length};"""


@pytest.mark.integration   # a browser
@pytest.mark.parametrize("op", ["form", "preview", "json"])
def test_each_view_fits_a_phone_and_names_its_controls(hub, server, op):  # noqa: F811
    loans(hub)
    source = hub.definition_versions("type", "EquipmentLoan")[0]["source"]
    got = _measure(build(server, token(hub, "jo"), {"source": [source], "did": ["EquipmentLoan"]}, op), 390, READ)
    assert got["page"] <= 390 and got["out"] == [] and got["unnamed"] == 0
    assert len(set(got["views"])) == 1   # the three stand on one line
