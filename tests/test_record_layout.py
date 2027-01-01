"""A record's page, top to bottom, in one column: its header (key and title, one action row), a small workflow strip (the
workflow's stages: the one it is at ringed, the ones behind it plain, the ones ahead greyed, with the move buttons on the
stage they lead to), its content (text, its file shown in the page, a lead view, what belongs to it), the open work the
viewer is asked to do under it, the tabs at the bottom (Details first: one table of the fields and the record's facts) and
the comments."""

import html
import re

import pytest

from conftest import M, make_doc
from dmslib import SCRIPT
from nova.web.server import App
from test_office import docs, mock_cool, _page  # noqa: F401 - fixtures
from test_rules import _in_force
from test_web import call, server, token  # noqa: F401 - server is a fixture

BRIEF = '''id = "Brief"
key = "BRF"
scheme = "correspondence"
[[field]]
name = "title"
required = true
[[field]]
name = "body"
type = "markdown"
[[field]]
name = "status"
type = "choice"
choices = ["draft", "review", "published", "dropped"]
[lifecycle]
terminal = ["published", "dropped"]
field = "status"
initial = "draft"
[[lifecycle.transition]]
from = ["draft"]
to = "review"
label = "Send for review"
[[lifecycle.transition]]
from = ["review"]
to = "draft"
label = "Send back"
[[lifecycle.transition]]
from = ["review"]
to = "published"
label = "Publish"
by = "workflow"
[[lifecycle.transition]]
from = ["*"]
to = "dropped"
label = "Drop it"
'''

MEMO = '''id = "Memo"
key = "MEM"
scheme = "correspondence"
[[field]]
name = "title"
required = true
[[field]]
name = "body"
type = "markdown"
'''


def strip_of(page: str) -> str:
    assert 'class="wf-strip"' in page, "no workflow strip"
    return page.split('class="wf-strip"', 1)[1].split("</section>", 1)[0]


def item_of(strip: str, state: str) -> str:
    """The strip's list item of a stage: its words and the moves beside it."""
    chunks = re.split(r'(?=<li class="wfs-(?:past|now|future)")', strip)
    return next(c.split("</li>", 1)[0] for c in chunks[1:] if f">{state}</span>" in c.split("</li>", 1)[0])


def stages_of(strip: str) -> list[tuple[str, str]]:
    """(how the strip draws it: past, now or future, its words) of each stage, in order."""
    return re.findall(r'<li class="wfs-(past|now|future)"[^>]*>(?:<span class="visually-hidden">Now: </span>)?'
                      r'(?:<span class="wfs-ring">)?<span class="loz[^"]*">([^<]*)</span>', strip)


