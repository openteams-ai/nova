"""An overlay's ``scripts/``: automation scripts and a demo script, code reviewed by digest like a module's. A changed
script is not run until a policy owner reviews it and another upgrades to it; its hooks (the tables a module's pack.py
declares) join the organization's under the overlay's own name; ``init --demo`` runs the required modules' demos, then the
overlay's. The fixture: an overlay "harbour", a copy of tests/packs/thin-root (over the kit module in tests/packs/thin-modules)."""

import shutil
from pathlib import Path

import pytest

from conftest import M
from nova import overlay_scripts
from nova import pack as packmod
from nova.hub import Denied, Hub

HERE = Path(__file__).parent / "packs"
THIN = str(HERE / "thin-root")
IGNORE = shutil.ignore_patterns("__pycache__")

AUTOMATE = '''
def act_hello(engine, run, step, params, actor):
    return {"summary": "Hello from the overlay"}


ACTIONS = {"harbour.hello": act_hello}
TICKS = {"harbour.nightly": {"every": 60, "run": lambda hub, now: None, "name": "Nightly"}}
CHECKS = {"harbour.never": lambda rec, *a, **k: []}
'''
DEMO = '''
DEMO_REPLACES = ("kit",)


def demo(hub):
    hub.db.set_setting("harbour_demo", [*(hub.db.get_setting("harbour_demo") or []), "overlay"])
'''
KIT_DEMO = '''

def demo(hub):
    hub.db.set_setting("harbour_demo", [*(hub.db.get_setting("harbour_demo") or []), "kit"])
'''


@pytest.fixture(autouse=True)
def modules_on_offer(tmp_path, monkeypatch):
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    mods = tmp_path / "modules"
    shutil.copytree(HERE / "thin-modules", mods, ignore=IGNORE)
    (mods / "kit" / "pack.py").write_text((mods / "kit" / "pack.py").read_text() + KIT_DEMO)
    monkeypatch.setattr(packmod, "MODULES_DIR", mods)


def _overlay(tmp_path, scripts: dict | None = None) -> Path:
    d = tmp_path / "overlays" / "harbour"
    shutil.copytree(THIN, d, ignore=IGNORE)
    if scripts is not None:
        (d / "scripts").mkdir()
        for name, src in scripts.items():
            (d / "scripts" / name).write_text(src)
    return d


def test_scripts_are_part_of_the_overlay_s_code_hash_and_its_hooks_join_the_organization(tmp_path):
    plain = packmod.load(str(_overlay(tmp_path)))
    shutil.rmtree(tmp_path / "overlays")
    d = _overlay(tmp_path, {"automate.py": AUTOMATE, "demo.py": DEMO})
    p = packmod.load(str(d))
    assert plain.module_sha256 == "" and p.module_sha256 and p.module_sha256 != plain.module_sha256
    assert {"harbour.hello"} <= set(p.actions) and "harbour.nightly" in p.ticks and "harbour.never" in p.checks
    assert p.scripts.demo.demo and overlay_scripts.demo_of(p) is not None
    # an overlay's scripts are read without running them too (to list, review or plan it)
    read = packmod.load(str(d), run_code=False)
    assert read.scripts is None and read.module_sha256 == p.module_sha256 and not read.actions
    assert read.digest == p.digest


def test_a_script_changed_on_disk_is_not_run_until_reviewed_and_upgraded(tmp_path):
    d = _overlay(tmp_path, {"automate.py": AUTOMATE})
    state = tmp_path / "state"
    hub = Hub(state, pack=str(d))
    hub.install(str(d))
    assert hub.pack_problem is None and "harbour.hello" in hub.pack.actions
    st = hub.overlay_scripts_status()
    assert list(st["files"]) == ["scripts/automate.py"] and not st["changed"] and st["running"]
    force = hub._pack_in_force()["pack_py_sha256"]

    (d / "scripts" / "automate.py").write_text(AUTOMATE + '\nACTIONS["harbour.sneaky"] = act_hello\n')
    again = Hub(state)
    assert again.pack_problem and "scripts/" in again.pack_problem and "not run" in again.pack_problem
    assert "harbour.hello" not in again.pack.actions and "harbour.sneaky" not in again.pack.actions
    st = again.overlay_scripts_status()
    assert st["changed"] and not st["running"] and st["in_force"] == force

    owners = [m["id"] for m in again.members("person") if again.is_policy_owner(m)]
    assert len(owners) == 2
    with pytest.raises(Denied, match="has not been reviewed by another"):
        again.upgrade_pack(M(again, owners[1]))
    again.review_pack(M(again, owners[0]))
    with pytest.raises(Denied, match="has not been reviewed by another"):
        again.upgrade_pack(M(again, owners[0]))  # the reviewer is not the one who puts it into force
    again.upgrade_pack(M(again, owners[1]))
    after = Hub(state)
    assert after.pack_problem is None and "harbour.sneaky" in after.pack.actions
    assert after._pack_in_force()["pack_py_sha256"] != force
    assert not after.overlay_scripts_status()["changed"]


