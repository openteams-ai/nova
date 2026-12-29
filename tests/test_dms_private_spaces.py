"""Private spaces: a space marked private, and every folder, document, template and package kept in it, is seen only by the
people and the groups it lists. A space that says nothing is open to whoever reads documents. (An organization from before:
``test_spaces_upgrade.py``.)"""
import pytest

from conftest import M, dms_org, item_for
from dmstree import doc, folder, link, office, package, read, ref, template
from nova.hub import Denied, Invalid
from test_module_workflows import open_run
from test_web import call, server, token  # noqa: F401 - server is a fixture

KEPT = ("Space", "DocumentFolder", "Document", "Template", "DocumentPackage")
NOBODY = "a private space says who may see it: list people or groups, or nobody could open it again"


@pytest.fixture
def org(hub):
    """The test organization with document control: Rana and Amara are document controllers, Sam a document author who does the
    billing, Liam and Noor only read documents (as everyone does)."""
    dms_org(hub)
    hub.set_roles(M(hub, "rana"), "sam", ["document-author", "workshop-billing"])
    return hub


def fill(hub, space) -> dict:
    """One of each kind in ``space``, as Rana makes them, some at its top and some below: their refs by name."""
    out = {"space": ref(space)}
    out["folder"] = ref(folder(hub, "rana", "Plans", space))
    out["inner"] = ref(folder(hub, "rana", "Older plans", out["folder"]))
    out["top"] = ref(doc(hub, "rana", "Site plan", space))
    out["deep"] = ref(doc(hub, "rana", "First site plan", out["inner"]))
    out["template"] = ref(template(hub, "rana", "Plan pack", space))
    out["part"] = ref(doc(hub, "rana", "Plan cover", out["template"]))
    out["package"] = ref(package(hub, "Autumn plans", out["folder"], who="rana"))
    out["packed"] = ref(doc(hub, "rana", "Autumn cover", out["package"]))
    return out


def make_space(hub, name="Site plans", who="rana", **more) -> dict:
    return hub.create_record(M(hub, who), "Space", {**hub.space_defaults("Space"), "name": name, **more})


def listed(hub, who) -> set[str]:
    """The refs a member is given when they list the records of each kind."""
    return {ref(r) for t in KEPT for r in hub.search_records(M(hub, who), t, limit=None)
            if not ((r.get("meta") or {}).get("withheld"))}


def sees(hub, who, refs) -> bool:
    """Whether a member sees every one of ``refs`` (True) or none of them (False), by every way there is to ask."""
    member, got = M(hub, who), set()
    reached = {r for r in refs if not hub.reach(member).keeps_from(r)}
    tree = {ref(r) for _, r in hub.tree(member, "Document")}
    for r in refs:
        try:
            got.add(r) if hub.read_record(member, r).get("id") else None
        except Denied:
            pass
    assert got == reached == listed(hub, who) & set(refs), who   # read, reach and list agree
    assert not (tree & set(refs)) - got
    assert not got or got == set(refs), f"{who} sees only {sorted(got)}"
    return bool(got)


# ----------------------------------------------------------------------------------------------- who sees a private space
def test_a_private_space_and_all_it_holds_is_seen_by_the_people_and_groups_it_lists_alone(org):
    said_nothing = fill(org, make_space(org))
    mine = fill(org, make_space(org, "Board papers", private=True, people=["rana", "liam"], reach_roles=["workshop-billing"]))
    assert sees(org, "liam", mine.values()) and sees(org, "rana", mine.values())   # the people it lists
    assert sees(org, "sam", mine.values())                                         # who holds a group it lists
    for who in ("noor", "amara"):   # who reads documents, and a document controller: neither is listed
        assert not sees(org, who, mine.values()), who
        assert sees(org, who, said_nothing.values()), who                          # a space that says nothing is open
    org.set_roles(M(org, "rana"), "noor", ["workshop-billing"])   # it reaches further than Rana does: a second owner approves
    org.approve_roles(M(org, "amara"), "noor")                                     # given the group: at once
    assert sees(org, "noor", mine.values())
    org.update_record(M(org, "rana"), mine["space"], {"private": False})           # opened again
    assert sees(org, "amara", mine.values()) and org.scope_problems() == []


def test_a_document_moved_into_a_private_space_takes_what_it_holds_out_of_sight(org):
    open_, mine = make_space(org), make_space(org, "Board papers", private=True, people=["rana"])
    pack = package(org, "Autumn plans", open_, who="rana")
    cover = doc(org, "rana", "Autumn cover", pack)
    assert sees(org, "liam", [ref(pack), ref(cover)])
    org.update_record({"id": "hub", "kind": "automation", "name": "Nova", "status": "active"}, ref(pack), {"owned_by": link(mine)})
    assert not sees(org, "liam", [ref(pack), ref(cover)]) and sees(org, "rana", [ref(pack), ref(cover)])
    assert org.scope_problems() == []


