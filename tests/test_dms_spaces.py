"""Controlled documents are kept in document spaces and document folders (dms 13): never loose, never under another kind of
page (a test-only Note, tests/notes.py). A document controller makes a space, whoever may write documents makes folders
(which nest and have no review, no signature and no text of their own), and the upgrade moves what an older version left."""

import re

import pytest

from conftest import M, make_doc
from nova.hub import Denied, Invalid, member_ref
from notes import notes  # noqa: F401 - a fixture: dms and its demo, with a few notes (another kind of page)
from test_web import call, server, token  # noqa: F401 - server is a fixture


def _space(hub, name="Manual"):
    return hub.create_record(M(hub, "rana"), "DocumentSpace", {"name": name})


def _folder(hub, actor, title, owner, parent=None):
    data = {"title": title, "owned_by": {"reference": owner}}
    if parent:
        data["parent"] = {"reference": parent}
    return hub.create_record(actor, "DocumentFolder", data)


def _ref(v):
    """A reference as stored: the text, or the object with it."""
    return v.get("reference") if isinstance(v, dict) else v


def _named(hub, rtype, title):
    return next(p for p in hub.records.search(rtype, limit=None) if p.get("title") == title)


@pytest.fixture
def dms(notes):  # noqa: F811
    return notes[0]


def test_a_folder_is_a_page_that_holds_pages_and_shows_no_text_of_its_own(dms):
    hub = dms
    rt = hub.record_type("DocumentFolder")
    assert hub.is_a("DocumentFolder", "Folder") and hub.is_a("DocumentFolder", "Page") and rt.abstract is False
    assert {"DocumentSpace", "DocumentFolder"} <= set(hub.record_type("Document").owner["target"])   # and the others it may be kept in
    body = rt.field("body")
    assert body is not None and body["type"] == "markdown" and body["show"] is False   # kept, as a Page has it, never shown
    assert rt.layout == "record"


def test_a_document_is_kept_in_a_space_or_a_folder_never_loose_and_never_under_another_kind_of_page(dms):
    hub = dms
    rana = M(hub, "rana")
    with pytest.raises(Invalid):   # not loose
        hub.create_record(rana, "Document", {"title": "Loose"})
    wspace = hub.records.search("Notebook", limit=1)[0]
    with pytest.raises(Invalid):   # not owned by a notebook
        hub.create_record(rana, "Document", {"title": "In notes", "owned_by": {"reference": f"Notebook/{wspace['id']}"}})
    page = _named(hub, "Note", "Workshop handbook")
    space = _space(hub)
    sref = f"DocumentSpace/{space['id']}"
    with pytest.raises(Invalid):   # not under a note
        hub.create_record(rana, "Document", {"title": "Under a page", "owned_by": {"reference": sref},
                                             "parent": f"Note/{page['id']}"})
    with pytest.raises(Invalid):
        hub.create_record(rana, "Document", {"title": "Owned by a page", "owned_by": {"reference": f"Note/{page['id']}"}})
    top = make_doc(hub, rana, {"title": "At the top", "owned_by": {"reference": sref}})
    assert hub.owner_chain(hub.records.read("Document", top["id"])) == [sref]
    with pytest.raises(Invalid):   # moved under a note afterwards
        hub.update_record(rana, f"Document/{top['id']}", {"parent": f"Note/{page['id']}"})
    folder = _folder(hub, rana, "Procedures", sref)
    inside = make_doc(hub, rana, {"title": "In a folder", "parent": f"DocumentFolder/{folder['id']}"})
    rec = hub.records.read("Document", inside["id"])   # its owner and its parent are one record
    assert _ref(rec["owned_by"]) == f"DocumentFolder/{folder['id']}"
    assert hub.owner_chain(rec) == [f"DocumentFolder/{folder['id']}", sref]
    moved = hub.update_record(rana, f"Document/{top['id']}", {"owned_by": {"reference": f"DocumentFolder/{folder['id']}"}})
    assert _ref(moved["parent"]) == f"DocumentFolder/{folder['id']}"
    assert any(e["subject"] == f"Document/{top['id']}" and e["action"] == "record.updated"
               for e in hub.db.events.find({"subject": f"Document/{top['id']}"}))   # a move is on the track like any write


