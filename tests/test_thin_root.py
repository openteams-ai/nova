"""A thin root: an overlay on the base organization that is only the organization (its words, people, portal, calendar and
subjects, groups and the lists of who may do what) over a domain module it requires (``[organization] requires``), which
holds the trade: the subject type, schemes, workflows and code (a module names no groups: the root does). Every setting of
the root that names a group, a scheme, a type or a
workflow may name the module's, the module's ``facts`` answers for its own subjects, and a root with no code of its own
is reviewed, installed and upgraded as one with code is. The fixtures: tests/packs/thin-root (marina) over tests/packs/thin-modules/kit."""

import shutil
from pathlib import Path

import pytest

import defs
from conftest import M, quiet
from nova import pack as packmod
from nova.hub import Denied, Hub, Invalid

HERE = Path(__file__).parent / "packs"
THIN = str(HERE / "thin-root")
FORM = {"content-type": "application/x-www-form-urlencoded"}


@pytest.fixture(autouse=True)
def modules_on_offer(monkeypatch):
    """The module a thin root names is found where the loader looks for modules."""
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    monkeypatch.setattr(packmod, "MODULES_DIR", HERE / "thin-modules")


@pytest.fixture
def marina():
    h = Hub(None, pack=THIN)
    h.install(THIN)
    return h


def _app(hub):
    from nova.web.server import App
    return App(hub, dev=True)


def test_a_thin_root_loads_over_the_module_it_requires():
    p = packmod.load(THIN)
    assert p.requires == ["spaces", "kit"] and [m.id for m in p.modules] == ["spaces", "kit"]
    # the root defines nothing of the trade itself; the module does
    assert p.roles == [] and p.data_classes == [] and p.access["schemes"]["kit-notes"]["view"] == ["kit-lead", "kit-desk"] and not p.type_sources and p.workflow_sources == {}
    assert p.module is None and p.module_sha256 == "" and p.actions == {}
    assert {"kit-lead", "kit-worker"} <= p.role_ids() and p.record_types() == ["Widget"]
    assert p.subject_type == "Widget" and p.subject_decl("Widget/3")["path"] == "widgets"
    assert p.event_label("widget.registered") == "Widget registered"


def test_the_modules_facts_answer_for_its_subjects_and_the_core_s_take_over_for_others(marina):
    from_module = marina.facts({"resourceType": "Widget", "id": "w1", "serial": "S-1"})
    assert from_module == {"Kit says": "widget w1"}
    # the module says nothing of another type: the core shows that type's own ``fact = true`` fields instead
    assert marina.pack.facts({"resourceType": "Other", "id": "x"}) is None


def test_the_organization_s_facts_still_come_when_no_module_has_them():
    import types
    code = lambda fn: types.SimpleNamespace(facts=fn)  # noqa: E731
    root = packmod.load(THIN, run_code=False)
    root.module = code(lambda rec, **_: {"organization": rec["id"]})
    root.modules[0].module = code(lambda rec: None)
    assert root.facts({"id": "7"}) == {"organization": "7"}
    root.modules[0].module = code(lambda rec: {"module": 1})
    assert root.facts({"id": "7"}) == {"module": 1}  # a module's answer comes before the organization's
    root.modules[0].module = code(lambda rec: 1 / 0)
    assert root.facts({"id": "7"}) == {"organization": "7"}  # a facts that raises is cosmetic: the next is asked


def test_a_thin_root_installs_into_a_hub_with_its_module_first(marina):
    assert marina.db.get_setting("modules") == ["spaces", "kit"]
    assert marina.pack.organization["escalation_role"] == "kit-lead" and marina.message_class == "kit-notes"
    assert {r["id"] for r in marina.roles()} >= {"kit-lead", "kit-worker", "kit-desk", "kit-online"}
    assert marina.member("wren")["roles"] == ["kit-worker"]
    assert marina.subject_types() == {"Widget"}
    install = [r for r in marina.db.events.find({"action": {"$in": ["organization.installed", "module.installed"]}})]
    assert [r["action"] for r in sorted(install, key=lambda r: r["seq"])] == ["organization.installed", "module.installed", "module.installed"]
    assert next(r for r in install if r["action"] == "organization.installed")["data"]["pack_py_sha256"] == ""


def test_a_thin_root_opens_again_from_its_own_database(tmp_path):
    state = tmp_path / "state"
    Hub(state, pack=THIN).install(THIN)
    again = Hub(state)
    assert again.pack.id == "marina" and again.pack_problem is None
    assert [m.id for m in again.pack.modules] == ["spaces", "kit"] and again.module_problems == {}
    assert again.facts({"resourceType": "Widget", "id": "w2"}) == {"Kit says": "widget w2"}  # the module's code runs


