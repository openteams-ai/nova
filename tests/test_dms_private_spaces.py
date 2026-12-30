"""Private spaces: a space that is limited to some people and groups (``nova/limits.py``), and every folder, document, template and package kept in it,
is seen by them alone. A space without a limit is open to whoever reads documents. (An organization from before: ``test_spaces_upgrade.py``,
``test_private_spaces_become_limits.py``.)"""
import json
import re
import urllib.parse

import pytest

from conftest import M, dms_org, item_for, private, private_to
from dmstree import doc, folder, link, office, package, ref, template
from nova import acting, mcp
from nova.hub import Denied, Invalid
from nova.web.limit_pages import AT_START
from nova.web.server import App
from test_module_workflows import open_run
from test_web import call, server, token  # noqa: F401 - server is a fixture

pytestmark = pytest.mark.usefixtures("at_a_page")

KEPT = ("Space", "DocumentFolder", "Document", "Template", "DocumentPackage")
NOVA = {"id": "hub", "kind": "automation", "name": "Nova", "status": "active"}


@pytest.fixture
def org(hub):
    """The test organization with document control: Rana and Amara are document controllers, Sam a document author who does the
    billing, Liam and Noor only read documents (as everyone does)."""
    dms_org(hub)
    hub.set_roles(M(hub, "rana"), "sam", ["document-author", "workshop-billing", "agent-sponsor"])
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


def make_space(hub, name="Site plans", who="rana", *, people=(), groups=(), **more) -> dict:
    """A space, private when it names people or groups."""
    made = hub.create_record(M(hub, who), "Space", {**hub.space_defaults("Space"), "name": name, **more})
    return private(hub, made, people, groups) if people or groups else made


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
def test_a_private_space_and_all_it_holds_is_seen_by_the_people_and_groups_on_its_limit_alone(org):
    said_nothing = fill(org, make_space(org))
    mine = fill(org, make_space(org, "Board papers", people=["rana", "liam"], groups=["workshop-billing"]))
    assert sees(org, "liam", mine.values()) and sees(org, "rana", mine.values())   # the people on it
    assert sees(org, "sam", mine.values())                                         # who holds a group on it
    for who in ("noor", "amara"):   # who reads documents, and a document controller: neither is on it
        assert not sees(org, who, mine.values()), who
        assert sees(org, who, said_nothing.values()), who                          # a space without a limit is open
    org.set_roles(M(org, "rana"), "noor", ["workshop-billing"])   # it reaches further than Rana does: a second owner approves
    org.approve_roles(M(org, "amara"), "noor")                                     # given the group: at once
    assert sees(org, "noor", mine.values())
    org.lift_limit(M(org, "rana"), mine["space"], "see")                            # opened again
    assert sees(org, "amara", mine.values()) and org.scope_problems() == []


def test_a_document_moved_into_a_private_space_takes_what_it_holds_out_of_sight(org):
    open_, mine = make_space(org), make_space(org, "Board papers", people=["rana"])
    pack = package(org, "Autumn plans", open_, who="rana")
    cover = doc(org, "rana", "Autumn cover", pack)
    assert sees(org, "liam", [ref(pack), ref(cover)])
    org.update_record(NOVA, ref(pack), {"owned_by": link(mine)})
    assert not sees(org, "liam", [ref(pack), ref(cover)]) and sees(org, "rana", [ref(pack), ref(cover)])
    assert org.scope_problems() == []


def test_what_a_private_space_lets_in_still_needs_the_right_to_read_documents(org):
    """A group on the limit gets nothing but the way in: an agent that may read no document reads none there either."""
    agent = next(m["id"] for m in org.members() if m["kind"] == "agent" and not org.may_read(m, "Document"))
    group = org.roles_of(agent)[0]
    mine = fill(org, make_space(org, "Board papers", people=["rana"], groups=[group]))
    assert not org.reach(M(org, agent)).keeps_from(mine["top"])
    with pytest.raises(Denied):
        org.read_record(M(org, agent), mine["top"])


