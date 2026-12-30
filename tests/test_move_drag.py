"""Dragging a row of the outline to another place (#194): the server draws which rows may be moved (a grip), which rows are
places and which types each refuses and why; the script drops a row on a place and asks the server (``Hub.place``, no new
version), asks first before another space, shows a refusal's reason, and offers Undo (a second move). The browser tests run
the real page and script in headless Chrome, with the POST caught and answered, or sent to the real endpoint.

Chrome needs its libraries here: NOVA_TEST_CHROME_LIBS=<dir>, as in tests/test_drag_in_browser.py."""
import json
import re
import urllib.parse
from html import unescape

import pytest

from chrome_helper import NO_FRAMES_JS, after_load, app_css, chrome_json
from conftest import UNTIL_JS, M, tree_org
from dmstree import ERRAND, decide, doc, errand, folder, in_force, link, pdf, proposal_template, read, ref, release, space, target
from nova.web import assets
from test_web import call, server, token  # noqa: F401 - server is a fixture


@pytest.fixture
def dms(hub):
    tree_org(hub)
    return hub


def tree_html(server, who: str, h) -> str:
    """The outline of the spaces as the server draws it for ``who``."""
    code, page = call(server, "GET", "/records/Space", token(h, who))
    assert code == 200
    start = page.index('<div class="otree', page.index("<main"))   # (the left panel is a tree too)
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
const point = (t, part) => { const b = t.getBoundingClientRect(); return { clientX: b.left + b.width / 2, clientY: b.top + b.height * (part === undefined ? 0.5 : part) }; };
const over = (t, dt, part) => t.dispatchEvent(new DragEvent("dragover", { bubbles: true, cancelable: true, dataTransfer: dt, ...point(t, part) }));   // the middle of the row, unless said
const drop = (t, dt, part) => t.dispatchEvent(new DragEvent("drop", { bubbles: true, cancelable: true, dataTransfer: dt, ...point(t, part) }));
const end = (src, dt) => src.dispatchEvent(new DragEvent("dragend", { bubbles: true, dataTransfer: dt }));
const drag = (src, target, part) => { const dt = new DataTransfer(); start(src, dt); over(target, dt, part); drop(target, dt, part); end(src, dt); };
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


@pytest.mark.integration   # a browser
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


@pytest.mark.integration   # a browser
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


@pytest.mark.integration   # a browser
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


@pytest.mark.integration   # a browser
def test_another_space_asks_first_in_the_server_s_words_and_cancel_moves_nothing(dms, server):
    h = dms
    a, b = space(h, "Alpha"), space(h, "Beta")
    d = ref(doc(h, "rana", "Plan", a))
    tree = opened(tree_html(server, "rana", h))
    got = in_chrome(tree, f"""
    const ask = {{ ok: false, error: "x", ask: {{ title: "Move “Plan” to the space “Beta”?", says: ["It gets a new key."], keep: "Alpha", lock_out: false, mark: "m1" }} }};
    answers.push(ask, ask, {{ ok: true, ref: "{d}", from: "{ref(a)}", to: "{ref(b)}", path: "Beta", title: "Plan" }});
    drag(link("{d}"), row("{ref(b)}"));
    until(() => document.querySelector("dialog.ot-confirm"), "the question").then(() => {{
      out.asked = document.querySelector("dialog.ot-confirm").textContent;
      out.before = posted.length;
      document.querySelector("dialog.ot-confirm .ot-cancel").click();
      return until(() => !document.querySelector("dialog.ot-confirm"), "the question to close");
    }}).then(() => {{
      out.after_cancel = posted.length;
      drag(link("{d}"), row("{ref(b)}"));
      return until(() => document.querySelector("dialog.ot-confirm"), "the question again");
    }}).then(() => {{
      document.querySelector("dialog.ot-confirm .ot-keep").checked = true;
      document.querySelector("dialog.ot-confirm .ot-ok").click();
      return until(() => document.querySelector(".ot-note .ot-undo"), "the notice");
    }}).then(say).catch((e) => {{ out.error = e.message; say(); }});
    """)
    assert all(x in got["asked"] for x in ("Move “Plan” to the space “Beta”?", "It gets a new key.", "“Alpha” goes on listing it"))
    said = [dict(urllib.parse.parse_qsl(p["body"])) for p in got["posted"]]
    assert got["before"] == got["after_cancel"] == 1 and said == [{"to": ref(b)}] * 2 + [{"to": ref(b), "agreed": "m1", "keep_listed": "1"}]


