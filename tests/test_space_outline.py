"""A space type's page is its spaces as a folded tree (``Hub.outline``, ``nova/web/outline.py``): the word Spaces over the left panel
(and "All notebooks" under it, for the spaces of any other kind of page, here the test-only Notebook, tests/notes.py) opens it. Each space holds its folders and pages, and theirs, as only the reader may read them; the
page offers a New <space> button, and a way to make what a space holds, to whoever may. The left panel (``nova/panel.py``) draws the same rows beside every page."""

import html as markup
import re

import pytest

from conftest import M, make_doc
from nova.hub import member_ref
from nova.panel import Here
from test_dms_spaces import _folder, _space
from dmstree import in_force
from panel_lines import lines, panel_of, under
from panel_yard import marked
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
    hub.update_record(olivia, ref_of(gone), {"status": "archived"})   # the notes' type hides archived notes: so does this
    held = {k["rec"]["title"] for n in hub.outline(olivia, "Notebook") for k in n["kids"]}
    assert held and "Old and archived" not in held
    beside = under(lines(hub, olivia), ref_of(wspace))   # and the left panel
    assert beside and ref_of(gone) not in beside
    assert not [x for x in lines(hub, M(hub, "billing-agent")) if x.partition("/")[0] in ("Space", "Notebook")]


def _page(server, hub, who, path, query=""):
    code, html = call(server, "GET", path + query, token(hub, who))
    assert code == 200, path
    return html


def _main(html):
    """What a page is about, without the left panel."""
    return html[html.index('<main id="main"'):]


def test_the_page_of_all_spaces_is_their_trees_folded_and_what_they_hold_inside(dms, server):
    hub = dms
    space, other, procedures, nested, doc, top = _tree(hub)
    side = panel_of(_page(server, hub, "rana", "/"))
    assert '<a href="/records/Space">Spaces</a>' in side and 'href="/records/Notebook">All notebooks</a>' in side
    html = _main(_page(server, hub, "rana", "/records/Space"))
    assert 'class="otree ot-still" data-tree="Space"' in html and "<table" not in html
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
    books = _main(_page(server, hub, "rana", "/records/Notebook"))
    assert 'data-tree="Notebook"' in books and "Quality manual" not in books and "Supplier checklist" not in books
    here = _main(_page(server, hub, "rana", "/records/Space", f"?at={ref_of(doc)}"))
    assert 'aria-current=page' in here and re.search(rf'<details data-id="{ref_of(space)}" open', here)   # opened to the record
    assert 'ot-row on' in here and "<table" in _page(server, hub, "rana", "/records/Space", "?as=list")
    assert "<table" in _page(server, hub, "rana", "/records/Space", "?q=quality")   # a search is a list of what matched


def test_the_new_space_buttons_are_for_whoever_may_make_one_and_a_space_offers_what_it_holds(dms, server):
    hub = dms
    space, other, procedures, nested, doc, top = _tree(hub)
    # the "+" over the spaces in the left panel: a space for whoever may make one, a notebook for who may make that alone
    over = lambda who: re.findall(r'<a class="ot-headplus" href="([^"]+)" data-modal title="([^"]+)"', panel_of(_page(server, hub, who, f"/records/{ref_of(doc)}")))   # noqa: E731
    assert over("rana") == [("/records/Space/new", "New space")] and over("liam") == [("/records/Notebook/new", "New notebook")]
    for who, book_btn, docs_btn in (("rana", True, True), ("liam", True, False)):   # a controller makes both, an author a notebook only
        w = _main(_page(server, hub, who, "/records/Notebook"))
        d = _main(_page(server, hub, who, "/records/Space"))
        assert ('<a class="btn primary" href="/records/Notebook/new" data-modal>New notebook</a>' in w) is book_btn, who
        assert ('<a class="btn primary" href="/records/Space/new" data-modal>New space</a>' in d) is docs_btn, who
        assert (w.count("/records/Notebook/new"), d.count("/records/Space/new")) == (book_btn, docs_btn), who   # one button, no second
        assert "Create</a>" not in w and "Create</a>" not in d
    html = _main(_page(server, hub, "rana", "/records/Space"))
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
    for path in ("/records/Space", f"/records/{ref_of(doc)}"):   # nor to make a space or a notebook, on any page
        assert "/new?owned_by=" not in _page(server, hub, "liam", path) and "/records/Space/new" not in _page(server, hub, "liam", path)
    assert over("liam") == [] and over("rana") == [("/records/Space/new", "New space")]