# --------------------------------------------------------------------------------------- who makes it private, and what is refused
def test_who_edits_spaces_makes_one_private_and_says_who_is_on_its_limit_while_they_are_on_it(org):
    space = ref(make_space(org))
    for who in ("sam", "liam"):   # an author of documents, and a reader: neither is in the Edit list of spaces
        with pytest.raises(Denied):
            org.set_limit(M(org, who), space, "see", [who])
        with pytest.raises(Denied):
            org.create_record(M(org, who), "Space", {**org.space_defaults("Space"), "name": "Mine"}, limit=[f"member:{who}"])
    org.set_limit(M(org, "rana"), space, "see", ["rana", "liam"])
    with pytest.raises(Denied):   # on it, so they see it; who else is on it is still for who edits spaces
        org.set_limit(M(org, "liam"), space, "see", ["rana", "liam", "noor"])
    with pytest.raises(Denied):   # a document controller who is not on it: it is not theirs to open
        org.set_limit(M(org, "amara"), space, "see", ["rana", "amara"])
    org.set_limit(M(org, "rana"), space, "see", ["rana", "amara"])
    org.set_limit(M(org, "amara"), space, "see", ["rana", "amara"], ["document-author"])
    assert private_to(org, space) == (["amara", "rana"], ["document-author"]) and sees(org, "sam", [space])


def test_a_limit_nobody_could_open_the_space_with_is_refused_in_words(org):
    rana, space = M(org, "rana"), ref(make_space(org))
    for people, groups, why in (([], [], "Name at least one person or group."), (["liam"], [], "You are not on it yourself: you would no longer open it."),
                                (["rana"], ["document-wizard"], "There is no group document-wizard.")):
        with pytest.raises(Invalid) as no:
            org.set_limit(rana, space, "see", people, groups)
        assert no.value.problems == [why]
    assert private_to(org, space) is None and sees(org, "liam", [space])
    org.set_limit(rana, space, "see", [], ["document-controller"])   # a group alone will do
    org.set_limit(rana, space, "see", ["liam"], ["document-controller"])
    org.set_limit(rana, space, "see", [], ["document-controller"])   # the last person taken off: the group still sees it
    assert sees(org, "amara", [space]) and not sees(org, "liam", [space])


def test_taking_someone_off_a_private_space_releases_their_open_work_there(org):
    rana = M(org, "rana")
    space = make_space(org, people=["rana", "amara", "sam"])
    made = doc(org, "sam", "Site plan", space, ("Site plan.docx", office("docx", "plan")))
    org.update_record(M(org, "sam"), ref(made), {"status": "review"})
    item = item_for(org, open_run(org, "dms-document", ref(made)), "approve")
    org.engine.claim(M(org, "amara"), item)
    org.set_limit(rana, ref(space), "see", ["rana", "sam"])
    left = org.db.items.get(item)
    assert left["status"] == "open" and not left.get("claimed_by") and left["note"] == "may not open it any more"


def test_the_fields_that_said_it_before_are_fields_a_space_has_not_got(org, server):  # noqa: F811
    """Who may see a space is said on its page alone: not in a new one that a page, a chat, the API or an import sends, nor in a change of one that is there."""
    rana, space, tok = M(org, "rana"), make_space(org), token(org, "rana")
    before = org.db.record_versions.count({})
    for name, value in (("private", True), ("people", ["rana"]), ("reach_roles", ["document-controller"])):
        rt = org.record_type("Space")
        assert rt.field(name) is None and rt.members is None
        new = {**org.space_defaults("Space"), "name": "Board papers", name: value}
        for write in (lambda new=new: org.create_record(rana, "Space", new),
                      lambda name=name, value=value: org.update_record(rana, ref(space), {name: value})):
            with pytest.raises(Invalid) as no:
                write()
            assert any(name in p for p in no.value.problems), no.value.problems
        assert call(server, "POST", "/api/records/Space", tok, body=new)[0] == 422
        assert call(server, "PATCH", f"/api/records/{ref(space)}", tok, body={name: value})[0] == 422
        said = json.dumps(mcp.call_tool(org, "spaces", rana, "create_space", new))
        assert name in said and '"isError": true' in said, said
    assert org.db.record_versions.count({}) == before and private_to(org, space) is None


# ------------------------------------------------------------------------------------------------------- its page and form
def _on_form(html: str) -> str:
    """The choice of who may see it, as the form of a new space has it ("" when it has none)."""
    return html.split(f'name="{AT_START}_who"', 1)[1].split("</fieldset>", 1)[0] if f'name="{AT_START}_who"' in html else ""


def sent(hub, who: str, path: str, form) -> tuple[int, str]:
    """A form that somebody sends from a page they are signed in on, and what they get: a limit is set by a person at a page alone."""
    head = {"cookie": f"nova_as={who}", "sec-fetch-site": "same-origin", "content-type": "application/x-www-form-urlencoded"}
    code, _, page = App(hub, dev=True).handle("POST", path, head, urllib.parse.urlencode(form).encode())
    return code, page.decode()


