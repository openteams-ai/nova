"""A copy takes the contents only, and says what it was copied from (#758): a document package from a template, a template from a folder with what it holds,
and a document that a template is filled into, made by a person and by an automation. Sam builds and holds, Rana and Amara control, and Jo is on no limit
(all invented). A copy of a view is in tests/test_space_views.py, and what another module makes in that module's own test of copies."""
import html
import json

import pytest

from conftest import M, item_for, off_the_list, tree_org
from dmstree import NOVA, doc, folder, from_folder, in_force, lib, link, pdf, proposal_template, read, ref, release, space, target, tree_of, use
from nova import limits, schema
from nova.hub import Denied, Invalid
from nova.limits import CHANGE, SEE
from nova.web.server import App
from test_dms_make_package import PARAMS, make
from test_dms_required_fields import dlib
from test_dms_templates import brief, fake, ids, new_documents, release as release_brief  # noqa: F401 - fake: a fixture
from test_limits import AUTHORS, may_limit

pytestmark = pytest.mark.usefixtures("at_a_page")

TEAM = ["sam", "rana", "amara"]
NOBODY_ELSE = "Nova writes it when it makes a copy"


@pytest.fixture
def org(hub):
    tree_org(hub)
    may_limit(hub, "Document", AUTHORS, "document-controller")
    return hub


@pytest.fixture
def pack(org):
    """A released template of three levels."""
    t = proposal_template(org)
    release(org, t["template"])
    return org, t


def limit(h, r: str, kind: str, people, by: str = "sam") -> None:
    h.set_limit(M(h, by), r, kind, people=people, groups=[])


def above(h, r: str) -> list[str]:
    """The records whose limits hold for one."""
    mark = h.db.records.get(r).get("limit")
    return [x for x, _ in limits.above(h, [mark] if mark else [], r)]


def free(h, r: str) -> bool:
    """Whether a record has no limit, of its own or from above, and Jo may open it and Sam change it."""
    return not h.db.records.get(r).get("limits") and not above(h, r) and bool(h.may(M(h, "jo"), "view", r)) and bool(h.may(M(h, "sam"), "edit", r))


def original(h, r: str) -> str | None:
    return target(read(h, r).get("made_from"))


def pages(h, r: str, who: str) -> dict[str, str]:
    """A record's page as somebody is shown it: each of its tabs."""
    out = {}
    for tab in ("details", "links", "history", "work"):
        code, _, body = App(h, dev=True).handle("GET", f"/records/{r}?tab={tab}", {"cookie": f"nova_as={who}", "sec-fetch-site": "same-origin"}, b"")
        assert code == 200, body[-1500:]
        out[tab] = html.unescape(body.decode())
    return out


def details(page: str) -> str:
    """The Details table, from its first row to its last."""
    return page.partition("rec-details'>")[2].partition("</table>")[0]


def handed(h, r: str, who: str) -> str:
    """The record, and each version of it, as somebody is handed them: what the API, an export and a tool give."""
    return json.dumps([h.read_record(M(h, who), r), h.record_history(M(h, who), r)], default=str)


# ------------------------------------------------------------------------------------------------ a package from a template
def by_hand(h, tpl: str) -> str:
    return use(h, tpl)[1]["package"]


def by_automation(h, tpl: str) -> str:
    sp = space(h, "Station documents")
    folder(h, "sam", "Proposals", sp)
    out = make(h, doc(h, "sam", "Acme proposal", sp, keeper="sam"), {**PARAMS, "template": tpl})
    assert out["made"], out["summary"]
    return out["package"]


