"""The page editor: its title box and Publish button, and the markdown that goes through the visual view.

The visual view turns the page's HTML back into markdown in the browser (``MD.toMd`` in assets.JS). The round trip
is checked here with the server's own renderer on both ends: markdown -> server HTML -> the editor's markdown ->
server HTML again must read the same. That part runs the script in a headless Chrome and is skipped without one."""

import pytest
import json

from chrome_helper import chrome_say
from nova import markup
from nova.web import assets
from notes import notes  # noqa: F401 - the fixture
from test_live_web import _live_cfg, _page
from test_web import call, server, token  # noqa: F401 - the server fixture


def _draft(hub, title="A new page", body="Words."):
    home = _page(hub, "Workshop handbook")
    return hub.create_record(hub.member("rana"), "Note",
                             {"title": title, "parent": {"reference": f"Note/{home['id']}"}, "body": body,
                              "keeper": "rana"})


def test_the_editor_is_given_the_title_and_for_a_draft_the_publish_move(notes):  # noqa: F811
    hub, srv = notes
    d = _draft(hub)
    assert d["status"] == "draft"
    cfg = _live_cfg(call(srv, "GET", f"/records/Note/{d['id']}", token(hub, "rana"))[1])
    assert cfg["title"] == "A new page" and cfg["publish"] == {"to": "published", "label": "Publish"}
    other = _live_cfg(call(srv, "GET", f"/records/Note/{d['id']}", token(hub, "jo"))[1])
    assert other["title"] == "A new page" and "publish" not in other  # only the owner (or a document controller) publishes
    p = _page(hub, "On-call guide")  # published already: its button is Update
    cfg = _live_cfg(call(srv, "GET", f"/records/Note/{p['id']}", token(hub, "jo"))[1])
    assert cfg["title"] == "On-call guide" and "publish" not in cfg


def test_the_title_is_saved_from_the_editor_and_kept_with_the_text_written_meanwhile(notes):  # noqa: F811
    hub, srv = notes
    d = _draft(hub, body="One.")
    jo = token(hub, "jo")
    base = f"/api/live/Note/{d['id']}/body"
    assert json.loads(call(srv, "POST", base + "/join", jo, body={})[1])["mode"] == "edit"
    assert call(srv, "POST", base + "/ops", jo, body={"cid": "jo-t-000001", "base": 0, "op": [4, " Two."]})[0] == 200
    code, out = call(srv, "POST", f"/api/records/Note/{d['id']}/title", jo, body={"title": "  Front   desk  "})
    assert code == 200 and json.loads(out)["title"] == "Front desk"
    call(srv, "POST", base + "/done", jo, body={})
    rec = hub.records.read("Note", d["id"])
    assert rec["title"] == "Front desk" and rec["body"] == "One. Two."


def test_a_title_is_refused_when_empty_too_long_or_from_a_reader(notes):  # noqa: F811
    hub, srv = notes
    d = _draft(hub)
    url = f"/api/records/Note/{d['id']}/title"
    assert call(srv, "POST", url, token(hub, "jo"), body={"title": "  "})[0] == 422
    assert call(srv, "POST", url, token(hub, "jo"), body={"title": "x" * 201})[0] == 422
    from nova.hub import member_ref
    hub.authz.delete([("group:document-author", "member", member_ref("sam"))])
    assert call(srv, "POST", url, token(hub, "sam"), body={"title": "Mine"})[0] in (403, 422)
    assert hub.records.read("Note", d["id"])["title"] == "A new page"


# ---------------------------------------------------------------- markdown through the visual view, in a browser

CORPUS = [
    "Plain words, **bold**, *italic*, ~~gone~~ and `code`.",
    "# Top\n\n## Second\n\n### Third\n\n#### Fourth\n\nText.",
    "- one\n- two\n  - nested\n- three\n\n1. first\n2. second",
    "- [ ] to do\n- [x] done\n- plain",
    "> [!note]\n> A note with **weight**.\n\n> [!warning]\n> Careful.\n\n> [!tip]\n> A tip.\n\n> A plain quote.",
    "| Task | Who |\n| --- | --- |\n| Backups | jo |\n| Fridge | noor |",
    "| Topic | Proposal |\n| --- | --- |\n| CALL-1 | [[ABC-1|ABC-1]] |\n| CALL-2 | [[Note/abc|the page]] and [[Onboarding]] |",
    "```\nssh nas\n  ls -la\n\nlast line\n```",
    "See [[Onboarding]] and [[Note/abc|the page]] and [a link](https://example.org/x) and @amara.",
    "Line one\nline two of the same paragraph.\n\n---\n\nAfter the rule.",
    "Intro.\n\n## Steps\n\n1. Open **the** door\n2. Check `fridge`\n\n- [ ] Log it\n\n> [!important]\n> Call @noor.\n\n| A | B |\n| --- | --- |\n| *x* | [y](https://e.org) |\n",
]


def _run_in_chrome(script: str, wait_ms: int = 0) -> str:  # wait_ms: let timers and fetches the script set run first
    page = ("<!doctype html><meta charset=utf-8><body><pre id=out></pre><script>" + assets.JS.replace("</script", "<\\/script")
            + "</script><script>" + script + "</script></body>")
    return chrome_say(doc=page, budget=wait_ms, timeout=60)


@pytest.mark.integration   # a browser
def test_markdown_round_trips_through_the_visual_view():
    docs = [d for d in CORPUS if d]
    served = [markup.render(d) for d in docs]
    script = """
    const docs = %s, served = %s, out = [];
    docs.forEach((d, i) => {
      const box = document.createElement("div"); box.innerHTML = served[i];
      const blocks = PH.MD.blocks(d, {});
      out.push({
        md: PH.MD.toMd(box),                                        // what the editor writes from the server's HTML
        stable: PH.MD.toHtml(PH.MD.toMd((() => { const b = document.createElement("div");
          b.innerHTML = PH.MD.toHtml(d, {}); return b; })()), {}) === PH.MD.toHtml(d, {}),
        blocks: blocks.map((b) => b.html).join("") === PH.MD.toHtml(d, {}),
        spans: blocks.every((b, k) => b.from <= b.to && (k === 0 || blocks[k - 1].to <= b.from)),
      });
    });
    document.getElementById("out").textContent = JSON.stringify(out);
    """ % (json.dumps(docs), json.dumps(served))
    got = json.loads(_run_in_chrome(script))
    assert len(got) == len(docs)
    for d, html_, g in zip(docs, served, got):
        assert markup.render(g["md"]) == html_, (d, g["md"])  # server HTML -> markdown -> the same server HTML
        assert g["stable"] and g["blocks"] and g["spans"], d