@pytest.mark.integration   # a browser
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


# ------------------------------------------------------------------------------------------------ "Move to…" and several at once
HELPERS = """
const key = (el, k) => el.dispatchEvent(new KeyboardEvent("keydown", { key: k, bubbles: true, cancelable: true }));
const tick = (el) => { el.checked = true; el.dispatchEvent(new Event("change", { bubbles: true })); };
const box = (r) => document.querySelector('.ot-pick[data-pick="' + r + '"]');
const moveto = (r) => document.querySelector('.ot-moveto[data-moveto="' + r + '"]');
const picker = () => document.querySelector("dialog.ot-picker");
const choices = () => Array.from(picker().querySelectorAll("option")).map((o) => ({ value: o.value, text: o.textContent, off: o.disabled }));
"""


def test_a_row_that_may_be_moved_has_a_box_and_move_to_and_one_that_may_not_has_neither(dms, server):
    h = dms
    t = proposal_template(h)
    release(h, t["template"])
    where = space(h, "Work")
    loose = doc(h, "rana", "Loose", where)
    page = tree_html(server, "rana", h)
    assert f'data-moveto="{ref(loose)}"' in page and f'data-pick="{ref(loose)}"' in page
    assert t["cover"] not in re.findall(r'data-moveto="([^"]+)"', page)                         # locked by its released template
    assert ref(where) not in re.findall(r'data-moveto="([^"]+)"', page)                        # a space is not moved
    assert "ot-tools" not in tree_html(server, "liam", h)                                        # a reader has none


@pytest.mark.integration   # a browser
def test_move_to_by_keyboard_only_names_each_place_by_its_path_and_disables_those_that_refuse(dms, server):
    h = dms
    where = space(h, "Manual")
    top = folder(h, "rana", "Top", where)
    inside = folder(h, "rana", "Inside", top)
    other = folder(h, "rana", "Other", where)
    tree = opened(tree_html(server, "rana", h))
    got = in_chrome(tree, HELPERS + f"""
    answers.push({{ ok: true, ref: "{ref(top)}", from: "{ref(where)}", to: "{ref(other)}", path: "Manual › Other", title: "Top" }});
    const a = link("{ref(top)}");
    a.focus();                                            // the row's one tab stop, with its box and "Move to…" after it
    out.tabs = {{ mine: moveto("{ref(top)}").tabIndex, box: box("{ref(top)}").tabIndex, others: moveto("{ref(other)}").tabIndex }};
    key(a, "m");                                          // no pointer: the key opens the picker
    out.opened = !!picker();
    out.focused = document.activeElement === picker().querySelector("input");
    out.options = choices();
    const sel = picker().querySelector("select");
    sel.value = "{ref(other)}";
    key(sel, "Enter");
    until(() => document.querySelector(".ot-note .ot-undo"), "the notice").then(say).catch((e) => {{ out.error = e.message; say(); }});
    """)
    assert got["tabs"] == {"mine": 0, "box": 0, "others": -1}                                     # one stop, not a tab for every row
    assert got["opened"] and got["focused"]
    by = {o["value"]: o for o in got["options"]}
    assert by[ref(other)]["text"] == "Manual › Other" and not by[ref(other)]["off"]
    assert by[ref(inside)]["off"] and "itself" in by[ref(inside)]["text"] and by[ref(top)]["off"]   # not in itself, or inside it
    assert by[ref(where)]["off"] and "(where it is)" in by[ref(where)]["text"]
    (post,) = got["posted"]
    assert post["url"].endswith(f"/records/{ref(top)}/place") and dict(urllib.parse.parse_qsl(post["body"])) == {"to": ref(other)}
    assert "Moved" in got["note"] and "Manual › Other" in got["note"]


