"""The base organization (``base/``, ``base = "base"``) and an overlay's ``requires``: an overlay stands on the shared
base with no pack under it, installs the modules it requires (id and least version) first, and names its
``[[subjects]]`` types from them. The fixtures: tests/packs/base-modules (``gadgets``, ``tags``)."""

import re
import shutil
from pathlib import Path

import pytest

import defs
from nova import pack as packmod
from nova.hub import Hub
from nova.web.server import App
from panel_yard import entries, marked

ROOT = Path(__file__).resolve().parent.parent
MODS = Path(__file__).parent / "packs" / "base-modules"
SUBJECT = '\n[[subjects]]\ntype = "Gadget"\nlabel = "Gadget"\nplural = "Gadgets"\npath = "gadgets"\n' \
          'registered_event = "gadget.registered"\nregister_label = "Register a gadget"\n'


@pytest.fixture(autouse=True)
def modules_on_offer(monkeypatch):
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    monkeypatch.setattr(packmod, "MODULES_DIR", MODS)


def _overlay(where: Path, head: str = 'requires = ["gadgets>=2"]\n', organization: str = "", subjects: str = SUBJECT,
             name: str = "shopfront") -> Path:
    d = where / name
    d.mkdir(parents=True)
    members = ('\n[[members]]\nid = "ola"\nname = "Ola Reid"\ngroups = ["gadget-keeper"]\nowner = true\n')
    access = ('\n[access.organization]\npolicy_owner = ["gadget-keeper"]\nmember_admin = ["gadget-keeper"]\n'
              + "".join(f'\n[access.schemes.{s}]\n' + "".join(f'{a} = ["gadget-keeper"]\n' for a in ("view", "create", "edit", "delete", "move"))
                        for s in ("gadgets", "tags")))
    (d / "pack.toml").write_text(f'base = "base"\n{head}\n[organization]\nname = "Shopfront"\ntimezone = "America/Halifax"\n'
                                 f'escalation_role = "gadget-keeper"\n{organization}{subjects}{members}{access}')
    return d


def test_the_base_organization_ships_with_nova_and_brings_no_types():
    d = packmod.find_base()
    assert d == ROOT / "base" and (d / "base.json").exists()
    assert not (d / "types").exists() and not (d / "pack.py").exists()
    b = packmod.load_base()
    assert b.dir == d and b.version and b.organization["requires_core"] and b.requires == ["spaces"]
    assert b.digest == packmod.load_base().digest  # the same files read the same


@pytest.mark.parametrize("name", ["types", "lib", "scripts", "blocks"])
def test_a_base_with_types_or_code_is_refused(tmp_path, monkeypatch, name):
    base = tmp_path / "base"
    shutil.copytree(ROOT / "base", base)
    (base / name).mkdir()
    monkeypatch.setattr(packmod, "BASE_DIR", base)
    with pytest.raises(ValueError, match=f"brings no {name}"):
        packmod.find_base()
    d = _overlay(tmp_path / "client")
    with pytest.raises(ValueError, match=f"brings no {name}"):
        packmod.load(str(d), run_code=False)


def test_a_base_with_a_pack_py_or_subjects_is_refused(tmp_path, monkeypatch):
    base = tmp_path / "base"
    shutil.copytree(ROOT / "base", base)
    monkeypatch.setattr(packmod, "BASE_DIR", base)
    (base / "pack.py").write_text("X = 1\n")
    with pytest.raises(ValueError, match="brings no code"):
        packmod.find_base()
    (base / "pack.py").unlink()
    defs.edit(base / "base", lambda x: x.update(subjects=[{"type": "Gadget"}]))
    with pytest.raises(ValueError, match="names no subjects"):
        packmod.find_base()


def test_a_missing_base_organization_is_named(tmp_path, monkeypatch):
    monkeypatch.setattr(packmod, "BASE_DIR", tmp_path / "nowhere")
    with pytest.raises(FileNotFoundError, match="no base organization"):
        packmod.find_base()


