"""Nested lists in formatted text: read the same by the server (``markup.render``) and by the editor's script
(``MD.toHtml``), and written back by the editor (``MD.toMd``) as they were, so that a plan with sub-points
does not flatten it.

The browser tests run the real script in a headless Chrome and are skipped without one. ``data/opus_plan_rate_limit.md``
is a plan as the planner writes one: a numbered list whose items hold bullets, bullets two levels down, a paragraph
after a nested list, bold, code and addresses in the items."""

import pytest
import json
import os
import re

from nova import markup
from nova.web import assets
from notes import notes  # noqa: F401 - a fixture: dms and a few notes
from test_web import server  # noqa: F401 - a fixture the notes use
from chrome_helper import chrome_say
from test_page_editor import _run_in_chrome

PLAN = open(os.path.join(os.path.dirname(__file__), "data", "opus_plan_rate_limit.md"), encoding="utf-8").read()

# Markdown as the editor writes it (two spaces under a bullet, the marker's width under a number), and the HTML it means
NESTED = [
    "1. **Part.** text\n   - sub one\n   - sub two\n     - deeper\n2. Two",
    "- a\n  - b\n    - c\n      - d\n- e",
    "1. a\n   1. b\n      1. c\n2. d",
    "- a\n  1. b\n     - c\n       1. d\n  2. e\n- f",
    "- [ ] top\n  - [x] done below\n    - plain",
    "- a\n\n  second paragraph of a\n\n  ```\n  code in a\n  ```\n- b",
    "- a\n  - b\n\n    more of b\n  - c\n\n  after the nested list\n- d",
    "Intro.\n\n1. Step\n   - detail with **bold**, `code` and [a link](https://example.org)\n\nAfter.",
]
# the same shapes as people type them: other indentation, a tab, a wrapped line, a loose list
OTHER = [
    "- a\n    - four\n        - eight",
    "- a\n\t- tab\n\t\t- two tabs\n- b",
    "1. a\n  - two under a number\n    - four\n2. b",
    "- x\n  wraps here\n  - sub",
    "1. a\n\n2. b\n\n3. c",
    "- a\n   - three\n     - five\n- b",
]


# ------------------------------------------------------------------------------------------------ the server's reader
def test_a_sub_bullet_is_a_list_inside_its_item_not_words_glued_to_it():
    out = markup.render("1. **Part.** text\n   - sub one\n   - sub two\n2. Two")
    assert out == ("<ol><li><strong>Part.</strong> text<ul><li>sub one</li><li>sub two</li></ul></li><li>Two</li></ol>")
    assert " - " not in markup.plain("x") and "- sub" not in re.sub(r"<[^>]+>", " ", out)


def test_lists_nest_to_any_depth_in_either_kind_and_with_any_indentation():
    assert markup.render("- a\n  - b\n    - c") == "<ul><li>a<ul><li>b<ul><li>c</li></ul></li></ul></li></ul>"
    assert markup.render("1. a\n   1. b\n      1. c") == "<ol><li>a<ol><li>b<ol><li>c</li></ol></li></ol></li></ol>"
    assert markup.render("- a\n  1. b\n     - c\n       1. d") == (
        "<ul><li>a<ol><li>b<ul><li>c<ol><li>d</li></ol></li></ul></li></ol></li></ul>")
    same = markup.render("- a\n  - b\n    - c\n- d")
    for text in ("- a\n    - b\n        - c\n- d", "- a\n\t- b\n\t\t- c\n- d", "- a\n - b\n  - c\n- d",
                 "- a\n   - b\n      - c\n- d"):
        assert markup.render(text) == same, text


