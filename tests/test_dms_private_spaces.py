"""Private document spaces (dms 88): a space marked private, and every folder, document, template and package kept in it, is
seen only by the people and the groups it lists. A space that says nothing is open to whoever reads documents, and an
organization that upgrades sees exactly what it saw before."""
import json
import shutil

import dms_groups
import pytest

from conftest import M, dms_org, item_for
from dmstree import build_dms, doc, folder, link, office, package, read, ref, template
from nova import pack as packmod
from nova import remarks
from nova.hub import Denied, Hub, Invalid
from test_module_workflows import open_run
from test_web import call, server, token  # noqa: F401 - server is a fixture

KEPT = ("DocumentSpace", "DocumentFolder", "Document", "Template", "DocumentPackage")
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
    return hub.create_record(M(hub, who), "DocumentSpace", {"name": name, **more})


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


def views(hub) -> dict:
    """What each member sees of what document control keeps: what a list, the tree and a read of each record give them."""
    every = [ref(r) for t in KEPT for r in hub.records.search(t, limit=None)]
    out = {}
    for m in hub.members():
        may = {}
        for r in every:
            try:
                may[r] = {k: v for k, v in hub.read_record(m, r).items() if k != "meta"}
            except Denied as no:
                may[r] = str(no)
        try:
            tree = [(depth, ref(r)) for depth, r in hub.tree(m, "Document")]
        except Denied as no:
            tree = str(no)
        lists = {}
        for t in KEPT:
            try:
                lists[t] = [ref(r) for r in hub.search_records(m, t, limit=None)]
            except Denied as no:
                lists[t] = str(no)
        out[m["id"]] = (may, tree, lists)
    return out


# ------------------------------------------------------------------------------------------------------------- an upgrade
def before_private_spaces(tmp_path):
    """A modules folder with document control as it was at 87: a space has a name and what it is for."""
    root = tmp_path / "modules"
    shutil.copytree(packmod.MODULES_DIR / "dms", root / "dms")
    at = root / "dms" / "types" / "DocumentSpace.json"
    old = remarks.raw(at.read_text())
    old["field"] = [f for f in old["field"] if f["name"] in ("name", "description")]
    del old["members"], old["check"]
    at.write_text(json.dumps(old))
    at = root / "dms" / "module.json"
    head = remarks.raw(at.read_text())
    head["module"]["version"] = "87"
    at.write_text(json.dumps(head))
    return root


def test_an_organization_that_upgrades_sees_exactly_what_it_saw(hub, tmp_path, monkeypatch):
    """Existing spaces, folders, documents, templates and packages, and a document kept nowhere: before the new version, with
    it installed and its type waiting, and once the type is approved, every member sees the same and the columns the
    access rules read say what the records do."""
    now = packmod.MODULES_DIR
    monkeypatch.setattr(packmod, "MODULES_DIR", before_private_spaces(tmp_path))
    build_dms(hub)
    assert next(m.version for m in hub.pack.modules if m.id == "dms") == "87" and hub.record_type("DocumentSpace").members is None
    one, two = fill(hub, make_space(hub)), fill(hub, make_space(hub, "Forms", "amara"))
    loose = doc(hub, "rana", "Kept nowhere", one["space"])
    raw = hub.records.read("Document", loose["id"])
    hub.records.update("Document", loose["id"], {k: v for k, v in raw.items() if k != "owned_by"})   # as an old version left it
    assert hub.scoped_types() == {} and hub.scope_problems() == []
    had = views(hub)
    assert all(not isinstance(had["liam"][0][r], str) for r in (*one.values(), *two.values(), ref(loose)))

    monkeypatch.setattr(packmod, "MODULES_DIR", now)
    hub.approve_module_code(M(hub, "amara"), "dms")
    got = hub.upgrade_module(M(hub, "rana"), "dms")
    (waiting,) = [p for p in got["proposed"] if p["id"] == "DocumentSpace"]
    assert views(hub) == had and hub.scope_problems() == []   # the module is in, its new type waits
    said = " ".join(hub.impact("type", "DocumentSpace", waiting["version"]))
    assert "0 are limited to them (the others stay open to every reader)" in said   # what the approver is told
    hub.approve(M(hub, "amara"), "type", "DocumentSpace", waiting["version"])

    assert set(KEPT) <= set(hub.scoped_types())
    assert views(hub) == had
    for refs in (one, two):
        for r in refs.values():
            assert hub.db.records.get(r)["scope"] == refs["space"], r   # each says which space it is in
        assert hub.db.records.get(refs["space"])["scope_closed"] is False
    assert hub.db.records.get(ref(loose))["scope"] is None              # and one kept nowhere is in none: open, as before
    assert hub.scope_problems() == []
    checked = hub.verify()
    assert checked["ok"] and checked["problems"] == []
    hub.update_record(M(hub, "rana"), one["space"], {"private": True, "people": ["sam"]})   # the first one marked, at once
    assert sees(hub, "sam", one.values()) and not sees(hub, "liam", one.values()) and sees(hub, "liam", two.values())
    assert hub.scope_problems() == []


