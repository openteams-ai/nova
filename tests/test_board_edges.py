"""A board offers a record moved by its workflow's edges the same dialogs its record page offers: a card dragged (or
moved with Move to...) to a column an edge of the open step reaches opens that edge's answer dialog, with the person to
pick for the work that follows; the move is made when the dialog is submitted, and the card stays put if it is
cancelled. Only the member the step is for is offered them."""

import html
import json
import re
import urllib.parse

import pytest

from chrome_helper import chrome_json
from conftest import M, set_access
from nova import views as viewmod
from nova.web.server import App
from test_web import call, server, token  # noqa: F401 - server is a fixture

CHORE = '''id = "Chore"
scheme = "workshop-visits"
title = "{title}"
{top}
[[field]]
name = "title"
required = true
[[field]]
name = "status"
type = "choice"
choices = ["waiting", "working", "finished"]
[lifecycle]
field = "status"
initial = "waiting"
abandoned = { "waiting" = "waiting", "working" = "working" }
'''

CHORE_FLOW = '''id = "chore-flow"
title = "Chore"
record = "Chore"
[start]
to = "waiting"
[[state]]
id = "waiting"
label = "Waiting"
[[state.work]]
id = "take"
title = "Take it up"
kind = "task"
[[state.work.fields]]
name = "note"
type = "text"
[[edge]]
id = "took"
label = "Start it"
from = "waiting"
to = "working"
[[state]]
id = "working"
label = "Working"
[[state.work]]
id = "do"
title = "Do it"
kind = "task"
[[state.work.fields]]
name = "note"
type = "text"
[[edge]]
id = "did"
label = "Finish it"
from = "working"
to = "finished"
[[state]]
id = "finished"
label = "Finished"
terminal = true
'''


@pytest.fixture
def chores(hub):
    rana, amara = M(hub, "rana"), M(hub, "amara")
    flow = 'workflow = { id = "chore-flow", when = "record.status in [\'waiting\', \'working\']" }'
    hub.approve(amara, "type", "Chore", hub.propose("type", rana, CHORE.replace("{top}", ""), "chores")["version"])
    hub.approve_workflow(amara, "chore-flow", hub.propose_workflow(rana, CHORE_FLOW, "chores")["version"])
    set_access(hub, "chore-flow", exits={"took": ["workshop-technician"], "did": ["workshop-technician"]})
    hub.approve(amara, "type", "Chore", hub.propose("type", rana, CHORE.replace("{top}", flow), "walked")["version"])
    return hub


def _chore(hub, title="Sweep"):
    return f"Chore/{hub.create_record(M(hub, 'amara'), 'Chore', {'title': title})['id']}"


def _board(hub, who="amara"):
    """The board of chores by status, as ``who`` is shown it."""
    one, wrong = viewmod.widget({"kind": "board", "type": "Chore", "group_by": "status"}, 0)
    assert not wrong, wrong
    me = M(hub, who)
    got = viewmod.compute(hub, me, viewmod.View(id="t", title="T", widgets=[one]))[0]
    return App(hub, dev=False).view_widget({"me": me, "query": {}, "path": "/views/t"}, me, got)


def _moves(page, ref):
    got = re.search(rf'data-card="{ref}" data-moves="([^"]*)"', page)
    return json.loads(html.unescape(got.group(1))) if got else None


def test_a_card_moved_by_its_workflow_s_edges_offers_the_dialog_of_each_edge_the_member_may_take(chores):
    hub = chores
    ref = _chore(hub)
    moves = _moves(_board(hub), ref)
    assert list(moves) == ["working"]  # the one edge out of waiting: not Finished, which no edge reaches from here
    got = moves["working"]
    run = next(r for r in hub.engine.runs(record=ref) if r["status"] == "running")
    item = hub.db.items.find_one({"run_id": run["id"], "status": {"$in": ["open", "claimed"]}})
    assert got["how"] == "screen" and got["label"] == "Start it…"
    assert got["href"].split("?")[0] == f"/items/{item['id']}/answer"
    assert urllib.parse.parse_qs(got["href"].split("?")[1]) == {"_back": ["/views/t"]}  # its one way on: no outcome to say
    assert _moves(_board(hub, "jo"), ref) is None  # a workshop-front-desk member is not who the step is for: a card, no moves


def test_the_dialog_of_an_edge_makes_the_move_when_it_is_submitted_and_the_card_waits_where_it_is_until_then(chores, server):
    hub = chores
    ref = _chore(hub)
    amara = token(hub, "amara")
    href = _moves(_board(hub), ref)["working"]["href"]
    code, dialog = call(server, "GET", href, amara)
    assert code == 200 and "Take it up" in dialog and 'action="/items/' in dialog
    assert hub.records.read(*ref.split("/"))["status"] == "waiting"  # looking at it moves nothing
    assert 'name="assign:' in dialog  # who does the work that follows, picked here
    iid = href.split("/")[2]
    pick = re.search(r'name="(assign:[^"]+)"', dialog).group(1)
    who = re.search(r'<option value="([^"]+)"', dialog.split(pick, 1)[1]).group(1)
    code, _ = call(server, "POST", f"/items/{iid}/complete", amara,
                   form={"_dialog": "1", "_back": "/views/t", pick: who})
    assert code == 200 or code == 303
    assert hub.records.read(*ref.split("/"))["status"] == "working"
    assert list(_moves(_board(hub), ref)) == ["finished"]  # the next edge, from where it is now


