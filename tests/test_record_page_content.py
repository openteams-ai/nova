"""A record's page has a content area and one header, on document control's kinds (invented, built in code): the main file or
a placeholder saying what will come and from whom, a contents table on a space, a folder, a template and a package, the step
under the content, one header with one primary move, a Linked tab that lists each record once, and a count on each tab."""
import re

import pytest

from conftest import M, item_for, tree_org
from dmstree import doc, folder, open_run, package, pdf, proposal_template, read, ref, space, template
from test_dms_revision import _released_then_revised
from test_web import call, server, token  # noqa: F401 - server is a fixture


@pytest.fixture
def dms(hub):
    tree_org(hub)
    return hub


def _page(server, h, who, r, query=""):
    code, page = call(server, "GET", f"/records/{r}{query}", token(h, who))
    assert code == 200, (r, code)
    return page


def _content(page: str) -> str:
    return page.split('id="content"', 1)[1].split('<nav class="tabs"', 1)[0]


def test_a_document_with_no_file_yet_says_what_will_come_and_from_whom(dms, server):
    h = dms
    d = ref(doc(h, "sam", "Sharps", space(h, "Policies"), keeper="sam"))
    content = _content(_page(server, h, "sam", d))
    assert 'class="rec-file rec-file-box rec-file-wait"' in content and "It is not here yet." in content
    assert "Waiting for" not in content.split("rec-file-wait", 1)[1].split("</figure>", 1)[0]   # who writes it: the strip says, once
    reader = _content(_page(server, h, "liam", d))
    assert "It is not here yet." in reader
    with_file = ref(doc(h, "sam", "Gloves", space(h, "Policies"), ("Gloves.pdf", pdf("gloves")), keeper="sam"))
    assert "rec-file-wait" not in _content(_page(server, h, "sam", with_file))             # a file: it is shown instead
    assert "<th>File</th>" not in _page(server, h, "sam", with_file).split('<nav class="tabs"', 1)[1]   # and listed once


def test_a_space_a_folder_a_template_and_a_package_each_list_what_they_hold_in_a_table(dms, server):
    h = dms
    t = proposal_template(h)
    pkg = package(h, "Gloves pack", space(h, "Packs"))
    inside = doc(h, "sam", "Gloves", pkg)
    for who_, r, held in (("rana", t["where"], "Proposal pack"), ("sam", t["vol2"], "Cost volume"),
                          ("sam", t["template"], "Cover letter"), ("sam", ref(pkg), inside["title"])):
        content = _content(_page(server, h, who_, r))
        table = content.split("<section class='children contents'", 1)[1].split("</section>", 1)[0]
        assert '<table class="under nostack' in table and f">{held}</a>" in table and "<h2 id='contents-h'>Contents " in table, r
        assert 'role="columnheader">Type</th>' in table, r   # said, as they are no spaces, folders or templates themselves


def test_the_step_the_viewer_does_is_under_the_content_and_the_header_has_no_status(dms, server):
    h = dms
    d = ref(doc(h, "sam", "Sharps", space(h, "Policies"), ("Sharps.pdf", pdf("one")), keeper="sam"))
    page = _page(server, h, "sam", d)
    assert page.index('class="wf-strip"') < page.index('id="content"') < page.index('id="work"') < page.index('<nav class="tabs"')


def test_a_step_that_reads_only_the_record_it_is_about_has_no_box_of_what_it_reads_on_that_records_page(dms, server):
    h = dms
    d = ref(doc(h, "sam", "Sharps", space(h, "Policies"), ("Sharps.pdf", pdf("one")), keeper="sam"))
    h.update_record(M(h, "sam"), d, {"status": "review", "change_summary": "Written"})
    item = item_for(h, open_run(h, "dms-document", d), "approve")
    read_by_it = h.engine.context(M(h, "amara"), item)["context"]
    assert [ref(x) for v in read_by_it.values() for x in v] == [d]   # all it is given is the document
    page = _page(server, h, "amara", d)
    assert f"/items/{item}/decide" in page and "What this step reads" not in page   # which is the page itself


KINDS = (("Space", "space"), ("DocumentFolder", "folder"), ("Template", "template"),
         ("DocumentPackage", "package"), ("Document", "document"))