def test_the_strip_draws_the_stages_with_the_one_it_is_at_ringed_and_the_moves_together_beside_them(hub, server):
    _in_force(hub, BRIEF)
    jo = M(hub, "jo")
    ref = f"Brief/{hub.create_record(jo, 'Brief', {'title': 'Rota'})['id']}"
    tok = token(hub, "jo")
    page = call(server, "GET", f"/records/{ref}", tok)[1]
    strip = strip_of(page)
    assert '<ol class="wfs">' in strip and "Came from" not in strip
    assert stages_of(strip) == [("now", "Draft"), ("future", "Review")] and "Starts here" in strip   # not the whole path
    now = strip.split('class="wfs-now"', 1)[1].split("</li>", 1)[0]
    assert 'aria-current="step"' in strip and "wfs-ring" in now and "Now: " in now
    acts = strip.split('class="wfs-acts"', 1)[1]
    assert f'<form method="post" action="/records/{ref}/move" class="inline" data-quick>' in acts and "<button" not in item_of(strip, "Review")
    assert 'name="to" value="review"' in acts and ">Send for review" in acts and "Drop it" in acts
    assert f'href="/records/{ref}/workflow" data-modal>View workflow</a>' in page.split('rec-menu"', 1)[1].split("</details>", 1)[0]
    assert "wp-lifecycle" not in page and "issue-side" not in page  # no side column
    # after a move: the stage behind it is plain, the one ahead is greyed, and the one it is at is ringed
    code, _ = call(server, "POST", f"/records/{ref}/move", tok, form={"to": "review"})
    assert code == 303
    strip = strip_of(call(server, "GET", f"/records/{ref}", tok)[1])
    assert stages_of(strip) == [("past", "Draft"), ("now", "Review"), ("future", "Published")]
    assert "Starts here" not in strip and "Ends here" not in strip
    assert "Send back" in strip.split('class="wfs-acts"', 1)[1]
    # and the moves were not changed: made from the strip, they ask and refuse as before
    code, _ = call(server, "POST", f"/records/{ref}/move", tok, form={"to": "draft"})
    assert code == 303 and hub.records.read(*ref.split("/"))["status"] == "draft"
    strip = strip_of(call(server, "GET", f"/records/{ref}", tok)[1])                     # sent back: it came from the review, and goes there again
    assert stages_of(strip) == [("past", "Review"), ("now", "Draft"), ("future", "Review")] and "Starts here" not in strip
    assert strip.count(">Send for review") == 1
    hub.move_record(jo, ref, "dropped")
    strip = strip_of(call(server, "GET", f"/records/{ref}", tok)[1])
    assert "Ends here" in strip and [k for k, _ in stages_of(strip)] == ["past", "now"]


def test_the_stages_say_how_they_stand_in_words_and_the_ringed_one_pulses_slowly_unless_motion_is_off(hub, server):
    from nova.web import assets
    _in_force(hub, BRIEF)
    ref = f"Brief/{hub.create_record(M(hub, 'jo'), 'Brief', {'title': 'Rota'})['id']}"
    hub.move_record(M(hub, "jo"), ref, "review")
    strip = strip_of(call(server, "GET", f"/records/{ref}", token(hub, "jo"))[1])
    assert "<span class=\"visually-hidden\"> (done)</span>" in item_of(strip, "Draft")
    assert "<span class=\"visually-hidden\"> (not yet)</span>" in item_of(strip, "Published")
    assert strip.count('aria-current="step"') == 1
    css = assets.CSS
    assert "animation:wfs-pulse 3s" in css and "prefers-reduced-motion:reduce){.wfs-ring{animation:none}" in css
    assert ".wf-strip .wfs>li .loz{" in css and "opacity" not in css.split(".wf-strip .wfs>li .loz{", 1)[1].split("}", 1)[0]  # quiet colours, not faded


def test_a_state_only_its_workflow_reaches_says_so_and_has_no_button(hub, server):
    _in_force(hub, BRIEF)
    jo = M(hub, "jo")
    ref = f"Brief/{hub.create_record(jo, 'Brief', {'title': 'Rota'})['id']}"
    hub.move_record(jo, ref, "review")
    tok = token(hub, "jo")
    page = call(server, "GET", f"/records/{ref}", tok)[1]
    strip = strip_of(page)
    published = item_of(strip, "Published")
    assert "<button" not in published and "<a class=\"btn" not in published and "by its workflow" not in strip
    assert "Send back" in strip and "Drop it" in strip
    assert "Its workflow moves it" not in page