def test_a_script_that_turns_up_in_an_overlay_installed_without_scripts_waits_for_review(tmp_path):
    d = _overlay(tmp_path)
    state = tmp_path / "state"
    Hub(state, pack=str(d)).install(str(d))
    assert Hub(state).overlay_scripts_status() is None
    (d / "scripts").mkdir()
    (d / "scripts" / "automate.py").write_text(AUTOMATE)
    again = Hub(state)
    assert again.pack_problem and "harbour.hello" not in again.pack.actions
    assert again.overlay_scripts_status()["changed"]


def test_a_script_joins_the_organization_under_the_overlay_s_name_only(tmp_path):
    d = _overlay(tmp_path, {"automate.py": 'ACTIONS = {"other.hello": lambda *a: None}\n'})
    with pytest.raises(ValueError, match=r"ACTIONS 'other.hello' must start with the overlay's name"):
        packmod.load(str(d))
    (d / "scripts" / "automate.py").write_text('TICKS = {"other.run": {"every": 60, "run": lambda h, n: None}}\n')
    with pytest.raises(ValueError, match=r"TICKS: 'other.run' must start with the module's id"):
        packmod.load(str(d))
    # two scripts do not declare the same id
    (d / "scripts" / "automate.py").write_text('ACTIONS = {"harbour.a": lambda *a: None}\n')
    (d / "scripts" / "more.py").write_text('ACTIONS = {"harbour.a": lambda *a: None}\n')
    with pytest.raises(ValueError, match="declared by more than one script"):
        packmod.load(str(d))


UPGRADE_ONE = '''
def one(hub, actor):
    hub.db.set_setting("harbour_ups", [*(hub.db.get_setting("harbour_ups") or []), "one"])
    return {"touched": 1}


UPGRADES = {"harbour-1-one": one}
'''
UPGRADE_TWO = UPGRADE_ONE.replace("UPGRADES = {", '''def two(hub, actor):
    hub.db.set_setting("harbour_ups", [*(hub.db.get_setting("harbour_ups") or []), "two"])
    return {"touched": 2}


UPGRADES = {"harbour-2-two": two, ''')


def test_an_overlay_s_upgrades_run_once_each_after_review_and_never_on_a_fresh_install(tmp_path):
    d = _overlay(tmp_path, {"upgrades.py": UPGRADE_ONE})
    state = tmp_path / "state"
    hub = Hub(state, pack=str(d))
    hub.install(str(d))
    assert "harbour-1-one" in hub.pack.upgrades
    assert hub.db.get_setting("harbour_ups") is None  # a fresh install has nothing an older version left
    assert "harbour-1-one" in hub.db.get_setting("pack_upgrades_done")

    (d / "scripts" / "upgrades.py").write_text(UPGRADE_TWO)
    again = Hub(state)
    assert again.pack_problem and "harbour-2-two" not in again.pack.upgrades  # not run before it is reviewed
    assert again.db.get_setting("harbour_ups") is None
    owners = [m["id"] for m in again.members("person") if again.is_policy_owner(m)]
    again.review_pack(M(again, owners[0]))
    again.upgrade_pack(M(again, owners[1]))
    assert again.db.get_setting("harbour_ups") is None  # the new code runs after the restart, as a module's does
    after = Hub(state)
    assert after.pack_problem is None and after.db.get_setting("harbour_ups") == ["two"]  # the new one only
    assert after.db.events.find_one({"action": "organization.upgrade_applied", "data.upgrade": "harbour-2-two"})
    assert Hub(state).db.get_setting("harbour_ups") == ["two"]  # opening again never runs one twice
    after.run_pack_upgrades()
    assert after.db.get_setting("harbour_ups") == ["two"]


def test_an_overlay_s_upgrade_is_named_under_the_overlay_and_is_a_function(tmp_path):
    d = _overlay(tmp_path, {"upgrades.py": "UPGRADES = {\"other-1\": lambda hub, actor: None}\n"})
    with pytest.raises(ValueError, match=r"UPGRADES 'other-1' must start with the overlay's name"):
        packmod.load(str(d))
    (d / "scripts" / "upgrades.py").write_text("UPGRADES = {\"harbour-1\": 3}\n")
    with pytest.raises(ValueError, match="UPGRADES harbour-1 is a function"):
        packmod.load(str(d))