@pytest.mark.integration   # a browser
def test_the_move_to_button_and_a_find_box_work_too(dms, server):
    h = dms
    where = space(h, "Manual")
    one, two = folder(h, "rana", "Alpha", where), folder(h, "rana", "Beta", where)
    d = ref(doc(h, "rana", "Plan", one))
    tree = opened(tree_html(server, "rana", h))
    got = in_chrome(tree, HELPERS + f"""
    answers.push({{ ok: true, ref: "{d}", from: "{ref(one)}", to: "{ref(two)}", path: "Manual › Beta", title: "Plan" }});
    moveto("{d}").click();
    const find = picker().querySelector("input");
    find.value = "bet"; find.dispatchEvent(new Event("input", {{ bubbles: true }}));
    out.found = choices().map((o) => o.value);
    key(find, "Enter");                                   // the first place that takes it
    until(() => document.querySelector(".ot-note .ot-undo"), "the notice").then(say).catch((e) => {{ out.error = e.message; say(); }});
    """)
    assert got["found"] == [ref(two)]
    assert dict(urllib.parse.parse_qsl(got["posted"][0]["body"])) == {"to": ref(two)} and got["posted"][0]["url"].endswith(f"/records/{d}/place")


@pytest.mark.integration   # a browser
def test_several_rows_selected_move_together_each_checked_on_its_own_and_the_refusals_are_listed(dms, server):
    h = dms
    where = space(h, "Manual")
    top = folder(h, "rana", "Top", where)
    inside = folder(h, "rana", "Inside", top)
    one, two, three = (ref(doc(h, "rana", n, where)) for n in ("One", "Two", "Three"))
    tree = opened(tree_html(server, "rana", h))
    got = in_chrome(tree, HELPERS + f"""
    answers.push({{ ok: true, ref: "{one}", from: "{ref(where)}", to: "{ref(inside)}", path: "Manual › Top › Inside", title: "One" }},
                 {{ ok: false, error: "Two cannot be moved: someone is revising it." }},
                 {{ ok: true, ref: "{three}", from: "{ref(where)}", to: "{ref(inside)}", path: "Manual › Top › Inside", title: "Three" }});
    [{ref(top)!r}, "{one}", "{two}", "{three}"].forEach((r) => tick(box(r)));
    out.bar = document.querySelector(".ot-selbar").textContent;
    out.on = document.querySelectorAll(".ot-row.ot-picked").length;
    document.querySelector(".ot-selbar .ot-selmove").click();
    const sel = picker().querySelector("select");
    sel.value = "{ref(inside)}";
    key(sel, "Enter");
    until(() => document.querySelector(".ot-note .ot-undo"), "the notice").then(say).catch((e) => {{ out.error = e.message; say(); }});
    """)
    assert "4 selected" in got["bar"] and got["on"] == 4
    assert [dict(urllib.parse.parse_qsl(p["body"]))["to"] for p in got["posted"]] == [ref(inside)] * 3 and \
        [p["url"].rsplit("/place", 1)[0].split("/records/")[1] for p in got["posted"]] == [one, two, three]   # the folder itself was never asked
    note = got["note"]
    assert "Moved 2 items to Manual › Top › Inside." in note
    assert "“Top” was not moved: It cannot be put in itself or inside itself." in note        # refused by the page, never asked
    assert "“Two” was not moved: Two cannot be moved: someone is revising it." in note         # refused by the server, in its words
    assert "error" in got["noted"] and "Undo" in got["note"]
    # the real server takes the two it was asked for, each as a move of its own
    for r in (one, three):
        code, _ = call(server, "POST", f"/records/{r}/place", token(h, "rana"), form={"to": ref(inside)})
        assert code == 200
    assert h.db.events.count({"action": "record.moved", "subject": {"$in": [one, two, three]}}) == 2


