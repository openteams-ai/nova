"""Dragging a row of the outline to another place (#194): the server draws which rows may be moved (a grip), which rows are
places and which types each refuses and why; the script drops a row on a place and asks the server (``Hub.place``, no new
version), asks first before another space, shows a refusal's reason, and offers Undo (a second move). The browser tests run
the real page and script in headless Chrome, with the POST caught and answered, or sent to the real endpoint.

Chrome needs its libraries here: NOVA_TEST_CHROME_LIBS=<dir>, as in tests/test_drag_in_browser.py."""
import json
import re
import urllib.parse

import pytest

from chrome_helper import NO_FRAMES_JS, after_load, app_css, chrome_json
from conftest import UNTIL_JS, M, snapshot_onto
from dmstree import build_dms, decide, doc, folder, pdf, proposal_template, read, ref, release, space, target
from nova.web import assets
from test_web import call, server, token  # noqa: F401 - server is a fixture


@pytest.fixture
def dms(hub):
    snapshot_onto(hub, "dmstree:dms", build_dms, modules=["dms"])
    return hub


def tree_html(server, who: str, h) -> str:
    """The outline of the document spaces as the server draws it for ``who``."""
    code, page = call(server, "GET", "/records/DocumentSpace", token(h, who))
    assert code == 200
    start = page.index('<div class="otree')
    return page[start:page.index("</ul></div>", start) + len("</ul></div>")]


def row_of(html: str, r: str) -> str:
    """The opening tag of the row of the record ``r`` and its link."""
    m = re.search(rf'<(?:summary|div) class="ot-row[^"]*"[^>]*>(?:(?!</summary>|</div>).)*?href="/records/{re.escape(r)}"[^>]*>', html, re.S)
    assert m, r
    return m.group(0)


# ------------------------------------------------------------------------------------------------ what the server draws
def test_a_row_the_member_may_move_has_a_grip_and_a_place_names_what_it_refuses(dms, server):
    h = dms
    where = space(h, "Manual")
    top = folder(h, "rana", "Top", where)
    d = doc(h, "rana", "Hand washing", top)
    page = tree_html(server, "rana", h)
    assert f'data-move="{ref(d)}"' in row_of(page, ref(d)) and 'data-type="Document"' in row_of(page, ref(d))
    assert 'class="ot-grip"' in row_of(page, ref(d))
    assert f'data-move="{ref(top)}"' in row_of(page, ref(top)) and 'data-move' not in row_of(page, ref(where))   # a space is not moved
    assert f'data-place="{ref(where)}"' in row_of(page, ref(where)) and f'data-place="{ref(top)}"' in row_of(page, ref(top))
    assert "data-place" not in row_of(page, ref(d))                                       # a document is not a place


def test_a_reader_who_may_not_edit_gets_no_grip_and_no_place(dms, server):
    h = dms
    where = space(h, "Manual")
    d = doc(h, "rana", "Hand washing", where)
    page = tree_html(server, "liam", h)
    assert "data-move" not in page and "data-place" not in page and "ot-grip" not in page and ref(d) in page


def test_what_a_package_locks_has_no_grip_and_the_locked_places_say_why_they_refuse(dms, server):
    h = dms
    t = proposal_template(h)
    release(h, t["template"])
    where = space(h, "Work")
    loose = doc(h, "rana", "Loose", where)
    page = tree_html(server, "rana", h)
    assert "data-move" not in row_of(page, t["cover"]) and "data-move" not in row_of(page, t["vol1"])   # in a released template
    assert "data-move" in row_of(page, ref(loose))
    refuses = json.loads(re.search(r'data-refuses="([^"]*)"', row_of(page, t["vol1"])).group(1).replace("&quot;", '"').replace("&#x27;", "'"))
    assert "Document" in refuses and "ocked" in refuses["Document"]                                    # Places.problem's own words
    assert "data-refuses" not in row_of(page, ref(where))                                              # an open space takes it


def test_a_document_in_force_has_a_grip_like_a_draft(dms, server):
    h = dms
    where = space(h, "Policies")
    d = ref(doc(h, "sam", "Sharps", where, ("Sharps.pdf", pdf("sharps")), keeper="sam"))
    h.update_record(M(h, "sam"), d, {"status": "review"})
    decide(h, d, "approve", "amara", workflow="dms-document")
    assert read(h, d)["status"] == "released"
    assert "data-move" in row_of(tree_html(server, "rana", h), d)


