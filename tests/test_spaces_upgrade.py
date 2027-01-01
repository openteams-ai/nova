"""An organization from before spaces were a module's of their own (#555) takes the versions that make them one: its document spaces are
spaces where they are, everyone sees and may do what they did, and its work goes on (``old_spaces``: what it was made with)."""

import contextlib
import json
import re

import dms_groups
import pytest

import access_matrix as am
import old_spaces
from conftest import M, private_to, workshop_overlay
from dmstree import doc, folder, ref
from nova import drawings, pictures, plain, remarks, schema, specifications
from nova import pack as packmod
from nova.hub import Denied, Hub, member_ref
from test_dms_private_spaces import fill, sees
from test_module_added_pages import _get
from test_pictures import CODE

pytestmark = pytest.mark.usefixtures("at_a_page")

KINDS = ("DocumentFolder", "Document", "Template", "DocumentPackage")


@pytest.fixture
def nova(tmp_path, monkeypatch):
    """``nova.before()`` puts the modules and the base organization of then in place, ``nova.after()`` the present ones."""
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    here = packmod.MODULES_DIR, packmod.BASE_DIR

    class Which:
        @staticmethod
        def before(**what):
            old = old_spaces.modules(tmp_path / "modules", **what), old_spaces.base(tmp_path / "base")
            monkeypatch.setattr(packmod, "MODULES_DIR", old[0])
            monkeypatch.setattr(packmod, "BASE_DIR", old[1])

        @staticmethod
        def after():
            monkeypatch.setattr(packmod, "MODULES_DIR", here[0])
            monkeypatch.setattr(packmod, "BASE_DIR", here[1])
    return Which


def organization(tmp_path, overlay, then=None):
    h = Hub(tmp_path / "state", pack=str(overlay))
    h.install(str(overlay))
    if then:
        then(h)
    return Hub(tmp_path / "state")


def as_was(said):
    """What is said of records, without the one thing the upgrade gives a space: Nova's standard specifications (#577), any other of which
    would still be here, and the version that gave it them."""
    if isinstance(said, list):
        return [as_was(x) for x in said]
    if not isinstance(said, dict):
        return said
    space = str(said.get("resourceType")).endswith("Space")
    return {k: as_was(v) for k, v in said.items() if not space or k != "meta" and v not in STANDARD}


NAMED = [k for k in specifications.KINDS if k not in specifications.REPLACED]   # what a space names
STANDARD = [{"reference": f"{k}/{specifications.STANDARD}"} for k in NAMED]
READ = [k for k, kind in specifications.KINDS.items() if not kind.kept]   # (who may do what is Nova's to keep, and nobody has it)


def standard(h) -> bool:
    """Whether every space is set up by the standard specification of each kind."""
    return all(specifications.followed(h, k, s) == schema.ref_of(v) for s in h.records.search("Space", limit=None)
               for k, v in zip(NAMED, STANDARD))


@contextlib.contextmanager
def one_page(h):
    """What one page asks, for one member: what it reads, it reads once (``nova/web/server.py`` answers each request so)."""
    with h.db.reads_once(), h.definitions_read_once():
        yield


def seen(h, spaces: str) -> str:
    """What each member sees of what document control keeps, and what a list and the tree of the spaces give them, as text."""
    out = {}
    for m in h.members():
        with one_page(h):
            for t in (spaces, *KINDS):
                try:
                    out[f"{m['id']} {t}"] = [{k: v for k, v in r.items() if k != "meta"} for r in h.search_records(m, t, limit=None)]
                except Denied as no:
                    out[f"{m['id']} {t}"] = str(no)
            out[f"{m['id']} outline"] = h.outline(m, spaces)
    return json.dumps(as_was(out), default=str)


