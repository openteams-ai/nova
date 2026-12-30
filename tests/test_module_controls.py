"""Removing a module is a decision of two policy owners, and what it leaves stays readable: its records open (the record page, its key,
a search), its work under way is named when it stops the removal, and nothing of it is written any more."""

import re

import pytest

from conftest import give_workflow_to, M, scheme_write
from nova import pack as packmod
from nova.hub import Denied, Hub, Invalid, member_ref
from nova.web.server import App
from test_load_order import make_module, make_root, modules_dir  # noqa: F401  (fixture)
from test_overlay_replace import with_extras


AUTOMATION = {"id": "fixture", "kind": "automation", "name": "Fixture", "status": "active"}


@pytest.fixture
def firm(tmp_path, modules_dir):  # noqa: F811
    """An organization over the module alpha (a record type with a key, and a workflow) and beta; Lee and Kai are its policy owners."""
    d = with_extras(modules_dir)
    t = d / "types" / "Alpha.toml"
    t.write_text(t.read_text().replace("strict = true", 'strict = true\nkey = "ALP"'))
    make_module(modules_dir, "beta")
    root = make_root(tmp_path, ["alpha", "beta"], requires=["beta"])
    h = Hub(None, pack=str(root))
    h.install(str(root))
    give_workflow_to(h, "alpha-flow", "alpha-lead", by="lee", approved_by="kai")   # the lead starts its flow and does its work
    return h


def _asked(firm, **kw):
    return firm.uninstall_module(M(firm, "lee"), "alpha", "not used", **kw)


def test_asking_to_remove_a_module_waits_for_a_second_policy_owner(firm):
    lee, kai = M(firm, "lee"), M(firm, "kai")
    got = _asked(firm)
    assert got["proposed"] is True and "alpha" in firm.installed_modules()
    assert firm.module_removal_request("alpha")["by"] == "lee"
    assert [w["what"] for w in firm.waiting_approvals(kai)] == ["Removing the alpha module"] and not firm.waiting_approvals(lee)
    with pytest.raises(Invalid, match="already asked for"):
        firm.uninstall_module(kai, "alpha")
    with pytest.raises(Denied, match="does not approve it"):
        firm.approve_module_removal(lee, "alpha")
    assert "alpha" in firm.installed_modules()
    firm.approve_module_removal(kai, "alpha")
    assert "alpha" not in firm.installed_modules() and firm.module_removal_request("alpha") is None
    (removed,) = [e for e in firm.track.list(limit=100) if e["action"] == "module.removed"]
    assert removed["actor"] == "kai" and removed["data"]["asked_by"] == "lee" and removed["data"]["reason"] == "not used"
    assert not firm.waiting_approvals(kai)   # answered: nothing waits any more
    assert firm.track.verify()["ok"]


def test_the_ask_to_remove_a_module_is_taken_back_by_whoever_asked(firm):
    lee, kai = M(firm, "lee"), M(firm, "kai")
    _asked(firm)
    firm.withdraw_module_removal(lee, "alpha")
    assert firm.module_removal_request("alpha") is None and "alpha" in firm.installed_modules()
    with pytest.raises(Invalid, match="nobody has asked"):
        firm.approve_module_removal(kai, "alpha")
    assert not firm.waiting_approvals(kai)


def test_a_module_is_refused_in_words_when_work_is_under_way_and_the_work_is_named(firm):
    lee = M(firm, "lee")
    alpha = firm.create_record(lee, "Alpha", {"name": "Boiler"})
    run = firm.engine.start(lee, "alpha-flow", record=f"Alpha/{alpha['id']}")
    with pytest.raises(Invalid) as e:
        _asked(firm)
    said = str(e.value)
    assert "its work is under way (1 running)" in said and (run.get("title") or "alpha-flow") in said
    assert firm.module_removal_request("alpha") is None


def test_work_started_after_the_ask_stops_the_approval_and_names_it(firm):
    lee, kai = M(firm, "lee"), M(firm, "kai")
    _asked(firm)
    alpha = firm.create_record(lee, "Alpha", {"name": "Pump"})
    firm.engine.start(lee, "alpha-flow", record=f"Alpha/{alpha['id']}")
    with pytest.raises(Invalid, match="its work is under way"):
        firm.approve_module_removal(kai, "alpha")
    assert "alpha" in firm.installed_modules()