def test_a_move_the_viewer_may_not_make_has_no_button_and_its_reason_is_in_the_pages_menu(hub, server):
    from test_rules import _jobs
    _jobs(hub, walked=False)
    amara = M(hub, "amara")
    ref = f"Job/{hub.create_record(amara, 'Job', {'title': 'Fix the autoclave'})['id']}"
    hub.move_record(amara, ref, "doing")
    hub.move_record(amara, ref, "done", {"outcome": "Fixed"})  # Approve is signed, by the workshop director only
    director = strip_of(call(server, "GET", f"/records/{ref}", token(hub, "amara"))[1])
    assert re.search(r'<a class="btn [^>]*>Approve', director.split('class="wfs-acts"', 1)[1])
    other = next(m["id"] for m in hub.members("person") if m["id"] != "amara" and hub.may_read(m, "Job")
                 and "approved" in {x["to"] for x in hub.transition_screen(m, ref)["may_not"]})
    page = call(server, "GET", f"/records/{ref}", token(hub, other))[1]
    strip = strip_of(page)
    assert item_of(strip, "Approved") and ">Approve<" not in strip and ">Approve…" not in strip  # not theirs to make: no button, nor a greyed one
    assert page.count('class="rw-not"') == 1 and 'class="rw-not"' not in strip
    why = call(server, "GET", f"/records/{ref}/not-allowed", token(hub, other))[1].split("data-modal-body", 1)[1]
    assert "What I can’t do here, and why" in page and "Approve" in why  # the reason is a dialog away


def test_the_strip_of_a_type_that_says_no_states_is_plains_and_its_text_is_still_the_content(hub, server):
    _in_force(hub, MEMO)
    ref = f"Memo/{hub.create_record(M(hub, 'jo'), 'Memo', {'title': 'Note', 'body': 'Hello **there**'})['id']}"
    page = call(server, "GET", f"/records/{ref}", token(hub, "jo"))[1]
    strip = page.split('class="wf-strip"', 1)[1].split("</ol>", 1)[0]
    assert [x for x in ("Draft", "Active", "Archived") if x in strip] == ["Draft", "Active", "Archived"] and strip.count("wfs-now") == 1
    content = page.split('id="content"', 1)[1].split('<nav class="tabs"', 1)[0]
    assert "<strong>there</strong>" in content  # its text, in the content
    assert "<th>Title</th>" not in content  # its fields are the Details tab's


def test_the_page_is_one_column_the_tabs_are_at_the_bottom_and_land_on_themselves(hub, server):
    _in_force(hub, BRIEF)
    ref = f"Brief/{hub.create_record(M(hub, 'jo'), 'Brief', {'title': 'Rota', 'body': '# One\n\nText'})['id']}"
    tok = token(hub, "jo")
    page = call(server, "GET", f"/records/{ref}", tok)[1]
    assert "issue-side" not in page and 'class="issue' not in page
    assert page.index('class="wf-strip"') < page.index('id="content"') < page.index('<nav class="tabs"')
    tabs = page.split('<nav class="tabs"', 1)[1].split("</nav>", 1)[0]
    labels = re.findall(r">([^<]+)</a>", tabs)
    assert labels == ["Details", "History 1"]  # one that lists has its count, and one with nothing in it is no tab
    assert 'href="?tab=history#tabs"' in tabs and 'href="?tab=details#tabs"' in tabs
    assert re.search(r'href="\?tab=details#tabs" aria-current=page>Details<', tabs)  # the default
    assert "Text" in page.split('id="content"', 1)[1].split('<nav class="tabs"', 1)[0]
    # another tab: what is above is the same
    other = call(server, "GET", f"/records/{ref}?tab=history", tok)[1]
    assert other.split('<nav class="tabs"', 1)[0].split('id="content"', 1)[1] == \
        page.split('<nav class="tabs"', 1)[0].split('id="content"', 1)[1]
    assert re.search(r'href="\?tab=history#tabs" aria-current=page>History \d+<', other)
    # a tab's count is said once, on the tab: the heading of its panel is its plain name
    assert other.count("History 1") == 1 and '<h2 class="visually-hidden">History</h2>' in other
    # a tab that is not listed still opens at its address (a link kept from before)
    links = call(server, "GET", f"/records/{ref}?tab=links", tok)[1]
    assert re.search(r'href="\?tab=links#tabs" aria-current=page>Linked<', links) and '<h2 class="visually-hidden">Linked</h2>' in links