def test_folders_nest_and_a_folder_is_kept_in_a_space_or_a_folder_only(dms):
    hub = dms
    rana = M(hub, "rana")
    sref = f"DocumentSpace/{_space(hub)['id']}"
    a = _folder(hub, rana, "Quality", sref)
    b = _folder(hub, rana, "Procedures", f"DocumentFolder/{a['id']}", f"DocumentFolder/{a['id']}")
    c = _folder(hub, rana, "Service", f"DocumentFolder/{b['id']}", f"DocumentFolder/{b['id']}")
    assert hub.owner_chain(hub.records.read("DocumentFolder", c["id"])) == [f"DocumentFolder/{b['id']}",
                                                                            f"DocumentFolder/{a['id']}", sref]
    doc = make_doc(hub, rana, {"title": "Hand hygiene", "parent": f"DocumentFolder/{c['id']}"})
    assert hub.owner_chain(hub.records.read("Document", doc["id"]))[-1] == sref
    with pytest.raises(Invalid):   # a folder never sits under a document or a note, or loose
        hub.create_record(rana, "DocumentFolder", {"title": "Loose"})
    page = _named(hub, "Note", "Workshop handbook")
    with pytest.raises(Invalid):
        hub.create_record(rana, "DocumentFolder", {"title": "Under a page", "owned_by": {"reference": sref},
                                                   "parent": f"Note/{page['id']}"})
    with pytest.raises(Invalid):   # nor under itself, or under what it holds
        hub.update_record(rana, f"DocumentFolder/{a['id']}", {"parent": f"DocumentFolder/{c['id']}"})
    assert hub.records.read("DocumentFolder", c["id"]).get("body") in (None, "")   # no text of its own


def test_controllers_make_spaces_and_writers_make_folders_and_nobody_else_makes_either(dms):
    hub = dms
    hub.authz.delete([("group:document-author", "member", member_ref(who)) for who in ("sam", "liam")])  # the notes' writers
    rana, sam, liam = M(hub, "rana"), M(hub, "sam"), M(hub, "liam")
    assert "document-controller" in rana["roles"] and "document-author" not in sam["roles"]
    hub.set_roles(rana, "sam", sam["roles"] + ["document-author"])    # an author who is no controller
    sam = M(hub, "sam")
    with pytest.raises(Denied):
        hub.create_record(sam, "DocumentSpace", {"name": "Mine"})
    space = _space(hub)
    sref = f"DocumentSpace/{space['id']}"
    with pytest.raises(Denied):    # nor renames one
        hub.update_record(sam, sref, {"name": "Renamed by an author"})
    hub.update_record(rana, sref, {"name": "Quality manual"})
    assert hub.records.read("DocumentSpace", space["id"])["name"] == "Quality manual"
    folder = _folder(hub, sam, "Forms", sref)    # a writer of documents makes a folder in it, with no review or signature
    hub.update_record(sam, f"DocumentFolder/{folder['id']}", {"title": "Forms and templates"})
    assert hub.records.read("DocumentFolder", folder["id"]).get("status") is None
    assert not hub.record_type("DocumentFolder").signatures
    assert any(e["action"] == "record.created" for e in hub.db.events.find({"subject": f"DocumentFolder/{folder['id']}"}))
    assert "document-controller" not in liam["roles"] and "document-author" not in liam["roles"]
    with pytest.raises(Denied):
        hub.create_record(liam, "DocumentFolder", {"title": "Mine", "owned_by": {"reference": sref}})
    with pytest.raises(Denied):
        hub.create_record(liam, "DocumentSpace", {"name": "Mine"})
    assert hub.may_read(liam, "DocumentSpace")      # everyone reads where documents are kept


def _old(hub, title, parent=None, **kw):
    """A document as an older dms left it: owned by no one, and perhaps under a page (written straight to the store)."""
    rec = {"resourceType": "Document", "title": title, "status": "released", "keeper": "rana", **kw}
    if parent:
        rec["parent"] = parent
    return f"Document/{hub.records.create('Document', rec)['id']}"


def _run_upgrade(hub):
    dmspack = next(m for m in hub.pack.modules if m.id == "dms").module
    actor = {"id": "hub", "kind": "automation", "name": "Nova"}
    hub.upgrade_state = {}
    got, made, moved = {"more": True}, [], []
    while got and got.get("more"):
        got = dmspack.upgrade_spaces(hub, actor)
        made += got["spaces_and_folders_made"]
        moved += got["documents_moved"]
    return made, moved


