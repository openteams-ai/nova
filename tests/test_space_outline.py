"""A space type's page is its spaces as a folded tree (``Hub.outline``, ``nova/web/outline.py``): the sidebar's Spaces
(and the spaces of any other kind of page, here the test-only Notebook, tests/notes.py) open it. Each space holds its folders and pages, and theirs, as only the reader may read them; the
page offers a New <space> button, and a way to make what a space holds, to whoever may."""

import re

import pytest

from conftest import M, make_doc
from nova.hub import member_ref
from test_dms_spaces import _folder, _space
from dmstree import in_force
from test_kept_in_a_place import QUOTE
from notes import notes  # noqa: F401 - a fixture: dms and its test data, with a few notes in notebooks
from test_web import call, server, token  # noqa: F401 - server is a fixture


@pytest.fixture
def dms(notes):  # noqa: F811
    return notes[0]


def ref_of(rec):
    return f"{rec['resourceType']}/{rec['id']}"


def _tree(hub):
    rana = M(hub, "rana")
    space = _space(hub, "Quality manual")
    other = _space(hub, "Empty shelf")
    sref = ref_of(space)
    procedures = _folder(hub, rana, "Procedures", sref)
    nested = _folder(hub, rana, "Supplier controls", ref_of(procedures), ref_of(procedures))
    doc = make_doc(hub, rana, {"title": "Supplier checklist", "parent": ref_of(nested)})
    top = make_doc(hub, rana, {"title": "Quality policy", "owned_by": {"reference": sref}})
    return space, other, procedures, nested, doc, top


def test_the_outline_nests_spaces_folders_and_documents_in_one_read(dms, monkeypatch):
    hub = dms
    space, other, procedures, nested, doc, top = _tree(hub)
    nodes = {n["ref"]: n for n in hub.outline(M(hub, "rana"), "Space")}
    assert {ref_of(space), ref_of(other)} <= set(nodes)   # and the test data's own
    q = nodes[ref_of(space)]
    assert [k["ref"] for k in q["kids"]] == [ref_of(procedures), ref_of(top)]   # folders first, then documents
    assert [k["ref"] for k in q["kids"][0]["kids"]] == [ref_of(nested)]
    assert [k["ref"] for k in q["kids"][0]["kids"][0]["kids"]] == [ref_of(doc)]
    assert q["n"] == 4 and nodes[ref_of(other)]["kids"] == [] and nodes[ref_of(other)]["n"] == 0
    assert {"Space", "Notebook"} <= set(hub.space_types())
    assert hub.outline(M(hub, "rana"), "Document") is None and hub.outline(M(hub, "rana"), "DocumentFolder") is None   # no space
    # the restrictions in force are read again every two seconds, which a slow run can land inside the counted call (a
    # second read of the same type): keep them for the hour and read them once, here, before counting
    monkeypatch.setattr("nova.restrictions._TTL", 3600)
    hub.restrictions.reset()
    hub.restrictions._load()
    reads = _reads(hub, lambda: hub.outline(M(hub, "rana"), "Space"))
    assert len(reads) == 1 and {"Space", "DocumentFolder", "Document"} <= set(reads[0])   # one query for all of them, never one a type or a record


def _reads(hub, work) -> list:
    """What ``work`` searches the store for: the types of each search."""
    reads, real = [], hub.records.search
    hub.records.search = lambda t, *a, **k: (reads.append(t), real(t, *a, **k))[1]
    try:
        work()
    finally:
        hub.records.search = real
    return reads


def test_the_outline_shows_only_what_the_person_may_read_and_not_what_a_type_hides(dms):
    hub = dms
    _tree(hub)
    assert hub.outline(M(hub, "billing-agent"), "Space") is None   # an agent whose role does not read documents
    assert hub.outline(M(hub, "billing-agent"), "Notebook") is None
    olivia = M(hub, "liam")
    wspace = hub.records.search("Notebook", limit=1)[0]
    gone = hub.create_record(olivia, "Note", {"title": "Old and archived", "owned_by": ref_of(wspace)})
    hub.update_record(olivia, ref_of(gone), {"status": "archived"})   # the notes' navigator hides archived notes: so does this
    held = {k["rec"]["title"] for n in hub.outline(olivia, "Notebook") for k in n["kids"]}
    assert held and "Old and archived" not in held


def _page(server, hub, who, path, query=""):
    code, html = call(server, "GET", path + query, token(hub, who))
    assert code == 200, path
    return html