def test_the_details_tab_is_one_table_with_no_cards_and_the_records_facts_are_a_line_under_it(hub, server):
    _in_force(hub, BRIEF)
    jo = M(hub, "jo")
    ref = f"Brief/{hub.create_record(jo, 'Brief', {'title': 'Rota'})['id']}"
    hub.sign_record(jo, ref, "Seen it")
    tok = token(hub, "jo")
    page = call(server, "GET", f"/records/{ref}", tok)[1]
    above, tab = page.split('<nav class="tabs"', 1)
    assert "Followers" not in above and "on this version" not in above and "Kept with" not in above
    panel = tab.split('class="rec-tab"', 1)[1].split("</table>", 1)[0]
    assert panel.count("<table") == 1 and "<th>Assignee</th>" in panel and "<th>Title</th><td>Rota</td>" in panel   # (its header calls it a Brief)
    assert not any(f"<th>{row}</th>" in panel for row in ("Type", "Last changed", "Kept with", "Version"))
    foot = tab.split('class="kv-foot"', 1)[1].split("</div>", 1)[0]
    assert re.search(r"<span>Brief, changed \d{4}-\d\d-\d\d \d\d:\d\d\.</span>", foot)
    every = foot.split("<summary>All values</summary>", 1)[1]
    assert "<th>Title</th><td>Rota</td>" in every and "<th>Type</th><td>Brief</td>" in every and "<th>Last changed</th>" in every
    assert "rec-fact" not in tab and "<h2>Signatures</h2>" not in tab and "/follow" not in tab   # Follow is in the header only
    assert re.search(r">Signatures 1</a>", page)  # the count is on the tab, which has the signatures


def test_the_recap_of_what_a_move_ran_is_in_the_history_tab_and_not_above_the_content(hub, server):
    _in_force(hub, BRIEF)
    ref = f"Brief/{hub.create_record(M(hub, 'jo'), 'Brief', {'title': 'Rota'})['id']}"
    page = call(server, "GET", f"/records/{ref}", token(hub, "jo"))[1]
    assert 'id="activity"' not in page.split('<nav class="tabs"', 1)[0]  # nothing ran: no recap anywhere


# ---------------------------------------------------------------------------------------------------- its file
def _doc_with(hub, data: bytes, name: str, ctype: str):
    rana = M(hub, "rana")
    att = hub.add_file(rana, "Document", data, name, ctype)
    rec = make_doc(hub, rana, {"title": name, "number": "SOP-077", "status": "draft", "file": att})
    return f"Document/{rec['id']}", att["blob"]


def _content(page: str) -> str:
    return page.split('id="content"', 1)[1].split('<nav class="tabs"', 1)[0]


def test_a_pdf_is_shown_in_a_frame_from_its_own_address_and_that_address_serves_it_inline(docs):
    hub, _, _ = docs
    pdf = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"
    ref, blob = _doc_with(hub, pdf, "Policy.pdf", "application/pdf")
    app = App(hub, dev=True)
    code, _, body = _page(app, f"/records/{ref}")
    content = _content(body.decode())
    src = f"/records/{ref}/files/{blob}"
    assert code == 200 and f'<iframe class="doc-frame" src="{src}" title="Policy.pdf"' in content
    assert f'<a href="{src}" download>Download</a>' in content
    code, headers, data = _page(app, src)
    assert code == 200 and headers["Content-Type"] == "application/pdf" and data == pdf
    assert headers["Content-Disposition"].startswith("inline")


def test_an_image_is_shown_as_an_image(docs):
    hub, _, _ = docs
    png = b"\x89PNG\r\n\x1a\n" + b"\0" * 20
    ref, blob = _doc_with(hub, png, "Floor plan.png", "image/png")
    content = _content(_page(App(hub, dev=True), f"/records/{ref}")[2].decode())
    assert f'<img class="doc-image" src="/records/{ref}/files/{blob}" alt="Floor plan.png">' in content
    assert "<iframe" not in content