@pytest.mark.integration   # a browser
def test_shift_click_selects_a_stretch_and_a_selected_row_dragged_takes_the_others_with_it(dms, server):
    h = dms
    where = space(h, "Manual")
    target_folder = folder(h, "rana", "Target", where)
    for n in ("One", "Two", "Three", "Four"):
        doc(h, "rana", n, where)
    tree = opened(tree_html(server, "rana", h))
    got = in_chrome(tree, HELPERS + f"""
    const shift = (r) => link(r).dispatchEvent(new MouseEvent("click", {{ bubbles: true, cancelable: true, shiftKey: true }}));
    const mine = document.querySelector('[data-place="{ref(where)}"]').closest("li");
    const order = Array.from(mine.querySelectorAll('a.ot-name[data-move^="Document/"]')).map((a) => a.dataset.move);   // as drawn
    out.order = order;
    answers.push(...order.slice(0, 3).map((r) => ({{ ok: true, ref: r, from: "{ref(where)}", to: "{ref(target_folder)}", path: "Manual › Target", title: r }})));
    shift(order[0]); shift(order[2]);                     // a click each with Shift: the stretch between them
    out.picked = Array.from(document.querySelectorAll(".ot-pick:checked")).map((b) => b.dataset.pick);
    drag(link(order[1]), row("{ref(target_folder)}"));   // dragged by one of them: all three go
    until(() => document.querySelector(".ot-note .ot-undo"), "the notice").then(say).catch((e) => {{ out.error = e.message; say(); }});
    """)
    order = got["order"]
    assert len(order) == 4 and sorted(got["picked"]) == sorted(order[:3])                       # the stretch, not the fourth
    assert sorted(p["url"].split("/records/")[1].rsplit("/place", 1)[0] for p in got["posted"]) == sorted(order[:3])
    assert "Moved 3 items" in got["note"]


# ------------------------------------------------------------------------------------------------ a record under its own kind (#572)
@pytest.fixture
def errands(dms):
    """Document control and a type of the organization's own that sits in a space or under its own kind, beside its folders and documents."""
    in_force(dms, ERRAND)
    return dms


def said(html: str, r: str, attr: str) -> str:
    """What the row of ``r`` says in ``attr``, or ""."""
    m = re.search(rf' {attr}="([^"]*)"', row_of(html, r))
    return unescape(m.group(1)) if m else ""


def kept(h, r: str) -> tuple:
    rec = read(h, r)
    return target(rec["owned_by"]), target(rec.get("parent"))


def test_a_row_is_a_place_when_its_type_may_hold_one_the_member_moves_and_the_words_for_the_rest_are_said_once(errands, server):
    h = errands
    where = space(h, "Work")
    top = folder(h, "rana", "Top", where)
    d = ref(doc(h, "rana", "Hand washing", top))
    a = ref(errand(h, "Paint the shed", where))
    under, done = ref(errand(h, "Buy paint", a)), ref(errand(h, "Old one", where))
    h.update_record(M(h, "rana"), done, {"status": "done"})
    page = tree_html(server, "rana", h)
    for r in (a, under):                                                    # with something under it, and with nothing
        assert said(page, r, "data-move") == r and said(page, r, "data-type") == "Errand" and 'class="ot-grip"' in row_of(page, r)
        assert said(page, r, "data-place") == r and said(page, r, "data-takes") == "Errand" and not said(page, r, "data-refuses")
        assert f'data-moveto="{r}"' in page
    assert "takes nothing new: it is closed" in json.loads(said(page, done, "data-refuses"))["Errand"]
    assert said(page, ref(top), "data-takes").split() == ["Document", "DocumentFolder"]          # a folder holds no errand
    assert said(page, ref(where), "data-takes").split() == ["Document", "DocumentFolder", "Errand"]
    assert said(page, d, "data-move") == d and "data-place" not in row_of(page, d)                # a document holds nothing
    words = json.loads(unescape(re.search(r'<div class="otree[^>]* data-not-a-place="([^"]*)"', page).group(1)))
    assert words["Errand"] == "{place} is not a place an errand may be kept in." and set(words) == {"Document", "DocumentFolder", "Errand"}
    assert page.count("is not a place") == len(words)                                             # once a type, never once a row
    reader = tree_html(server, "liam", h)
    assert a in reader and not any(x in reader for x in ("data-move", "data-place", "data-takes", "data-not-a-place"))