def test_the_upgrade_moves_documents_into_a_space_and_folders_named_after_the_notes_they_sat_under(dms):
    hub = dms
    rana = M(hub, "rana")
    handbook, rooms = _named(hub, "Note", "Workshop handbook"), _named(hub, "Note", "How we work")
    kept = make_doc(hub, rana, {"title": "Already kept"})    # already in a space: left alone
    one = _old(hub, "Under the handbook", f"Note/{handbook['id']}")
    two = _old(hub, "Also under the handbook", f"Note/{handbook['id']}")
    three = _old(hub, "Under how we work", f"Note/{rooms['id']}")
    bare = _old(hub, "Under nothing")
    kept_before = hub.records.read("Document", kept["id"])
    made, moved = _run_upgrade(hub)
    spaces = [s for s in hub.records.search("DocumentSpace", limit=None) if s["name"] == "Controlled documents"]
    assert len(spaces) == 1 and len(moved) == 4
    sref = f"DocumentSpace/{spaces[0]['id']}"
    folders = {f["title"]: f for f in hub.records.search("DocumentFolder", limit=None) if _ref(f.get("owned_by")) == sref}
    assert set(folders) == {"Workshop handbook", "How we work"}    # one folder for each page, at the top of the space
    fref = lambda t: f"DocumentFolder/{folders[t]['id']}"
    for ref, where in ((one, fref("Workshop handbook")), (two, fref("Workshop handbook")), (three, fref("How we work"))):
        rec = hub.records.read(*ref.split("/", 1))
        assert _ref(rec["owned_by"]) == where and _ref(rec["parent"]) == where
        assert hub.owner_chain(rec) == [where, sref]
    top = hub.records.read(*bare.split("/", 1))
    assert _ref(top["owned_by"]) == sref and not top.get("parent")
    assert hub.records.read("Document", kept["id"])["owned_by"] == kept_before["owned_by"]   # untouched
    assert len(made) == 3 and sref in made
    ev = hub.db.events.find_one({"subject": one, "action": "record.updated"}, sort="-at") or {}
    assert "dms module 13" in str((ev.get("data") or {}).get("comment"))    # on the track, by Nova
    again, moved_again = _run_upgrade(hub)    # idempotent: nothing is moved or made twice
    assert again == [] and moved_again == []
    assert len([s for s in hub.records.search("DocumentSpace", limit=None) if s["name"] == "Controlled documents"]) == 1
    assert len([f for f in hub.records.search("DocumentFolder", limit=None) if f["title"] == "Workshop handbook"]) == 1


def test_the_upgrade_makes_no_space_when_every_document_is_kept_already(dms):
    hub = dms
    assert not any(s["name"] == "Controlled documents" for s in hub.records.search("DocumentSpace", limit=None))
    made, moved = _run_upgrade(hub)
    assert made == [] and moved == []
    assert not any(s["name"] == "Controlled documents" for s in hub.records.search("DocumentSpace", limit=None))


def test_the_sidebar_has_one_entry_document_spaces_and_the_documents_board_stays_under_views(dms, server):
    from nova.web.server import App
    hub = dms
    app = App(hub, dev=False)
    rana = hub.member("rana")
    shown = {v.id: v for v in app._sidebar_views(rana)}
    assert "dms-documents" in shown and shown["dms-documents"].title == "Documents"
    listed = {v.id for v in hub.views_for(rana)}
    for left_out in ("base-documentfolder-list", "base-document-list", "base-documentspace-list"):
        assert left_out not in shown and (left_out in listed or hub.view(left_out) is not None)
    tok = token(hub, "rana")
    side = call(server, "GET", "/", tok)[1]
    assert 'href="/records/DocumentSpace"' in side and 'href="/records/Document"' not in side
    assert 'href="/records/DocumentFolder"' not in side and 'href="/views/dms-documents"' in side
    assert "Controlled documents</a>" not in side and "Document folders</a>" not in side
    assert call(server, "GET", "/records/DocumentFolder", tok)[0] == 200    # still open by its address
    space = hub.records.search("DocumentSpace", limit=1)[0]
    page = call(server, "GET", f"/records/DocumentSpace/{space['id']}", tok)
    tabs = re.search(r'<nav class="tabs".*?</nav>', page[1], re.S)
    assert page[0] == 200 and not (tabs and "Controlled documents" in tabs.group(0))   # what it holds is in the tree beside it
    form = call(server, "GET", "/records/DocumentFolder/new", tok)[1]
    assert 'name="title"' in form
    # neither a folder nor a document has text of its own: no body box (a document's words are its file)
    assert form.count('name="body"') == 0 == call(server, "GET", "/records/Document/new", tok)[1].count('name="body"')