def test_an_office_file_is_framed_when_collabora_is_set_up_for_who_may_edit_it_the_editable_one(docs, mock_cool, monkeypatch):
    hub, ref, blob = docs
    monkeypatch.setenv("NOVA_COLLABORA_URL", mock_cool)
    monkeypatch.setenv("NOVA_WOPI_BASE", "http://172.17.0.1:8204")
    app = App(hub, dev=True)
    page = _page(app, f"/records/{ref}")[2].decode()
    content = _content(page)
    frame = f"/records/{ref}/office/file/{blob}?embed=1"   # a draft the person may edit: the embedded view is the editable one
    assert f'<iframe class="doc-frame doc-office" src="{frame.replace("&", "&amp;")}" title="Visitors.odt"' in content
    assert ">Full screen</a>" in content and ">Download</a>" in content and ">Edit document</a>" not in content  # beside it; the way in is at the top
    assert f'href="/records/{ref}/office/file/{blob}">Edit document</a>' in page
    assert content.count("<b>Visitors.odt</b>") == 1  # the file is listed once
    details = page.split('class="rec-tab"', 1)[1]
    assert "Visitors.odt" not in details.split("</table>", 1)[0]  # and not again among the values
    # what the frame loads: the document alone, editable, no comments column, and the editor's own policy
    code, headers, framed = _page(app, frame)
    framed = framed.decode()
    assert code == 200 and "permission=readonly" not in framed and "closebutton" not in framed
    body = framed.split("<body", 1)[1]
    assert 'id="office-frame"' in body and "office-side" not in body and "office-bar" not in body
    assert f"frame-src {mock_cool}" in headers["Content-Security-Policy"] and headers["Referrer-Policy"] == "same-origin"
    assert "frame-ancestors 'self'" in headers["Content-Security-Policy"]  # only Nova's own page may frame it
    full = _page(app, f"/records/{ref}/office/file/{blob}?view=1")[2].decode()
    assert "office-side" not in full and "closebutton=1" in full  # no comments beside the editor: they are on the record
    assert f'href="/records/{ref}#comments"' in full and "Back to the record" in full
    # one who may only read it sees it framed too, read only, without the editing button
    reader = _page(app, f"/records/{ref}", "jo")[2].decode()
    seen = _content(reader)
    assert "doc-office" in seen and "Edit document" not in reader and ">Read full screen</a>" in reader
    assert f"/office/file/{blob}?view=1&amp;embed=1" in seen
    assert "permission=readonly" in _page(app, f"/records/{ref}/office/file/{blob}?view=1&embed=1", "jo")[2].decode()


def test_the_frame_is_kept_from_taking_focus_and_skip_links_stand_before_and_after_it(docs, mock_cool, monkeypatch):
    """Collabora takes focus as it loads: the page holds the frame inert until a click on it or Enter on "Work in the
    document", so the first Tab goes to the page's own skip link; a "Skip the document" link comes before the frame and one
    after it."""
    from nova.web import assets
    hub, ref, blob = docs
    monkeypatch.setenv("NOVA_COLLABORA_URL", mock_cool)
    monkeypatch.setenv("NOVA_WOPI_BASE", "http://172.17.0.1:8204")
    page = _page(App(hub, dev=True), f"/records/{ref}")[2].decode()
    fig = _content(page).split('<figure class="rec-file" data-doc>', 1)[1].split("</figure>", 1)[0]
    before, rest = fig.split('<div class="doc-wrap">', 1)
    frame, after = rest.split("</div>", 1)
    assert 'Skip the document</a>' in before and "data-doc-work" in before and "Work in the document" in before
    end = re.search(r'href="#(doc-end-\d+)">Skip the document', before).group(1)
    assert f'id="{end}"' in after and 'href="#tabs">Skip the document</a>' in after   # the first jumps past, the last on to the tabs
    assert '<nav class="tabs" id="tabs"' in page
    assert "<iframe" in frame and " inert" not in frame  # the page's script makes it inert; with none it is as before
    assert "frame.inert = true" in assets.JS and "wrap.addEventListener(\"pointerdown\"" in assets.JS
    assert "if (focus) frame.focus()" in assets.JS and "docFocus();" in assets.JS


