"""The install order is explicit: the modules an organization names, each after the ones it ``requires`` (whatever order
they are listed in), then the organization itself (the base organization with its overlay) last. A group or code
id two modules both bring still refuses the later one and leaves the organization as it was."""

from pathlib import Path

import pytest

from conftest import M
from nova import pack as packmod, specifications
from nova.definition_records import type_of
from nova.hub import Hub, Invalid

TOML = """[module]
requires_core = "1"
id = "{id}"
name = "{id}"
version = "{version}"
summary = "A module of the load-order tests."
requires = {requires}

[[groups]]
id = "{role}"
name = "{role}"
description = "x"

[[schemes]]
id = "{id}-data"
name = "{id}"
record_types = ["{type}"]
"""
TYPE = """id = "{type}"
label = "{type}"
plural = "{type}s"
scheme = "{id}-data"
extends = "Subject"
strict = true
title = "{{name}}"

[base]
identifier = "serial"
contact = "phone"
responsible = false

[[field]]
name = "serial"
label = "Serial"
type = "string"

[[field]]
name = "phone"
label = "Phone"
type = "string"

[[field]]
name = "name"
label = "Name"
type = "string"
required = true
match = true
"""


def make_module(root: Path, mid: str, *, requires=(), role=None, type=None, version="1") -> Path:
    """A small module ``mid`` in ``root`` with one group, one scheme and one record type."""
    d = root / mid
    (d / "types").mkdir(parents=True)
    tid = type or mid.title().replace("-", "")
    fields = dict(id=mid, role=role or f"{mid}-lead", type=tid, version=version,
                  requires="[" + ", ".join(f'"{r}"' for r in requires) + "]")
    (d / "module.toml").write_text(TOML.format(**fields))
    (d / "types" / f"{tid}.toml").write_text(TYPE.format(**fields))
    return d


def make_root(where: Path, modules, *, extra: str = "", requires=()) -> Path:
    """A thin root over ``modules``: only the organization, and one owner."""
    d = where / "root"
    d.mkdir(parents=True, exist_ok=True)
    listed = "[" + ", ".join(f'"{m}"' for m in modules) + "]"
    reqs = "[" + ", ".join(f'"{m}"' for m in requires) + "]"
    (d / "pack.toml").write_text(
        f'base = "base"\nmodules = {listed}\n[organization]\nrequires_core = "1"\nid = "order"\nkind = "order"\nname = "Order"\n'
        f'timezone = "America/Halifax"\nrequires = {reqs}\n\n[[members]]\nid = "lee"\nname = "Lee Fraser"\n'
        f'groups = ["{modules[0]}-lead"]\nowner = true\n[[members]]\nid = "kai"\nname = "Kai Murray"\n'
        f'groups = ["{modules[0]}-lead"]\nowner = true\n'
        f'\n[access.organization]\npolicy_owner = ["{modules[0]}-lead"]\nmember_admin = ["{modules[0]}-lead"]\n'
        + "".join(f'\n[access.schemes.{m}-data]\n' + "".join(f'{a} = ["{modules[0]}-lead"]\n' for a in ("view", "create", "edit", "delete", "move"))
                  for m in modules)
        + f'\n[[subjects]]\ntype = "{modules[0].title().replace("-", "")}"\nlabel = "Thing"\nplural = "Things"\n'
        f'path = "things"\n' + extra)
    return d


@pytest.fixture
def modules_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    d = tmp_path / "modules"
    d.mkdir()
    monkeypatch.setattr(packmod, "MODULES_DIR", d)
    return d


def installed(h, action):
    rows = sorted(h.db.events.find({"action": action}), key=lambda r: r["seq"])
    return rows


def test_modules_install_after_what_they_require_whatever_the_order_listed(tmp_path, modules_dir):
    make_module(modules_dir, "alpha")
    make_module(modules_dir, "beta", requires=["alpha"])
    make_module(modules_dir, "gamma", requires=["beta"])
    root = make_root(tmp_path, ["gamma", "beta", "alpha"])  # listed the wrong way round
    h = Hub(None, pack=str(root))
    h.install(str(root))
    assert [r["data"]["module"] for r in installed(h, "module.installed")] == ["spaces", "alpha", "beta", "gamma"]   # the base organization's own first
    # the definitions went in the same order, the organization's own (it has none here) after them
    types = [r["subject"] for r in installed(h, "type.installed")]
    # then the types Nova keeps (nova/view_records.py, nova/groups.py, nova/drawings.py, nova/specifications.py, nova/people.py, nova/permission_lines.py,
    # nova/definition_records.py, nova/module_records.py), and the space of those that say how the organization works before the first of them (nova/setup_space.py)
    assert types == ["type:Space", "type:SpacePicture", "type:Alpha", "type:Beta", "type:Gamma", "type:View", "type:UserGroup", "type:Drawing", "type:Setup",
                     *(f"type:{k}" for k, kind in specifications.KINDS.items() if not kind.kept and k not in specifications.REPLACED), "type:Member", "type:Person", "type:Agent", "type:Service",
                     *(f"type:{k}" for k, kind in specifications.KINDS.items() if kind.kept), *(f"type:{type_of(k)}" for k in Hub.KINDS if k != "view"), "type:NovaModule", "type:NovaConnector"]