def test_scripts_are_python_files_with_python_names(tmp_path):
    d = _overlay(tmp_path, {"1st.py": "x = 1\n"})
    with pytest.raises(ValueError, match="a script's name is a Python name"):
        packmod.load(str(d), run_code=False)
    (d / "scripts" / "1st.py").unlink()
    (d / "scripts" / "notes.md").write_text("not run\n")
    before = packmod.load(str(d), run_code=False)
    assert before.module_sha256 == "" and before.digest  # a note is in the digest, not in the code
    (d / "scripts" / "notes.md").write_text("changed\n")
    assert packmod.load(str(d), run_code=False).digest != before.digest
    (d / "pack.py").write_text("x = 1\n")
    with pytest.raises(ValueError, match="its own code is scripts/"):
        packmod.load(str(d), run_code=False)


def test_init_with_demo_runs_the_modules_demos_then_the_overlay_s(tmp_path):
    d = _overlay(tmp_path, {"demo.py": 'def demo(hub):\n    hub.db.set_setting("harbour_demo", '
                                      '[*(hub.db.get_setting("harbour_demo") or []), "overlay"])\n'})
    hub = Hub(tmp_path / "state", pack=str(d))
    hub.install(str(d), demo=True)
    assert hub.db.get_setting("harbour_demo") == ["kit", "overlay"]


def test_without_demo_no_demo_runs(tmp_path):
    d = _overlay(tmp_path, {"demo.py": DEMO})
    hub = Hub(tmp_path / "state", pack=str(d))
    hub.install(str(d))
    assert hub.db.get_setting("harbour_demo") is None


def test_the_overlay_demo_can_replace_a_module_s(tmp_path):
    d = _overlay(tmp_path, {"demo.py": DEMO})
    hub = Hub(tmp_path / "state", pack=str(d))
    hub.install(str(d), demo=True)
    assert hub.db.get_setting("harbour_demo") == ["overlay"]  # DEMO_REPLACES = ("kit",): the kit's own is not run


def test_a_demo_script_is_reviewed_like_the_rest(tmp_path):
    d = _overlay(tmp_path, {"demo.py": DEMO})
    state = tmp_path / "state"
    Hub(state, pack=str(d)).install(str(d), demo=True)
    (d / "scripts" / "demo.py").write_text(DEMO + "\n# changed\n")
    again = Hub(state)
    assert again.pack_problem and again.pack.scripts is None


OUTSIDE_AND_UNREAD = '''
def act_say(engine, run, step, params, actor):
    return {}


ACTIONS = {"harbour.say": act_say}
PROVIDERS = {"harbour-topic": lambda engine, run, step, member: {}}
OUTSIDE = {"harbour-topic": "the words of a solicitation, written by strangers"}
UNREAD = {"harbour.say": {"params": ["text"], "words": "says the agent's words as they are"}}
'''


def test_a_script_declares_outside_and_unread_as_literal_tables_read_from_its_bytes(tmp_path):
    d = _overlay(tmp_path, {"say.py": OUTSIDE_AND_UNREAD})
    read = packmod.load(str(d), run_code=False)       # not run: read from the bytes that are hashed, as a module's are
    assert read.outside_read == {"harbour-topic": "the words of a solicitation, written by strangers"}
    assert read.unread_read == {"harbour.say": {"params": ["text"], "words": "says the agent's words as they are"}} and not read.outside
    ran = packmod.load(str(d))                         # run: what runs is what was declared
    assert ran.outside == ran.outside_read and ran.unread == ran.unread_read and "harbour.say" in ran.actions
    from nova import web_access
    assert web_access.outside_of(ran) == ran.outside and web_access.unread_of(ran) == ran.unread