def test_the_outline_of_a_space_draws_the_same_places_as_the_tree_beside_a_record(errands):
    from nova.web.outline import outline_html
    from nova.web.server import App
    h = errands
    a = ref(errand(h, "Paint the shed", space(h, "Work")))
    rana = M(h, "rana")
    page = outline_html(App(h), rana, h.outline(rana, "Space"), "Space")
    assert said(page, a, "data-takes") == "Errand" and "{place} is not a place an errand" in unescape(page[:page.index(">")])


@pytest.mark.integration   # a browser
def test_a_drop_on_a_row_with_nothing_under_it_moves_it_there_and_the_place_is_open(errands, server):
    h = errands
    where = space(h, "Work")
    a, b = ref(errand(h, "Paint the shed", where)), ref(errand(h, "Buy paint", where))
    tree = opened(tree_html(server, "rana", h))
    n = h.db.record_versions.count({"type": "Errand", "id": b.split("/")[1]})
    h.place(M(h, "rana"), b, a)
    after = tree_html(server, "rana", h)                                    # as the server draws it once moved: the row folded
    assert re.search(rf'<details data-id="{a}">', after)
    h.place(M(h, "rana"), b, ref(where))
    got = in_chrome(tree, f"""
    window.TREE = {json.dumps(after)};
    answers.push({{ ok: true, ref: "{b}", from: "{ref(where)}", to: "{a}", path: "Work › Paint the shed", title: "Buy paint" }});
    const dt = new DataTransfer();
    start(link("{b}"), dt);
    out.takes = !row("{a}").classList.contains("ot-nodrop") && !row("{ref(where)}").classList.contains("ot-nodrop");
    over(row("{a}"), dt);
    out.lit = row("{a}").classList.contains("ot-over");
    drop(row("{a}"), dt); end(link("{b}"), dt);
    until(() => document.querySelector(".ot-note .ot-undo"), "the notice").then(() => {{
      out.open = document.querySelector('details[data-id="{a}"]').open;
      out.space = document.querySelector('details[data-id="{ref(where)}"]').open;
      say();
    }}).catch((e) => {{ out.error = e.message; say(); }});
    """)
    assert got["takes"] and got["lit"] and got["open"] and got["space"]     # what was moved is in sight
    (post,) = got["posted"]
    assert dict(urllib.parse.parse_qsl(post["body"])) == {"to": a} and "Moved" in got["note"] and "Work › Paint the shed" in got["note"]
    code, _ = call(server, "POST", urllib.parse.urlparse(post["url"]).path, token(h, "rana"), form=dict(urllib.parse.parse_qsl(post["body"])))
    assert code == 200 and kept(h, b) == (a, a) and h.db.record_versions.count({"type": "Errand", "id": b.split("/")[1]}) == n