def test_the_order_is_the_same_each_time(tmp_path, modules_dir):
    make_module(modules_dir, "alpha")
    make_module(modules_dir, "beta", requires=["alpha"])
    make_module(modules_dir, "delta")
    root = make_root(tmp_path, ["beta", "delta", "alpha"])
    runs = []
    for _ in range(2):
        h = Hub(None, pack=str(root))
        h.install(str(root))
        runs.append([r["subject"] for r in installed(h, "module.installed")])
    assert runs[0] == runs[1] == ["module:spaces", "module:alpha", "module:beta", "module:delta"]


def test_the_organization_goes_in_after_every_module(tmp_path, modules_dir):
    make_module(modules_dir, "alpha")
    make_module(modules_dir, "beta", requires=["alpha"])
    root = make_root(tmp_path, ["beta", "alpha"], requires=["beta"])
    (root / "types").mkdir()
    (root / "types" / "Own.toml").write_text(
        'id = "Own"\nlabel = "Own"\nplural = "Owns"\nscheme = "alpha-data"\nextends = "Alpha"\n'
        '[[field]]\nname = "mine"\ntype = "string"\n')
    h = Hub(None, pack=str(root))
    h.install(str(root))
    seq = {r["subject"]: r["seq"] for r in installed(h, "type.installed")}
    assert seq["type:Alpha"] < seq["type:Beta"] < seq["type:Own"]  # a type of the organization may extend a module's
    assert h.db.type_versions.find_one({"type_id": "Own"})["module"] == "" and h.db.type_versions.find_one({"type_id": "Beta"})["module"] == "beta"


def test_a_module_that_brings_a_group_another_module_has_is_refused_and_the_organization_stays_as_it_was(tmp_path, modules_dir):
    make_module(modules_dir, "alpha")
    make_module(modules_dir, "beta", role="alpha-lead")  # the group alpha has
    root = make_root(tmp_path, ["alpha"])
    h = Hub(None, pack=str(root))
    h.install(str(root))
    before = (h.db.get_setting("modules"), sorted(r["id"] for r in h.roles()), [m.id for m in h.pack.modules])
    h.approve_module_code(M(h, "kai"), "beta")
    with pytest.raises(Invalid, match="alpha-lead"):
        h.install_module(M(h, "lee"), "beta")
    assert (h.db.get_setting("modules"), sorted(r["id"] for r in h.roles()), [m.id for m in h.pack.modules]) == before
    assert not h.db.type_versions.find_one({"type_id": "Beta"})


def test_a_module_that_brings_a_type_another_module_has_is_refused_not_replaced(tmp_path, modules_dir):
    """Only the organization's overlay replaces a module's definition: another module's never does."""
    make_module(modules_dir, "alpha")
    make_module(modules_dir, "beta", type="Alpha")
    root = make_root(tmp_path, ["alpha"])
    h = Hub(None, pack=str(root))
    h.install(str(root))
    h.approve_module_code(M(h, "kai"), "beta")
    with pytest.raises(Invalid, match="Alpha"):
        h.install_module(M(h, "lee"), "beta")
    assert h.db.get_setting("modules") == ["spaces", "alpha"]
    assert [r["version"] for r in h.db.type_versions.find({"type_id": "Alpha"})] == [1]
    assert h.overlay_overrides() == []


def test_two_modules_in_one_organization_with_the_same_group_refuse_the_install(tmp_path, modules_dir):
    make_module(modules_dir, "alpha")
    make_module(modules_dir, "beta", role="alpha-lead")
    root = make_root(tmp_path, ["alpha", "beta"])
    with pytest.raises(ValueError, match="alpha-lead"):
        Hub(None, pack=str(root))


def test_the_owner_installs_a_module_alone_on_their_own_review(tmp_path, modules_dir):
    """Issue 121: with their own review and a reason, the owner puts a module into force; the event says so."""
    from nova.hub import Denied
    make_module(modules_dir, "alpha")
    make_module(modules_dir, "beta")
    root = make_root(tmp_path, ["alpha"])
    h = Hub(None, pack=str(root))
    h.install(str(root))
    lee = M(h, "lee")
    with pytest.raises(Denied, match="has not been reviewed by another"):
        h.install_module(lee, "beta", "I own it")          # nobody reviewed it
    h.approve_module_code(lee, "beta")
    with pytest.raises(Denied, match="has not been reviewed by another"):
        h.install_module(lee, "beta")                       # without alone, as today
    h.install_module(lee, "beta", "the only other owner is away")
    assert "beta" in h.installed_modules()
    ev = next(e for e in h.track.list(limit=100) if e["action"] == "module.installed" and e["subject"] == "module:beta")
    assert ev["data"]["alone"] == "owner" and ev["data"]["alone_reason"] == "the only other owner is away"
    assert "approved alone" in ev["data"]["signed"]["meaning"]


def test_a_review_by_another_owner_installs_plainly_and_is_not_marked_alone(tmp_path, modules_dir):
    make_module(modules_dir, "alpha")
    make_module(modules_dir, "beta")
    root = make_root(tmp_path, ["alpha"])
    h = Hub(None, pack=str(root))
    h.install(str(root))
    h.approve_module_code(M(h, "kai"), "beta")
    h.install_module(M(h, "lee"), "beta", "not needed")
    ev = next(e for e in h.track.list(limit=100) if e["action"] == "module.installed" and e["subject"] == "module:beta")
    assert "alone" not in ev["data"]