def test_the_sidebar_entries_open_the_trees_with_spaces_folded_and_what_they_hold_inside(dms, server):
    hub = dms
    space, other, procedures, nested, doc, top = _tree(hub)
    side = _page(server, hub, "rana", "/")
    assert 'href="/records/Space"' in side
    html = _page(server, hub, "rana", "/records/Space")
    assert 'class="otree ot-nav ot-still" data-tree="Space"' in html and "<table" not in html   # the record page's navigator
    toggles = len(hub.records.search("Space", limit=None)) + len(hub.records.search("DocumentFolder", limit=None))
    assert html.count("<details data-id") == toggles   # every space and folder, and no document: it holds nothing
    assert not re.search(r'<details data-id="[^"]*" open', html)   # every space starts folded
    order = [html.index(f'href="/records/{r}"') for r in (ref_of(space), ref_of(procedures), ref_of(nested), ref_of(doc))]
    assert order == sorted(order)   # a folder follows its space, a document its folder, in the one tree
    assert f'href="/records/{ref_of(top)}"' in html and "Nothing here yet" in html and "Expand all" in html and "Collapse all" in html
    key = hub.key_shown(hub.records.read("Document", doc["id"]))
    assert f'<span class="key">{key}</span>' in html
    assert f'ot-document" href="/records/{ref_of(doc)}"' in html
    assert 'class="ot-dot' in html   # a document not yet in force says so, as a dot
    books = _page(server, hub, "rana", "/records/Notebook")
    assert 'data-tree="Notebook"' in books and "Quality manual" not in books and "Supplier checklist" not in books
    here = _page(server, hub, "rana", "/records/Space", f"?at={ref_of(doc)}")
    assert 'aria-current=page' in here and re.search(rf'<details data-id="{ref_of(space)}" open', here)   # opened to the record
    assert 'ot-row on' in here and "<table" in _page(server, hub, "rana", "/records/Space", "?as=list")
    assert "<table" in _page(server, hub, "rana", "/records/Space", "?q=quality")   # a search is a list of what matched


def test_the_new_space_buttons_are_for_whoever_may_make_one_and_a_space_offers_what_it_holds(dms, server):
    hub = dms
    space, other, procedures, nested, doc, top = _tree(hub)
    for who, book_btn, docs_btn in (("rana", True, True), ("liam", True, False)):   # a controller makes both, an author a notebook only
        w = _page(server, hub, who, "/records/Notebook")
        d = _page(server, hub, who, "/records/Space")
        assert ('<a href="/records/Notebook/new" data-modal aria-label="New notebook">' in w) is book_btn, who   # the bar's "+ New"
        assert ('<a href="/records/Space/new" data-modal aria-label="New space">' in d) is docs_btn, who
        assert 'class="btn primary" href=' not in w and 'class="btn primary" href=' not in d   # no second button in the content pane
        assert "Create</a>" not in w and "Create</a>" not in d
    html = _page(server, hub, "rana", "/records/Space")
    sref = ref_of(space)
    assert f'href="/records/DocumentFolder/new?owned_by={sref}" data-modal' in html     # a folder lands in its space
    assert 'aria-label="Add to Quality manual"' in html and 'menu-pop ot-add"' in html   # one "+" menu on the row, no row of links
    assert "ot-add\"><a" not in html and '<a class="btn subtle" href="/records/DocumentFolder/new' not in html
    fref = ref_of(procedures)
    assert f'href="/records/Document/new?owned_by={fref}" data-modal' in html
    assert 'href="/records/Note/new?owned_by=' not in html   # a space offers no note
    hub.authz.delete([("group:document-author", "member", member_ref("liam"))])
    liam = _page(server, hub, "liam", "/records/Space")   # who may write no documents is offered no way to make one
    assert "/new?owned_by=" not in liam and "Nothing here yet" in liam
    # the navigator beside a page: one "+ New" menu, with New space in it, for whoever may
    page = hub.records.search("Note", limit=1)[0]
    nav = lambda who: re.search(r'<nav class="subnav".*?</nav>', _page(server, hub, who, f"/records/Note/{page['id']}"), re.S).group(0)
    assert '>New space</a>' in nav("rana")   # whoever may write notes may make a notebook (liam, no author now, may not)
    assert '>New space</a>' not in nav("liam")
    docnav = lambda who: re.search(r'<nav class="subnav".*?</nav>', _page(server, hub, who, f"/records/{ref_of(doc)}"), re.S).group(0)
    assert 'href="/records/Space/new"' in docnav("rana") and "New space" not in docnav("liam")   # only a controller makes a space