def test_an_item_keeps_its_paragraphs_its_code_and_what_comes_after_its_nested_list():
    assert markup.render("- a\n\n  second\n\n  ```\n  x = 1\n\n  y = 2\n  ```\n- b") == (
        "<ul><li>a<p>second</p><pre><code>x = 1\n\ny = 2</code></pre></li><li>b</li></ul>")
    assert markup.render("- a\n  - b\n\n  after\n- c") == "<ul><li>a<ul><li>b</li></ul><p>after</p></li><li>c</li></ul>"
    # a quotation, a table and a heading inside an item are read as anywhere
    out = markup.render("- a\n\n  > quoted\n\n  | h |\n  | --- |\n  | v |")
    assert "<blockquote><p>quoted</p></blockquote>" in out and "<table>" in out


def test_a_wrapped_line_still_continues_its_item_and_a_blank_line_between_items_keeps_one_list():
    assert markup.render("- one\n  wraps\n- two") == "<ul><li>one wraps</li><li>two</li></ul>"
    assert markup.render("1. a\n\n2. b\n\n3. c") == "<ol><li>a</li><li>b</li><li>c</li></ol>"
    assert markup.render("- a\n\ntext\n\n- b") == "<ul><li>a</li></ul><p>text</p><ul><li>b</li></ul>"
    assert markup.render("- a\n1. b") == "<ul><li>a</li></ul><ol><li>b</li></ol>"          # another kind: another list
    assert markup.render("- a\n  1. b\n  - c") == "<ul><li>a<ol><li>b</li></ol><ul><li>c</li></ul></li></ul>"


def test_the_plan_renders_with_its_sub_points_as_lists():
    out = markup.render(PLAN)
    assert "over gRPC. - " not in re.sub(r"<[^>]+>", "", out) and "<li>Source: https://" in out
    assert out.count("<ol>") + out.count("<ul>") > 25
    m = re.search(r"<li><strong>Envoy HTTP rate limit filter\.</strong>.*?</li></ul></li>", out)
    assert m and m.group(0).count("<li>") == 5 and "<ul><li>Under the limit" in m.group(0)
    assert "<li><strong>Redis failover or a Redis that hangs:</strong>" in out
    assert "<li>Configuration only:<ul><li>The limits themselves" in out
    assert "<p>All are measured from Envoy" in out                                       # a paragraph in an item


def test_a_very_deep_list_is_cut_to_words_and_never_fails():
    deep = "\n".join("  " * k + "- level" for k in range(400))
    out = markup.render(deep)
    assert out.startswith("<ul><li>level<ul>") and out.count("<li>") <= 14   # the rest is the words of the last item
    assert "level" in out and out.count("level") == 400
    quoted = "\n".join("  " * k + "- > q" for k in range(60))
    assert markup.render(quoted)


# ------------------------------------------------------------------------------------------------ the editor's script
def _outline(html):
    """What a list is made of, whatever else differs between the server's HTML and the editor's."""
    return re.findall(r"</?(?:ul|ol|li|p|pre|blockquote|h[1-6]|table)\b", re.sub(r"<div class='tablewrap'>|</div>", "", html))


def _lines(md):
    """The text with the white space that does not matter: no trailing space, no blank lines (the editor puts one
    between blocks, a person may or may not)."""
    return "\n".join(l.rstrip() for l in md.replace("\r\n", "\n").split("\n") if l.strip())


@pytest.mark.integration   # a browser
def test_the_editor_reads_nested_lists_as_the_server_does_and_writes_them_back_as_they_were():
    docs = NESTED + OTHER + [PLAN]
    script = """
    const docs = %s, out = [];
    docs.forEach((d) => {
      const html = PH.MD.toHtml(d, {}), box = document.createElement("div");
      box.innerHTML = html;
      const md = PH.MD.toMd(box), again = document.createElement("div");
      again.innerHTML = PH.MD.toHtml(md, {});
      out.push({ html, md, same: PH.MD.toHtml(md, {}) === html, text: PH.MD.toMd(again) === md,
                 blocks: PH.MD.blocks(d, {}).map((b) => b.html).join("") === html });
    });
    document.getElementById("out").textContent = JSON.stringify(out);
    """ % json.dumps(docs)
    got = json.loads(_run_in_chrome(script))
    assert len(got) == len(docs)
    for d, g in zip(docs, got):
        assert _outline(g["html"]) == _outline(markup.render(d)), d              # the script and the server agree
        assert g["same"] and g["text"] and g["blocks"], d                          # writing it back changes nothing it says
    for d, g in zip(NESTED + [PLAN], got[:len(NESTED)] + got[-1:]):
        assert _lines(g["md"]) == _lines(d), d                                     # and as the text it was


