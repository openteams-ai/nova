"""The picker's drawing (#774, ``nova/web/picker.py``): what it draws is a plain control of a form, with what the script reads of
each choice beside it. What the script makes of it is in tests/test_picker_in_browser.py."""

import re

from nova.web import assets
from nova.web.picker import MANY, Choice, line, option, picker

TOOLS = [("saw", "Saw"), Choice("plane", "Plane", "takes the <rough> off"), Choice("lathe", "Lathe", "turns", "already in")]


def test_a_list_is_a_drop_down_that_a_form_posts_as_it_is():
    html = picker("tool", TOOLS, "plane", attrs=' id="f-1" aria-describedby="f-1-help"', blank="No tool", required=True)
    assert html == ('<select name="tool" id="f-1" aria-describedby="f-1-help" required><option value="">No tool</option>'
                    '<option value="saw">Saw</option>'
                    '<option value="plane" selected data-line="takes the &lt;rough&gt; off">Plane</option>'
                    '<option value="lathe" data-line="turns" data-off="already in" disabled>Lathe (already in)</option></select>')
    assert picker("tool", TOOLS, blank=None).startswith('<select name="tool"><option value="saw">')   # one is always chosen


def test_several_are_a_list_with_each_chosen_one_marked():
    html = picker("tools", TOOLS, ["saw", "plane"], several=True)
    assert html.startswith('<select name="tools" multiple size=6><option value="saw" selected>') and html.count(" selected") == 2
    assert '<option value="">' not in html


def test_a_search_is_a_text_box_that_takes_what_is_typed():
    html = picker('bench.0.tool "a"', TOOLS, "Saw · 7", find="/api/links/suggest?of=Tool", hint="a name or key")
    box, rest = html.split("<datalist", 1)
    assert box.startswith('<input name="bench.0.tool &quot;a&quot;"') and 'data-find="/api/links/suggest?of=Tool"' in box
    assert 'value="Saw · 7"' in box and 'placeholder="a name or key"' in box and "data-several" not in box
    assert re.search(r'list="([^"]+)"', box).group(1) == re.search(r'^ id="([^"]+)"', rest).group(1)
    assert "Saw" in rest and "Lathe" not in rest   # one that cannot be chosen is not suggested where its reason cannot be read
    alone = picker("tool", [], "Saw", typed=True)   # what is typed, with no address to ask
    assert alone.startswith('<input name="tool" data-picker list=') and "data-find" not in alone
    assert 'value="a, b"' in picker("tools", [], ["a", "b"], several=True, find="/x") and "data-several" in picker("t", [], several=True, find="/x")


def test_a_list_says_it_is_searched_only_when_it_is_asked_to_and_the_script_knows_how_many_are_many():
    assert " data-picker" in picker("tool", TOOLS, search=True) and " data-picker" not in picker("tool", TOOLS)
    assert f"const MANY = {MANY};" in assets.JS and "PICKER_MANY" not in assets.JS


def test_an_option_says_its_name_its_line_and_why_it_cannot_be_chosen():
    assert option(Choice("a", "A & B")) == '<option value="a">A &amp; B</option>'
    assert option(Choice("a", "A, in B", whole="B › A")) == '<option value="a" title="B › A">A, in B</option>'
    told = option(Choice("a", "A", "Says what it is.\n\nAnd much more"))
    assert told == '<option value="a" data-line="Says what it is.">A</option>'
    assert line("word " * 60) == ("word " * 28).strip() + "…"   # cut at a word
    assert option(Choice("a", "A", off='not "yet"')) == '<option value="a" data-off="not &quot;yet&quot;" disabled>A (not &quot;yet&quot;)</option>'