def test_back_from_the_editor_the_embedded_view_opens_the_file_as_it_is_now(docs, mock_cool, monkeypatch):
    """An address drawn before the editor saved names the file as it was: it is sent to the record's file now, whichever
    way it came (a page left open, the way back from its own page)."""
    from dmslib import collabora as cool
    hub, ref, blob = docs
    monkeypatch.setenv("NOVA_COLLABORA_URL", mock_cool)
    monkeypatch.setenv("NOVA_WOPI_BASE", "http://172.17.0.1:8204")
    app = App(hub, dev=True)
    old = f"/records/{ref}/office/file/{blob}?view=1&embed=1"
    assert _page(app, old)[0] == 200
    sess = hub.editor.open(M(hub, "rana"), ref, "file", blob)
    new = hub.add_file(M(hub, "rana"), "Document", cool.blank_document("odt") + b" ", "Visitors.odt", cool.mime_of("odt"))
    hub.editor.db.update({"_id": sess["_id"]}, {"$set": {"working": new["blob"]}})
    hub.editor.commit(M(hub, "rana"), hub.editor.open(M(hub, "rana"), ref, "file", blob))   # the editor saved a new version
    assert hub.records.read(*ref.split("/", 1))["file"]["blob"] == new["blob"]
    code, headers, _ = _page(app, old)
    assert code == 303 and headers["Location"] == f"/records/{ref}/office/file/{new['blob']}?view=1&embed=1"
    assert _page(app, headers["Location"])[0] == 200   # and the file it names now opens
    assert _page(app, f"/records/{ref}/office/file/{'0' * 64}?view=1&embed=1")[0] == 404   # one the record never held does not


def test_an_office_file_without_collabora_is_a_box_with_its_name_its_size_and_a_download(docs, monkeypatch):
    hub, ref, blob = docs
    monkeypatch.delenv("NOVA_COLLABORA_URL", raising=False)
    content = _content(_page(App(hub, dev=True), f"/records/{ref}")[2].decode())
    assert "<iframe" not in content and 'class="rec-file rec-file-box"' in content
    box = content.split('class="rec-file rec-file-box"', 1)[1].split("</figure>", 1)[0]
    assert "<b>Visitors.odt</b>" in box and " KB" in box
    assert f'<a href="/records/{ref}/files/{blob}" download>Download</a>' in box
    assert "comes with Collabora" in box


def test_an_unreachable_collabora_is_the_box_too(docs, monkeypatch):
    hub, ref, _ = docs
    monkeypatch.setenv("NOVA_COLLABORA_URL", "http://127.0.0.1:9")
    content = _content(_page(App(hub, dev=True), f"/records/{ref}")[2].decode())
    assert "<iframe" not in content and "comes with Collabora" in content


def test_every_address_of_the_new_page_carries_the_apps_prefix(docs, mock_cool, monkeypatch, tapas_runtime):
    """The strip's links, its buttons' forms, the tabs, the file and the frame: written as the page writes them, and
    put under the prefix like every other address (``nova/web/prefix.py``)."""
    from test_tapas_prefix import PREFIX, PUBLIC, addresses, pfx, sign_in
    hub, ref, blob = docs
    monkeypatch.setenv("NOVA_AUTH", "tapas")
    monkeypatch.setenv("NOVA_PUBLIC_URL", PUBLIC)
    monkeypatch.setenv("NOVA_COLLABORA_URL", mock_cool)
    pfx.forget()
    app = App(hub, dev=True)
    code, _, page = app.handle("GET", f"/records/{ref}", {**sign_in(hub, "rana"), pfx.PEER_HEADER: "10.1.2.3",
                                                         pfx.HEADER: PREFIX}, b"")
    pfx.forget()
    assert code == 200
    found = addresses(page)
    assert any(t == "iframe" and v.startswith(PREFIX + "/records/") for t, _, v in found)
    assert any(t == "a" and v.endswith("/workflow") and v.startswith(PREFIX + "/") for t, _, v in found)
    for tag, attr, value in found:
        if value.startswith("/") and not value.startswith("//"):
            assert value.startswith(PREFIX + "/") or value == PREFIX, (tag, attr, value)
            assert not value.startswith(PREFIX + PREFIX), value