JOB = {"id": "Job", "key": "JOB", "label": "Job", "plural": "Jobs", "scheme": "workshop-billing", "title": "{title}", "owner": ["Space", "Job"],
       "parent": "owned_by", "navigator": {"tops": "Spaces", "hide": ["dropped", "sent"]}, "field": [{"name": "title", "required": True}, {"name": "owned_by"},
       {"name": "status", "type": "choice", "choices": ["open", "sent", "dropped"]}],
       "lifecycle": {"field": "status", "initial": "open", "final": ["sent", "dropped"], "terminal": ["sent", "dropped"],
                     "transition": [{"from": ["open"], "to": "sent"}, {"from": ["open"], "to": "dropped"}]}}


def test_the_side_tree_holds_every_kind_kept_in_a_space_whichever_module_keeps_it(dms, server, monkeypatch):
    """Jobs have a tree of their own in the same spaces as the documents; a quote has none. All are in the one tree, on the page of each."""
    hub = dms
    space, other, procedures, nested, doc, top = _tree(hub)
    for t in (JOB, QUOTE):
        in_force(hub, t)
    hub.set_roles(M(hub, "rana"), "sam", ["document-author", "workshop-billing"])
    sam, sref = M(hub, "sam"), ref_of(space)
    job = hub.create_record(sam, "Job", {"title": "Paint the hull", "owned_by": {"reference": sref}})
    part = hub.create_record(sam, "Job", {"title": "Sand it first", "owned_by": {"reference": ref_of(job)}})
    quote = hub.create_record(sam, "Quote", {"title": "The paint", "owned_by": {"reference": sref}})
    hub.move_record(sam, ref_of(quote), "sent")   # a state that jobs hide too: it is theirs to hide
    dropped = hub.create_record(sam, "Job", {"title": "Varnish the deck", "owned_by": {"reference": sref}})
    hub.move_record(sam, ref_of(dropped), "dropped")
    theirs, docs = {ref_of(job), ref_of(part), ref_of(quote)}, {ref_of(x) for x in (procedures, nested, doc, top)}

    def drawn(who, at) -> set:
        nav = hub.navigator(M(hub, who), at.split("/")[0], at)
        assert [ref_of(r) for _, r in nav["tree"]] == [ref_of(r) for _, r in nav["branches"][sref]] and nav["top"] == sref, at
        return {ref_of(r) for _, r in nav["tree"]}
    for at in (sref, ref_of(doc), ref_of(job), ref_of(part), ref_of(quote)):   # the same tree beside each, but the job that was dropped
        assert drawn("rana", at) == docs | theirs, at
    assert drawn("rana", ref_of(dropped)) == docs | theirs | {ref_of(dropped)}   # its own page keeps it
    assert drawn("jo", sref) == drawn("jo", ref_of(doc)) == docs   # who reads documents and no jobs
    depth = {ref_of(r): d for d, r in hub.navigator(M(hub, "rana"), "Space", sref)["tree"]}
    assert depth[ref_of(job)] == 0 and depth[ref_of(part)] == 1
    monkeypatch.setattr("nova.restrictions._TTL", 3600)
    hub.restrictions._load()
    assert len(_reads(hub, lambda: hub.navigator(M(hub, "rana"), "Space", sref))) == 1   # one query, however many kinds there are
    page = _page(server, hub, "rana", f"/records/{sref}")
    nav = re.search(r'<nav class="subnav".*?</nav>', page, re.S).group(0)
    assert "Paint the hull" in nav and "The paint" in nav and "Supplier checklist" in nav
    assert "<table" in _page(server, hub, "rana", "/records/Quote")   # the list of a kind with no tree of its own stays a list


def _rows(html):
    """Each row of a tree (``ot-row``) by the record's address it links to, as drawn."""
    return {m.group(2): m.group(0) for m in re.finditer(
        r'<(div|summary) class="ot-row(?: on)?"[^>]*>.*?<a class="ot-name [^"]*" href="([^"]+)".*?</\1>', html, re.S)}


def _same(row):
    return row.replace(" on", "", 1) if row.startswith('<div class="ot-row on"') or row.startswith('<summary class="ot-row on"') \
        else row


