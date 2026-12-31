"""Controlled documents are kept in spaces and document folders (dms 13): never loose, never under another kind of
page (a test-only Note, tests/notes.py). A document controller makes a space, whoever may write documents makes folders
(which nest and have no review, no signature and no text of their own), and the upgrade moves what an older version left."""

import re

import pytest

from conftest import M, make_doc
from nova.hub import Denied, Invalid, member_ref
from nova.natural import natural_key
from nova.setup_space import SETUP_REF
from notes import notes  # noqa: F401 - a fixture: dms and its test data, with a few notes (another kind of page)
from panel_lines import panel_of
from panel_yard import entries, marked, spaces_in
from test_web import call, server, token  # noqa: F401 - server is a fixture


def _space(hub, name="Manual"):
    return hub.create_record(M(hub, "rana"), "Space", {**hub.space_defaults("Space"), "name": name})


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
    assert {"Space", "DocumentFolder"} <= set(hub.record_type("Document").owner["target"])   # and the others it may be kept in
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
    sref = f"Space/{space['id']}"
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
    sref = f"Space/{_space(hub)['id']}"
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
        hub.create_record(sam, "Space", {**hub.space_defaults("Space"), "name": "Mine"})
    space = _space(hub)
    sref = f"Space/{space['id']}"
    with pytest.raises(Denied):    # nor renames one
        hub.update_record(sam, sref, {"name": "Renamed by an author"})
    hub.update_record(rana, sref, {"name": "Quality manual"})
    assert hub.records.read("Space", space["id"])["name"] == "Quality manual"
    folder = _folder(hub, sam, "Forms", sref)    # a writer of documents makes a folder in it, with no review or signature
    hub.update_record(sam, f"DocumentFolder/{folder['id']}", {"title": "Forms and templates"})
    assert hub.record_type("DocumentFolder").stages is None and hub.records.read("DocumentFolder", folder["id"])["status"] == "active"
    assert not hub.record_type("DocumentFolder").signatures
    assert any(e["action"] == "record.created" for e in hub.db.events.find({"subject": f"DocumentFolder/{folder['id']}"}))
    assert "document-controller" not in liam["roles"] and "document-author" not in liam["roles"]
    with pytest.raises(Denied):
        hub.create_record(liam, "DocumentFolder", {"title": "Mine", "owned_by": {"reference": sref}})
    with pytest.raises(Denied):
        hub.create_record(liam, "Space", {**hub.space_defaults("Space"), "name": "Mine"})
    assert hub.may_read(liam, "Space")      # everyone reads where documents are kept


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
    spaces = [s for s in hub.records.search("Space", limit=None) if s["name"] == "Controlled documents"]
    assert len(spaces) == 1 and len(moved) == 4
    sref = f"Space/{spaces[0]['id']}"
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
    assert len([s for s in hub.records.search("Space", limit=None) if s["name"] == "Controlled documents"]) == 1
    assert len([f for f in hub.records.search("DocumentFolder", limit=None) if f["title"] == "Workshop handbook"]) == 1


def test_the_upgrade_makes_no_space_when_every_document_is_kept_already(dms):
    hub = dms
    assert not any(s["name"] == "Controlled documents" for s in hub.records.search("Space", limit=None))
    made, moved = _run_upgrade(hub)
    assert made == [] and moved == []
    assert not any(s["name"] == "Controlled documents" for s in hub.records.search("Space", limit=None))


def test_the_first_column_has_the_spaces_and_no_list_of_documents_and_the_documents_view_is_in_setup(dms, server):
    hub = dms
    tok = token(hub, "rana")
    home = call(server, "GET", "/", tok)[1]
    assert entries(home) == ["Your work"]
    names = [hub.title(r) for t in hub.space_types() for r in hub.search_records(M(hub, "rana"), t, limit=None)]
    assert spaces_in(home) == ["Setup", *sorted(names, key=natural_key)] and "Quality manual" in names
    assert '<a href="/records/Space">Spaces</a>' in panel_of(home)   # over them, the way to all of them as an outline
    assert 'href="/records/Document"' not in home and 'href="/records/DocumentFolder"' not in home
    assert 'href="/views/dms-documents"' not in home
    # the module's own view is not one of the generated lists, is found among the views in Setup, and opens
    listed = {v.id: v for v in hub.views_for(hub.member("rana"))}
    assert listed["dms-documents"].title == "Documents" and not listed["dms-documents"].generated
    assert f'href="/records/{hub.view_type()}"' in panel_of(call(server, "GET", f"/records/{SETUP_REF}", tok)[1])
    views = call(server, "GET", f"/records/{hub.view_type()}", tok)[1]
    assert "/dms-documents" in views[views.index('<main id="main"'):]
    assert call(server, "GET", "/views/dms-documents", tok)[0] == 200
    assert call(server, "GET", "/records/DocumentFolder", tok)[0] == 200    # still open by its address
    space = hub.records.search("Space", limit=1)[0]
    page = call(server, "GET", f"/records/Space/{space['id']}", tok)
    tabs = re.search(r'<nav class="tabs".*?</nav>', page[1], re.S)
    assert page[0] == 200 and not (tabs and "Controlled documents" in tabs.group(0))   # what it holds is in the panel beside it
    form = call(server, "GET", "/records/DocumentFolder/new", tok)[1]
    assert 'name="title"' in form
    # neither a folder nor a document has text of its own: no body box (a document's words are its file)
    assert form.count('name="body"') == 0 == call(server, "GET", "/records/Document/new", tok)[1].count('name="body"')