# ------------------------------------------------------------------------------------------------ in the browser
# what the page does with a drag: its posts, answered with what the test says; the page asked for again gives the same tree
CATCH = UNTIL_JS + """
const out = {}, posted = [];
let answers = [];
window.fetch = (url, opts) => {
  opts = opts || {};
  if (opts.method === "POST") {
    posted.push({ url: String(url), body: String(opts.body) });
    const a = answers.shift();
    return a ? Promise.resolve(new Response(JSON.stringify(a), { status: a.ok ? 200 : 422, headers: { "Content-Type": "application/json" } }))
             : new Promise(() => {});
  }
  return Promise.resolve(new Response("<!doctype html><body>" + window.TREE + "</body>", { status: 200 }));
};
const say = () => { out.posted = posted; out.note = (document.querySelector(".ot-note") || {}).textContent || null;
  out.noted = document.querySelector(".ot-note") ? document.querySelector(".ot-note").className : null;
  document.getElementById("out").textContent = JSON.stringify(out); };
const row = (r) => document.querySelector('[data-place="' + r + '"]') || document.querySelector('a.ot-name[href$="/records/' + r + '"]');
const link = (r) => document.querySelector('a.ot-name[href$="/records/' + r + '"]');
const start = (src, dt) => src.dispatchEvent(new DragEvent("dragstart", { bubbles: true, dataTransfer: dt }));
const over = (t, dt) => t.dispatchEvent(new DragEvent("dragover", { bubbles: true, cancelable: true, dataTransfer: dt }));
const drop = (t, dt) => t.dispatchEvent(new DragEvent("drop", { bubbles: true, cancelable: true, dataTransfer: dt }));
const end = (src, dt) => src.dispatchEvent(new DragEvent("dragend", { bubbles: true, dataTransfer: dt }));
const drag = (src, target) => { const dt = new DataTransfer(); start(src, dt); over(target, dt); drop(target, dt); end(src, dt); };
"""


def in_chrome(tree: str, script: str) -> dict:
    page = ("<!doctype html><meta charset=utf-8><style>" + app_css() + "</style><body><main>" + tree
            + "<pre id=out></pre></main><script>window.TREE = " + json.dumps(tree).replace("</", "<\\/") + ";</script><script>"
            + NO_FRAMES_JS + "</script><script>" + assets.JS.replace("</script", "<\\/script") + "</script><script>"
            + after_load(CATCH + script) + "</script></body>")
    return chrome_json(doc=page, window=(1200, 1600), budget=6000, timeout=90)


def opened(tree: str) -> str:
    """The tree with everything open, so a row is there to drag."""
    return re.sub(r'<details data-id=', '<details open data-id=', tree)


def test_a_document_dropped_on_a_folder_asks_the_server_to_move_it_and_the_move_is_one_place_write(dms, server):
    h = dms
    where = space(h, "Manual")
    one, two = folder(h, "rana", "One", where), folder(h, "rana", "Two", where)
    d = ref(doc(h, "rana", "Hand washing", one))
    tree = opened(tree_html(server, "rana", h))
    got = in_chrome(tree, f"""
    answers.push({{ ok: true, ref: "{d}", from: "{ref(one)}", to: "{ref(two)}", path: "Manual › Two", title: "Hand washing" }});
    drag(link("{d}"), row("{ref(two)}"));
    until(() => document.querySelector(".ot-note .ot-undo"), "the notice").then(say).catch((e) => {{ out.error = e.message; say(); }});
    """)
    (post,) = got["posted"]
    assert post["url"].endswith(f"/records/{d}/place") and dict(urllib.parse.parse_qsl(post["body"])) == {"to": ref(two)}
    assert "Moved" in got["note"] and "Hand washing" in got["note"] and "Manual › Two" in got["note"] and "Undo" in got["note"]
    before, n = read(h, d), h.db.record_versions.count({"type": "Document", "id": d.split("/")[1]})
    code, _ = call(server, "POST", urllib.parse.urlparse(post["url"]).path, token(h, "rana"), form=dict(urllib.parse.parse_qsl(post["body"])))
    now = read(h, d)
    assert code == 200 and target(now["owned_by"]) == ref(two) and now["meta"] == before["meta"]
    assert h.db.record_versions.count({"type": "Document", "id": d.split("/")[1]}) == n


def test_a_place_that_will_not_take_it_shows_its_reason_and_nothing_is_asked(dms, server):
    h = dms
    where = space(h, "Manual")
    top = folder(h, "rana", "Top", where)
    inside = folder(h, "rana", "Inside", top)
    tree = opened(tree_html(server, "rana", h))
    got = in_chrome(tree, f"""
    const dt = new DataTransfer();
    start(link("{ref(top)}"), dt);
    const target = row("{ref(inside)}");
    out.dimmed = target.classList.contains("ot-nodrop");
    out.tip = target.title;
    out.fine = !row("{ref(where)}").classList.contains("ot-nodrop");   // its own space still takes it
    over(target, dt);
    out.reason = (document.querySelector(".ot-note") || {{}}).textContent;
    drop(target, dt); end(link("{ref(top)}"), dt);   // (a browser sends no drop here; one sent anyway is refused too)
    say();
    """)
    assert got["dimmed"] and "itself" in got["tip"] and got["fine"]
    assert "itself" in got["reason"] and got["posted"] == []
    assert "itself" in got["note"] and "error" in got["noted"]                            # the reason stays on the page