JOB = {"id": "Job", "key": "JOB", "label": "Job", "plural": "Jobs", "scheme": "workshop-billing", "title": "{title}", "owner": ["Space", "Job"],
       "parent": "owned_by", "navigator": {"tops": "Spaces", "hide": ["dropped", "sent"]}, "field": [{"name": "title", "required": True}, {"name": "owned_by"},
       {"name": "status", "type": "choice", "choices": ["open", "sent", "dropped"]}],
       "lifecycle": {"field": "status", "initial": "open", "final": ["sent", "dropped"], "terminal": ["sent", "dropped"],
                     "transition": [{"from": ["open"], "to": "sent"}, {"from": ["open"], "to": "dropped"}]}}


def test_the_panel_holds_every_kind_kept_in_a_space_whichever_module_keeps_it(dms, server, monkeypatch):
    """Jobs have a tree of their own in the same spaces as the documents; a quote has none. All are under the one space, on the page of each."""
    hub = dms
    space, other, procedures, nested, doc, top = _tree(hub)
    for t in (JOB, QUOTE):
        in_force(hub, t)
    hub.set_roles(M(hub, "rana"), "sam", ["document-author", "workshop-billing", "agent-sponsor"])
    sam, rana, sref = M(hub, "sam"), M(hub, "rana"), ref_of(space)
    monkeypatch.setattr("nova.restrictions._TTL", 3600)
    hub.restrictions._load()
    asked = lambda: len(_asks(hub, lambda: hub.panel(rana, Here(ref=sref))))   # noqa: E731
    before = asked()
    job = hub.create_record(sam, "Job", {"title": "Paint the hull", "owned_by": {"reference": sref}})
    part = hub.create_record(sam, "Job", {"title": "Sand it first", "owned_by": {"reference": ref_of(job)}})
    quote = hub.create_record(sam, "Quote", {"title": "The paint", "owned_by": {"reference": sref}})
    hub.move_record(sam, ref_of(quote), "sent")   # a state that jobs hide too: it is theirs to hide
    dropped = hub.create_record(sam, "Job", {"title": "Varnish the deck", "owned_by": {"reference": sref}})
    hub.move_record(sam, ref_of(dropped), "dropped")
    theirs, docs = {ref_of(job), ref_of(part), ref_of(quote)}, {ref_of(x) for x in (procedures, nested, doc, top)}

    def drawn(who, at) -> set:
        got = hub.panel(M(hub, who), Here(ref=at))
        assert got.current == (at if hub.may_read(M(hub, who), at.split("/")[0]) else "") and sref in [n.id for n in got.spaces], (who, at)
        return under(lines(hub, M(hub, who), Here(ref=at)), sref)
    for at in (sref, ref_of(doc), ref_of(job), ref_of(part), ref_of(quote)):   # the same beside each, but the job that was dropped
        assert drawn("rana", at) == docs | theirs, at
    assert drawn("rana", ref_of(dropped)) == docs | theirs | {ref_of(dropped)}   # its own page keeps it
    assert drawn("jo", sref) == drawn("jo", ref_of(doc)) == docs   # who reads documents and no jobs
    there, jos = lines(hub, rana), lines(hub, M(hub, "jo"))
    assert there[ref_of(job)] == f"{sref}#Job" and there[ref_of(part)] == ref_of(job) and there[ref_of(quote)] == sref   # jobs on a line of theirs; a folder holds quotes, so they are among what it is with
    assert [x for x in jos if x.startswith(f"{sref}#") and "#view:" not in x] == []
    assert asked() == before   # as many questions, however many kinds there are
    page = panel_of(_page(server, hub, "rana", f"/records/{ref_of(part)}"))
    assert "Paint the hull" in page and "Sand it first" in page and "The paint" in page and "Varnish the deck" not in page
    whole = _main(_page(server, hub, "rana", "/records/Space"))   # and the outline of all spaces has them in one tree
    assert "Paint the hull" in whole and "The paint" in whole and "Supplier checklist" in whole and "Varnish the deck" not in whole
    assert "<table" in _main(_page(server, hub, "rana", "/records/Quote"))   # the list of a kind with no tree of its own stays a list


def _asks(hub, work) -> list:
    """Every question ``work`` puts to the database's records."""
    asked, rows = [], hub.db.records
    counted = lambda way, real: lambda *a, **k: (asked.append((way, a)), real(*a, **k))[1]   # noqa: E731
    ways = ("aggregate", "find", "get")
    for way in ways:
        setattr(rows, way, counted(way, getattr(rows, way)))
    try:
        work()
    finally:
        for way in ways:
            delattr(rows, way)
    return asked


def _rows(html):
    """Each row of a tree (``ot-row``) by the record's address it links to, as drawn."""
    return {m.group(2): m.group(0) for m in re.finditer(
        r'<(div|summary) class="ot-row(?: on)?"[^>]*>.*?<a class="ot-name [^"]*" href="([^"]+)".*?</\1>', html, re.S)}