def test_a_removed_modules_records_open_by_page_key_and_search_and_are_not_written(firm):
    lee, kai = M(firm, "lee"), M(firm, "kai")
    made = firm.create_record(lee, "Alpha", {"name": "Boiler"})
    ref = f"Alpha/{made['id']}"
    key = firm.records.read("Alpha", made["id"])["meta"]["key"]
    _asked(firm)
    firm.approve_module_removal(kai, "alpha")
    assert firm.record_type("Alpha") is None   # no longer a kind of record the organization makes
    scheme_write(firm, [("scheme:alpha-data", "viewer", member_ref("lee"))])   # the organization keeps them readable by its own list (the removed group grants nothing any more)
    assert firm.read_record(lee, ref)["name"] == "Boiler"
    assert firm.find_key(lee, key)["ref"] == ref
    assert ref in [f"Alpha/{r['id']}" for r in firm.search_records(lee, "Alpha", limit=None)]
    page = str(App(firm, dev=False).page_record({"me": lee, "query": {}, "path": "/records/" + ref, "headers": {}}, "Alpha", made["id"]))
    assert "Boiler" in page and key in page
    assert "belongs to a module that was removed" in page, page[page.find("<main"):][:1500]   # it says the kind of record was taken out with its module
    assert 'href="/records/Alpha/' + made["id"] + '/edit"' not in page
    with pytest.raises(Invalid, match="no longer"):
        firm.update_record(lee, ref, {"name": "Changed"})
    with pytest.raises(Invalid, match="no longer"):
        firm.create_record(lee, "Alpha", {"name": "New"})


STAGES = """
[[field]]
name = "stage"
label = "Stage"
type = "choice"
choices = ["open", "done"]

[lifecycle]
field = "stage"
initial = "open"
terminal = ["done"]
[[lifecycle.transition]]
from = ["open"]
to = "done"
label = "Finish it"
[[lifecycle.transition]]
from = ["done"]
to = "open"
label = "Open it again"
"""


def test_a_removed_modules_records_with_states_open_and_offer_no_way_on_or_back(tmp_path, modules_dir):  # noqa: F811
    """Under way, sent on by whoever reads it, or finished: the page says where it is, and an offer it can't make is none, never a refusal."""
    t = with_extras(modules_dir) / "types" / "Alpha.toml"
    t.write_text(t.read_text() + STAGES)
    root = make_root(tmp_path, ["alpha", "beta"], requires=["beta"])
    make_module(modules_dir, "beta")
    firm = Hub(None, pack=str(root))
    firm.install(str(root))
    lee, kai = M(firm, "lee"), M(firm, "kai")
    under_way, finished = (f"Alpha/{firm.create_record(lee, 'Alpha', {'name': n})['id']}" for n in ("Boiler", "Lathe"))
    firm.move_record(lee, finished, "done")

    def page(ref):
        return str(App(firm, dev=False).page_record({"me": lee, "query": {}, "path": "/records/" + ref, "headers": {}}, *ref.split("/")))
    assert "Finish it" in page(under_way) and "Open it again" in page(finished)
    _asked(firm)
    firm.approve_module_removal(kai, "alpha")
    scheme_write(firm, [("scheme:alpha-data", "viewer", member_ref("lee")), ("scheme:alpha-data", "editor", member_ref("lee"))])
    for ref, name, state in ((under_way, "Boiler", "open"), (finished, "Lathe", "done")):
        assert firm.take_back_offer(lee, ref) is None
        screen = firm.transition_screen(lee, ref)
        assert (screen["state"], screen["may"], screen["may_not"]) == (state, [], [])
        html = page(ref)
        assert name in html and "belongs to a module that was removed" in html
        assert "Finish it" not in html and "Open it again" not in html and "Take back" not in html
        with pytest.raises(Invalid, match="no longer"):
            firm.move_record(lee, ref, "open" if state == "done" else "done", comment="Needed after all")


# ------------------------------------------------------------------------------------------- the module pages tell the truth
def _req(who, path="/", **query):
    return {"me": who, "query": query, "path": path, "headers": {}}


def test_the_install_page_says_what_installing_does_and_what_it_needs_first(firm, modules_dir):  # noqa: F811
    make_module(modules_dir, "gamma", requires=["delta"])
    page = str(App(firm, dev=False).page_module(_req(M(firm, "lee")), "gamma"))
    assert "Install version 1" in page and "Upgrade" not in page
    assert "builds on <b>delta</b> (not installed: install it first)" in page
    assert "Arrive in force when you install" in page and "type Gamma" in page
    assert "Not reviewed yet" in page and "The review is the approval of all this" in page and "Nothing waits for approval" not in page
    firm.approve_module_code(M(firm, "kai"), "gamma")
    assert "Nothing waits for approval: another policy owner reviewed the module" in str(App(firm, dev=False).page_module(_req(M(firm, "lee")), "gamma"))
    assert "What changed in version" not in page and "is <b>changed</b>" not in page   # not an upgrade's changelog
    assert "Gamma-lead" in page or "gamma-lead" in page   # its role, which no one holds yet