def test_an_overlay_stands_on_the_base_with_the_modules_it_requires(tmp_path):
    d = _overlay(tmp_path)
    p = packmod.load(str(d), run_code=False)
    assert p.base == "base" and p.kind == "organization" and p.id == "shopfront"
    assert p.requires == ["spaces", "gadgets"] and p.requires_version == {"gadgets": "2"}   # the base's own, then its own
    assert [m.id for m in p.modules] == ["spaces", "gadgets"] and p.subject_type == "Gadget"
    assert p.role_ids() >= {"gadget-keeper"} and p.organization["requires_core"] == "1"  # the base's setting reaches it
    assert not p.type_sources and "Gadget" in p.modules[1].type_sources  # the types are the module's
    assert p.module is None and p.module_sha256 == ""


def test_the_overlay_s_digest_covers_the_base_too(tmp_path, monkeypatch):
    d = _overlay(tmp_path / "client")
    before = packmod.digest(d)
    base = tmp_path / "base"
    shutil.copytree(ROOT / "base", base)
    monkeypatch.setattr(packmod, "BASE_DIR", base)
    assert packmod.digest(d) == before
    defs.edit(base / "base", lambda x: x.update(remark="explained"))    # only a remark: the same files, said again
    assert packmod.digest(d) == before
    defs.edit(base / "base", lambda x: x.update(version="9"))           # changed in what it says
    assert packmod.digest(d) != before


def test_requires_merge_with_the_base_s_and_the_organization_table(tmp_path, monkeypatch):
    base = tmp_path / "base"
    shutil.copytree(ROOT / "base", base)
    defs.edit(base / "base", lambda x: x.update(requires=["gadgets"]))
    monkeypatch.setattr(packmod, "BASE_DIR", base)
    assert packmod.load_base().requires == ["gadgets"]
    d = _overlay(tmp_path / "client", head='requires = ["tags>=1", "gadgets>=2"]\n')
    p = packmod.load(str(d), run_code=False)
    # the base's and the overlay's, no module twice, the later least version kept; each installs, gadgets before tags
    assert sorted(p.requires) == ["gadgets", "tags"] and p.requires_version == {"gadgets": "2", "tags": "1"}
    assert sorted(m.id for m in p.modules) == ["gadgets", "tags"]
    why = packmod.module_reasons(p, ["gadgets", "tags"])
    assert ("requires", "shopfront") in why["tags"] and ("requires", "shopfront") in why["gadgets"]


def test_a_requires_in_the_organization_table_is_the_same_as_one_at_the_top(tmp_path):
    d = _overlay(tmp_path, head="", organization='requires = ["gadgets>=2"]\n')
    p = packmod.load(str(d), run_code=False)
    assert p.requires == ["spaces", "gadgets"] and p.requires_version == {"gadgets": "2"}


def test_modules_is_still_an_alias_and_adds_to_requires(tmp_path):
    d = _overlay(tmp_path, head='requires = ["gadgets>=2"]\nmodules = ["tags"]\n')
    p = packmod.load(str(d), run_code=False)
    assert [m.id for m in p.modules] == ["spaces", "gadgets", "tags"]
    why = packmod.module_reasons(p, ["gadgets", "tags"])
    assert ("overlay", "shopfront") in why["tags"] and ("requires", "shopfront") in why["gadgets"]


def test_a_module_older_than_the_overlay_asks_is_refused(tmp_path):
    d = _overlay(tmp_path, head='requires = ["gadgets>=3"]\n')
    with pytest.raises(ValueError, match=r"gadgets 2 \(needs 3 or later\)"):
        packmod.load(str(d), run_code=False)


def test_a_module_that_is_not_there_is_named(tmp_path):
    d = _overlay(tmp_path, head='requires = ["gadgets>=2", "nothere"]\n')
    with pytest.raises(FileNotFoundError, match="nothere"):
        packmod.load(str(d), run_code=False)