def test_the_navigator_and_the_outline_draw_the_same_row_and_the_navigator_opens_the_current_folder(dms, server):
    hub = dms
    space, other, procedures, nested, doc, top = _tree(hub)
    outline = _page(server, hub, "rana", "/records/Space", f"?at={ref_of(procedures)}")
    column = re.search(r'<nav class="subnav".*?</nav>', _page(server, hub, "rana", f"/records/{ref_of(procedures)}"), re.S).group(0)
    drawn, beside = _rows(outline), _rows(column)
    for rec in (space, other, procedures, nested, doc, top):   # a space, folders, documents: key, title, lozenge, count and all
        href = f"/records/{ref_of(rec)}"
        assert href in drawn and href in beside, href
        assert _same(drawn[href]).replace(" aria-current=page", "") == _same(beside[href]).replace(" aria-current=page", ""), href
    assert 'class="ot-dot' in beside[f"/records/{ref_of(doc)}"] and 'class="ot-n"' in beside[f"/records/{ref_of(procedures)}"]
    # the column opens the way to the current record, and the current folder itself, since it holds some; another folded
    assert f'<details data-id="{ref_of(space)}" open>' in column and f'<details data-id="{ref_of(procedures)}" open>' in column
    assert f'<details data-id="{ref_of(nested)}">' in column and f'<details data-id="{ref_of(other)}">' in column
    assert column.count('aria-current=page') == 1 and 'class="ot-row on"' in beside[f"/records/{ref_of(procedures)}"]
    # every space the reader may read is in it, as the outline's tops, with Expand all and Collapse all; no separate list
    assert "Empty shelf" in column and "Expand all" in column and "Collapse all" in column and "ot-flat" not in column
    # each space and folder has its own "+", with the links the outline has
    for what, path in (("outline", outline), ("column", column)):
        assert f'aria-label="Add to {hub.title(procedures)}"' in path, what
        assert f'href="/records/Document/new?owned_by={ref_of(procedures)}" data-modal' in path, what
    # the sidebar lights the space type's entry, not All records, for a record in its tree
    side = _page(server, hub, "rana", f"/records/{ref_of(doc)}")
    assert re.search(r'<a class="nav on" href="/records/Space" aria-current="page">', side)
    assert 'class="nav on" href="/records"' not in side


def test_a_folder_in_a_space_lists_its_children_once_in_its_contents_and_the_two_trees_share_one_indent(dms, server):
    from nova.web.assets import COLS_BOOT, COLS_CSS
    from nova.web.outline_assets import OUTLINE_CSS
    hub = dms
    space, other, procedures, nested, doc, top = _tree(hub)
    html = _page(server, hub, "rana", f"/records/{ref_of(procedures)}")
    body = re.sub(r'<nav class="subnav".*?</nav>', "", html, flags=re.S)
    contents = re.search(r"<section class='children contents'.*?</section>", body, re.S).group(0)   # the page's own table of what it holds
    assert "Supplier controls" in contents and "Supplier controls" not in body.replace(contents, "")   # listed once there, not again
    assert "Under this" not in body and "Linked here" not in body
    assert f'href="/records/DocumentFolder/new?owned_by={ref_of(procedures)}" data-modal' in html   # and its "+" makes them
    assert "Supplier controls" in re.search(r'<nav class="subnav".*?</nav>', html, re.S).group(0)
    tabs = lambda h: re.search(r'<nav class="tabs".*?</nav>', h, re.S).group(0)
    assert all(w in tabs(html) for w in ("Details", "Linked", "History")) and "Signatures" not in tabs(html)   # (one with nothing in it is not there)
    assert not any(w in tabs(html) for w in ("Controlled documents", "Document folders", "Document packages", "Templates"))  # the tree draws them
    assert "Linked here" not in re.sub(r'<nav class="subnav".*?</nav>', "", _page(server, hub, "rana", f"/records/{ref_of(space)}"), flags=re.S)
    # one indent for a level, for the outline and the column alike, and a wider column
    assert len(re.findall(r"ul\.ot-list\{[^}]*margin:0 0 0 8px;padding:0 0 0 4px", OUTLINE_CSS)) == 1
    # but from the fourth level on (#563), where the column, and the outline on a phone, go in by a third of it, the same in both
    wide, _, column = OUTLINE_CSS.partition("@media (max-width:640px){")
    phone, column = column.split("\n}", 1)
    deep = lambda css: re.findall(r"([^{}]*ul\.ot-list)\{([^}]*(?:margin|padding)[^}]*)\}", css)  # noqa: E731
    (outlines, less), = deep(phone)
    (columns, same), = deep(column)
    assert less == same == "margin-left:1px;padding-left:2px" and columns.split() == outlines.replace(".otree", ".ot-nav").split()
    assert all(s.count(".ot-list ") + s.count(".ot-list>") >= 3 for s in columns.split(","))
    assert not any(".ot-nav" in s or s.count(".ot-list") > 1 for s, _ in deep(wide))
    assert "--nav-w,340px" in COLS_CSS and "nav:{def:root.dataset.cols?260:340," in COLS_BOOT      # (the settings' own is narrower)