def _nav(html):
    """The second navigation column of a page, as html ("" when it has none)."""
    i = html.find('<nav class="subnav"')
    return html[i:html.find("</nav>", i)] if i >= 0 else ""


def test_a_documents_navigator_lists_document_spaces_and_a_notes_lists_notebooks_never_the_other_s(dms, server):
    hub = dms
    rana = M(hub, "rana")
    tok = token(hub, "rana")
    space = _space(hub, "Quality manual")
    sref = f"DocumentSpace/{space['id']}"
    folder = _folder(hub, rana, "Infection control", sref)
    fref = f"DocumentFolder/{folder['id']}"
    doc = make_doc(hub, rana, {"title": "Hand hygiene policy", "parent": fref})
    top = make_doc(hub, rana, {"title": "Quality policy", "owned_by": {"reference": sref}})
    other = _space(hub, "Forms")
    note = _named(hub, "Note", "Workshop handbook")
    book = hub.records.search("Notebook", limit=1)[0]

    def column(path):
        code, html = call(server, "GET", path, tok)
        assert code == 200
        return _nav(html)
    for path in (f"/records/Document/{doc['id']}", f"/records/DocumentFolder/{folder['id']}", f"/records/{sref}"):
        nav = column(path)
        assert "Document spaces" in nav, path
        assert f'href="/records/{sref}"' in nav and f'href="/records/DocumentSpace/{other["id"]}"' in nav
        assert fref in nav and f"Document/{doc['id']}" in nav and f"Document/{top['id']}" in nav   # the open space's folders and documents
        assert "Notebook" not in nav and "Note/" not in nav and "Sbir" not in nav and note["title"] not in nav
        menu = nav.split('<ul class="nav-menu">', 1)[1].split("</ul>", 1)[0]   # the top menu makes a space, and what the open space or folder takes
        assert re.findall(r">(New [^<]+)</a>", menu)[-1] == "New space", menu
        if path.endswith(sref) or "DocumentFolder" in path:   # a space or a folder is open: its own "+" is in the menu, under its name
            name = "Quality manual" if path.endswith(sref) else "Infection control"
            assert f"In {name}</li>" in menu and "New document folder" in menu and "New controlled document" in menu, menu
            assert menu.index(f"In {name}") < menu.index("New document folder") < menu.index("New space")
            opened = nav.split(f'aria-label="Add to {name}"', 1)[1].split("</ul>", 1)[0]
            links = lambda part: {(m.group(2), m.group(1)) for m in re.finditer(r'<a href="([^"]+)" data-modal>(New [^<]+)</a>', part)}
            assert links(menu) - {("New space", "/records/DocumentSpace/new")} == links(opened) != set()   # the very links of the row's "+"
        else:   # a document holds nothing: only a space may be made
            assert re.findall(r">(New [^<]+)</a>", menu) == ["New space"] and "In " not in menu, menu
        mine = nav.split(f'aria-label="Add to Quality manual"', 1)[1].split("</ul>", 1)[0]   # what a space takes is its own "+"
        assert sorted(re.findall(r">(New [^<]+)</a>", mine)) == ["New controlled document", "New document folder",
                                                                 "New document package", "New template"], mine
        assert f'href="/records/Document/new?owned_by={sref}"' in mine and "pagetree" not in nav and "+ Add under" not in nav
    nav = column(f"/records/Note/{note['id']}")      # and a note's lists notebooks and notes only
    assert f"Notebook/{book['id']}" in nav and note["title"] in nav
    assert "DocumentSpace" not in nav and "DocumentFolder" not in nav and "Document/" not in nav
    assert "Quality manual" not in nav and "Infection control" not in nav and "Hand hygiene policy" not in nav
    assert "New controlled document" not in nav and "New document folder" not in nav
    assert "Document spaces" not in nav