@pytest.mark.parametrize("way", [by_hand, by_automation])
def test_a_package_has_what_its_template_holds_no_limit_of_it_and_a_link_to_it(pack, way):
    h, t = pack
    limit(h, t["template"], SEE, TEAM)
    limit(h, t["template"], CHANGE, ["amara"], by="amara")
    limit(h, t["vol1"], SEE, ["sam", "amara"])
    pkg = way(h, t["template"])
    held, was = tree_of(h, pkg), {path: ref(r) for path, r in tree_of(h, t["template"]).items()}
    assert set(held) == set(was) and len(held) == 8
    assert original(h, pkg) == t["template"] and {path: target(r["made_from"]) for path, r in held.items()} == was
    assert read(h, was["Volume 1", "Technical volume"])["file"]["blob"] == held["Volume 1", "Technical volume"]["file"]["blob"]
    assert free(h, pkg) and all(free(h, ref(r)) for r in held.values()) and h.limit_marks_problems() == []
    assert {r["change_summary"] for r in held.values() if r["resourceType"] == "Document"} == {"First version, made as a copy."}


@pytest.mark.parametrize("shut", ["a limit", "its type is not theirs"])
def test_its_page_links_to_the_original_for_whoever_may_open_that_and_says_nothing_of_it_to_anybody_else(pack, monkeypatch, shut):
    h, t = pack
    if shut == "a limit":
        limit(h, t["template"], SEE, TEAM)
    pkg = by_hand(h, t["template"])
    if shut != "a limit":
        off_the_list(h, monkeypatch, ["Template"], "jo")
    key, inside = h.key_of(t["template"]), t["cover"] if shut == "a limit" else t["template"]
    row = f"<th>Copied from</th><td><span class=\"key\">{key}</span> <a href=\"/records/{t['template']}\">Proposal pack</a>"
    assert row in details(pages(h, pkg, "sam")["details"]) and "Revision it was copied from" in details(pages(h, pkg, "sam")["details"])
    letter = next(ref(r) for path, r in tree_of(h, pkg).items() if path[-1] == "Cover letter")
    for r in (pkg, letter):
        said = pages(h, r, "jo")
        for tab, page in said.items():
            no = [key, t["template"], "Proposal pack", "Template you", "you may not"]
            if shut == "a limit" or r == pkg:   # (the letter's own original is a document, which the lists still let them open)
                no += ["Copied from", "copied from"]
            assert not [w for w in no if w in page], (r, tab)
        assert t["template"] not in handed(h, r, "jo") and inside not in handed(h, r, "jo")
    assert t["template"] in handed(h, pkg, "sam") and "made_from" in h.redact(NOVA, read(h, pkg))


def test_the_original_has_its_copies_under_linked_for_whoever_may_open_them(pack):
    h, t = pack
    one, two = by_hand(h, t["template"]), use(h, t["template"], "For the harbour")[1]["package"]
    limit(h, two, SEE, ["sam", "rana"])
    row = lambda r: f"<span class='muted'>copy</span> <span class=\"key\">{h.key_of(r)}</span> <a href=\"/records/{r}\">"   # noqa: E731
    seen = {who: pages(h, t["template"], who)["links"].partition("<main")[2] for who in ("sam", "jo")}   # (the tree beside it names spaces)
    assert row(one) in seen["sam"] and row(two) in seen["sam"]
    assert row(one) in seen["jo"] and h.key_of(two) not in seen["jo"] and "For the harbour" not in seen["jo"]


def test_a_copy_put_under_something_limited_has_that_limit_as_anything_there_has(pack):
    h, t = pack
    limit(h, t["template"], SEE, TEAM)
    shelf = ref(folder(h, "sam", "Shelf", space(h, "Work")))
    limit(h, shelf, SEE, ["sam", "rana"])
    pkg = use(h, t["template"], where=shelf)[1]["package"]
    assert not h.db.records.get(pkg).get("limits") and {tuple(above(h, r)) for r in (pkg, *map(ref, tree_of(h, pkg).values()))} == {(shelf,)}


# ------------------------------------------------------------------------------------------------ a template from a folder, a document from a template
def folder_by_hand(h, top: str) -> str:
    return from_folder(h, top)[1]["template"]


def folder_by_automation(h, top: str) -> str:
    run = {"id": "a-run", "workflow_id": "an-edge", "version": 1, "title": "An edge", "record": top, "started_by": "rana"}
    return lib(h).act_template_from_folder(h.engine, run, None, {"where": ref(space(h, "Templates")), "title": "A new template", "keeper": "rana"},
                                           h.engine.automation_actor(run))["template"]