def test_the_tree_title_wins_and_breaks_at_word_ends():
    """UI 1.6: a title takes one or two lines, is cut with an ellipsis and never breaks mid-word; the state is a dot."""
    from nova.web.outline_assets import OUTLINE_CSS
    rule = re.search(r"\.ot-title\{(min-width[^}]*)\}", OUTLINE_CSS).group(1)
    assert "line-clamp:2" in rule and "text-overflow:ellipsis" in rule and "anywhere" not in rule
    assert "max-width:40%" not in OUTLINE_CSS and ".ot-dot{" in OUTLINE_CSS


def test_the_tree_is_nested_lists_with_native_open_and_shut_and_no_half_made_tree_roles(dms, server):
    hub = dms
    space, other, procedures, nested, doc, top = _tree(hub)
    html = _page(server, hub, "rana", "/records/Space")
    # the focus moves between the links inside a row, so a tree role on the list item would announce the wrong thing:
    # the lists and the <details> carry the structure, named once at the top
    assert not re.search(r'role="(tree|treeitem|group)"', html) and "aria-expanded" not in re.search(
        r'<div class="otree.*?</ul></div>', html, re.S).group(0)
    assert re.search(r'<ul class="ot-list ot-top" aria-label="Spaces">', html)
    assert re.search(r'<li class="ot-node ot-space"><details data-id="Space/[^"]+">', html)
    assert re.search(r'<li class="ot-node ot-leaf"><div class="ot-row">', html)
    # a state is a dot named by its words, for the eye and for a screen reader; no state text on the row
    dot = re.search(r'<span class="ot-dot [a-z]+" role="img" title="([^"]+)" aria-label="\1"></span>', html)
    assert dot and "FROZEN" not in html and "frozen" not in re.sub(r"<script.*?</script>|<style.*?</style>", "", html, flags=re.S)
    # a count says what it counts
    assert re.search(r'<span class="ot-n" title="4 (items|[a-z ]+)" aria-label="4 [a-z ]+">4</span>', html)
    assert 'title="1 below"' not in html
    from nova.web.outline_assets import OUTLINE_JS
    assert "ArrowRight" in OUTLINE_JS and "Home" in OUTLINE_JS and "aria-expanded" not in OUTLINE_JS


def test_a_count_says_what_it_counts_keeping_acronyms_and_counts_each_tree_once(dms, server):
    from nova.web import outline
    hub = dms
    space, other, procedures, nested, doc, top = _tree(hub)
    nodes = hub.outline(M(hub, "rana"), "Space")
    below = outline._kinds_below(nodes)
    q = next(n for n in nodes if n["ref"] == ref_of(space))
    assert below[ref_of(space)] == {"DocumentFolder": 2, "Document": 2} and below[ref_of(nested)] == {"Document": 1}
    assert outline._counted_noun(hub, q, below) == "4 records"
    n_nested = next(k for p in q["kids"] for k in p["kids"])
    assert outline._counted_noun(hub, n_nested, below) == "1 controlled document"
    # a label that is an acronym is kept as written, not lower-cased
    rt = hub.record_type("Document")
    saved = (rt.label, rt.plural)
    rt.label, rt.plural = "HSE plan", "HSE plans"
    try:
        assert outline._counted_noun(hub, {"ref": "x", "n": 3}, {"x": {"Document": 3}}) == "3 HSE plans"
        assert outline._counted_noun(hub, {"ref": "x", "n": 1}, {"x": {"Document": 1}}) == "1 HSE plan"
    finally:
        rt.label, rt.plural = saved