def harbour(tmp_path, version, own_space: bool):
    """Harbour Survey's overlay over document control: in version 1 it replaces ``DocumentSpace`` with one of its own that may be
    private; in version 2 it gives that back to the module (``hand_over``)."""
    d = tmp_path / "harbour"
    shutil.rmtree(d, ignore_errors=True)
    d.mkdir()
    people = {"lee": ("Lee Fraser", ["document-controller"]), "kai": ("Kai Murray", ["document-controller"]),
              "ben": ("Ben Wilson", []), "mary": ("Mary Clark", ["surveyors"]), "joan": ("Joan Reid", ["document-author"])}
    (d / "pack.json").write_text(json.dumps({
        "base": "base", "version": version, "requires": ["dms"],
        "organization": {"requires_core": "1", "id": "harbour", "kind": "office", "name": "Harbour Survey", "timezone": "America/Halifax"},
        "groups": [*dms_groups.GROUPS, {"id": "surveyors", "name": "Surveyors", "description": "Survey the harbour."}],
        "members": [{"id": i, "name": name, "groups": groups, **({"owner": True} if i in ("lee", "kai") else {})} for i, (name, groups) in people.items()],
        "access": dms_groups.access(organization={"policy_owner": ["document-controller"], "member_admin": ["document-controller"]}),
        **({} if own_space else {"hand_over": [{"to": "dms", "types": ["DocumentSpace"]}]})}))
    if own_space:
        said = remarks.raw((packmod.MODULES_DIR / "dms" / "types" / "DocumentSpace.json").read_text())
        said["members"] = {"field": "people", "restricted": "private", "roles": "reach_roles"}
        said["field"] += [{"name": "private", "label": "Private", "type": "boolean", "help": "only the survey team's spaces are"},
                          {"name": "people", "label": "Also open to", "type": "member", "list": True, "agents": False},
                          {"name": "reach_roles", "label": "Groups that may see it", "type": "choice", "choices_from": "groups", "list": True}]
        (d / "types").mkdir()
        (d / "types" / "DocumentSpace.json").write_text(json.dumps(said))
    return d


def test_an_organization_that_had_private_spaces_of_its_own_keeps_them_private_when_it_takes_the_module_s(tmp_path, monkeypatch):
    """An overlay that replaced ``DocumentSpace`` to have private spaces gives the type back: who could not open the private
    space, a folder or a document in it still cannot, who was listed still can, and not one column of who sees it is lost."""
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    now = packmod.MODULES_DIR
    monkeypatch.setattr(packmod, "MODULES_DIR", before_private_spaces(tmp_path))
    d = harbour(tmp_path, "1", own_space=True)
    hub = Hub(tmp_path / "state", pack=str(d))
    hub.install(str(d))
    lee = M(hub, "lee")
    refs = []
    for name, more in (("Survey", {"private": True, "people": ["lee", "ben"], "reach_roles": ["surveyors"]}), ("Forms", {})):
        space = hub.create_record(lee, "DocumentSpace", {"name": name, **more})
        plans = folder(hub, "lee", f"{name} plans", space)
        refs.append([ref(space), ref(plans), ref(doc(hub, "lee", f"{name} plan", plans))])
    private, open_ = refs
    kept = {r: {k: v for k, v in hub.db.records.get(r).items() if k.startswith("scope")} for r in (*private, *open_)}
    assert kept[private[0]] == {"scope": private[0], "scope_closed": True, "scope_members": ["lee", "ben"], "scope_roles": ["surveyors"]}

    def as_before(h):
        for who in ("ben", "mary", "lee"):     # a person it lists, one of a group it lists, and its keeper
            assert sees(h, who, private), who
        for who in ("joan", "kai"):            # an author, and a document controller, of whom it lists neither
            assert not sees(h, who, private), who
            for r in private:
                with pytest.raises(Denied):
                    h.read_record(M(h, who), r)
        assert all(sees(h, who, open_) for who in ("ben", "mary", "lee", "joan", "kai"))
        assert {r: {k: v for k, v in h.db.records.get(r).items() if k.startswith("scope")} for r in kept} == kept
        assert h.scope_problems() == [] and h.verify()["problems"] == []
    as_before(hub)

    monkeypatch.setattr(packmod, "MODULES_DIR", now)
    hub.approve_module_code(M(hub, "kai"), "dms")
    got = hub.upgrade_module(lee, "dms")
    assert "DocumentSpace" not in [p["id"] for p in got["proposed"]]   # the organization's own, until it gives it back
    as_before(hub)
    d = harbour(tmp_path, "2", own_space=False)
    hub.review_pack(M(hub, "kai"), str(d))
    out = hub.upgrade_pack(lee)
    assert out["handed_over"]["modules"]["dms"]["back"] == ["type DocumentSpace"]
    for h in (hub, Hub(tmp_path / "state")):   # where it was upgraded, and once Nova is started again
        assert h.overlay_overrides() == [] and h.record_type("DocumentSpace").checks   # the module's own text
        as_before(h)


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
    for who in ("sam", "liam"):   # an author of documents, and a reader: neither is in the Edit list of document-spaces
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
    assert left["status"] == "open" and not left.get("claimed_by") and left["note"] == "removed from the document space"


# ------------------------------------------------------------------------------------------------------- its page and form
def test_the_form_and_the_page_of_a_space_show_who_may_see_it(org, server):  # noqa: F811
    tok = token(org, "rana")
    code, html = call(server, "GET", "/records/DocumentSpace/new", tok)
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
    code, html = call(server, "GET", f"/{ref(space).replace('DocumentSpace', 'records/DocumentSpace')}", token(org, "liam"))
    assert code == 200 and "Also open to" in html and "Groups that may see it" in html and "Document author" in html
    code, html = call(server, "GET", f"/records/DocumentSpace/{space['id']}", token(org, "noor"))
    assert "Site plans" not in html and "Rana" not in html.split("<main", 1)[-1]   # not theirs to open, and it says nothing of it