@pytest.fixture
def contracts(org):
    h = org
    top = ref(folder(h, "sam", "Contracts", space(h, "Work")))
    inner = ref(folder(h, "sam", "Fees", top))
    return h, top, {"Fees": inner, **{title: ref(doc(h, "sam", title, where, (f"{title}.pdf", pdf(title)))) for title, where in (("Terms", top), ("Rates", inner))}}


@pytest.mark.parametrize("way", [folder_by_hand, folder_by_automation])
def test_a_template_made_from_a_limited_folder_has_what_it_holds_and_links_to_it(contracts, way):
    h, top, was = contracts
    limit(h, top, SEE, TEAM)
    limit(h, top, CHANGE, ["sam"])
    limit(h, was["Fees"], SEE, ["sam", "rana"])
    tpl = way(h, top)
    held = {path[-1]: ref(r) for path, r in tree_of(h, tpl).items()}
    assert original(h, tpl) == top and {title: original(h, r) for title, r in held.items()} == was
    assert not h.db.records.get(tpl).get("limits") and all(free(h, r) for r in held.values())
    assert read(h, held["Rates"])["file"]["blob"] == read(h, was["Rates"])["file"]["blob"]
    assert "Contracts" not in json.dumps([read(h, r) for r in (tpl, *held.values())])


def test_a_copy_of_a_copy_names_the_one_it_was_made_from(contracts):
    h, top, was = contracts
    tpl = folder_by_hand(h, top)
    release(h, tpl, who="rana")
    pkg = by_hand(h, tpl)
    terms = lambda r: next(ref(x) for path, x in tree_of(h, r).items() if path == ("Terms",))   # noqa: E731
    assert original(h, pkg) == tpl and original(h, terms(pkg)) == terms(tpl) and original(h, terms(tpl)) == was["Terms"]


def test_an_original_that_is_deleted_is_said_to_be(contracts):
    h, top, was = contracts
    tpl = folder_by_hand(h, top)
    terms = next(ref(x) for path, x in tree_of(h, tpl).items() if path == ("Terms",))
    h.delete_record(M(h, "sam"), was["Terms"], "Written twice")
    row = details(pages(h, terms, "sam")["details"]).partition("<th>Copied from</th>")[2].partition("</td>")[0]
    assert "Terms</a> <span class=\"muted\">(deleted)</span>" in row


@pytest.mark.parametrize("by", ["a person", "an automation"])
def test_a_document_that_a_limited_template_is_filled_into_has_no_limit_and_links_to_it(org, fake, by):  # noqa: F811
    h, words = org, {"theme": "Moving", "owner": "Rana", "scope": "One."}
    fake()
    rana = M(h, "rana")
    r = release_brief(h, "Project brief", brief(), name="Brief.dotx")
    limit(h, r, SEE, ["rana", "sam"], by="rana")
    before = ids(h)
    if by == "a person":
        run = h.engine.start(rana, "dms-template-fill", record=r, inputs={"title": "Brief for the move"})
        i = item_for(h, run, "supply")
        h.engine.claim(rana, i)
        h.engine.complete(rana, i, words)
    else:
        run = {"id": "a-run", "workflow_id": "an-edge", "version": 1, "title": "An edge", "record": r, "started_by": "rana"}
        dlib(h).templates.act_fill(h.engine, run, None, {"title": "Brief for the move", "keeper": "rana", "values": json.dumps(words)}, h.engine.automation_actor(run))
    [made] = new_documents(h, before)
    assert original(h, ref(made)) == r and made["made_from_revision"] == 1 and not above(h, ref(made)) and h.may(M(h, "jo"), "view", ref(made))
    assert h.key_of(r) not in handed(h, ref(made), "jo") and r not in handed(h, ref(made), "jo") and r in handed(h, ref(made), "rana")