def _same(row):
    """A row without what differs between the two trees: which is the page's own, how much is below it (which the outline alone has read), the letters
    of a space for the strip of icons, and which types may be dropped on it (in the panel of whatever may be opened later too)."""
    row = re.sub(r'<span class="(?:ot-n|mono)"[^>]*>[^<]*</span>| aria-current=page| data-takes="[^"]*"', "", row)
    return row.replace('class="ot-row on"', 'class="ot-row"', 1)


def test_the_panel_and_the_outline_draw_the_same_row_and_the_panel_opens_the_way_to_the_page(dms, server):
    hub = dms
    space, other, procedures, nested, doc, top = _tree(hub)
    path = f"/records/{ref_of(procedures)}"
    column = panel_of(_page(server, hub, "rana", path))
    # the panel opens the way to the page's record; that one and any other are as the person left them: folded, until they open them
    assert f'<details data-id="{ref_of(space)}" open data-now>' in column and f'<details data-id="{ref_of(procedures)}">' in column
    assert f'<details data-id="{ref_of(other)}">' in column and f'href="{path}">Open its page</a>' in column and ref_of(nested) not in column
    hub.panel_fold(M(hub, "rana"), [ref_of(procedures), ref_of(nested)])
    outline, column = _main(_page(server, hub, "rana", "/records/Space", f"?at={ref_of(procedures)}")), panel_of(_page(server, hub, "rana", path))
    drawn, beside = _rows(outline), _rows(column)
    takes = lambda row: set(re.search(r' data-takes="([^"]*)"', row)[1].split()) if " data-takes=" in row else set()   # noqa: E731
    for rec in (space, other, procedures, nested, doc, top):   # a space, folders, documents: key, title, lozenge and all
        href = f"/records/{ref_of(rec)}"
        assert href in drawn and href in beside, href
        assert _same(drawn[href]) == _same(beside[href]), href
        assert takes(drawn[href]) <= takes(beside[href]) and (not takes(beside[href])) is (rec in (doc, top)), href   # a document is no place
    assert 'class="ot-dot' in beside[f"/records/{ref_of(doc)}"] and 'class="ot-n"' in drawn[path] and 'class="ot-n"' not in column
    assert f'<details data-id="{ref_of(space)}" open data-now>' in column and f'<details data-id="{ref_of(procedures)}" open>' in column
    assert f'<details data-id="{ref_of(nested)}" open>' in column and f'<details data-id="{ref_of(other)}">' in column
    assert column.count('aria-current=page') == 1 and 'class="ot-row on"' in beside[path]
    # every space the reader may read is in it, as the outline's tops
    assert "Empty shelf" in column and "Fold everything" in column and "ot-flat" not in column
    # each space and folder has its own "+", with the links the outline has
    for what, tree in (("outline", outline), ("panel", column)):
        assert f'aria-label="Add to {hub.title(procedures)}"' in tree, what
        assert f'href="/records/Document/new?owned_by={ref_of(procedures)}" data-modal' in tree, what
    # a record's own line is lit, and nothing else of the first column
    side = _page(server, hub, "rana", f"/records/{ref_of(doc)}")
    assert marked(side) == [f"/records/{ref_of(doc)}"] and 'class="nav on"' not in side