def test_a_package_hold_is_marked_locked_for_now_or_names_the_state_it_is_locked_for_good_in(dms):
    from nova.web.outline import _hold_mark
    gone = _hold_mark(("TPL-1", "frozen", True, "Withdrawn"))
    assert ">Withdrawn</span>" in gone and "TPL-1 is withdrawn, and locked for good: nothing below it can be changed" in gone
    assert "Locked for good" not in gone
    now = _hold_mark(("TPL-1", "locked", True, "In review"))
    assert ">Locked</span>" in now and "locked for now" in now and "for good" not in now
    assert _hold_mark(("TPL-1", "frozen", False, "Withdrawn")) == _hold_mark(("TPL-1", "editable", True, "Draft")) \
        == _hold_mark(("TPL-1", "let_go", True, "Released")) == _hold_mark(None) == ""


def test_a_withdrawn_package_is_marked_withdrawn_in_the_tree_as_its_page_says_it_not_locked_for_good(dms, server):
    """Walk 5: the tree marked a withdrawn submission "Locked for good" where its page says Withdrawn. A package's mark
    names its state when nothing below it can change again (withdrawn), says "Locked" while its hold ends (in review), and
    says nothing once it has let go (released: its row's dot says Released)."""
    from dmstree import package, space as a_space
    hub = dms
    rana = M(hub, "rana")
    pkg = package(hub, "March review", a_space(hub, "Monthly"), "rana")
    mark = lambda: re.findall(r'<span class="loz moved ot-lock" title="[^"]*">([^<]*)</span>',
                              _page(server, hub, "rana", "/records/Space"))
    assert mark() == []   # drafting: editable
    hub.update_record(rana, ref_of(pkg), {"status": "review"})
    assert mark() == ["Locked"]
    hub.update_record(rana, ref_of(pkg), {"status": "withdrawn", "withdrawn_because": "Not needed this month"})
    html = _page(server, hub, "rana", "/records/Space")
    assert mark() == ["Withdrawn"] and "Locked for good" not in html
    assert f'title="{hub.title(pkg)} is withdrawn, and locked for good: nothing below it can be changed"' in html


def test_a_tree_types_page_is_its_record_pages_layout_with_the_content_pane_empty(dms, server):
    hub = dms
    space, other, procedures, nested, doc, top = _tree(hub)
    page = _page(server, hub, "rana", "/records/Space")
    record = _page(server, hub, "rana", f"/records/{ref_of(space)}")
    nav = lambda h: re.search(r'<nav class="subnav"[^>]* id="subnav">.*?</nav>', h, re.S)
    bar = lambda h: re.search(r'<div class="ot-bar">.*?</div>\s*<ul', h, re.S).group(0)
    assert nav(page) and 'class="shell has-subnav"' in page and 'data-col="nav"' in page   # a navigator and its hide button
    # the same bar, but an open space's "+ New" offers first what goes in it, then the rest under "Elsewhere"
    assert f'<li class="nav-head">In {hub.title(space)}</li>' in bar(record) and '<li class="nav-head">Elsewhere</li>' in bar(record)
    plain = lambda h: re.sub(r'<li class="nav-head">In .*?<li class="nav-head">Elsewhere</li>', "", h, flags=re.S).replace(
        'aria-label="Add"', 'aria-label="Add a space"')
    assert plain(bar(record)) == bar(page) and "Expand all" in bar(page) and "Collapse all" in bar(page) and "+ New" in bar(page)
    assert 'href="/records/Space/new"' in nav(page).group(0)   # the bar's "+ New" makes a space ...
    assert "New space</a>" not in page.replace(nav(page).group(0), "")   # ... so no second button in the content
    assert not re.search(r'<details data-id="[^"]*" open', page)   # every space starts folded
    main = page[page.index('<main id="main"'):]
    assert "Pick something in the tree" in main and "<table" not in main
    assert re.search(r'class="muted tree-pick-folded">Open Navigator to pick a space or folder\.</p>', main)   # said where it is, folded away
    assert 'href="/records/Space?as=list"' in main and "<table" in _page(server, hub, "rana", "/records/Space", "?as=list")
    assert "Spaces" in re.search(r'<h1>(.*?)</h1>', main).group(1)   # the landing is titled, in view
    folders = _page(server, hub, "rana", "/records/DocumentFolder")   # a type inside the tree: the same layout, and may make its own
    assert nav(folders) and "Pick something in the tree" in folders and "<table" not in folders
