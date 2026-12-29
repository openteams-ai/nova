"""dms 16, Discard draft (core 1.22, a lifecycle's ``gone``): a draft that was never released is put aside by its keeper or a
document controller, with a reason. It is locked, out of the outline, the left panel and a package's contents and counts, and not
made again by Use this template or Make a template from this folder. It is still on record. A document released once is never
discarded. Everything is invented and built in code (tests/dmstree.py)."""
import pytest

from conftest import M, tree_org
from dmstree import (decide, doc, from_folder, pdf, proposal_template, read, ref, release, space, status, tree_of, use)
from nova.hub import Denied, Invalid
from nova.panel import Here
from panel_lines import lines, panel_of
from panel_yard import marked
from test_web import call, server, token  # noqa: F401 - server is a fixture


@pytest.fixture
def dms(hub):
    tree_org(hub)
    return hub


def _walk(node):
    yield node
    for k in node["kids"]:
        yield from _walk(k)


def test_a_draft_never_released_is_discarded_by_its_keeper_and_leaves_the_tree_the_counts_and_a_template_s_uses(dms):
    h = dms
    t = proposal_template(h)
    sam, rana, amara = M(h, "sam"), M(h, "rana"), M(h, "amara")
    h.update_record(sam, t["notes"], {"keeper": "sam"})
    shown = lambda who: {n["ref"] for top in h.outline(who, "Space") for n in _walk(top)}
    assert t["notes"] in shown(rana)
    contents = len(h.package_contents(t["template"]))
    with pytest.raises(Invalid):   # a reason is required
        h.move_record(sam, t["notes"], "discarded", {})
    h.move_record(sam, t["notes"], "discarded", {"discarded_because": "Folded into the cost volume"})
    rec = read(h, t["notes"])
    assert rec["status"] == "discarded" and rec["discarded_because"] == "Folded into the cost volume"
    with pytest.raises(Invalid):   # locked, and no move leaves it
        h.update_record(sam, t["notes"], {"title": "Changed"})
    with pytest.raises(Invalid):
        h.update_record(amara, t["notes"], {"status": "draft"})
    assert t["notes"] not in shown(rana) and t["cost"] in shown(rana)   # out of the outline
    beside = lines(h, rana, Here(ref=t["cost"]))
    assert beside[t["cost"]] == t["vol2"] and t["notes"] not in beside    # and of the left panel, however far it is opened
    assert t["notes"] not in lines(h, rana, Here(ref=t["notes"]))         # on its own page too
    assert len(h.package_contents(t["template"])) == contents - 1
    assert sum(r.startswith("Document/") for r in h.package_contents(t["template"])) == 4
    # still on record: it reads by its reference and its history shows
    assert read(h, t["notes"])["title"] == "Notes"
    assert h.db.record_versions.find_one({"type": "Document", "id": t["notes"].split("/", 1)[1], "data.status": "discarded"})
    # it does not stand in the template's way, and neither a use nor a folder makes it again
    release(h, t["template"])
    _run, got = use(h, t["template"])
    assert got["documents"] == 4 and ("Volume 2", "Notes") not in tree_of(h, got["package"])
    _run, got = from_folder(h, t["vol2"])
    assert got["documents"] == 1 and set(tree_of(h, got["template"])) == {("Cost volume",)}


def test_a_document_released_once_is_never_discarded_and_only_its_keeper_or_a_controller_discards_a_draft(dms):
    h = dms
    sp = space(h, "Policies")
    sam, amara, liam = M(h, "sam"), M(h, "amara"), M(h, "liam")
    h.set_roles(M(h, "rana"), "liam", liam["roles"] + ["document-author"])   # an author who keeps neither
    d = ref(doc(h, "sam", "Sharps", sp, ("Sharps.pdf", pdf("sharps")), keeper="sam"))
    other = ref(doc(h, "sam", "Rota", sp, ("Rota.pdf", pdf("rota")), keeper="sam"))
    with pytest.raises(Denied):
        h.move_record(M(h, "liam"), other, "discarded", {"discarded_because": "Not mine"})
    h.move_record(amara, other, "discarded", {"discarded_because": "Not wanted"})   # a document controller may
    assert status(h, other) == "discarded"
    h.update_record(sam, d, {"status": "review"})
    decide(h, d, "approve", "amara", workflow="dms-document")
    assert status(h, d) == "released"
    with pytest.raises(Invalid):   # in force: it has no such move
        h.move_record(sam, d, "discarded", {"discarded_because": "Oops"})
    h.update_record(sam, d, {"status": "draft", "revision_reason": "Revised"})   # revised: a draft again, but it was released once
    assert status(h, d) == "draft"
    with pytest.raises(Denied, match="released once"):   # its revision is dropped instead (tests/test_dms_drop_revision.py)
        h.move_record(sam, d, "discarded", {"discarded_because": "Oops"})
    assert status(h, d) == "draft"


def test_a_discarded_draft_is_not_in_the_tree_or_its_counts_on_its_own_page_either(dms, server):
    import re
    h = dms
    t = proposal_template(h)
    sam = M(h, "sam")
    h.update_record(sam, t["notes"], {"keeper": "sam"})

    def column(at):
        code, html = call(server, "GET", f"/records/{at}", token(h, "rana"))
        assert code == 200
        return panel_of(html)

    def below() -> int:
        """How many records the outline of the spaces says are below the folder."""
        html = call(server, "GET", "/records/Space", token(h, "rana"))[1]
        row = re.search(rf'<summary[^>]*>(?:(?!</summary>).)*?href="/records/{re.escape(t["vol2"])}".*?</summary>', html[html.index("<main"):], re.S)[0]
        return int(re.search(r'class="ot-n"[^>]*>([^<]*)<', row)[1])
    other, n = column(t["cost"]), below()
    assert f'href="/records/{t["notes"]}"' in other
    h.move_record(sam, t["notes"], "discarded", {"discarded_because": "Folded into the cost volume"})
    elsewhere, own = column(t["cost"]), column(t["notes"])
    assert f'href="/records/{t["notes"]}"' not in elsewhere and f'href="/records/{t["notes"]}"' not in own
    assert "DISCARDED" not in own.upper() and marked(own) == [f"/records/{t['vol2']}"]   # its page is in the folder it is kept in
    assert below() == n - 1