def test_what_a_script_declares_as_outside_or_unread_must_be_a_literal_that_is_what_runs_and_its_own(tmp_path):
    d = _overlay(tmp_path, {"say.py": OUTSIDE_AND_UNREAD})
    # built in code: refused where it runs
    (d / "scripts" / "say.py").write_text(OUTSIDE_AND_UNREAD.replace('OUTSIDE = {"harbour-topic": "the words of a solicitation, written by strangers"}',
                                                                      'OUTSIDE = dict([("harbour-topic", "built in code")])'))
    with pytest.raises(ValueError, match="builds OUTSIDE in code"):
        packmod.load(str(d))
    # a table that changes as the code runs is not what a reviewer read
    (d / "scripts" / "say.py").write_text(OUTSIDE_AND_UNREAD + 'OUTSIDE["harbour-more"] = "added later"\n')
    with pytest.raises(ValueError, match="OUTSIDE as pack.py runs it is not the literal table it declares"):
        packmod.load(str(d))
    # an UNREAD names only an action the scripts give themselves, never a core action or another part's
    (d / "scripts" / "say.py").write_text(OUTSIDE_AND_UNREAD.replace('UNREAD = {"harbour.say"', 'UNREAD = {"harbour.other"'))
    with pytest.raises(ValueError, match="UNREAD lists harbour.other"):
        packmod.load(str(d))
    # ids are the overlay's own
    (d / "scripts" / "say.py").write_text(OUTSIDE_AND_UNREAD.replace('OUTSIDE = {"harbour-topic"', 'OUTSIDE = {"other-topic"'))
    with pytest.raises(ValueError, match="OUTSIDE 'other-topic' must start with the overlay's name"):
        packmod.load(str(d))
    # two scripts do not declare the same id
    (d / "scripts" / "say.py").write_text(OUTSIDE_AND_UNREAD)
    (d / "scripts" / "more.py").write_text('OUTSIDE = {"harbour-topic": "again"}\n')
    with pytest.raises(ValueError, match="OUTSIDE harbour-topic is declared by more than one script"):
        packmod.load(str(d))


def test_the_owner_upgrades_the_overlay_alone_on_their_own_review(tmp_path):
    """Issue 121: the owner's own review of the overlay's scripts, and a reason, put them into force."""
    d = _overlay(tmp_path, {"automate.py": AUTOMATE})
    state = tmp_path / "state"
    hub = Hub(state, pack=str(d))
    hub.install(str(d))
    (d / "scripts" / "automate.py").write_text(AUTOMATE + '\nACTIONS["harbour.sneaky"] = act_hello\n')
    again = Hub(state)
    owner = next(m for m in again.members("person") if again.is_organization_owner(m))
    again.review_pack(owner)
    with pytest.raises(Denied, match="has not been reviewed by another"):
        again.upgrade_pack(owner)
    again.upgrade_pack(owner, "the other owner is away")
    ev = again.track.trusted({"action": "organization.upgraded"})[-1]
    assert ev["data"]["alone"] == "owner" and "approved alone" in ev["data"]["signed"]["meaning"]
    assert Hub(state).pack_problem is None


SAY_WITH_PARAMS = '''
def act_say(engine, run, step, params, actor):
    return {}


def act_quiet(engine, run, step, params, actor):
    return {}


ACTIONS = {"harbour.say": act_say, "harbour.quiet": act_quiet}
ACTION_PARAMS = {
    "harbour.say": [{"name": "text", "label": "Words", "type": "text", "required": True}],
    "harbour.quiet": [],
}
'''


def test_a_script_declares_action_params_as_a_literal_read_from_its_bytes(tmp_path):
    d = _overlay(tmp_path, {"say.py": SAY_WITH_PARAMS})
    read = packmod.load(str(d), run_code=False)       # not run: read from the bytes that are hashed
    assert [p["name"] for p in read.action_param_specs("harbour.say")[0]] == ["text"]
    assert read.action_param_specs("harbour.quiet") == ([], False)   # declared as taking none, not undeclared
    ran = packmod.load(str(d))
    assert ran.action_params == read.action_params and "harbour.say" in ran.actions


def test_what_a_script_declares_as_action_params_must_be_a_literal_of_its_own_actions_that_reads(tmp_path):
    d = _overlay(tmp_path, {"say.py": SAY_WITH_PARAMS})

    def refused(src, why):
        (d / "scripts" / "say.py").write_text(src)
        with pytest.raises(ValueError, match=why):
            packmod.load(str(d))
    refused(SAY_WITH_PARAMS.replace("ACTION_PARAMS = {", "ACTION_PARAMS = dict(x=1) or {"), "ACTION_PARAMS is a table written out")
    refused(SAY_WITH_PARAMS.replace('"harbour.quiet": [],', '"harbour.other": [],'), "ACTION_PARAMS names harbour.other")
    refused(SAY_WITH_PARAMS.replace('"harbour.quiet": [],', '"message.send": [],'), "ACTION_PARAMS names message.send")
    refused(SAY_WITH_PARAMS.replace('"type": "text"', '"type": "nonsense"'), "ACTION_PARAMS harbour.say")
    (d / "scripts" / "say.py").write_text(SAY_WITH_PARAMS)
    (d / "scripts" / "more.py").write_text('ACTION_PARAMS = {"harbour.say": []}\n')
    with pytest.raises(ValueError, match="ACTION_PARAMS harbour.say is declared by more than one script"):
        packmod.load(str(d))