def test_the_subject_pages_run_and_a_widget_is_registered(marina):
    app = _app(marina)
    dale = {"cookie": "nova_as=dale", "sec-fetch-site": "same-origin"}
    code, _, body = app.handle("GET", "/widgets", dale, b"")
    assert code == 200 and "Register a widget" in body.decode()
    code, headers, _ = app.handle("POST", "/widgets", {**dale, **FORM}, b"name=Bell&serial=S-9&phone=902+555+0100")
    assert code == 303 and headers["Location"].startswith("/widgets/")
    made = marina.records.read("Widget", headers["Location"].rsplit("/", 1)[1])
    assert made["name"] == "Bell"
    code, _, body = app.handle("GET", headers["Location"], dale, b"")
    page = body.decode()
    assert code == 200 and "Kit says" in page and f"widget {made['id']}" in page  # the module's facts head the page


def test_a_workflow_of_the_module_is_started_on_a_subject_and_done_by_the_group_that_takes_its_exit(marina):
    dale, wren = M(marina, "dale"), M(marina, "wren")
    w = marina.create_record(dale, "Widget", {"name": "Bell", "serial": "S-9", "phone": "902 555 0100"})
    run = marina.engine.start(dale, "kit-inspect", record=f"Widget/{w['id']}")
    item = marina.db.items.find_one({"run_id": run["id"], "status": {"$in": ["open", "claimed"]}})
    assert item["role"] == "kit-worker"
    with pytest.raises(Denied):  # the desk is not in the group that takes its exit
        marina.engine.complete(dale, item["id"], {"finding": "fine"})
    marina.engine.claim(wren, item["id"])
    marina.engine.complete(wren, item["id"], {"finding": "Sound"})
    assert marina.engine.run(run["id"])["status"] == "completed"


def test_the_workflow_editor_offers_the_groups_schemes_and_skills(marina):
    app = _app(marina)
    cat = app._catalog()
    assert {"kit-lead", "kit-worker"} <= {r["id"] for r in cat["roles"]}
    assert {"widgets", "kit-notes"} <= {d["id"] for d in cat["data_classes"]}
    lee = {"cookie": "nova_as=lee", "sec-fetch-site": "same-origin"}
    code, _, body = app.handle("GET", "/workflows/new", lee, b"")
    assert code == 200 and "kit-worker" in body.decode()


def test_the_portal_names_the_module_s_workflow_and_subject(marina):
    from nova import portal
    assert portal.check_config(marina.pack) == []


def test_each_setting_of_the_root_that_names_a_module_s_thing_is_checked_against_the_module(tmp_path):
    """The names are checked, not waved through: a group or a workflow neither the root nor its module has is
    refused as it is for any pack."""
    def broken(edit):
        d = tmp_path / "thin"
        shutil.rmtree(d, ignore_errors=True)
        shutil.copytree(THIN, d)
        defs.edit(d / "pack", edit)
        return packmod.load(str(d), run_code=False)
    with pytest.raises(ValueError, match="workflow"):
        broken(lambda d: d["portal"]["kinds"]["inspect"].update(workflow="kit-nothing"))
    with pytest.raises(FileNotFoundError, match="kit-missing"):
        broken(lambda d: d["organization"].update(requires=["kit-missing"]))
    with pytest.raises(ValueError, match="Gadget"):
        broken(lambda d: d["subjects"][0].update(type="Gadget"))