def might(h) -> dict:
    """What each member, and a probe for each group, may do (``access_matrix``); the probes are taken out again. Left out is what spaces bring:
    their pictures (#511), with which each may do what they may with a space, and the drawings of those; and the ways of Nova's own plain
    workflow (#768), which the types with no workflow follow."""
    of = lambda may, kind: [a.replace(kind, "") for a in may if a.startswith(kind)]  # noqa: E731
    out = am.matrix(h)
    given = {x["type"] for x in specifications.workflows_given(h) if x["workflow"] == plain.ID}
    for who, may in out.items():
        ways = [a for a in may if a.startswith(f"exit:{plain.ID}/")]   # whoever may edit a record of a type that follows it, and nobody else
        assert bool(ways) == any(f"type:{t}:edit" in may for t in given), who
        may = [a for a in may if a not in ways]
        assert of(may, "type:SpacePicture:") == (of(may, "type:Space:") if h.record_type("SpacePicture") else []), who
        out[who] = [a for a in may if not a.startswith(("type:SpacePicture:", "type:Drawing:"))]
    h.authz.delete([t for t in h.authz.read(relation="member") if t[2].startswith("member:probe:")])
    return out


def but_specifications(h, may: dict) -> dict:
    """``might`` without the types the upgrade brings, the specifications (#577), of which it is said here who has them: every person reads
    and writes one, for what makes it count is its approval, and no agent and no service does."""
    of_one = lambda x: x.split(":")[1] in READ   # noqa: E731
    for who, x in may.items():
        person = who.startswith("probe:") or h.member(who)["kind"] == "person"
        assert {y for y in x if of_one(y)} == {f"type:{k}:{a}" for k in READ for a in ("view", "create", "edit", "move") if person}, who
    return {who: [y for y in x if not of_one(y)] for who, x in may.items()}


def called_now(text: str) -> str:
    for old, new in (("DocumentSpace", "Space"), ("Document space", "Space"), ("document space", "space")):
        text = text.replace(old, new)
    return text


def still_said(page: str) -> list[str]:
    """Where a page still says document space, with the words around it."""
    return [page[max(0, m.start() - 60):m.end() + 40] for m in re.finditer("ocument.?[Ss]pace", page)]


def take_it(h, tmp_path, one, two):
    """What the policy owners ``one`` and ``two`` do, in the order Nova asks for it. Returns what the upgrade of dms said."""
    assert "base organization" in h.pack_problem and h.module_problems == {"spaces": "the organization pack names it, but it was never installed"}
    h.approve_module_code(M(h, two), "spaces")
    h.install_module(M(h, one), "spaces")
    for mid in ("dms", *h.module_plan("dms")["along"]):
        h.approve_module_code(M(h, two), mid)
    out = h.upgrade_module(M(h, one), "dms")
    h = Hub(tmp_path / "state")
    h.review_pack(M(h, two))
    h.upgrade_pack(M(h, one))
    return out


def two_spaces(h, private: bool = True) -> dict:
    """An open space and a private one (as open where a space can't be ``private`` yet), each filled by Rana: the refs of each by name."""
    h.authz.write([(f"group:{g}", "member", member_ref(who)) for who, groups in (
        ("rana", ["document-controller", "document-author"]), ("sam", ["document-author", "workshop-billing"])) for g in groups
        if g not in h.member(who)["roles"]])
    return {name: fill(h, h.create_record(M(h, "rana"), "DocumentSpace", {"name": name, **(more if private else {})})) for name, more in (
        ("Site plans", {}), ("Board papers", {"private": True, "people": ["rana", "liam"], "reach_roles": ["workshop-billing"]}))}