def _where(server, path, tok, form):
    """Where a form posted to ``path`` sends the browser (the redirect's address), and its status."""
    import urllib.error
    import urllib.request
    from test_web import opener
    req = urllib.request.Request(server + path, data=urllib.parse.urlencode(form).encode(), method="POST", headers={
        "Authorization": f"Bearer {tok}", "Content-Type": "application/x-www-form-urlencoded"})
    try:
        with opener.open(req) as r:
            return r.status, ""
    except urllib.error.HTTPError as exc:
        return exc.code, exc.headers.get("Location", "")


def test_a_board_move_to_list_without_the_script_goes_to_the_edge_s_dialog_and_moves_nothing_itself(chores, server):
    hub = chores
    ref = _chore(hub)
    amara = token(hub, "amara")
    href = _moves(_board(hub), ref)["working"]["href"]
    code, where = _where(server, f"/records/{ref}/move", amara, {"to": "working", "_ask": "1", "_back": "/views/t"})
    assert code == 303 and where == href  # the same dialog the drag opens
    assert hub.records.read(*ref.split("/"))["status"] == "waiting"
    code, _ = _where(server, f"/records/{ref}/move", amara, {"to": "finished", "_ask": "1"})  # no edge reaches it
    assert code in (403, 422) and hub.records.read(*ref.split("/"))["status"] == "waiting"


@pytest.mark.integration   # a browser
def test_in_a_browser_a_drag_to_an_edge_s_column_opens_its_dialog_cancelling_leaves_the_card_and_submitting_posts_it(chores, server):
    """Real headless Chrome, the board's own script: dragging a card to the column an edge reaches opens that edge's
    dialog (the answer dialog of the record page, with the person to pick); the card has not moved; cancelling leaves
    it where it was; submitting posts the dialog's form (to the step's complete, back to the board)."""
    from nova.web import assets
    hub = chores
    ref = _chore(hub)
    page = _board(hub)
    href = _moves(page, ref)["working"]["href"]
    code, dialog = call(server, "GET", href, token(hub, "amara"))
    assert code == 200
    script = """
    const out = [], calls = [], DIALOG = %s;
    setInterval(() => { document.getElementById("out").textContent = JSON.stringify(out); }, 50);
    window.addEventListener("error", (e) => out.push("ERR " + e.message));
    window.requestAnimationFrame = (f) => setTimeout(f, 0);  // headless Chrome may draw no frame: the script's frame runs now
    window.fetch = (url, opts) => {
      calls.push([String(url), (opts && opts.method) || "GET", opts && opts.body ? String(opts.body) : ""]);
      if (!opts || !opts.method) return Promise.resolve(new Response(DIALOG, { status: 200 }));
      return new Promise(() => {});  // a post is never answered here
    };
    const card = document.querySelector('[data-card="%s"]');
    const where = () => card.closest(".col").dataset.col;
    const working = document.querySelector('.col[data-col="working"]');
    const finished = document.querySelector('.col[data-col="finished"]');
    // the script's work (a frame, a fetch, a dialog) is real time; wait for it, not for a time
    const until = (fn) => new Promise((go) => { const t = () => (fn() ? go() : setTimeout(t, 20)); t(); });
    const dialog = () => document.querySelector("dialog.form-modal .fm-body form");
    const dt = new DataTransfer();
    card.dispatchEvent(new DragEvent("dragstart", { bubbles: true, dataTransfer: dt }));
    until(() => working.classList.contains("drop-ok")).then(() => {
      out.push(working.classList.contains("drop-ok"), finished.classList.contains("drop-ok"));
      working.dispatchEvent(new DragEvent("drop", { bubbles: true, cancelable: true, dataTransfer: dt }));
      return until(dialog);
    }).then(() => {
      const dlg = document.querySelector("dialog.form-modal");
      out.push(true, where(), calls.map((c) => c[0]), !!dlg.querySelector('select[name^="assign:"]'));
      dlg.querySelector("[data-modal-close]").click();
      out.push(document.querySelector("dialog.form-modal"), where());
      // a dialog opened at once after the cancelled one (its own close event has not fired yet) stays open
      const a = document.createElement("a");
      a.href = "%s"; a.dataset.modal = ""; a.textContent = "again"; document.body.appendChild(a);
      a.click();
      return until(dialog).then(() => new Promise((go) => setTimeout(go, 0)));  // a turn for the stale event
    }).then(() => {
      out.push(!!dialog());
      document.querySelector("dialog.form-modal [data-modal-close]").click();
      const form = card.querySelector("form.move-to");  // and from the keyboard: Move to... Working
      form.elements.to.value = "working";
      form.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
      return until(dialog);
    }).then(() => {
      const form = dialog();
      form.querySelectorAll("select[required]").forEach((sel) => { sel.selectedIndex = sel.options.length - 1; });  // who
      form.requestSubmit();
      return until(() => calls.some((c) => c[1] === "POST"));
    }).then(() => {
      const post = calls.find((c) => c[1] === "POST");
      out.push(post[0], new URLSearchParams(post[2]).has("_dialog"), where(), "end");
    }).catch((e) => { out.push("ERR " + e); });
    """ % (json.dumps(dialog).replace("</", "<\\/"), ref, href)
    doc = ("<!doctype html><meta charset=utf-8><body><main>" + page + "<pre id=out></pre></main><script>"
           + assets.JS.replace("</script", "<\\/script") + "</script><script>window.addEventListener('load', () => {" + script
           + "});</script></body>")
    got = chrome_json(doc=doc, budget=300000)
    iid = href.split("/")[2]
    assert got == [True, False,  # the edge's column may be dropped on, the one no edge reaches may not
                   True, "waiting", [href], True,  # its dialog is open, the person is to be picked, the card has not moved
                   None, "waiting",  # cancelled: the dialog is gone and the card is where it was
                   True,  # a dialog opened at once after it stays open (its stale close event shuts nothing)
                   f"file:///items/{iid}/complete", True, "waiting", "end"], json.dumps(got)