def test_a_subject_naming_a_type_nobody_defines_is_refused_as_the_organization_loads(tmp_path, monkeypatch):
    """An organization's ``[[subjects]]`` name types, each defined by the organization itself or by a module it requires or
    names: one that nobody defines is refused when the organization loads, naming it, not only when the first page of it
    is asked for. (Here the portal names no workflow of the subject, so nothing else would catch it.)"""
    d = tmp_path / "thin"
    shutil.copytree(THIN, d)
    def cut(data):  # no portal: nothing else names the subject's type
        data.pop("portal")
        data.pop("calendar", None)
    defs.edit(d / "pack", cut)
    assert packmod.load(str(d), run_code=False).subject_type == "Widget"  # the module's type, as it is
    defs.edit(d / "pack", lambda data: data["subjects"][0].update(type="Gadget"))
    with pytest.raises(ValueError, match=r"\[\[subjects\]\] Gadget: no record type of that name is defined by the "
                                         r"organization or by any module it requires or names"):
        packmod.load(str(d), run_code=False)
    # a second subject is checked as the first is; a near miss is offered
    defs.edit(d / "pack", lambda data: data["subjects"].__setitem__(0, {**data["subjects"][0], "type": "Widget"}) or
              data["subjects"].append({"type": "Widgit", "label": "Widgit"}))
    with pytest.raises(ValueError, match=r"Widgit: no record type.*did you mean 'Widget'"):
        packmod.load(str(d), run_code=False)
    # an overlay on the base organization is held to what it requires too
    (tmp_path / "northside").mkdir()
    (tmp_path / "northside" / "pack.toml").write_text(
        'base = "base"\nrequires = ["kit"]\n[organization]\ntimezone = "America/Halifax"\n'
        '[[subjects]]\ntype = "Widget"\n[[subjects]]\ntype = "Boat"\n')
    with pytest.raises(ValueError, match="Boat: no record type"):
        packmod.load(str(tmp_path / "northside"), run_code=False, run_modules=False)


# ------------------------------------------------------------------------------------- review, digest, upgrade
def test_a_root_with_no_code_is_reviewed_and_upgraded_like_one_with_code(marina, tmp_path, monkeypatch):
    lee, kai = M(marina, "lee"), M(marina, "kai")
    p = marina.pack
    assert p.module_sha256 == "" and p.digest
    # the root as installed is the one in force: nothing to upgrade, nothing to review into force
    with pytest.raises(Invalid, match="is the one in force"):
        marina.upgrade_pack(lee)
    # the reviewed record carries the digest and an empty code hash
    data = marina.review_pack(lee)
    assert data["pack_py_sha256"] == "" and data["digest"] == p.digest
    # a root changed on disk (a copy: the fixture stays as it is) is a new digest, reviewed by one owner and put into
    # force by the other, with no pack.py anywhere in it
    copy = tmp_path / "thin"
    shutil.copytree(THIN, copy)
    defs.edit(copy / "pack", lambda d: d["organization"].update(name=d["organization"]["name"] + " Ltd"))
    marina.db.set_setting("pack", str(copy))
    changed = packmod.load(str(copy), run_code=False)
    assert changed.digest != p.digest and not (copy / "pack.py").exists()
    with pytest.raises(Denied, match="has not been reviewed by another"):
        marina.upgrade_pack(kai)
    marina.review_pack(lee)
    done = marina.upgrade_pack(kai)
    assert done is not None
    assert marina.db.get_setting("organization")["name"] == "Marina Kit Shop Ltd"
    assert marina._pack_in_force()["digest"] == changed.digest and marina._pack_in_force()["pack_py_sha256"] == ""


def test_a_root_with_no_code_opens_with_no_problem_about_code(tmp_path):
    state = tmp_path / "state"
    Hub(state, pack=THIN).install(THIN)
    again = Hub(state)
    assert again.pack_problem is None and again.pack.module is None


def test_a_list_the_root_gives_is_taken_back_when_a_reviewed_upgrade_drops_it(marina, tmp_path):
    """A group in a list of the root's ``access`` (here, the desk in what may view the shop's messages) is taken out of it by a
    reviewed upgrade that drops it; the same group in another scheme's list stays."""
    lee, kai = M(marina, "lee"), M(marina, "kai")
    held = lambda: {tuple(t) for t in marina.authz.read()}  # noqa: E731
    root_grant = ("scheme:kit-notes", "viewer", "group:kit-desk#member")
    module_grant = ("scheme:widgets", "viewer", "group:kit-desk#member")
    assert root_grant in held() and module_grant in held()
    copy = tmp_path / "thin"
    shutil.copytree(THIN, copy)
    defs.edit(copy / "pack", lambda d: d["access"]["schemes"]["kit-notes"]["view"].remove("kit-desk"))
    marina.db.set_setting("pack", str(copy))
    marina.review_pack(lee)
    marina.upgrade_pack(kai)
    assert root_grant not in held() and module_grant in held()


def test_a_root_that_gains_a_pack_py_is_refused(tmp_path):
    """An overlay brings no pack.py: its own code is scripts/, reviewed by digest, and a module brings the rest."""
    root = tmp_path / "root"
    shutil.copytree(THIN, root)
    (root / "pack.py").write_text("def facts(rec):\n    return {'Root says': 'hello'}\n")
    with pytest.raises(ValueError, match="brings no pack.py or lib/"):
        packmod.load(str(root), run_code=False)