def test_a_new_space_is_made_private_in_its_form_and_one_that_is_there_on_its_page(org, server):  # noqa: F811
    tok = token(org, "rana")
    code, html = call(server, "GET", "/records/Space/new", tok)
    assert code == 200 and _on_form(html)
    assert "Liam Fraser" in _on_form(html) and "Document controller" in _on_form(html)   # people and groups by name
    assert not [m["name"] for m in org.members() if m["kind"] == "agent" and m["name"] in _on_form(html)]   # and no agent: one is let in by its group
    for gone in ('name="private"', 'name="people"', 'name="reach_roles"', "Also open to", "Groups that may see it"):
        assert gone not in html, gone
    said = [("name", "Board papers"), *((f, v["reference"]) for f, v in org.space_defaults("Space").items())]
    code, html = sent(org, "rana", "/records/Space", [*said, (f"{AT_START}_who", "some"), (AT_START, "member:sam")])
    assert code == 422 and "You are not on it yourself" in html and re.search(r'<input[^>]*value="member:sam"[^>]*checked', _on_form(html))   # as it was asked
    just = [*said, (f"{AT_START}_who", "some"), (AT_START, "member:rana"), (AT_START, "group:document-author")]
    assert call(server, "POST", "/records/Space", tok, form=just)[0] == 403 and "Board papers" not in {s["name"] for s in org.records.search("Space", limit=None)}   # with a token
    code, html = sent(org, "rana", "/records/Space", just)
    space = next(s for s in org.records.search("Space", limit=None) if s["name"] == "Board papers")
    assert code == 303 and private_to(org, space) == (["rana"], ["document-author"])
    code, html = call(server, "GET", f"/records/{ref(space)}", token(org, "sam"))
    assert code == 200 and "Board papers" in html and 'name="private"' not in html
    code, html = call(server, "GET", f"/records/{ref(space)}/edit", tok)
    assert not _on_form(html) and 'name="private"' not in html and 'name="people"' not in html
    code, html = call(server, "GET", f"/records/{ref(space)}", token(org, "noor"))
    assert "Board papers" not in html and "Rana" not in html.split("<main", 1)[-1]   # not theirs to open, and it says nothing of it


def test_whoever_makes_a_space_private_is_on_its_limit_and_needs_no_more_than_to_make_one(org):
    """Who may make a space says who may see it with it: the list of who may limit records is not asked, as nothing is kept from anybody who had it."""
    org.authz.write([(org.lists_for("Space"), "creator", "group:workshop-billing#member")])
    org.authz.write([("group:workshop-billing", "member", "member:noor")])
    noor, new = M(org, "noor"), {**org.space_defaults("Space"), "name": "Night shift"}
    assert org.may(noor, "create", "Space") and not org.listed(noor, "edit", "Space") and not org.listed(noor, "limit", "Space")
    with pytest.raises(Invalid) as no:
        org.create_record(noor, "Space", new, limit=["member:rana"])
    assert no.value.problems == ["You are not on it yourself: you would no longer open it."]
    with pytest.raises(Denied, match="Only a person limits a record"):
        org.create_record(NOVA, "Space", new, limit=["member:rana"])
    with acting.acting_for(org, noor, "a-chat") as held, pytest.raises(Denied, match="Only a person limits a record"):
        org.create_record(held, "Space", new, limit=["member:noor"])
    with acting.at_a_page(None), pytest.raises(Denied, match="signed in on a page of Nova's: not with a token"):
        org.create_record(noor, "Space", new, limit=["member:noor"])
    yard = make_space(org)
    with pytest.raises(Invalid, match="is limited on its page, once it is made"):
        org.create_record(M(org, "rana"), "DocumentFolder", {"title": "Plans", "owned_by": link(yard)}, limit=["member:rana"])
    assert not [s for s in org.records.search("Space", limit=None) if s["name"] == "Night shift"]
    made = org.create_record(noor, "Space", new, limit=["member:noor"])
    did = [e["action"] for e in org.db.events.find({"subject": ref(made)}, sort=[("seq", 1)])]
    assert did == ["record.created", "limit.set"]
    assert private_to(org, made) == (["noor"], []) and sees(org, "noor", [ref(made)]) and not sees(org, "rana", [ref(made)])
    assert org.verify()["problems"] == []