@pytest.mark.parametrize("private", [True, False], ids=["dms-92", "dms-87-before-a-space-could-be-private"])
def test_the_document_spaces_are_spaces_where_they_are_and_everyone_sees_what_they_saw(tmp_path, nova, private):
    nova.before(private=private)
    h = organization(tmp_path, old_spaces.overlay(workshop_overlay(), tmp_path / "overlays"))
    refs = two_spaces(h, private)
    every = [r for of in refs.values() for r in of.values()]
    keys = [h.key_of(r) for r in every]
    was, could = seen(h, "DocumentSpace"), json.dumps(might(h))
    assert [k for k in keys if k.startswith("DSPACE")] == ["DSPACE-1", "DSPACE-2"] and "Board papers" in was

    nova.after()
    h = Hub(tmp_path / "state")
    assert seen(h, "DocumentSpace") == was   # the new Nova, before anybody has done anything
    out = take_it(h, tmp_path, "rana", "amara")

    h = Hub(tmp_path / "state")
    assert h.pack_problem is None and h.module_problems == {} and h.verify()["problems"] == [] and h.scope_problems() == []
    assert seen(h, "Space") == called_now(was) and standard(h)
    now = [r.replace("DocumentSpace/", "Space/") for r in every]
    assert [h.key_of(r) for r in now] == keys and not h.db.records.exists({"type": "DocumentSpace"})
    assert {who: sorted(x) for who, x in json.loads(called_now(could)).items()} == but_specifications(h, might(h))
    board = [r.replace("DocumentSpace/", "Space/") for r in refs["Board papers"].values()]
    if private:   # what its fields said is its limit
        assert private_to(h, board[0]) == (["liam", "rana"], ["workshop-billing"])
    else:         # it can be limited from now on, and is so at once
        assert not h.db.records.exists({"limit": {"$gt": ""}})
        h.set_limit(M(h, "rana"), board[0], "see", ["rana", "liam"], ["workshop-billing"])
    assert [sees(h, who, board) for who in ("rana", "liam", "sam", "amara", "noor")] == [True, True, True, False, False]
    assert h.key_of(ref(h.create_record(M(h, "rana"), "Space", {**h.space_defaults("Space"), "name": "New"}))) == "SPACE-1"
    for p in out["proposed"]:   # what the other types say of spaces waits for a second policy owner, as any changed definition
        if p["kind"] == "workflow":
            h.approve_workflow(M(h, "amara"), p["id"], p["version"])
        else:
            h.approve(M(h, "amara"), p["kind"], p["id"], p["version"])
    page = _get(h, "rana", f"/records/{every[0]}")   # by its old address
    assert "Site plans" in page and 'href="/records/Space"' in page
    assert still_said(page) == still_said(_get(h, "rana", "/records/Space")) == []


def drawn(h, kind: str) -> dict:
    """What each member has of each picture: what it lists for them, what draws it, and why nothing does."""
    out = {}
    for m in h.members():
        with one_page(h):
            for r in h.db.records.find({"type": kind}):
                try:
                    look = pictures.look(h, m, h.record_type(kind), h.read_record(m, r["_id"]))
                    got = [[a.problem, a.rows, a.refs] for a in look.answers], look.code and (look.code.version, look.code.approved), look.why
                except Denied:
                    got = "not theirs to open"
                out[f"{m['id']}: {r['data']['title']}"] = got
    return json.loads(json.dumps(out, default=str))