@pytest.mark.integration   # a browser
def test_a_drop_on_what_is_below_it_or_never_holds_it_posts_nothing_and_says_why(errands, server):
    h = errands
    where = space(h, "Work")
    a = ref(errand(h, "Paint the shed", where))
    b = ref(errand(h, "Buy paint", a))
    c = ref(errand(h, "Compare prices", b))
    d = ref(doc(h, "rana", "Hand washing", where))
    tree = opened(tree_html(server, "rana", h))
    key = h.key_of(a)
    got = in_chrome(tree, f"""
    drag(link("{a}"), row("{c}"));                        // onto what is two below it
    out.below = document.querySelector(".ot-note").textContent;
    const dt = new DataTransfer();
    start(link("{d}"), dt);                               // a document over an errand
    out.dimmed = row("{a}").classList.contains("ot-nodrop"); out.tip = row("{a}").title;
    out.space = row("{ref(where)}").classList.contains("ot-nodrop");
    over(row("{a}"), dt); drop(row("{a}"), dt); end(link("{d}"), dt);
    out.never = document.querySelector(".ot-note").textContent;
    drag(link("{c}"), row("{b}"));                        // onto where it is: nothing to ask
    say();
    """)
    assert "It cannot be put in itself or inside itself." in got["below"] and got["posted"] == []
    assert got["dimmed"] and not got["space"] and got["tip"] in got["never"]
    with pytest.raises(Exception) as no:
        h.place(M(h, "rana"), d, a)
    assert got["tip"] == str(no.value) == f"{key} is not a place a controlled document may be kept in."   # the server's own words


@pytest.mark.integration   # a browser
def test_move_to_by_keyboard_lists_what_may_hold_it_and_leaves_out_what_never_does(errands, server):
    h = errands
    where = space(h, "Work")
    top = ref(folder(h, "rana", "Top", where))
    d = ref(doc(h, "rana", "Hand washing", where))
    a = ref(errand(h, "Paint the shed", where))
    b, done = ref(errand(h, "Buy paint", a)), ref(errand(h, "Old one", where))
    h.update_record(M(h, "rana"), done, {"status": "done"})
    tree = opened(tree_html(server, "rana", h))
    got = in_chrome(tree, HELPERS + f"""
    answers.push({{ ok: true, ref: "{b}", from: "{a}", to: "{ref(where)}", path: "Work", title: "Buy paint" }});
    link("{d}").focus(); key(link("{d}"), "m");
    out.document = choices();
    picker().querySelector(".ot-cancel").click();
    link("{b}").focus(); key(link("{b}"), "m");
    out.errand = choices();
    const sel = picker().querySelector("select");
    sel.value = "{ref(where)}";
    key(sel, "Enter");
    until(() => document.querySelector(".ot-note .ot-undo"), "the notice").then(say).catch((e) => {{ out.error = e.message; say(); }});
    """)
    kinds = lambda opts: {o["value"].split("/")[0] for o in opts}  # noqa: E731
    assert kinds(got["document"]) == {"Space", "DocumentFolder"} and top in {o["value"] for o in got["document"]}
    assert kinds(got["errand"]) == {"Space", "Errand"}
    by = {o["value"]: o for o in got["errand"]}
    assert not by[ref(where)]["off"] and by[a]["off"] and "(where it is)" in by[a]["text"]
    assert by[done]["off"] and "it is closed" in by[done]["text"] and by[b]["off"] and "itself" in by[b]["text"]   # refused for now: listed, with why
    assert [dict(urllib.parse.parse_qsl(p["body"])) for p in got["posted"]] == [{"to": ref(where)}]


@pytest.mark.integration   # a browser
def test_where_a_row_is_now_is_read_from_the_row_above_it_not_from_a_place_beside_it(errands, server):
    """An errand shown under a document, which holds none (made before its type was narrowed): dropped on the errand beside it, it is asked
    for, not taken to be there already."""
    h = errands
    wide = {**ERRAND, "field": [{**ERRAND["field"][0], "target": ["Page"]}, *ERRAND["field"][1:]]}
    in_force(h, wide)
    where = space(h, "Work")
    d = doc(h, "rana", "Hand washing", where)
    first, second = (ref(errand(h, t, where, parent=link(d))) for t in ("Buy soap", "Fit a tap"))
    in_force(h, ERRAND)
    tree = opened(tree_html(server, "rana", h))
    assert "data-place" not in row_of(tree, ref(d)) and re.search(rf'<details open data-id="{ref(d)}">', tree)
    got = in_chrome(tree, f"""drag(link("{second}"), row("{first}")); say();""")
    assert [dict(urllib.parse.parse_qsl(p["body"])) for p in got["posted"]] == [{"to": first}]