def _makes(panel: str, name: str) -> set[tuple[str, str]]:
    """What the "+" on the line of a space or folder offers, with where each leads."""
    menu = panel.split(f'aria-label="Add to {name}"', 1)[1].split("</ul>", 1)[0]
    menu = re.sub(r'<span class="from"><span class="visually-hidden">, from </span>[^<]*</span>', "", menu)   # (which module each comes from)
    return {(m.group(2), m.group(1)) for m in re.finditer(r'<a href="([^"]+)" data-modal>(New [^<]+)</a>', menu)}


def test_a_documents_page_lists_what_its_space_holds_and_a_notes_what_its_notebook_holds_never_what_is_in_the_other(dms, server):
    hub = dms
    rana = M(hub, "rana")
    tok = token(hub, "rana")
    space = _space(hub, "Quality binder")
    sref = f"Space/{space['id']}"
    folder = _folder(hub, rana, "Infection control", sref)
    fref = f"DocumentFolder/{folder['id']}"
    doc = make_doc(hub, rana, {"title": "Hand hygiene policy", "parent": fref})
    top = make_doc(hub, rana, {"title": "Quality policy", "owned_by": {"reference": sref}})
    other = _space(hub, "Forms")
    away = make_doc(hub, rana, {"title": "Request form", "owned_by": {"reference": f"Space/{other['id']}"}})
    note = _named(hub, "Note", "Workshop handbook")
    book = hub.records.search("Notebook", limit=1)[0]
    bref = f"Notebook/{hub.ancestors(rana, 'Note/' + note['id'])[0]['id']}"

    def beside(path):
        code, html = call(server, "GET", path, tok)
        assert code == 200 and '<nav class="subnav"' not in html, path   # no second column
        return panel_of(html)
    listed = lambda nav: re.sub(r'<ul class="ot-menu">.*?</ul>', "", nav, flags=re.S)   # noqa: E731 - without what each "+" offers
    spaces = [f'href="/records/{r}"' for r in (sref, f"Space/{other['id']}", f"Notebook/{book['id']}", bref)]
    made = [("New controlled document", f"/records/Document/new?owned_by={sref}"), ("New document folder", f"/records/DocumentFolder/new?owned_by={sref}"),
            ("New document package", f"/records/DocumentPackage/new?owned_by={sref}"), ("New picture", f"/records/SpacePicture/new?owned_by={sref}"),
            ("New template", f"/records/Template/new?owned_by={sref}")]
    for path in (f"/records/Document/{doc['id']}", f"/records/{fref}", f"/records/{sref}"):
        nav = beside(path)
        assert all(s in nav for s in spaces), path   # every space there is
        assert f'href="/records/{fref}"' in nav and f'href="/records/Document/{top["id"]}"' in nav   # what the open one holds
        assert (f'href="/records/Document/{doc["id"]}"' in nav) is ("Document/" in path), path   # and what is in a folder, where the page is in it
        assert away["id"] not in nav and "/Note/" not in listed(nav) and note["title"] not in nav, path   # nothing of what is in a closed one
        assert 'href="/records/Space/new" data-modal title="New space"' in nav
        assert _makes(nav, "Quality binder") == set(made), path
        assert {words for words, _ in _makes(nav, "Infection control")} >= {"New controlled document", "New document folder"}
        assert _makes(nav, hub.title(book)) == {("New note", f"/records/Note/new?owned_by=Notebook/{book['id']}")}   # a notebook takes notes
    nav = beside(f"/records/Note/{note['id']}")      # and beside a note, its notebook is the open one
    assert all(s in nav for s in spaces) and f'href="/records/Note/{note["id"]}"' in nav
    assert "/DocumentFolder/" not in listed(nav) and "/Document/" not in listed(nav)
    assert "Infection control" not in nav and "Hand hygiene policy" not in nav and "Quality policy" not in nav