def test_the_office_pages_carry_the_prefix_and_say_same_origin_in_tapas_mode(docs, mock_cool, monkeypatch, tapas_runtime):
    """The office page and its embed send their own Content-Security-Policy, so ``on_the_way_out`` leaves them alone:
    they write prefixed links themselves, carry the page script under a hash the policy allows, and a Referrer-Policy
    of same-origin (the gateway lets a frame through only when its Referer is a page of the app)."""
    import base64
    import hashlib
    import re
    from test_tapas_prefix import PREFIX, PUBLIC, addresses, pfx, sign_in
    hub, ref, blob = docs
    monkeypatch.setenv("NOVA_AUTH", "tapas")
    monkeypatch.setenv("NOVA_PUBLIC_URL", PUBLIC)
    monkeypatch.setenv("NOVA_COLLABORA_URL", PUBLIC + "/cool")
    monkeypatch.setenv("NOVA_COLLABORA_DISCOVERY_URL", mock_cool)
    pfx.forget()
    app = App(hub, dev=True)
    headers = {**sign_in(hub, "rana"), pfx.PEER_HEADER: "10.1.2.3", pfx.HEADER: PREFIX}
    for query in ("", "?view=1", "?view=1&embed=1"):
        code, h, page = app.handle("GET", f"/records/{ref}/office/file/{blob}{query}", headers, b"")
        assert code == 200, query
        assert h["Referrer-Policy"] == "same-origin", query
        text = page.decode()
        for tag, attr, value in addresses(page):
            if value.startswith("/") and not value.startswith("//"):
                assert value.startswith(PREFIX + "/"), (query, tag, attr, value)
        assert f'href="{PREFIX}/static/app.css"' in text or "embed" in query
        assert f'src="{PREFIX}{SCRIPT}"' in text
        assert f'data-back="{PREFIX}/records/' in text
        # the page script is there, and the policy lets exactly that script run
        script = re.search(r"<script>(.*?)</script>", text, re.S).group(1)
        digest = base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()
        assert f"script-src 'self' 'sha256-{digest}'" in h["Content-Security-Policy"], query
        assert PREFIX + PREFIX not in text  # never twice
    pfx.forget()


def test_a_record_whose_only_way_on_is_back_does_not_say_it_ends_there(hub, server):
    """"Ends here" is said at an end, not where the one way on is back to the stage it came from."""
    flow = BRIEF.split('[[lifecycle.transition]]\nfrom = ["review"]\nto = "published"', 1)[0]    # the review only goes back
    assert flow != BRIEF
    _in_force(hub, flow.replace('terminal = ["published", "dropped"]\n', "").replace(', "published", "dropped"]', "]"))
    jo = M(hub, "jo")
    ref = f"Brief/{hub.create_record(jo, 'Brief', {'title': 'Rota'})['id']}"
    hub.move_record(jo, ref, "review")
    strip = strip_of(call(server, "GET", f"/records/{ref}", token(hub, "jo"))[1])
    assert stages_of(strip) == [("past", "Draft"), ("now", "Review")] and "Ends here" not in strip
    assert "Send back" in strip.split('class="wfs-acts"', 1)[1]
