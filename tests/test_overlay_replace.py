"""An overlay may replace a module's type, workflow, skill or view by its id. It goes in after the module (the
organization installs last), is owned by the overlay, and is recorded: a later upgrade of the module does not overwrite it
or call it a clash, and says "overridden by the overlay, the module has a newer version" in its plan and in the
overrides the hub lists. A group or code id two modules bring still refuses."""

import re
import shutil

import pytest

from conftest import M, remove_module
from nova import pack as packmod
from nova.hub import Hub, Invalid
from test_load_order import installed, make_module, make_root, modules_dir  # noqa: F401  (fixture)

FLOW = """id = "alpha-flow"
title = "{title}"
record = "Alpha"
summary = "x"

[start]
to = "doing"

[[state]]
id = "doing"
label = "Doing"
tone = "active"

[[state.work]]
id = "do"
title = "Do it"
kind = "task"
persons_only = true
[[state.work.fields]]
name = "note"
type = "text"

[[edge]]
id = "done"
from = "doing"
to = "done"

[[state]]
id = "done"
label = "Done"
tone = "done"
terminal = true
"""
# who starts the flow and who takes its exit: the organization's lists (a module names no group)
ACCESS = """
[access.workflows.alpha-flow]
start = ["alpha-lead"]
[access.workflows.alpha-flow.exits]
done = ["alpha-lead"]
"""
VIEW = """id = "alpha-board"
title = "{title}"
summary = "x"
roles = ["alpha-lead"]
nav = true

[[widget]]
kind = "count"
title = "How many"
type = "Alpha"
"""
SKILL = """id = "alpha-read"
title = "{title}"
instructions = "Read it."

[[output]]
name = "summary"
type = "text"
required = true
"""


def with_extras(modules_dir):
    d = make_module(modules_dir, "alpha")
    for sub, name, text in (("workflows", "alpha-flow", FLOW), ("views", "alpha-board", VIEW),
                            ("skills", "alpha-read", SKILL)):
        (d / sub).mkdir()
        (d / sub / f"{name}.toml").write_text(text.format(title="The module's"))
    return d


def overlay_root(tmp_path, types=True, workflow=True, view=True, skill=True):
    """An organization over alpha that replaces what the module ships, by id."""
    root = make_root(tmp_path, ["alpha"], requires=["alpha"], extra=ACCESS)
    if types:  # the module's own text, with a field more
        (root / "types").mkdir()
        text = (tmp_path / "modules" / "alpha" / "types" / "Alpha.toml").read_text()
        (root / "types" / "Alpha.toml").write_text(text + '\n[[field]]\nname = "colour"\nlabel = "Colour"\ntype = "string"\n')
    for ok, sub, name, text in ((workflow, "workflows", "alpha-flow", FLOW), (view, "views", "alpha-board", VIEW),
                                (skill, "skills", "alpha-read", SKILL)):
        if ok:
            (root / sub).mkdir(exist_ok=True)
            (root / sub / f"{name}.toml").write_text(text.format(title="The overlay's"))
    return root


@pytest.fixture
def hub(tmp_path, modules_dir):  # noqa: F811
    with_extras(modules_dir)
    root = overlay_root(tmp_path)
    h = Hub(None, pack=str(root))
    h.install(str(root))
    return h


def active(h, kind, did):
    return h._active_row(kind, did)


def test_the_overlay_s_definition_wins_over_the_module_s_for_each_kind(hub):
    assert any(f["name"] == "colour" for f in hub.record_type("Alpha").fields)
    assert hub.workflow("alpha-flow")[0].title == "The overlay's"
    assert hub._def_get("view", "alpha-board").title == "The overlay's"
    assert active(hub, "skill", "alpha-read")["source"].count("The overlay's") == 1
    assert hub.shipped_from(hub.view_ref("alpha-board"))["module"] == ""   # a view is a record: the overlay's own file is the one it is made of
    for kind, did in (("type", "Alpha"), ("workflow", "alpha-flow"), ("skill", "alpha-read")):
        table, col = hub.KINDS[kind]
        rows = sorted(hub.db[table].find({col: did}), key=lambda r: r["version"])
        assert [(r["version"], r["module"]) for r in rows] == [(1, "alpha"), (2, "")]  # the module's, then the overlay's
        assert rows[1]["status"] == "active" and rows[0]["status"] == "retired"
        assert installed(hub, f"{kind}.overridden")