def test_a_place_a_package_locks_is_dimmed_with_the_servers_words(dms, server):
    h = dms
    t = proposal_template(h)
    release(h, t["template"])
    where = space(h, "Work")
    loose = doc(h, "rana", "Loose", where)
    tree = opened(tree_html(server, "rana", h))
    got = in_chrome(tree, f"""
    const dt = new DataTransfer();
    start(link("{ref(loose)}"), dt);
    const target = row("{t['vol1']}");
    out.dimmed = target.classList.contains("ot-nodrop"); out.tip = target.title;
    over(target, dt); drop(target, dt); end(link("{ref(loose)}"), dt);
    say();
    """)
    assert got["dimmed"] and "ocked" in got["tip"] and got["posted"] == []


def test_another_space_asks_first_and_cancel_asks_nothing(dms, server):
    h = dms
    a, b = space(h, "Alpha"), space(h, "Beta")
    d = ref(doc(h, "rana", "Plan", a))
    tree = opened(tree_html(server, "rana", h))
    got = in_chrome(tree, f"""
    answers.push({{ ok: true, ref: "{d}", from: "{ref(a)}", to: "{ref(b)}", path: "Beta", title: "Plan" }});
    drag(link("{d}"), row("{ref(b)}"));
    until(() => document.querySelector("dialog.ot-confirm"), "the question").then(() => {{
      out.asked = document.querySelector("dialog.ot-confirm p").textContent;
      out.before = posted.length;
      document.querySelector("dialog.ot-confirm .ot-cancel").click();
      return until(() => !document.querySelector("dialog.ot-confirm"), "the question to close");
    }}).then(() => {{
      out.after_cancel = posted.length;
      drag(link("{d}"), row("{ref(b)}"));
      return until(() => document.querySelector("dialog.ot-confirm"), "the question again");
    }}).then(() => {{
      document.querySelector("dialog.ot-confirm .ot-ok").click();
      return until(() => document.querySelector(".ot-note .ot-undo"), "the notice");
    }}).then(say).catch((e) => {{ out.error = e.message; say(); }});
    """)
    assert "Plan" in got["asked"] and "Beta" in got["asked"] and got["before"] == 0 and got["after_cancel"] == 0
    assert len(got["posted"]) == 1 and dict(urllib.parse.parse_qsl(got["posted"][0]["body"])) == {"to": ref(b)}


def test_a_drop_the_server_refuses_shows_its_words_and_undo_moves_it_back(dms, server):
    h = dms
    where = space(h, "Manual")
    one, two = folder(h, "rana", "One", where), folder(h, "rana", "Two", where)
    d = ref(doc(h, "rana", "Hand washing", one))
    tree = opened(tree_html(server, "rana", h))
    got = in_chrome(tree, f"""
    answers.push({{ ok: false, error: "Two takes nothing new: it is closed." }});
    drag(link("{d}"), row("{ref(two)}"));
    until(() => document.querySelector(".ot-note.error"), "the refusal").then(() => {{
      out.refused = document.querySelector(".ot-note").textContent;
      answers.push({{ ok: true, ref: "{d}", from: "{ref(one)}", to: "{ref(two)}", path: "Manual › Two", title: "Hand washing" }},
                   {{ ok: true, ref: "{d}", from: "{ref(two)}", to: "{ref(one)}", path: "Manual › One", title: "Hand washing" }});
      drag(link("{d}"), row("{ref(two)}"));
      return until(() => document.querySelector(".ot-note .ot-undo"), "the notice");
    }}).then(() => {{
      document.querySelector(".ot-note .ot-undo").click();
      return until(() => (document.querySelector(".ot-note") || {{}}).textContent.includes("back"), "the notice that it is back");
    }}).then(say).catch((e) => {{ out.error = e.message; say(); }});
    """)
    assert "takes nothing new" in got["refused"]
    assert [dict(urllib.parse.parse_qsl(p["body"]))["to"] for p in got["posted"]] == [ref(two), ref(two), ref(one)]   # the refused one, the move, its undo
    assert "back" in got["note"] and "Manual › One" in got["note"]
    # and the real server: the move and its undo are two moves, the history keeps both, and the version never changed
    n = h.db.record_versions.count({"type": "Document", "id": d.split("/")[1]})
    for to in (ref(two), ref(one)):
        code, _ = call(server, "POST", f"/records/{d}/place", token(h, "rana"), form={"to": to})
        assert code == 200
    assert target(read(h, d)["owned_by"]) == ref(one)
    assert h.db.events.count({"action": "record.moved", "subject": d}) == 2
    assert h.db.record_versions.count({"type": "Document", "id": d.split("/")[1]}) == n
