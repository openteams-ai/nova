"""Delete on the pages (#231): one "Delete…" in a record's "…" menu for whoever is on its type's Delete list, a dialog that asks why
(or says why not), the page of a deleted record, and the Deleted list in Settings, where an administrator restores it. Everything
is invented and built in code (tests/dmstree.py)."""
import re
import urllib.error
import urllib.parse
import urllib.request

import pytest

from conftest import M, tree_org
from dmstree import doc, folder, read, ref, release, space, template
from nova.deletion import DeletionMixin
from nova.hub import Hub
from nova.live import live_of
from nova.web.deletion_pages import DeletionPages
from nova.web.server import App
from test_web import call, opener, server, token  # noqa: F401 - server is a fixture

WHY = "Made twice"


@pytest.fixture
def dms(hub):
    tree_org(hub)
    return hub


def post(server, path, who, form):  # noqa: F811
    """Where a form sends the browser when it is taken, or the page (code, html) that says why it is not."""
    data = urllib.parse.urlencode(form).encode()
    req = urllib.request.Request(server + path, data=data, method="POST",
                                 headers={"Authorization": f"Bearer {who}", "Content-Type": "application/x-www-form-urlencoded"})
    try:
        with opener.open(req) as r:
            return r.status, r.read().decode()
    except urllib.error.HTTPError as exc:
        return (303, exc.headers["Location"]) if exc.code == 303 else (exc.code, exc.read().decode())


def test_delete_is_in_the_menu_of_whoever_is_on_the_delete_list_and_of_nobody_else(dms, server):
    h = dms
    sp = ref(space(h))
    d, f = ref(doc(h, "sam", "Field notes", sp)), ref(folder(h, "sam", "Drafts", sp))
    page = lambda r, who: call(server, "GET", f"/records/{r}", token(h, who))[1]
    for r in (d, f, sp):
        assert (f'href="/records/{r}/delete"' in page(r, "rana")) is h.may_delete(M(h, "rana"), r.split("/")[0]) is True, r
        assert "/delete" not in page(r, "liam"), r            # he reads documents and deletes none
        code, html = call(server, "GET", f"/records/{r}/delete", token(h, "liam"))
        assert code == 200 and "<form method=\"post\" action=\"/records/" + r + "/delete" not in html and "is for the" in html
        assert post(server, f"/records/{r}/delete", token(h, "liam"), {"reason": WHY})[0] == 403


def test_the_dialog_asks_why_and_goes_back_to_what_held_the_record(dms, server):
    h, who = dms, token(dms, "rana")
    sp = ref(space(h))
    f = ref(folder(h, "sam", "Drafts", sp))
    code, html = call(server, "GET", f"/records/{f}/delete", who)
    assert code == 200 and "Nothing is erased" in html and re.search(r'<textarea name="reason"[^>]* required', html)
    code, html = post(server, f"/records/{f}/delete", who, {"reason": " "})
    assert code == 422 and "Say why it is deleted" in html and 'name="reason"' in html
    code, html = post(server, f"/records/{f}/delete", who, {"reason": WHY, "_version": "9"})
    assert code == 409 and f">{WHY}</textarea>" in html        # what was typed is still there
    assert post(server, f"/records/{f}/delete", who, {"reason": WHY}) == (303, f"/records/{sp}")
    assert read(h, f)["status"] == "removed"
    assert post(server, f"/records/{sp}/delete", who, {"reason": WHY, "_back": f"/records/{sp}"}) == (303, "/records/Space")


def test_the_dialog_of_a_record_that_is_kept_says_why_and_asks_nothing(dms, server):
    h, who = dms, token(dms, "rana")
    sp = ref(space(h))
    t = ref(template(h, "sam", "Bid pack", sp))
    ref(doc(h, "sam", "Report", t))
    for r, said in ((sp, "It still holds 1 template. Move or delete it first."), (t, "Finish or cancel that work first.")):
        code, html = call(server, "GET", f"/records/{r}/delete", who)
        assert code == 200 and (said in html or "It still holds" in html) and 'name="reason"' not in html, r
    release(h, t)
    assert "is released" in call(server, "GET", f"/records/{t}/delete", who)[1]