def test_what_the_overlay_s_definition_goes_back_to_is_the_overlay_s(hub):
    """Back to the default (nova/back_to_default.py), of a definition that the module has a text for too."""
    text, by = hub.default_text("workflow", "alpha-flow")
    assert "The overlay's" in text and by == "the organization's overlay" and hub.default_differs("workflow", "alpha-flow") is None


def test_what_the_overlay_replaced_is_recorded_and_is_not_newer_yet(hub):
    got = {(o["kind"], o["id"]): o for o in hub.overlay_overrides()}
    assert set(got) == {("type", "Alpha"), ("workflow", "alpha-flow"), ("skill", "alpha-read")}
    assert all(o["module"] == "alpha" and o["module_version"] == "1" and not o["newer"] for o in got.values())
    plan = hub.module_plan("alpha")
    assert sorted(plan["overridden"]) == ["skill alpha-read", "type Alpha", "workflow alpha-flow"]
    assert plan["overridden_newer"] == [] and plan["clashes"] == [] and plan["changed"] == [] and plan["removed"] == []


def test_the_replacement_is_signed_into_the_track_and_runs(hub):
    hub._require_sealed("type", active(hub, "type", "Alpha"))  # the track puts the overlay's version in force
    assert hub.sealed_active("workflow", "alpha-flow") == 2
    alpha = hub.create_record(M(hub, "lee"), "Alpha", {"name": "A", "colour": "red"})
    assert hub.records.read("Alpha", alpha["id"])["colour"] == "red"
    run = hub.engine.start(M(hub, "lee"), "alpha-flow", record=f"Alpha/{alpha['id']}")
    assert hub.engine.run(run["id"])["status"] == "running"


def test_a_module_upgrade_leaves_the_replacement_and_says_the_module_has_a_newer_version(hub, tmp_path, modules_dir):  # noqa: F811
    d = modules_dir / "alpha"
    (d / "module.toml").write_text(re.sub(r'version = "1"', 'version = "2"', (d / "module.toml").read_text()))
    (d / "workflows" / "alpha-flow.toml").write_text(FLOW.format(title="The module's, newer"))
    (d / "views" / "alpha-board.toml").write_text(VIEW.format(title="The module's, newer"))
    (d / "types" / "Alpha.toml").write_text((d / "types" / "Alpha.toml").read_text() + '\n[[field]]\nname = "size"\ntype = "string"\n')
    plan = hub.module_plan("alpha")
    assert plan["clashes"] == [] and plan["changed"] == [] and plan["kept"] == [] and plan["new"] == []
    assert sorted(plan["overridden"]) == ["skill alpha-read", "type Alpha", "workflow alpha-flow"]
    assert sorted(plan["overridden_newer"]) == ["type Alpha", "workflow alpha-flow"]
    hub.approve_module_code(M(hub, "kai"), "alpha")
    out = hub.upgrade_module(M(hub, "lee"), "alpha")
    assert out["proposed"] == []  # nothing is proposed over the overlay's text
    assert hub.workflow("alpha-flow")[0].title == hub.view("alpha-board").title == "The overlay's"
    assert any(f["name"] == "colour" for f in hub.record_type("Alpha").fields)
    assert not any(f["name"] == "size" for f in hub.record_type("Alpha").fields)
    assert hub.db.workflow_versions.count({"workflow_id": "alpha-flow"}) == 2  # no new version either
    flags = {(o["kind"], o["id"]): o["newer"] for o in hub.overlay_overrides()}
    assert flags == {("type", "Alpha"): True, ("workflow", "alpha-flow"): True, ("skill", "alpha-read"): False}
    assert "newer version" in next(o for o in hub.overlay_overrides() if o["id"] == "Alpha")["note"]
    # a policy owner compares and keeps the overlay's: the flag clears
    hub.acknowledge_override(M(hub, "lee"), "type", "Alpha")
    assert {(o["kind"], o["id"]): o["newer"] for o in hub.overlay_overrides()}[("type", "Alpha")] is False