def test_the_navigator_beside_a_record_draws_the_same_tree_as_the_outline_with_the_current_record_marked(dms, server):
    """One tree style: the record page's column draws with the outline's classes (``ot-*``), the way down to the open
    record is open, the record is marked, titles come first with the key quiet (hover, tooltip), the state is a dot with
    its words, and the whole column reads with no script (``<details>``)."""
    hub = dms
    rana = M(hub, "rana")
    tok = token(hub, "rana")
    sref = f"DocumentSpace/{_space(hub, 'Quality manual')['id']}"
    a = _folder(hub, rana, "Procedures", sref)
    aref = f"DocumentFolder/{a['id']}"
    b = _folder(hub, rana, "Infection control", aref, aref)
    bref = f"DocumentFolder/{b['id']}"
    other = _folder(hub, rana, "Forms", sref)
    doc = make_doc(hub, rana, {"title": "Hand hygiene policy and the long title of it that a narrow column must cut", "parent": bref})
    code, html = call(server, "GET", f"/records/Document/{doc['id']}", tok)
    assert code == 200
    nav = _nav(html)
    assert 'class="subnav"' in nav and "pagetree" not in nav and 'class="branch"' not in nav
    assert nav.count("<script") == 0 and nav.count("<details") >= 5   # a toggle for each space and folder, and the "+" menus
    # the way to the open record is open, the record is the one marked, and a folder beside the path stays folded
    for ref in (sref, aref, bref):
        assert f'<details data-id="{ref}" open>' in nav, ref
    assert f'<details data-id="DocumentFolder/{other["id"]}">' in nav
    marked = re.findall(r'<div class="ot-row on">.*?</div>', nav, re.S)
    assert len(marked) == 1 and nav.count("aria-current=page") == 1   # the record in the tree
    here = marked[0]
    assert f'href="/records/Document/{doc["id"]}"' in here and "aria-current=page" in here and "Hand hygiene policy" in here
    # a row reads as the outline's: the key first and always there, then the title, whose whole words and state are in the tooltip
    key = hub.key_shown(hub.records.read("Document", doc["id"]))
    assert f'<span class="key">{key}</span> <span class="ot-title">Hand hygiene policy' in nav and "ot-key" not in nav
    assert f'title="{key} Hand hygiene policy and the long title of it that a narrow column must cut (Draft) · ' in nav   # the key too: a narrow column leaves it out
    # a draft is the same lozenge as the outline's, with its words; no kind badge on a row of another type
    assert re.search(r'<span class="ot-dot [a-z]+" role="img" title="Draft" aria-label="Draft"></span>', nav) and "badge" not in nav
    # a folder holds one below it, and says so on the right as the outline does
    assert re.search(r'<span class="ot-n" title="1 [a-z ]+" aria-label="1 [a-z ]+">1</span>', nav)
    # the same pieces as the outline: its icons and row classes, so one stylesheet draws both
    assert 'class="ot-name ot-document"' in nav and 'class="ot-name ot-folder"' in nav and 'class="ot-name ot-space"' in nav
    # folders before documents in a folder, as the outline has them
    top = make_doc(hub, rana, {"title": "Aardvark policy", "parent": aref})
    code, html = call(server, "GET", f"/records/Document/{doc['id']}", tok)
    inside = _nav(html).split(f'data-id="{aref}"', 1)[1]
    assert inside.index("Infection control") < inside.index("Aardvark policy")
    # the top "+ New" menu makes a space; each row that takes something has its own "+"; links go through record_href (the prefix)
    assert nav.count('class="menu-pop nav-new"') == 1 and f'href="/records/Document/new?owned_by={sref}"' in nav
    assert f'href="/records/DocumentFolder/new?owned_by={bref}" data-modal' in nav


def test_the_way_up_from_a_folder_at_the_top_of_its_space_reaches_the_space(dms):
    hub = dms
    rana = M(hub, "rana")
    space = _space(hub, "Breadcrumbs")
    sref = f"DocumentSpace/{space['id']}"
    top = _folder(hub, rana, "Top", sref)
    inner = _folder(hub, rana, "Inner", f"DocumentFolder/{top['id']}", parent=f"DocumentFolder/{top['id']}")
    up = [(r["resourceType"], r["id"]) for r in hub.ancestors(rana, f"DocumentFolder/{inner['id']}")]
    assert up == [("DocumentSpace", space["id"]), ("DocumentFolder", top["id"])]