def test_the_page_of_a_deleted_record_says_so_and_offers_nothing_but_restore_to_an_administrator(dms, server):
    h = dms
    sp = ref(space(h, "Old projects"))
    live_of(h).comment(M(h, "sam"), sp, "Is this one used?")
    h.delete_record(M(h, "rana"), sp, WHY)
    assert h.may_write(M(h, "rana"), "Space")   # who may write it changes it no more
    writers = call(server, "GET", f"/records/{sp}", token(h, "rana"))[1].split('<main', 1)[1]
    html = call(server, "GET", f"/records/{sp}", token(h, "sam"))[1]
    note = html.split('class="flash warning deleted-note"', 1)[1].split("</div>", 1)[0]
    assert "Deleted" in note and h.member("rana")["name"] in note and WHY in note and "an administrator can restore it" in note
    main = html.split('<main', 1)[1]
    for gone in ("?edit=1", "/delete\"", "/undelete", "/comments\"", "Reply</summary>", "/kind\"", "/attach\"", "Add to Old projects"):
        assert gone not in main and (gone not in writers or gone == "/undelete"), gone   # (rana owns the organization)
    assert "Is this one used?" in main                       # what was said on it is still read
    assert "Deleted" in call(server, "GET", f"/records/{sp}?tab=history", token(h, "sam"))[1]
    html = call(server, "GET", f"/records/{sp}", token(h, "amara"))[1]
    assert f'action="/records/{sp}/undelete"' in html
    assert post(server, f"/records/{sp}/undelete", token(h, "sam"), {})[0] == 403
    assert post(server, f"/records/{sp}/undelete", token(h, "amara"), {}) == (303, f"/records/{sp}")
    html = call(server, "GET", f"/records/{sp}", token(h, "amara"))[1]
    assert "deleted-note" not in html and f'href="/records/{sp}/delete"' in html


def test_a_record_with_no_comments_shows_the_box_alone_and_nothing_once_it_is_deleted(dms, server):
    h = dms
    sp = ref(space(h, "Old projects"))
    page = lambda: call(server, "GET", f"/records/{sp}", token(h, "sam"))[1]  # noqa: E731
    assert page().count('class="stack c-new"') == 1 and "No comments yet" not in page()
    h.delete_record(M(h, "rana"), sp, WHY)
    assert 'id="comments"' not in page() and "No comments yet" not in page()


def test_a_field_that_names_a_deleted_record_says_so(dms, server):
    h = dms
    d = ref(doc(h, "sam", "Field notes", space(h), keeper="sam"))
    w = ref(h.create_record(M(h, "sam"), "WatchedPage", {"title": "A page", "address": "https://example.org/a", "watcher": "sam",
                                                         "about": {"reference": d}}))
    shown = lambda r: call(server, "GET", f"/records/{r}", token(h, "sam"))[1].split("<main", 1)[1]
    assert "A page" in shown(d) and "Field notes" in shown(w) and "(deleted)" not in shown(w)
    h.delete_record(M(h, "sam"), d, WHY)
    assert "Field notes" in shown(w) and "(deleted)" in shown(w)      # what the page says of itself is not changed for it
    h.restore_record(M(h, "amara"), d)
    h.delete_record(M(h, "sam"), w, WHY)
    assert "deleted-note" in shown(w) and "A page" not in shown(d)    # and what named it says no more of it


def test_the_deleted_list_is_in_the_settings_of_an_administrator_and_restores(dms, server):
    h = dms
    sp = ref(space(h, "Old projects"))
    d = ref(doc(h, "sam", "Field notes", space(h), keeper="sam"))
    amara = token(h, "amara")
    assert "Nothing is deleted." in call(server, "GET", "/settings/deleted", amara)[1]
    h.delete_record(M(h, "rana"), sp, WHY)
    h.delete_record(M(h, "sam"), d, "Written elsewhere")
    assert 'href="/settings/deleted"' in call(server, "GET", "/records/Setup/setup", amara)[1]
    assert 'href="/settings/deleted"' not in call(server, "GET", "/records/Setup/setup", token(h, "sam"))[1]
    assert call(server, "GET", "/settings/deleted", token(h, "sam"))[0] == 403
    html = call(server, "GET", "/settings/deleted", amara)[1]
    rows = html.split('class="deleted-list"', 1)[1].split("</table>", 1)[0]
    assert rows.index("Field notes") < rows.index("Old projects")                       # the last deleted first
    assert "Written elsewhere" in rows and WHY in rows and h.member("rana")["name"] in rows and rows.count("/undelete\"") == 2
    assert post(server, f"/records/{d}/undelete", amara, {"_back": "/settings/deleted"}) == (303, "/settings/deleted")
    assert read(h, d)["status"] == "draft" and "Field notes" not in call(server, "GET", "/settings/deleted", amara)[1]


def test_the_move_page_of_a_move_that_puts_a_folder_aside_leads_to_the_delete_dialog(dms, server):
    h = dms
    f = ref(folder(h, "sam", "Drafts", space(h)))
    req = urllib.request.Request(f"{server}/records/{f}/move?to=removed", headers={"Authorization": f"Bearer {token(h, 'sam')}"})
    with pytest.raises(urllib.error.HTTPError) as went:
        opener.open(req)
    assert went.value.code == 303 and went.value.headers["Location"] == f"/records/{f}/delete"


@pytest.mark.parametrize("whole, part", [(App, DeletionPages), (Hub, DeletionMixin)])
def test_what_deleting_adds_takes_no_name_another_part_has(whole, part):
    """Restoring a version of a page has its own address and method, and so on: no name here hides another part's."""
    taken = {n: c.__name__ for c in whole.__mro__ if c not in (part, object) for n in vars(c) if not n.startswith("__")}
    assert {n: taken[n] for n in vars(part) if n in taken} == {}