def test_an_upgrade_that_stops_shipping_a_replaced_definition_does_not_retire_the_overlay_s(hub, modules_dir):  # noqa: F811
    d = modules_dir / "alpha"
    (d / "views" / "alpha-board.toml").unlink()
    (d / "module.toml").write_text(re.sub(r'version = "1"', 'version = "2"', (d / "module.toml").read_text()))
    assert "view alpha-board" not in hub.module_plan("alpha")["removed"]
    hub.approve_module_code(M(hub, "kai"), "alpha")
    hub.upgrade_module(M(hub, "lee"), "alpha")
    assert active(hub, "view", "alpha-board") is not None
    assert hub._def_get("view", "alpha-board").title == "The overlay's"


def test_definitions_the_overlay_did_not_replace_upgrade_as_ever(hub, tmp_path, modules_dir):  # noqa: F811
    d = modules_dir / "alpha"
    (d / "module.toml").write_text(re.sub(r'version = "1"', 'version = "2"', (d / "module.toml").read_text()))
    (d / "workflows" / "alpha-other.toml").write_text(FLOW.replace("alpha-flow", "alpha-other").format(title="Other"))
    plan = hub.module_plan("alpha")
    assert plan["new"] == ["workflow alpha-other"]
    hub.approve_module_code(M(hub, "kai"), "alpha")
    hub.upgrade_module(M(hub, "lee"), "alpha")
    assert hub.workflow("alpha-other")[0].title == "Other"


def test_a_reopened_hub_keeps_the_overlay_s_versions_in_force(tmp_path, modules_dir):  # noqa: F811
    with_extras(modules_dir)
    root = overlay_root(tmp_path)
    state = tmp_path / "state"
    Hub(state, pack=str(root)).install(str(root))
    again = Hub(state)
    assert again.workflow("alpha-flow")[0].title == "The overlay's"
    assert [o["id"] for o in again.overlay_overrides() if o["kind"] == "type"] == ["Alpha"]


def test_removing_the_module_takes_the_replacement_and_the_record_with_it(tmp_path, modules_dir):  # noqa: F811
    """A module the overlay merely names (not requires) can be removed: what it shipped goes, the overlay's
    replacement of it too, and nothing is left flagged."""
    with_extras(modules_dir)
    make_module(modules_dir, "beta")
    root = overlay_root(tmp_path)
    (root / "pack.toml").write_text((root / "pack.toml").read_text().replace('modules = ["alpha"]', 'modules = ["alpha", "beta"]')
                                    .replace('requires = ["alpha"]', 'requires = ["beta"]'))
    h = Hub(None, pack=str(root))
    h.install(str(root))
    assert h.overlay_overrides()
    remove_module(h, M(h, "lee"), "alpha")
    assert h.overlay_overrides() == []
    assert active(h, "workflow", "alpha-flow") is None


def test_the_organization_is_not_replacing_anything_when_no_module_has_the_id(tmp_path, modules_dir):  # noqa: F811
    with_extras(modules_dir)
    root = overlay_root(tmp_path, types=False, workflow=False, view=False, skill=False)
    h = Hub(None, pack=str(root))
    h.install(str(root))
    assert h.overlay_overrides() == []
    assert h.module_plan("alpha")["overridden"] == []


def test_the_owner_upgrades_a_module_alone_on_their_own_review(hub, modules_dir):  # noqa: F811
    """Issue 121: the owner's own review, and a reason, put the upgrade into force; without the reason it is refused."""
    from nova.hub import Denied
    d = modules_dir / "alpha"
    (d / "module.toml").write_text(re.sub(r'version = "1"', 'version = "2"', (d / "module.toml").read_text()))
    lee = M(hub, "lee")
    hub.approve_module_code(lee, "alpha")
    with pytest.raises(Denied, match="has not been reviewed by another"):
        hub.upgrade_module(lee, "alpha")
    hub.upgrade_module(lee, "alpha", "the other owner is away")
    ev = next(e for e in hub.track.list(limit=100) if e["action"] == "module.upgraded")
    assert ev["data"]["alone"] == "owner" and "approved alone" in ev["data"]["signed"]["meaning"]