def test_the_panel_beside_a_record_draws_the_same_tree_as_the_outline_with_the_current_record_marked(dms, server):
    """One tree style: the panel draws with the outline's classes (``ot-*``), the way down to the open record is open, the record is
    marked, titles come first with the key quiet (hover, tooltip), the state is a dot with its words, and the whole of it reads with
    no script (``<details>``)."""
    hub = dms
    rana = M(hub, "rana")
    tok = token(hub, "rana")
    sref = f"Space/{_space(hub, 'Quality manual')['id']}"
    a = _folder(hub, rana, "Procedures", sref)
    aref = f"DocumentFolder/{a['id']}"
    b = _folder(hub, rana, "Infection control", aref, aref)
    bref = f"DocumentFolder/{b['id']}"
    other = _folder(hub, rana, "Forms", sref)
    doc = make_doc(hub, rana, {"title": "Hand hygiene policy and the long title of it that a narrow column must cut", "parent": bref})
    code, html = call(server, "GET", f"/records/Document/{doc['id']}", tok)
    assert code == 200
    nav = panel_of(html)
    assert "pagetree" not in nav and 'class="branch"' not in nav
    assert nav.count("<script") == 0 and nav.count("<details") >= 5   # a toggle for each space and folder, and the "+" menus
    # the way to the open record is open, the record is the one marked, and a folder beside the path stays folded
    for ref in (sref, aref, bref):
        assert f'<details data-id="{ref}" open data-now>' in nav, ref
    assert f'<details data-id="DocumentFolder/{other["id"]}">' in nav
    lit = re.findall(r'<div class="ot-row on">.*?</div>', nav, re.S)
    assert len(lit) == 1 and marked(html) == [f'/records/Document/{doc["id"]}'] and nav.count("aria-current=page") == 1   # the record in the tree
    here = lit[0]
    assert f'href="/records/Document/{doc["id"]}"' in here and "aria-current=page" in here and "Hand hygiene policy" in here
    # a row reads as the outline's: the key first and always there, then the title, whose whole words and state are in the tooltip
    key = hub.key_shown(hub.records.read("Document", doc["id"]))
    assert f'<span class="key">{key}</span> <span class="ot-title">Hand hygiene policy' in nav and "ot-key" not in nav
    assert f'title="{key} Hand hygiene policy and the long title of it that a narrow column must cut (Draft) · ' in nav   # the key too: a narrow column leaves it out
    # a draft is the same lozenge as the outline's, with its words; no kind badge on a row of another type
    assert re.search(r'<span class="ot-dot [a-z]+" role="img" title="Draft" aria-label="Draft"></span>', nav) and "badge" not in nav
    # the same pieces as the outline: its icons and row classes, so one stylesheet draws both
    assert 'class="ot-name ot-document"' in nav and 'class="ot-name ot-folder"' in nav and 'class="ot-name ot-space"' in nav
    # folders before documents in a folder, as the outline has them
    make_doc(hub, rana, {"title": "Aardvark policy", "parent": aref})
    code, html = call(server, "GET", f"/records/Document/{doc['id']}", tok)
    inside = panel_of(html).split(f'data-id="{aref}"', 1)[1]
    assert inside.index("Infection control") < inside.index("Aardvark policy")
    # the "+" over them makes a space; each row that takes something has its own "+"; links go through record_href (the prefix)
    assert nav.count('aria-label="New space"') == 1 and f'href="/records/Document/new?owned_by={sref}"' in nav
    assert f'href="/records/DocumentFolder/new?owned_by={bref}" data-modal' in nav


def test_the_way_up_from_a_folder_at_the_top_of_its_space_reaches_the_space(dms):
    hub = dms
    rana = M(hub, "rana")
    space = _space(hub, "Breadcrumbs")
    sref = f"Space/{space['id']}"
    top = _folder(hub, rana, "Top", sref)
    inner = _folder(hub, rana, "Inner", f"DocumentFolder/{top['id']}", parent=f"DocumentFolder/{top['id']}")
    up = [(r["resourceType"], r["id"]) for r in hub.ancestors(rana, f"DocumentFolder/{inner['id']}")]
    assert up == [("Space", space["id"]), ("DocumentFolder", top["id"])]


def _crumb_texts(html):
    if '<nav class="crumbs"' in html:                              # a record's own page: its path, by names, to its key
        return re.findall(r">([^<>]+)</a>", html.split('<nav class="crumbs"', 1)[1].split("</nav>", 1)[0])
    bar = html.split('class="crumbs">', 1)[1].split("</div>", 1)[0]
    return [re.sub(r"<[^>]+>", "", c).strip() for c in bar.split('<span class="sep">/</span>')]