@pytest.mark.parametrize("kind", ["Chart", "Picture"])   # (what a space's pictures are called now is a name it may have had for its own)
def test_pictures_of_the_organization_s_own_go_on_drawing_what_they_drew(tmp_path, nova, kind):
    """It had a type of its own for pictures of what is kept in its document spaces, before a space had pictures: who sees which, what each
    lists for whom, and what draws it are as they were, whatever name a picture calls the spaces by."""
    nova.before()
    h = organization(tmp_path, old_spaces.overlay(workshop_overlay(), tmp_path / "overlays"))
    rana, amara = M(h, "rana"), M(h, "amara")
    refs = two_spaces(h)
    site, board = refs["Site plans"], refs["Board papers"]
    h.approve(amara, "type", kind, h.propose("type", rana, json.dumps({
        "id": kind, "label": kind, "plural": f"{kind}s", "extends": "Visualization", "owner": ["DocumentSpace", "DocumentFolder"],
        "scheme": "documents", "title": "{title}"}))["version"])
    boxes = ref(h.create_record(rana, "Drawing", {"name": "Boxes", "code": CODE}))
    h.move_record(rana, boxes, "review")
    h.move_record(amara, boxes, "in-force", signature={"meaning": drawings.APPROVED, "seen": h.record_digest(amara, boxes)})
    papers = "type = Document ORDER BY title"
    for title, home, place, query in (
            ("Here", board["space"], "here", papers), ("From another space", site["space"], board["space"], papers),
            ("From a folder", site["folder"], site["space"], papers), ("Kept inside", site["folder"], "here", papers),
            ("By its label", site["folder"], "everywhere", 'type = "Document space" ORDER BY name'),
            ("By its plural", site["folder"], "everywhere", 'type = "Document spaces" ORDER BY name'),
            ("By its id", site["space"], "everywhere", "type = DocumentSpace ORDER BY name"),
            ("Of pictures", site["space"], "everywhere", f"type = {kind}s ORDER BY title")):
        h.create_record(rana, kind, {"title": title, "owned_by": {"reference": home}, "drawing": {"reference": boxes},
                                     "data": [{"place": place, "query": query, "columns": "record"}]})
    was, could = drawn(h, kind), json.dumps(might(h))
    assert was["rana: Here"][1][1] is True and was["rana: Here"][2] == "" and was["noor: Here"] == "not theirs to open"
    assert [len(was[f"rana: {t}"][0][0][1]) for t in ("Here", "From another space", "From a folder", "Kept inside", "By its label", "By its plural", "By its id",
                                                      "Of pictures")] == [3, 3, 3, 2, 2, 2, 2, 8]

    nova.after()
    h = Hub(tmp_path / "state")
    assert drawn(h, kind) == was   # the new Nova, before anybody has done anything
    take_it(h, tmp_path, "rana", "amara")
    new = "PIC2" if kind == "Picture" else "PIC"   # (its own have the key PIC, from their name)
    assert Hub(tmp_path / "state").key_of(ref(h.create_record(rana, "SpacePicture", {
        "title": "New", "owned_by": {"reference": site["space"].replace("DocumentSpace/", "Space/")}, "data": [{"query": papers, "columns": "record"}]}))) == f"{new}-1"
    for hub in (h, Hub(tmp_path / "state")):
        assert drawn(hub, kind) == json.loads(called_now(json.dumps(was)))
        assert hub.verify()["problems"] == [] and hub.scope_problems() == []
    assert hub.pack_problem is None and hub.module_problems == {}
    assert {who: sorted(x) for who, x in json.loads(called_now(could)).items()} == but_specifications(h, might(h))


def harbour(tmp_path, version, own_space: bool):
    """Harbour Survey's overlay over document control: in version 1 it replaces the document space with one of its own that may be
    private; in version 2 it takes the module's, as spaces has it now (``hand_over``)."""
    d = tmp_path / version / "harbour"
    d.mkdir(parents=True)
    people = {"lee": ("Lee Fraser", ["document-controller"]), "kai": ("Kai Murray", ["document-controller"]),
              "ben": ("Ben Wilson", []), "mary": ("Mary Clark", ["surveyors"]), "joan": ("Joan Reid", ["document-author"])}
    access = dms_groups.access(organization={"policy_owner": ["document-controller"], "member_admin": ["document-controller"]})
    if own_space:
        access["schemes"]["document-spaces"] = access["schemes"].pop("spaces")
    (d / "pack.json").write_text(json.dumps({
        "base": "base", "version": version, "requires": ["dms"],
        "organization": {"requires_core": "1", "id": "harbour", "kind": "office", "name": "Harbour Survey", "timezone": "America/Halifax"},
        "groups": [*dms_groups.GROUPS, {"id": "surveyors", "name": "Surveyors", "description": "Survey the harbour."}],
        "members": [{"id": i, "name": name, "groups": groups, **({"owner": True} if i in ("lee", "kai") else {})} for i, (name, groups) in people.items()],
        "access": access, **({} if own_space else {"hand_over": [{"to": "spaces", "types": ["Space"]}]})}))
    if own_space:
        said = remarks.raw((packmod.MODULES_DIR / "dms" / "types" / "DocumentSpace.json").read_text())
        said["members"] = {"field": "people", "restricted": "private", "roles": "reach_roles"}
        said["field"] += [{"name": "private", "label": "Private", "type": "boolean", "help": "only the survey team's spaces are"},
                          {"name": "people", "label": "Also open to", "type": "member", "list": True, "agents": False},
                          {"name": "reach_roles", "label": "Groups that may see it", "type": "choice", "choices_from": "groups", "list": True}]
        (d / "types").mkdir()
        (d / "types" / "DocumentSpace.json").write_text(json.dumps(said))
    return d