@pytest.mark.parametrize("kind", [k for k, _ in KINDS])
def test_one_header_for_every_kind_with_the_title_one_primary_move_and_the_rest_in_the_menu(dms, server, kind):
    h = dms
    t = proposal_template(h)
    r = {"Space": t["where"], "DocumentFolder": t["vol2"], "Template": t["template"],
         "DocumentPackage": ref(package(h, "Gloves pack", t["where"])), "Document": t["cost"]}[kind]
    page = _page(server, h, "rana", r)
    head = page.split('<div class="pagehead">', 1)[1].split('id="content"', 1)[0]
    head = head.split('<section class="wf-strip"', 1)[0] if '<section class="wf-strip"' in head else head
    assert "<h1>" in head and 'class="loz' not in head, kind                              # status: only in the strip
    actions = head.split("<div class=actions>", 1)[1].split("</div>", 1)[0] if "<div class=actions>" in head else ""
    assert 'aria-label="More actions"' in actions and f'/records/{r}/export' in actions and "/follow" in actions, kind
    assert actions.count('class="btn primary"') <= 1, kind
    strip = page.split('<section class="wf-strip"', 1)[1].split("</section>", 1)[0] if 'class="wf-strip"' in page else ""
    assert len(re.findall(r'class="(?:btn )?primary"', strip + actions)) <= 1, kind        # one primary move on the page
    assert "/follow" not in page.split('<nav class="tabs"', 1)[1], kind                   # Follow: the header's only


def test_a_never_released_draft_is_not_offered_to_be_superseded_and_a_revision_of_a_released_one_is(dms, server):
    h = dms
    sam = M(h, "sam")
    fresh = ref(doc(h, "sam", "Gloves", space(h, "Policies"), ("Gloves.pdf", pdf("gloves")), keeper="sam"))
    labels = lambda r, who: [m["label"] for m in h.transition_screen(M(h, who), r)["may"]]       # noqa: E731
    assert "Propose superseding it" not in labels(fresh, "sam") and "Discard draft" in labels(fresh, "sam")
    why = [m["why"] for m in h.transition_screen(sam, fresh)["may_not"] if m["label"] == "Propose superseding it"]
    assert why and "never released" in why[0] and "discard" in why[0] and ":" not in why[0]   # said in the quiet list, with why, as one sentence
    page = _page(server, h, "sam", fresh)
    assert "to=retiring" not in page.split('<nav class="tabs"', 1)[0].split('<ol class="wfs">', 1)[1].split("</ol>", 1)[0]
    revised, _first, _draft = _released_then_revised(h)                                    # a draft that revises a released one
    assert "Propose superseding it" in labels(revised, "sam")
    assert "to=retiring" in _page(server, h, "sam", revised)


def test_the_linked_tab_lists_each_record_once_and_not_what_the_page_lists_as_its_contents(dms, server):
    h = dms
    t = proposal_template(h)
    page = _page(server, h, "sam", t["tech"], "?tab=links")
    panel = page.split('class="rec-tab"', 1)[1]
    assert panel.count(">Volume 1</a>") == 1                       # its folder is its owner and its parent: one row
    assert "owned by" not in panel.lower() and "<h2>This record points at</h2>" not in panel
    folder_page = _page(server, h, "sam", t["vol1"], "?tab=links")
    panel = folder_page.split('class="rec-tab"', 1)[1]
    assert "<h2>Contains</h2>" not in panel and ">Technical volume</a>" not in panel and ">Annexes</a>" not in panel
    assert _content(folder_page).count(">Technical volume</a>") == 1 and _content(folder_page).count(">Annexes</a>") == 1


def test_every_tab_that_lists_things_has_its_count_and_an_empty_one_is_no_tab(dms, server):
    h = dms
    t = proposal_template(h)
    page = _page(server, h, "sam", t["tech"])
    tabs = page.split('<nav class="tabs"', 1)[1].split("</nav>", 1)[0]
    labels = re.findall(r">([^<]+)</a>", tabs)
    assert labels[0] == "Details" and all(re.search(r"\w [1-9]\d*$", x) for x in labels[1:]), labels
    assert "Linked 1" in labels and not any(x.startswith("Signatures") for x in labels)   # its folder; nobody signed it
    comments = page.split('id="comments"', 1)[1]
    assert "<h2" in page and "textarea" in comments


def test_the_comment_box_is_as_wide_as_the_tabs(dms):
    from nova.web import assets
    assert ".page-comments.record-comments{max-width:none}" in assets.CSS