def test_what_a_private_space_lets_in_still_needs_the_right_to_read_documents(org):
    """Listing a group gives it nothing but the way in: an agent that may read no document reads none there either."""
    agent = next(m["id"] for m in org.members() if m["kind"] == "agent" and not org.may_read(m, "Document"))
    group = org.roles_of(agent)[0]
    mine = fill(org, make_space(org, "Board papers", private=True, people=["rana"], reach_roles=[group]))
    assert not org.reach(M(org, agent)).keeps_from(mine["top"])
    with pytest.raises(Denied):
        org.read_record(M(org, agent), mine["top"])


# --------------------------------------------------------------------------------------- who marks it, and what is refused
def test_who_edits_document_spaces_marks_one_private_and_changes_its_lists_while_it_is_in_their_reach(org):
    space = ref(make_space(org))
    for who in ("sam", "liam"):   # an author of documents, and a reader: neither is in the Edit list of spaces
        with pytest.raises(Denied):
            org.update_record(M(org, who), space, {"private": True, "people": [who]})
        with pytest.raises(Denied):
            make_space(org, "Mine", who, private=True, people=[who])
    org.update_record(M(org, "rana"), space, {"private": True, "people": ["rana", "liam"]})
    with pytest.raises(Denied):   # listed, so they see it; the lists are still a document controller's
        org.update_record(M(org, "liam"), space, {"people": ["rana", "liam", "noor"]})
    with pytest.raises(Denied):   # a document controller it does not list: it is not theirs to open
        org.update_record(M(org, "amara"), space, {"people": ["rana", "amara"]})
    org.update_record(M(org, "rana"), space, {"people": ["rana", "amara"]})
    org.update_record(M(org, "amara"), space, {"reach_roles": ["document-author"]})
    assert read(org, space)["people"] == ["rana", "amara"] and sees(org, "sam", [space])


def test_a_private_space_that_lists_nobody_is_refused_in_words(org):
    rana, space = M(org, "rana"), ref(make_space(org))
    for write in (lambda: org.update_record(rana, space, {"private": True}),
                  lambda: make_space(org, "Board papers", private=True, people=[], reach_roles=[])):
        with pytest.raises(Invalid) as no:
            write()
        assert any(NOBODY in p for p in no.value.problems), no.value.problems
    assert not read(org, space).get("private") and sees(org, "liam", [space])
    org.update_record(rana, space, {"private": True, "reach_roles": ["document-controller"]})   # a group alone will do
    org.update_record(rana, space, {"people": ["liam"]})
    org.update_record(rana, space, {"people": []})      # the last person taken off: the group still sees it
    assert sees(org, "amara", [space]) and not sees(org, "liam", [space])
    with pytest.raises(Invalid):
        org.update_record(rana, space, {"reach_roles": []})
    with pytest.raises(Invalid) as no:
        org.update_record(rana, space, {"reach_roles": ["document-wizard"]})
    assert any("there is no group 'document-wizard'" in p for p in no.value.problems)


def test_taking_someone_off_a_private_space_releases_their_open_work_there(org):
    rana = M(org, "rana")
    space = make_space(org, private=True, people=["rana", "amara", "sam"])
    made = doc(org, "sam", "Site plan", space, ("Site plan.docx", office("docx", "plan")))
    org.update_record(M(org, "sam"), ref(made), {"status": "review"})
    item = item_for(org, open_run(org, "dms-document", ref(made)), "approve")
    org.engine.claim(M(org, "amara"), item)
    org.update_record(rana, ref(space), {"people": ["rana", "sam"]})
    left = org.db.items.get(item)
    assert left["status"] == "open" and not left.get("claimed_by") and left["note"] == "removed from the space"


# ------------------------------------------------------------------------------------------------------- its page and form
def test_the_form_and_the_page_of_a_space_show_who_may_see_it(org, server):  # noqa: F811
    tok = token(org, "rana")
    code, html = call(server, "GET", "/records/Space/new", tok)
    assert code == 200
    at = [html.index(f">{label}") for label in ("Name", "What it is for", "Private", "Also open to", "Groups that may see it")]
    assert at == sorted(at)                                       # Private, then who
    assert "is seen only by the people and groups listed below" in html
    control = {name: html.split(f'name="{name}"', 1)[1] for name in ("private", "people", "reach_roles")}
    assert ">Yes</option>" in control["private"].split("</select>", 1)[0]
    offered = control["people"].split('name="reach_roles"', 1)[0]
    assert "Liam Fraser" in offered                               # people by name, and no agent: one is let in by its group
    assert not [m["name"] for m in org.members() if m["kind"] == "agent" and m["name"] in offered]
    assert "Document controller" in control["reach_roles"]        # groups by name, never by id alone
    space = make_space(org, private=True, people=["rana", "liam"], reach_roles=["document-author"])
    code, html = call(server, "GET", f"/{ref(space).replace('Space', 'records/Space')}", token(org, "liam"))
    assert code == 200 and "Also open to" in html and "Groups that may see it" in html and "Document author" in html
    code, html = call(server, "GET", f"/records/Space/{space['id']}", token(org, "noor"))
    assert "Site plans" not in html and "Rana" not in html.split("<main", 1)[-1]   # not theirs to open, and it says nothing of it