def test_a_folder_in_a_space_lists_its_children_once_in_its_contents_and_the_two_trees_share_one_indent(dms, server, monkeypatch):
    from nova.web.assets import COLS_BOOT, COLS_CSS
    from nova.web.outline_assets import OUTLINE_CSS
    hub = dms
    space, other, procedures, nested, doc, top = _tree(hub)
    html = _page(server, hub, "rana", f"/records/{ref_of(procedures)}")
    body = _main(html)
    contents = re.search(r"<section class='children contents'.*?</section>", body, re.S).group(0)   # the page's own table of what it holds
    assert "Supplier controls" in contents and "Supplier controls" not in body.replace(contents, "")   # listed once there, not again
    assert "Under this" not in body and "Linked here" not in body
    assert f'href="/records/DocumentFolder/new?owned_by={ref_of(procedures)}" data-modal' in panel_of(html)   # and its "+" makes them
    assert under(lines(hub, M(hub, "rana"), Here(ref=ref_of(procedures))), ref_of(procedures)) == {ref_of(nested), ref_of(doc)}   # its line in the panel opens to them
    tabs = lambda h: re.search(r'<nav class="tabs".*?</nav>', h, re.S).group(0)
    assert all(w in tabs(html) for w in ("Details", "Linked", "History")) and "Signatures" not in tabs(html)   # (one with nothing in it is not there)
    monkeypatch.setattr("nova.defaults.enabled", lambda catalog: True)   # an organization on the base one has a view of each kind a record owns
    owned = [v for v in hub.record_views(M(hub, "rana"), "DocumentFolder") if v.generated]
    assert "Document" in {w["type"] for v in owned for w in v.widgets}
    for tab in ("details", *(f"view-{v.id}" for v in owned)):   # none is a tab, nor opened by its address: the panel draws them
        on_base = tabs(_page(server, hub, "rana", f"/records/{ref_of(procedures)}?tab={tab}"))
        assert '<a href="?tab=details#tabs" aria-current=page>Details</a>' in on_base and not any(markup.escape(v.title) in on_base for v in owned), tab
    assert "Linked here" not in _main(_page(server, hub, "rana", f"/records/{ref_of(space)}"))
    # one indent for a level, for the outline and the column alike, and a wider column
    assert len(re.findall(r"ul\.ot-list\{[^}]*margin:0 0 0 8px;padding:0 0 0 4px", OUTLINE_CSS)) == 1
    # but from the fourth level on (#563), where the column, and the outline on a phone, go in by a third of it, the same in both
    wide, _, column = OUTLINE_CSS.partition("@media (max-width:640px){")
    phone, column = column.split("\n}", 1)
    deep = lambda css: re.findall(r"([^{}]*ul\.ot-list)\{([^}]*(?:margin|padding)[^}]*)\}", css)  # noqa: E731
    (outlines, less), = deep(phone)
    (columns, same), (headed, none) = deep(column)
    assert headed.strip().endswith(".ot-panel .ot-sec>ul.ot-list") and none == "margin:0;padding:0;border:0"   # (what is under a heading of the panel is no level of its own)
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
    page = _page(server, hub, "rana", "/records/Space")
    html = _main(page)
    # the focus moves between the links inside a row, so a tree role on the list item would announce the wrong thing:
    # the lists and the <details> carry the structure, named once at the top
    for tree in (re.search(r'<div class="otree.*?</ul></div>', html, re.S).group(0), panel_of(page)):   # the outline's, and the left panel's
        assert not re.search(r'role="(tree|treeitem|group)"', tree) and "aria-expanded" not in tree
        assert tree.count('<ul class="ot-list ot-top" aria-label="Spaces">') == 1
        assert re.search(r'<li class="ot-node ot-space"><details data-id="Space/[^"]+">', tree)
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
    marks = lambda tree: re.findall(r'<span class="loz moved ot-lock" title="[^"]*">([^<]*)</span>', tree)   # noqa: E731

    def mark() -> list[str]:
        said = marks(_main(_page(server, hub, "rana", "/records/Space")))
        assert marks(panel_of(_page(server, hub, "rana", f"/records/{ref_of(pkg)}"))) == said   # the left panel says the same
        return said
    assert mark() == []   # drafting: editable
    hub.update_record(rana, ref_of(pkg), {"status": "review"})
    assert mark() == ["Locked"]
    hub.update_record(rana, ref_of(pkg), {"status": "withdrawn", "withdrawn_because": "Not needed this month"})
    html = _page(server, hub, "rana", "/records/Space")
    assert mark() == ["Withdrawn"] and "Locked for good" not in html
    assert f'title="{hub.title(pkg)} is withdrawn, and locked for good: nothing below it can be changed"' in html


def test_the_page_of_a_space_type_has_the_outline_in_its_content_and_one_button_for_a_new_one(dms, server):
    hub = dms
    _tree(hub)
    page = _page(server, hub, "rana", "/records/Space")
    main = _main(page)
    assert '<nav class="subnav"' not in page and 'data-col="nav"' not in page   # the spaces are in the left panel: no second column
    assert "New space</a>" in main and main.count("/records/Space/new") == 1   # one button makes a space
    bar = re.search(r'<div class="ot-bar">.*?</div>\s*<ul', main, re.S).group(0)
    assert "Expand all" in bar and "Collapse all" in bar and "/new" not in bar
    assert not re.search(r'<details data-id="[^"]*" open', main)   # every space starts folded
    assert "<table" not in main and 'href="/records/Space?as=list"' in main and "<table" in _main(_page(server, hub, "rana", "/records/Space", "?as=list"))
    assert "Spaces" in re.search(r'<h1>(.*?)</h1>', main).group(1)   # the landing is titled, in view
    folders = _page(server, hub, "rana", "/records/DocumentFolder")   # a type kept in spaces: the list of all there are, and no tree of its own beside it
    assert '<nav class="subnav"' not in folders and "<table" in _main(folders) and "Procedures" in _main(folders)
