"""An ``@id`` in a page's text: drawn as the member's name when the page is read, offered from a list while it is typed,
and kept as ``@id`` in the stored text (what reads the table, such as a batch's accept, still finds the id)."""

import pytest
import json
import re

from nova import markup
from nova.mentions import mentioned_ids
from nova.web import assets
from notes import notes  # noqa: F401 - a fixture: dms and a few notes
from test_web import call, server, token  # noqa: F401 - a fixture the notes use
from test_page_editor import _run_in_chrome

TABLE = "| Topic | Assignee |\n| --- | --- |\n| Alpha | @sam |\n| Beta | @nobody-here |\n| Gamma | mail a@sam.example |\n"


def test_a_resolver_that_knows_members_draws_them_and_leaves_the_rest_as_typed():
    seen = []

    def member(mid, plain=False):
        seen.append((mid, plain))
        return None if mid == "nobody-here" else f"<b>{mid.title()}</b>"
    resolve = lambda target: None  # noqa: E731
    resolve.member = member
    out = markup.render(TABLE + "\n`@sam` and [see @sam](https://example.org) <@sam>", resolve)
    assert "<td><b>Sam</b></td>" in out and "<td>@nobody-here</td>" in out
    assert "a@sam.example" in out and "<code>@sam</code>" in out
    assert '>see <b>Sam</b></a>' in out and ("sam", True) in seen  # inside a link only the words
    assert markup.render("hi @sam") == "<p>hi @sam</p>"  # no resolver, no change


def test_a_page_read_shows_the_name_and_the_stored_text_keeps_the_id(notes):
    hub, server = notes
    sam = token(hub, "sam")
    name = hub.member("sam")["name"]
    oncall = next(p for p in hub.records.search("Note", limit=None) if p["title"] == "On-call guide")
    code, _ = call(server, "POST", "/records/Note", sam, form={"title": "Topics", "body": TABLE, "parent": f"Note/{oncall['id']}"})
    assert code == 303
    note = next(p for p in hub.records.search("Note", limit=None) if p["title"] == "Topics")
    page = call(server, "GET", f"/records/Note/{note['id']}", sam)[1]
    assert f'<a href="/records/Person/sam">{name}</a>' in page and 'data-member="sam"' in page
    assert "<td>@nobody-here</td>" in page and "a@sam.example" in page  # nobody, and an address, stay as typed
    stored = hub.records.read("Note", note["id"])
    assert "| Alpha | @sam |" in stored["body"] and mentioned_ids(stored["body"]) == ["sam", "nobody-here"]


def test_the_page_editor_carries_the_hook_for_the_at_list(notes):
    hub, server = notes
    sam = token(hub, "sam")
    note = next(p for p in hub.records.search("Note", limit=None) if p["title"] == "On-call guide")
    editing = call(server, "GET", f"/records/Note/{note['id']}?edit=1", sam)[1]
    assert f'data-mention-ref="Note/{note["id"]}"' in editing and 'class="markdown"' in editing
    assert "window.PH.atPickerCE(surface, mentionRef)" in assets.JS and "window.PH.atPickerCE = atPickerCE" in assets.JS
    # the list is the live editor's own: it asks for the people who may be mentioned on this record
    got = json.loads(call(server, "GET", f"/api/mentions/candidates?ref=Note/{note['id']}&q=sa", sam)[1])["members"]
    assert "sam" in [m["id"] for m in got]


@pytest.mark.integration   # a browser
def test_typing_at_in_the_page_editor_opens_the_list_of_people():
    script = """
    const area = document.createElement("textarea");
    area.className = "markdown"; area.id = "md-body"; area.dataset.mentionRef = "Note/n1"; area.value = "";
    const form = document.createElement("form"); form.append(area); document.body.append(form);
    const asked = [];
    window.fetch = async (url) => { asked.push(url);
      return { ok: true, json: async () => ({ members: [{ id: "chloe", name: "Chloe Tremblay", kind: "person", may_read: true, why: "" }] }) }; };
    document.dispatchEvent(new Event("DOMContentLoaded"));
    const surface = document.querySelector(".md-surface");
    surface.focus();
    const p = document.createElement("p"); p.textContent = "@ch"; surface.replaceChildren(p);
    const r = document.createRange(); r.setStart(p.firstChild, 3); r.collapse(true);
    getSelection().removeAllRanges(); getSelection().addRange(r);
    surface.dispatchEvent(new Event("input", { bubbles: true }));
    setTimeout(() => {
      const menu = document.querySelector("ul.at-float");
      document.getElementById("out").textContent = JSON.stringify({ asked, shown: !!menu && !menu.hidden,
        text: menu ? menu.textContent : "" });
    }, 600);
    """
    got = json.loads(_run_in_chrome(script, wait_ms=3000))
    assert got["shown"] and "Chloe Tremblay" in got["text"] and "@chloe" in got["text"]
    assert got["asked"] and "ref=Note%2Fn1" in got["asked"][0] and "q=ch" in got["asked"][0]