def test_an_organization_that_had_private_spaces_of_its_own_keeps_them_private_when_it_takes_the_module_s(tmp_path, nova):
    """An overlay that replaced the document space to have private ones gives the type back: who could not open the private
    space, a folder or a document in it still cannot, who was listed still can, and it is limited to the people and groups its own fields listed."""
    nova.before(private=False)
    h = organization(tmp_path, harbour(tmp_path, "1", own_space=True))
    lee, refs = M(h, "lee"), []
    for name, more in (("Survey", {"private": True, "people": ["lee", "ben"], "reach_roles": ["surveyors"]}), ("Forms", {})):
        space = h.create_record(lee, "DocumentSpace", {"name": name, **more})
        plans = folder(h, "lee", f"{name} plans", space)
        refs.append([ref(space), ref(plans), ref(doc(h, "lee", f"{name} plan", plans))])

    def columns(h, rs):
        rows = [h.db.records.get(r) for r in rs]
        return [[r["scope"], r.get("limit") or "", private_to(h, r["_id"])] for r in rows]

    def as_before(h, private, open_):
        for who in ("ben", "mary", "lee"):     # a person it lists, one of a group it lists, and its keeper
            assert sees(h, who, private), who
        for who in ("joan", "kai"):            # an author, and a document controller, of whom it lists neither
            assert not sees(h, who, private), who
        assert all(sees(h, who, open_) for who in ("ben", "mary", "lee", "joan", "kai"))
        assert h.scope_problems() == [] and h.verify()["problems"] == []
    kept = [columns(h, rs) for rs in refs]
    assert kept[0] == [[refs[0][0], refs[0][0], (["ben", "lee"], ["surveyors"])], *[[refs[0][0], refs[0][0], None]] * 2]
    kept = json.loads(json.dumps(kept))

    nova.after()
    h = Hub(tmp_path / "state")
    out = take_it(h, tmp_path, "lee", "kai")
    assert "Space" not in [p["id"] for p in out["proposed"]]   # the organization's own, until it gives it back
    now = [[r.replace("DocumentSpace/", "Space/") for r in rs] for rs in refs]
    kept = json.loads(json.dumps(kept).replace("DocumentSpace/", "Space/"))
    h = Hub(tmp_path / "state")
    as_before(h, *now)
    assert json.loads(json.dumps([columns(h, rs) for rs in now])) == kept and [o["id"] for o in h.overlay_overrides()] == ["Space"]
    h.review_pack(M(h, "kai"), str(harbour(tmp_path, "2", own_space=False)))
    out = h.upgrade_pack(M(h, "lee"))
    assert out["handed_over"]["modules"]["spaces"]["back"] == ["type Space"]
    for hub in (h, Hub(tmp_path / "state")):   # where it was upgraded, and once Nova is started again
        assert hub.overlay_overrides() == [] and hub.record_type("Space").members is None   # the module's own text
        as_before(hub, *now)
        assert json.loads(json.dumps([columns(hub, rs) for rs in now])) == kept