def test_a_malformed_requires_is_refused_in_words(tmp_path):
    d = _overlay(tmp_path, head='requires = ["Gadgets 2"]\n')
    with pytest.raises(ValueError, match="requires = 'Gadgets 2'"):
        packmod.load(str(d), run_code=False)


def test_a_subject_must_come_from_a_module_the_overlay_requires(tmp_path):
    d = _overlay(tmp_path, head="")  # requires nothing, so Gadget is defined nowhere
    with pytest.raises(ValueError, match=r"\[\[subjects\]\] Gadget: no record type of that name"):
        packmod.load(str(d), run_code=False)
    d2 = _overlay(tmp_path, head='requires = ["gadgets>=2"]\n', subjects=SUBJECT.replace("Gadget\"", "Gadgett\"", 1),
                  name="typo")
    with pytest.raises(ValueError, match="did you mean 'Gadget'"):
        packmod.load(str(d2), run_code=False)


def test_an_overlay_on_the_base_brings_no_code(tmp_path):
    d = _overlay(tmp_path)
    (d / "pack.py").write_text("ACTIONS = {}\n")
    with pytest.raises(ValueError, match="brings no pack.py"):
        packmod.load(str(d), run_code=False)


def test_an_overlay_can_not_stand_on_itself_as_the_base(tmp_path, monkeypatch):
    base = tmp_path / "base"
    shutil.copytree(ROOT / "base", base)
    monkeypatch.setattr(packmod, "BASE_DIR", base)
    (base / "pack.json").write_text('{"base": "base"}\n')
    with pytest.raises(ValueError, match="base names itself"):
        packmod.load(str(base), run_code=False)


def test_an_overlay_on_the_base_installs_its_modules_and_runs(tmp_path):
    d = _overlay(tmp_path, head='requires = ["gadgets>=2", "tags>=1"]\n')
    state = tmp_path / "state"
    hub = Hub(state, pack=str(d))
    hub.install(str(d))
    assert hub.pack.base == "base" and hub.subject_types() == {"Gadget"}
    assert hub.db.get_setting("modules") == ["spaces", "gadgets", "tags"]
    assert {r["id"] for r in hub.roles()} >= {"gadget-keeper"}
    assert hub.member("ola")["roles"] == ["agent-sponsor", "gadget-keeper"]   # the overlay's owner is in Agent sponsors from the start
    owner = hub.member("ola")
    g = hub.create_record(owner, "Gadget", {"name": "Dial", "serial": "G-1"})
    assert hub.records.read("Gadget", g["id"])["name"] == "Dial"
    # it opens again from its own database, the base and the modules as they were put into force
    again = Hub(state)
    assert again.pack_problem is None and not again.module_problems and again.pack.base == "base"
    assert [m.id for m in again.pack.modules] == ["spaces", "gadgets", "tags"] and again.track.verify()["ok"]


def test_a_type_that_no_space_holds_has_one_line_in_the_left_panel_which_leads_to_its_list(tmp_path):
    """Under "Not in a space": a subject to its own pages, a shortcut and any other to its records. The list of each that the base
    organization generates is a view of everybody's (``views_for``), and no line beside it."""
    d = _overlay(tmp_path, head='requires = ["gadgets>=2", "tags>=1"]\n', organization='shortcuts = ["Tag"]\n')
    hub = Hub(tmp_path / "state", pack=str(d))
    hub.install(str(d))
    ola = hub.member("ola")
    assert {"base-gadget-list", "base-tag-list"} <= {v.id for v in hub.views_for(ola)}  # generated, in the hub's views
    app = App(hub, dev=False)
    for page, line in (("/records/Tag", "/records/Tag"), ("/gadgets", "/gadgets")):
        side = app._sidebar({"path": page, "query": {}}, ola)
        lines = re.findall(r'<a class="ot-name ot-line" href="([^"]+)"', side.split("Not in a space</span>", 1)[1])
        assert sorted(x for x in lines if x in ("/gadgets", "/records/Tag", "/records/Gadget")) == ["/gadgets", "/records/Tag"]
        assert marked(side) == [line] and entries(side) == ["Your work"] and "/views/" not in side