@pytest.mark.integration   # a browser
def test_what_the_server_shows_written_back_and_shown_again_is_the_same_page():
    docs = NESTED + OTHER + [PLAN]
    served = [markup.render(d) for d in docs]
    script = """
    const served = %s, out = [];
    served.forEach((h) => { const box = document.createElement("div"); box.innerHTML = h; out.push(PH.MD.toMd(box)); });
    document.getElementById("out").textContent = JSON.stringify(out);
    """ % json.dumps(served)
    got = json.loads(_run_in_chrome(script))
    for d, h, md in zip(docs, served, got):
        assert _outline(markup.render(md)) == _outline(h), (d, md)
        assert markup.render(md).replace('<h2 id=', "<h2 ").count("<li") == h.count("<li"), d


ONERROR = ("window.onerror = (m, u, l) => { document.getElementById('out').textContent = "
           "JSON.stringify({ error: String(m) + ' @' + l }); };")
EDITOR = """
<form id="f"><label>Body<textarea class="markdown" id="body" name="body"></textarea></label></form>
<script>document.getElementById("body").value = %s;</script>
"""


@pytest.mark.integration   # a browser
def test_an_editor_nobody_touched_gives_the_text_back_unchanged_and_one_that_was_edited_keeps_the_nesting():
    a = assets
    script = """
    const f = document.getElementById("f"), area = document.getElementById("body"), seen = {};
    f.addEventListener("submit", (ev) => { ev.preventDefault(); seen.body = new FormData(f).get("body"); });
    f.requestSubmit();
    const first = seen.body;
    // an edit in a nested item: the new words are written where the item is, with the nesting round it
    const li = [...document.querySelectorAll(".md-surface li")].find((x) => x.firstChild && x.firstChild.nodeType === 3 && x.firstChild.nodeValue.includes("Under the limit"));
    li.firstChild.nodeValue = li.firstChild.nodeValue.replace("Under the limit", "Below the limit");
    f.requestSubmit();
    document.getElementById("out").textContent = JSON.stringify({ first, edited: seen.body,
      surface: document.querySelectorAll(".md-surface ul ul, .md-surface ol ul").length });
    """
    page = ("<!doctype html><meta charset=utf-8><body>" + EDITOR % json.dumps(PLAN) + "<pre id=out></pre><script>"
            + ONERROR + a.JS.replace("</script", "<\\/script") + "</script><script>"
            "window.addEventListener('load', () => {" + script + "});</script></body>")
    got = json.loads(_run_in_page(page))
    assert got["first"] == PLAN and got["surface"] >= 5
    assert _lines(got["edited"]) == _lines(PLAN.replace("Under the limit", "Below the limit", 1))
    assert "   - Below the limit" in got["edited"]


def _run_in_page(page: str) -> str:
    said = chrome_say(doc=page, budget=24000)
    assert "error" not in json.loads(said), said
    return said


# ------------------------------------------------------------------------------------------------ storing a plan
def test_a_json_post_of_the_markdown_is_stored_verbatim_and_read_nested(notes):  # noqa: F811
    h, _ = notes
    book = h.records.search("Notebook", limit=1)[0]
    rec = h.create_record(h.member("jo"), "Note", {"title": "Nested", "body": NESTED[0],
                                                   "owned_by": {"reference": f"Notebook/{book['id']}"}})
    assert h.records.read("Note", rec["id"])["body"] == NESTED[0]