def test_a_module_page_names_its_roles_no_one_holds_and_offers_to_give_them(firm):
    assert [r["id"] for r in firm.module_roles_unheld("beta")] == ["beta-lead"]   # alpha's lead role is held by the owners
    assert firm.module_roles_unheld("alpha") == []
    page = str(App(firm, dev=False).page_module(_req(M(firm, "lee")), "beta"))
    assert "Groups no one is in" in page and 'action="/modules/beta/give-role"' in page and "Give the group" in page
    assert "Groups no one is in" not in str(App(firm, dev=False).page_module(_req(M(firm, "lee")), "alpha"))
    firm.authz.write([("group:beta-lead", "member", "member:kai")])
    assert firm.module_roles_unheld("beta") == []


def test_the_module_list_says_who_installed_each_module(firm, modules_dir):  # noqa: F811
    make_module(modules_dir, "gamma")
    firm.approve_module_code(M(firm, "kai"), "gamma")
    firm.install_module(M(firm, "lee"), "gamma")
    page = str(App(firm, dev=False).page_records(_req(M(firm, "lee")), "NovaModule"))
    who = re.search(r'href="/records/NovaModule/gamma".*?module-who">([^<]*)<', page, re.S)[1]
    assert re.fullmatch(r"Installed by Lee \w+, \d{4}-\d\d-\d\d. Reviewed by Kai \w+\.", who), who
    by = firm.module_installed_by("alpha")
    assert by and by["version"] == "1" and by["by"]


def test_a_module_that_stops_running_is_said_on_the_home_page_and_on_its_records(firm):
    lee = M(firm, "lee")
    made = firm.create_record(AUTOMATION, "Beta", {"name": "Gauge"})
    scheme_write(firm, [("scheme:beta-data", "viewer", "group:alpha-lead#member")])   # Lee reads betas
    app = App(firm, dev=False)
    assert "has stopped" not in str(app.page_inbox(_req(lee)))
    firm.module_problems["beta"] = "its files changed after they were reviewed"
    home = str(app.page_inbox(_req(lee)))
    assert "A module has stopped" in home and "<b>beta</b> is not running" in home and 'href="/modules/beta"' in home
    page = str(app.page_record(_req(lee, "/records/Beta/" + made["id"]), "Beta", made["id"]))
    assert "module, which is not running" in page and "its work and actions have stopped" in page
    other = str(app.page_record(_req(lee), "Alpha", firm.create_record(AUTOMATION, "Alpha", {"name": "Fan"})["id"]))
    assert "which is not running" not in other   # another module's record is not told it


def test_a_definition_retired_in_the_browser_stays_retired_unless_the_module_changed_it(firm, modules_dir):  # noqa: F811
    lee, kai = M(firm, "lee"), M(firm, "kai")
    firm.retire(lee, "skill", "alpha-read", "not used here")
    firm.approve_retirement(kai, "skill", "alpha-read")
    plan = firm.module_plan("alpha")
    assert "skill alpha-read" in plan["stays_retired"] and "skill alpha-read" not in plan["changed"]
    skill = modules_dir / "alpha" / "skills" / "alpha-read.toml"
    skill.write_text(skill.read_text().replace("The module's", "The module's new words"))
    plan = firm.module_plan("alpha")
    assert "skill alpha-read" in plan["kept"] and "skill alpha-read" not in plan["stays_retired"]   # proposed, for them to say


def test_the_modules_page_offers_install_alone_only_to_the_owner_who_reviewed_it(firm, modules_dir):
    """Issue 121: a module only the owner reviewed shows "Install alone"; one another owner reviewed shows the plain button."""
    make_module(modules_dir, "gamma")
    lee, kai = M(firm, "lee"), M(firm, "kai")
    firm.approve_module_code(lee, "gamma")
    mine = str(App(firm, dev=False).page_module(_req(lee), "gamma"))
    assert "Install alone, as the organization" in mine and "You reviewed it: another policy owner" in mine
    assert "puts it into force, or you alone, as the organization's owner, with a reason." in mine
    theirs = str(App(firm, dev=False).page_module(_req(kai), "gamma"))
    assert 'class="primary"' in theirs and "Install alone" not in theirs      # kai installs plainly
    make_module(modules_dir, "delta")
    firm.authz.delete([("organization:main", "owner", "member:kai")])            # kai: a policy owner by their group only
    firm.approve_module_code(kai, "delta")
    own = str(App(firm, dev=False).page_module(_req(kai), "delta"))
    assert "You reviewed it: another policy owner puts it into force." in own and "Install alone" not in own