def test_the_path_of_every_record_in_a_space_starts_at_the_space_with_no_type_list_before_it(dms, server):
    hub = dms
    rana = M(hub, "rana")
    tok = token(hub, "rana")
    space = _space(hub, "Crumb space")
    sref = f"Space/{space['id']}"
    top = _folder(hub, rana, "Top folder", sref)
    tref = f"DocumentFolder/{top['id']}"
    doc = make_doc(hub, rana, {"title": "Deep policy", "parent": tref})
    loose = make_doc(hub, rana, {"title": "Policy at the top", "owned_by": {"reference": sref}})
    first = {}
    for kind, rec in (("DocumentFolder", top), ("Document", doc), ("Document", loose)):
        code, html = call(server, "GET", f"/records/{kind}/{rec['id']}", tok)
        assert code == 200
        c = _crumb_texts(html)
        assert c[0] == "Crumb space" and c[-1] == hub.key_of(f"{kind}/{rec['id']}"), c
        assert "Controlled documents" not in c and "Document folders" not in c, c
        first[rec["id"]] = c
    assert first[doc["id"]][1] == "Top folder" and len(first[loose["id"]]) == 2, first
    # the space's own page keeps its type list: its way up reaches no space
    code, html = call(server, "GET", f"/records/Space/{space['id']}", tok)
    assert _crumb_texts(html) == [hub.record_type("Space").plural, hub.key_of(sref)]


def test_a_note_in_a_notebook_has_the_notebook_first_in_its_path_the_same_way(dms, server):
    hub = dms
    tok = token(hub, "rana")
    note = hub.records.search("Note", limit=1)[0]
    code, html = call(server, "GET", f"/records/Note/{note['id']}", tok)
    assert code == 200
    c = _crumb_texts(html)
    book = hub.ancestors(M(hub, "rana"), f"Note/{note['id']}")[0]
    assert c[0] == hub.short_title(book) and not c[0].startswith("NBK-") and c[-1] == hub.key_of(f"Note/{note['id']}") and hub.record_type("Note").plural not in c, c


def test_a_new_folders_in_folder_choices_are_its_owner_and_what_is_inside_it_never_another_spaces_or_a_templates(dms, server):
    hub = dms
    rana = M(hub, "rana")
    tok = token(hub, "rana")
    mine, other = _space(hub, "Station documents"), _space(hub, "Quality manual")
    mref, oref = f"Space/{mine['id']}", f"Space/{other['id']}"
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


def test_a_documents_edit_form_does_not_offer_a_place_it_is_moved_not_edited(dms, server):
    """Walk 4 once let a private space's record be put, by its Edit form, in any folder of every space. A record already made is
    not given a place by its form at all now: it is moved (``Hub.place``, tests/test_move_place.py), which makes no version."""
    hub = dms
    rana = M(hub, "rana")
    tok = token(hub, "rana")
    mine = _space(hub, "Station documents")
    here = _folder(hub, rana, "Reviews", f"Space/{mine['id']}")
    doc = make_doc(hub, rana, {"title": "Summary", "parent": f"DocumentFolder/{here['id']}"})
    code, html = call(server, "GET", f"/records/Document/{doc['id']}?edit=1", tok)
    assert code == 200 and '<select name="owned_by"' not in html and '<select name="parent"' not in html


def test_a_package_in_a_folder_says_its_folder_once_in_its_details(dms, server):
    hub = dms
    rana = M(hub, "rana")
    tok = token(hub, "rana")
    space = _space(hub, "Station documents")
    sref = f"Space/{space['id']}"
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
    assert "<th>Location</th>" in page and "<th>Folder</th>" not in page and page.count("Station documents") == 1, page


def test_the_new_space_dialog_has_cancel_alone_and_a_way_back_only_from_the_create_list(dms, server):
    hub = dms
    tok = token(hub, "rana")
    code, html = call(server, "GET", "/records/Space/new", tok)   # from the document tree's "+ New": Cancel is the way out
    assert code == 200 and ">Cancel</a>" in html and "← Back" not in html and 'name="_from"' not in html
    code, html = call(server, "GET", "/records/Space/new?from=start", tok)   # from the Create list: back to it, too
    assert code == 200 and ">Cancel</a>" in html and 'href="/start" data-modal>← Back</a>' in html and 'name="_from" value="start"' in html
    code, html = call(server, "POST", "/records/Space", tok, form={"_from": "start", "name": ""})   # a refusal keeps it
    assert code == 422 and 'href="/start" data-modal>← Back</a>' in html
    code, html = call(server, "POST", "/records/Space", tok, form={"name": ""})
    assert code == 422 and "← Back" not in html
    code, html = call(server, "GET", "/start", tok)
    assert 'href="/records/Space/new?from=start" data-modal' in html