def _crumb_texts(html):
    bar = html.split('class="crumbs">', 1)[1].split("</div>", 1)[0]
    return [re.sub(r"<[^>]+>", "", c).strip() for c in bar.split('<span class="sep">/</span>')]


def test_the_crumbs_of_every_record_in_a_space_go_records_then_the_space_with_no_type_list_between(dms, server):
    hub = dms
    rana = M(hub, "rana")
    tok = token(hub, "rana")
    space = _space(hub, "Crumb space")
    sref = f"DocumentSpace/{space['id']}"
    top = _folder(hub, rana, "Top folder", sref)
    tref = f"DocumentFolder/{top['id']}"
    doc = make_doc(hub, rana, {"title": "Deep policy", "parent": tref})
    loose = make_doc(hub, rana, {"title": "Policy at the top", "owned_by": {"reference": sref}})
    first = {}
    for kind, rec in (("DocumentFolder", top), ("Document", doc), ("Document", loose)):
        code, html = call(server, "GET", f"/records/{kind}/{rec['id']}", tok)
        assert code == 200
        c = _crumb_texts(html)
        assert c[0] == "Records" and "Crumb space" in c[1] and "Controlled documents" not in c and "Document folders" not in c, c
        first[rec["id"]] = c[1]
    assert len(set(first.values())) == 1, first
    # the space's own page keeps its type list: its way up reaches no space
    code, html = call(server, "GET", f"/records/DocumentSpace/{space['id']}", tok)
    assert _crumb_texts(html)[:2] == ["Records", hub.record_type("DocumentSpace").plural]


def test_a_note_in_a_notebook_has_the_notebook_as_its_second_crumb_the_same_way(dms, server):
    hub = dms
    tok = token(hub, "rana")
    note = hub.records.search("Note", limit=1)[0]
    code, html = call(server, "GET", f"/records/Note/{note['id']}", tok)
    assert code == 200
    c = _crumb_texts(html)
    assert c[0] == "Records" and c[1].startswith("NBK-") and hub.record_type("Note").plural not in c[:2], c


def test_a_new_folders_in_folder_choices_are_its_owner_and_what_is_inside_it_never_another_spaces_or_a_templates(dms, server):
    hub = dms
    rana = M(hub, "rana")
    tok = token(hub, "rana")
    mine, other = _space(hub, "SBIR documents"), _space(hub, "Quality manual")
    mref, oref = f"DocumentSpace/{mine['id']}", f"DocumentSpace/{other['id']}"
    here = _folder(hub, rana, "Monthly reviews", mref)
    deeper = _folder(hub, rana, "June", f"DocumentFolder/{here['id']}")
    away = _folder(hub, rana, "Procedures", oref)
    tpl = hub.create_record(rana, "Template", {"title": "Proposal template", "owned_by": {"reference": oref}})
    inner = _folder(hub, rana, "Template section", f"Template/{tpl['id']}")

    def choices(query):
        code, html = call(server, "GET", f"/records/DocumentFolder/new?{query}", tok)
        assert code == 200
        sel = html.split('<select name="owned_by"', 1)[1].split("</select>", 1)[0]   # the one Location
        return set(re.findall(r'<option value="([^"]+)"', sel)) - {""}
    got = choices(f"owned_by={mref}")   # made in a space: it and its folders, none of another space's
    assert got >= {mref, f"DocumentFolder/{here['id']}", f"DocumentFolder/{deeper['id']}"}
    assert not got & {f"DocumentFolder/{away['id']}", f"Template/{tpl['id']}", f"DocumentFolder/{inner['id']}"}   # nor a template, nor a folder in one
    got = choices(f"owned_by=DocumentFolder/{here['id']}")   # made in a folder: that folder and what is inside it
    assert got == {f"DocumentFolder/{here['id']}", f"DocumentFolder/{deeper['id']}"}
    assert {f"DocumentFolder/{away['id']}", f"DocumentFolder/{inner['id']}", f"Template/{tpl['id']}"} <= choices("")   # no owner given: every one, as before