def test_a_view_that_names_the_type_of_space_there_was_names_the_one_there_is_and_shows_the_same(tmp_path, nova):
    """Views are records (#554), and the upgrade changes what they say of spaces: a type, a condition, what is added, a link."""
    from nova import views as viewmod
    nova.before()
    h = organization(tmp_path, old_spaces.overlay(workshop_overlay(), tmp_path / "overlays"))
    h.authz.write([(f"group:{g}", "member", member_ref("rana")) for g in ("document-controller", "document-author") if g not in h.member("rana")["roles"]])
    rana = M(h, "rana")
    site = h.create_record(rana, "DocumentSpace", {"name": "Site plans"})["id"]
    fill(h, h.records.read("DocumentSpace", site))
    says = lambda t: [  # noqa: E731
        {"kind": "table", "title": "Each one", "type": t, "where": "record.name == 'Site plans'", "columns": ["name"], "add": t},
        {"kind": "count", "title": "How many", "type": t},
        {"kind": "table", "title": "By its type", "type": "Record", "where": f"record.type in ['{t}', 'Document']", "columns": ["title", "type"]},
        {"kind": "list", "title": "In one", "type": "Document", "where": f"record.owned_by under '{t}/{site}'", "columns": ["title"]},
        {"kind": "links", "title": "Go to", "links": [{"label": "The site", "href": f"/records/{t}/{site}"}]}]
    h.save_view(rana, json.dumps({"id": "places", "title": "Places", "widget": says("DocumentSpace")}))

    def shown(h) -> dict:
        return {who: [(w["title"], w["total"], w.get("note"), sorted(h.title(r) for r in w.get("rows") or []))
                      for w in viewmod.compute(h, M(h, who), h.view("places"))] for who in ("rana", "amara", "sam")}
    was = shown(h)
    assert all(w[1] for w in was["rana"]), was["rana"]
    nova.after()
    take_it(Hub(tmp_path / "state"), tmp_path, "rana", "amara")
    h = Hub(tmp_path / "state")
    assert json.loads(h.view("places").source)["widget"] == says("Space") and shown(h) == was and h.verify()["problems"] == []


def test_a_space_s_views_go_with_it(tmp_path, nova):
    """Its own views, the tab it changed and what a view of the whole organization says of spaces (#554)."""
    from nova import views as viewmod
    nova.before()
    h = organization(tmp_path, old_spaces.overlay(workshop_overlay(), tmp_path / "overlays"))
    h.authz.write([(f"group:{g}", "member", member_ref("rana")) for g in ("document-controller", "document-author") if g not in h.member("rana")["roles"]])
    rana = M(h, "rana")
    site = h.create_record(rana, "DocumentSpace", {"name": "Site plans"})["id"]
    fill(h, h.records.read("DocumentSpace", site))
    listed = f"base-space-list-{site}"
    here = {"kind": "table", "title": "Here", "type": "Document", "columns": ["title"]}
    h.save_view(rana, json.dumps({"id": "papers", "title": "Papers", "widget": [here]}), space=f"DocumentSpace/{site}")
    h.save_view(rana, json.dumps({"id": listed, "title": "Everything", "widget": [here]}), space=f"DocumentSpace/{site}")
    h.save_view(rana, json.dumps({"id": "places", "title": "Places", "widget": [
        {"kind": "table", "title": "Spaces", "type": "Record", "query": "type = DocumentSpace ORDER BY name", "columns": ["title"]}]}))

    def shown(h, space):
        return [(v.id, v.title, [[h.title(r) for r in w.get("rows") or []] for w in viewmod.compute(h, M(h, "rana"), v)])
                for v in (*h.views_of_space(M(h, "rana"), space), h.view("places")) if v.id in ("papers", listed, "places")]
    was = shown(h, f"DocumentSpace/{site}")
    assert [x[0] for x in was] == [listed, "papers", "places"] and all(rows for _, _, [rows] in was)
    nova.after()
    take_it(Hub(tmp_path / "state"), tmp_path, "rana", "amara")
    h = Hub(tmp_path / "state")
    assert shown(h, f"Space/{site}") == was and h.view("papers").space == f"Space/{site}" and h.verify()["problems"] == []