# ------------------------------------------------------------------------------------------------ Nova writes it, and nobody else
@pytest.mark.parametrize("who", ["sam", "Nova"])
def test_nobody_says_of_what_they_make_or_change_that_it_is_a_copy(contracts, who):
    h, top, was = contracts
    me = M(h, "sam") if who == "sam" else NOVA
    with pytest.raises(Denied, match=NOBODY_ELSE):
        h.create_record(me, "Document", {"title": "Mine", "owned_by": link(top), "parent": link(top), "made_from": link(was["Terms"])})
    copied = h.create_record(NOVA, "Document", {"title": "Terms", "owned_by": link(top), "parent": link(top), "keeper": "sam"}, copied_from=was["Terms"])
    for said in ({"made_from": link(was["Rates"])}, {"made_from": None}):
        with pytest.raises(Denied, match=NOBODY_ELSE):
            h.update_record(me, ref(copied), said)
    with pytest.raises(Denied, match=NOBODY_ELSE):
        h.update_record(me, was["Rates"], {"made_from": link(was["Terms"])})
    h.update_record(me, ref(copied), {"title": "Terms, again", "made_from": link(was["Terms"])})   # what it says already may be sent back
    assert original(h, ref(copied)) == was["Terms"] and original(h, was["Rates"]) is None
    assert "made_from" not in {f["name"] for f in schema.form_fields(h.record_type("Document"))}


def test_a_record_keeps_what_it_was_copied_from_when_somebody_saves_who_is_not_told_of_it(pack):
    h, t = pack
    limit(h, t["template"], SEE, TEAM)
    pkg = by_hand(h, t["template"])
    h.set_roles(M(h, "rana"), "jo", [*M(h, "jo")["roles"], AUTHORS])
    shown = h.read_record(M(h, "jo"), pkg)
    assert "made_from" not in shown
    h.update_record(M(h, "jo"), pkg, {**{k: v for k, v in shown.items() if k not in ("meta", "id", "resourceType")}, "title": "For the harbour"})
    assert read(h, pkg)["title"] == "For the harbour" and original(h, pkg) == t["template"]


def test_a_type_whose_own_page_does_not_place_it_still_shows_it(pack):
    h, t = pack
    in_force(h, {"id": "Bid", "extends": "DocumentPackage", "key": "BID", "label": "Bid", "plural": "Bids", "scheme": "documents",
                 "screen": [{"id": "view", "tab": [{"label": "Bid", "fields": ["title", "keeper"]}]}]})
    out = make(h, doc(h, "sam", "Acme proposal", space(h, "Station documents"), keeper="sam"),
               {**PARAMS, "template": t["template"], "into": "Station documents", "kind": "Bid"})
    assert out["made"], out["summary"]
    assert "<th>Copied from</th>" in details(pages(h, out["package"], "sam")["details"])


# ------------------------------------------------------------------------------------------------ what is written beside it
def test_what_was_not_made_is_named_unless_fewer_may_see_it(pack, monkeypatch):
    h, t = pack
    limit(h, t["cost"], SEE, ["sam", "amara"])
    create = h.create_record

    def failing(actor, kind, data, **more):
        if data.get("title") in ("Cost volume", "Notes"):
            raise Invalid("it is full")
        return create(actor, kind, data, **more)
    monkeypatch.setattr(h, "create_record", failing)
    pkg = by_hand(h, t["template"])
    assert sorted(read(h, pkg)["gaps"].splitlines()) == ["A document was not made: it is full", "The document Notes was not made: it is full"]


def test_an_agent_that_is_not_told_of_the_original_still_marks_what_is_not_needed(org):
    h, t = org, proposal_template(org)
    h.update_record(M(h, "sam"), t["cover"], {"needed_when": "The client asks for one"})
    release(h, t["template"])
    pkg = by_hand(h, t["template"])
    letter = next(ref(r) for path, r in tree_of(h, pkg).items() if path[-1] == "Cover letter")
    shown = {k: v for k, v in read(h, letter).items() if k != "made_from"}
    assert dlib(h).left_blank.agent_refusal(h, letter, shown) == ""