def test_a_documents_edit_form_moves_it_only_within_its_own_space_and_names_each_place_by_its_path(dms, server):
    """Walk 4: a private space's record could be put, by its Edit form, in any folder of every space, the folders named
    alike and no space shown. A record already made is moved within the space it is kept in, each place named by its
    path from the space down, so two folders of one name are told apart."""
    hub = dms
    rana = M(hub, "rana")
    tok = token(hub, "rana")
    mine, other = _space(hub, "SBIR documents"), _space(hub, "Quality manual")
    mref, oref = f"DocumentSpace/{mine['id']}", f"DocumentSpace/{other['id']}"
    here = _folder(hub, rana, "Reviews", mref)
    deeper = _folder(hub, rana, "June", f"DocumentFolder/{here['id']}")
    away = _folder(hub, rana, "Reviews", oref)   # the same name, in another space
    doc = make_doc(hub, rana, {"title": "Summary", "parent": f"DocumentFolder/{deeper['id']}"})
    code, html = call(server, "GET", f"/records/Document/{doc['id']}?edit=1", tok)
    assert code == 200

    def options(name):
        sel = html.split(f'<select name="{name}"', 1)[1].split("</select>", 1)[0]
        return dict(re.findall(r'<option value="([^"]+)"[^>]*>([^<]*)</option>', sel))
    key = lambda rec: hub.records.read("DocumentFolder", rec["id"])["meta"]["key"]
    assert '<select name="parent"' not in html   # the parent follows the Location: it is asked once
    for name in ("owned_by",):
        got = options(name)
        assert f"DocumentFolder/{away['id']}" not in got and oref not in got, (name, got)   # nothing of another space
        assert got[f"DocumentFolder/{here['id']}"] == f"Reviews ({key(here)}), in SBIR documents", got
        assert got[f"DocumentFolder/{deeper['id']}"] == f"June ({key(deeper)}), in SBIR documents › Reviews", got
    assert mref in options("owned_by")   # kept at the top of its own space, still offered


def test_a_package_in_a_folder_says_its_folder_once_in_its_details(dms, server):
    hub = dms
    rana = M(hub, "rana")
    tok = token(hub, "rana")
    space = _space(hub, "SBIR documents")
    sref = f"DocumentSpace/{space['id']}"
    folder = _folder(hub, rana, "Proposals", sref)
    fref = f"DocumentFolder/{folder['id']}"
    inside = hub.create_record(rana, "DocumentPackage", {"title": "In a folder", "parent": {"reference": fref}, "owned_by": {"reference": fref}})
    top = hub.create_record(rana, "DocumentPackage", {"title": "At the top", "owned_by": {"reference": sref}})

    def details(rec):
        code, html = call(server, "GET", f"/records/DocumentPackage/{rec['id']}", tok)
        assert code == 200
        return html.split("<table class='kv'>", 1)[1].split("</table>", 1)[0]
    page = details(inside)
    assert "<th>Location</th>" in page and "<th>Folder</th>" not in page and page.count("Proposals") == 1, page
    page = details(top)   # no folder: only the space it is at the top of, still said
    assert "<th>Location</th>" in page and "<th>Folder</th>" not in page and page.count("SBIR documents") == 1, page


def test_the_new_space_dialog_has_cancel_alone_and_a_way_back_only_from_the_create_list(dms, server):
    hub = dms
    tok = token(hub, "rana")
    code, html = call(server, "GET", "/records/DocumentSpace/new", tok)   # from the document tree's "+ New": Cancel is the way out
    assert code == 200 and ">Cancel</a>" in html and "← Back" not in html and 'name="_from"' not in html
    code, html = call(server, "GET", "/records/DocumentSpace/new?from=start", tok)   # from the Create list: back to it, too
    assert code == 200 and ">Cancel</a>" in html and 'href="/start" data-modal>← Back</a>' in html and 'name="_from" value="start"' in html
    code, html = call(server, "POST", "/records/DocumentSpace", tok, form={"_from": "start", "name": ""})   # a refusal keeps it
    assert code == 422 and 'href="/start" data-modal>← Back</a>' in html
    code, html = call(server, "POST", "/records/DocumentSpace", tok, form={"name": ""})
    assert code == 422 and "← Back" not in html
    code, html = call(server, "GET", "/start", tok)
    assert 'href="/records/DocumentSpace/new?from=start" data-modal' in html
