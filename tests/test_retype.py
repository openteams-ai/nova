"""A module renames one of its record types in an upgrade (``replaces_types = { NewType = "OldType" }`` in its [module]):
every record of the old type becomes one of the new, in place, whatever state it is in. Its id, key, links, versions and
track stay; a sealed (final) record is retyped too, and what a person signed on it still covers it; what named the old
type (a view's query, a run, a link, a saved filter) is rewritten or still finds it. A connector says it the same way.

Neutral fixtures: a module ``alpha`` that has Alpha records (and Notes that point at them) in version 1, and Beta in
version 2, where Beta is what Alpha was."""

import json
import shutil

import pytest

from conftest import M
from nova import pack as packmod
from nova.hub import Hub, Invalid
from test_load_order import make_module, modules_dir  # noqa: F401  (fixture)

OLD = '''id = "Alpha"
label = "Alpha"
plural = "Alphas"
key = "AL"
scheme = "alpha-data"
extends = "Record"
title = "{name}"
flag = "status"

[[field]]
name = "name"
label = "Name"
type = "string"
required = true

[[field]]
name = "status"
type = "choice"
choices = ["open", "closed"]

[lifecycle]
terminal = ["closed"]
field = "status"
initial = "open"
final = ["closed"]

[[lifecycle.transition]]
from = ["open"]
to = "closed"
label = "Close it"
'''
NEW = OLD.replace('"Alpha"', '"Beta"').replace("Alpha", "Beta").replace('key = "AL"', 'key = "BE"')
NOTE = '''id = "Note"
label = "Note"
plural = "Notes"
key = "NT"
scheme = "alpha-data"
extends = "Record"
title = "{text}"

[[field]]
name = "text"
type = "string"
required = true

[[field]]
name = "about"
label = "About"
type = "reference"
target = ["{target}"]
rel = "about"
'''


def version_one(modules_dir):  # noqa: F811
    d = make_module(modules_dir, "alpha", type="Holder")  # the organization's subject, which stays
    (d / "module.toml").write_text((d / "module.toml").read_text().replace('["Holder"]', '["Holder", "Alpha", "Note"]'))
    (d / "types" / "Alpha.toml").write_text(OLD)
    (d / "types" / "Note.toml").write_text(NOTE.replace("{target}", "Alpha"))
    return d


def version_two(modules_dir, *, replaces='replaces_types = { Beta = "Alpha" }\n'):  # noqa: F811
    d = modules_dir / "alpha"
    text = (d / "module.toml").read_text().replace('version = "1"', 'version = "2"').replace('"Alpha", "Note"]', '"Beta", "Note"]')
    (d / "module.toml").write_text(text.replace('requires = []', 'requires = []\n' + replaces))
    (d / "types" / "Alpha.toml").unlink()
    (d / "types" / "Beta.toml").write_text(NEW)
    (d / "types" / "Note.toml").write_text(NOTE.replace("{target}", "Beta"))
    return d


def root(tmp_path, words: str = ""):
    d = tmp_path / "root"
    d.mkdir(exist_ok=True)
    (d / "pack.toml").write_text(
        'base = "base"\nmodules = ["alpha"]\n[organization]\nrequires_core = "1"\nid = "order"\nkind = "order"\nname = "Order"\n'
        'timezone = "America/Halifax"\nrequires = ["alpha"]\n\n[[members]]\nid = "lee"\nname = "Lee Fraser"\n'
        'groups = ["alpha-lead"]\nowner = true\n[[members]]\nid = "kai"\nname = "Kai Murray"\n'
        'groups = ["alpha-lead"]\nowner = true\n\n[access.organization]\npolicy_owner = ["alpha-lead"]\n'
        'member_admin = ["alpha-lead"]\n\n[access.schemes.alpha-data]\n'
        + "".join(f'{a} = ["alpha-lead"]\n' for a in ("view", "create", "edit", "delete", "move"))
        + '\n[[subjects]]\ntype = "Holder"\nlabel = "Thing"\nplural = "Things"\n'
        'path = "things"\n' + words)
    return d


@pytest.fixture
def old_hub(tmp_path, modules_dir):  # noqa: F811
    version_one(modules_dir)
    r = root(tmp_path)
    h = Hub(None, pack=str(r))
    h.install(str(r))
    lee = M(h, "lee")
    h.alpha = [h.create_record(lee, "Alpha", {"name": n}) for n in ("First", "Second", "Third")]
    h.note = h.create_record(lee, "Note", {"text": "About the second", "about": {"reference": f"Alpha/{h.alpha[1]['id']}"}})
    h.update_record(lee, f"Alpha/{h.alpha[0]['id']}", {"name": "First, edited"})
    h.move_record(lee, f"Alpha/{h.alpha[2]['id']}", "closed")  # sealed: nothing changes it
    return h


def upgrade(h, modules_dir, **kw):  # noqa: F811
    version_two(modules_dir, **kw)
    h.approve_module_code(M(h, "kai"), "alpha")
    return h.upgrade_module(M(h, "lee"), "alpha")


def test_an_upgrade_that_drops_a_type_with_records_is_refused_unless_it_says_it_is_renamed(old_hub, modules_dir):  # noqa: F811
    version_two(modules_dir, replaces="")
    old_hub.approve_module_code(M(old_hub, "kai"), "alpha")
    with pytest.raises(Invalid) as err:
        old_hub.upgrade_module(M(old_hub, "lee"), "alpha")
    assert any("no longer has the record type Alpha" in p for p in err.value.problems)
    assert old_hub.records.read("Alpha", old_hub.alpha[0]["id"])


def test_the_records_become_the_new_type_with_their_id_key_and_versions(old_hub, modules_dir):  # noqa: F811
    keys = [r["meta"]["key"] for r in old_hub.alpha]
    versions = {r["id"]: old_hub.db.record_versions.count({"type": "Alpha", "id": r["id"]}) for r in old_hub.alpha}
    assert keys == ["AL-1", "AL-2", "AL-3"] and versions[old_hub.alpha[0]["id"]] == 2
    got = upgrade(old_hub, modules_dir)
    assert got["retyped"] == {"Beta": 3}
    for r, key in zip(old_hub.alpha, keys):
        now = old_hub.records.read("Beta", r["id"])
        assert now["resourceType"] == "Beta" and now["meta"]["key"] == key
        assert old_hub.find_key(None, key)["ref"] == f"Beta/{r['id']}" and old_hub.key_of(f"Beta/{r['id']}") == key
        assert old_hub.db.records.get(f"Alpha/{r['id']}") is None
        assert old_hub.db.record_versions.count({"type": "Beta", "id": r["id"]}) == versions[r["id"]]
        assert old_hub.db.record_versions.count({"type": "Alpha", "id": r["id"]}) == 0
    assert old_hub.records.read("Beta", old_hub.alpha[0]["id"])["name"] == "First, edited"
    assert old_hub.record_type("Alpha").id == "Beta"  # what still says the old id means the new type
    assert old_hub._active_row("type", "Alpha") is None and old_hub.db.events.exists({"action": "type.retired",
                                                                                        "subject": "type:Alpha"})
    # the counter goes on where the old type's left off, and a new record of the new type is keyed by its own key
    fresh = old_hub.create_record(M(old_hub, "lee"), "Beta", {"name": "Fourth"})
    assert fresh["meta"]["key"] == "BE-1"


def test_a_sealed_record_is_retyped_too_and_nothing_about_it_changes(old_hub, modules_dir):  # noqa: F811
    sealed = old_hub.alpha[2]
    before = old_hub.records.read("Alpha", sealed["id"])
    assert before["status"] == "closed"
    upgrade(old_hub, modules_dir)
    now = old_hub.records.read("Beta", sealed["id"])
    assert now["status"] == "closed" and now["name"] == "Third" and now["meta"]["versionId"] == before["meta"]["versionId"]
    assert [v["data"]["resourceType"] for v in old_hub.db.record_versions.find({"id": sealed["id"]})] == ["Beta"] * 2


def test_one_event_for_each_record_names_the_ref_it_had(old_hub, modules_dir):  # noqa: F811
    upgrade(old_hub, modules_dir)
    rows = sorted(old_hub.db.events.find({"action": "record.retyped"}), key=lambda e: e["seq"])
    assert sorted((e["subject"], e["data"]["from"], e["data"].get("key")) for e in rows) == sorted(
        (f"Beta/{r['id']}", f"Alpha/{r['id']}", r["meta"]["key"]) for r in old_hub.alpha)
    assert old_hub.refs_of(f"Beta/{old_hub.alpha[0]['id']}") == [f"Beta/{old_hub.alpha[0]['id']}",
                                                                 f"Alpha/{old_hub.alpha[0]['id']}"]
    assert old_hub.track.verify()["ok"]


def test_what_points_at_a_retyped_record_follows_it_and_the_old_ref_still_reads(old_hub, modules_dir):  # noqa: F811
    second = old_hub.alpha[1]["id"]
    upgrade(old_hub, modules_dir)
    note = old_hub.records.read("Note", old_hub.note["id"])
    assert note["about"] == {"reference": f"Beta/{second}"}
    assert {(r["rel"], r["to_ref"]) for r in old_hub.db.links.find({"from_ref": f"Note/{old_hub.note['id']}"})} == \
        {("about", f"Beta/{second}")}
    assert not old_hub.db.links.exists({"to_ref": f"Alpha/{second}"})
    # a ref kept from before (a bookmark, an old version's reference) finds the record
    assert old_hub.records.read("Alpha", second)["resourceType"] == "Beta"
    assert old_hub.records.read_many([f"Alpha/{second}"])[f"Alpha/{second}"]["id"] == second


def test_work_under_way_and_a_members_saved_filter_follow(old_hub, modules_dir):  # noqa: F811
    lee = M(old_hub, "lee")
    old_hub.db.members.set("lee", {"prefs": {"filters": [{"id": "f1", "name": "Mine", "type": "Alpha", "query": ""}]}})
    ref = f"Alpha/{old_hub.alpha[0]['id']}"
    old_hub.db.runs.insert({"_id": "run-x", "id": "run-x", "workflow_id": "w", "status": "running", "record": ref,
                            "title": "t", "ctx": {"made": ref}})
    upgrade(old_hub, modules_dir)
    assert old_hub.db.runs.get("run-x")["record"] == f"Beta/{old_hub.alpha[0]['id']}"
    assert old_hub.db.members.get("lee")["prefs"]["filters"][0]["type"] == "Beta"
    assert lee


def test_a_view_lists_the_new_type_wherever_it_named_the_old(old_hub, modules_dir):  # noqa: F811
    from nova import views as viewmod
    lee = M(old_hub, "lee")
    old_hub.save_view(lee, json.dumps({"id": "alphas", "title": "Alphas", "widget": [
        {"kind": "table", "title": "Of the type", "type": "Alpha", "add": "Alpha"},
        {"kind": "table", "title": "Of any", "type": "Record", "where": "record.type == 'Alpha'"},
        {"kind": "table", "title": "Searched", "type": "Record", "query": "type = Alpha ORDER BY updated"}]}))
    before = [w["total"] for w in viewmod.compute(old_hub, lee, old_hub.view("alphas"))]
    upgrade(old_hub, modules_dir)
    shown = viewmod.compute(old_hub, lee, old_hub.view("alphas"))
    assert before == [w["total"] for w in shown] == [3, 3, 3] and [w["note"] for w in shown] == [None] * 3
    assert {r["resourceType"] for w in shown for r in w["rows"]} == {"Beta"} and shown[0]["add"] == "Beta"
    old_hub.save_view(lee, old_hub.view("alphas").source, "nothing wrong with it")


def test_a_signature_given_before_the_rename_still_covers_the_record(old_hub, modules_dir):  # noqa: F811
    ref = f"Alpha/{old_hub.alpha[1]['id']}"
    rec = old_hub.records.read("Alpha", old_hub.alpha[1]["id"])
    digest = old_hub._record_digest(rec)
    upgrade(old_hub, modules_dir)
    now = old_hub.records.read("Beta", old_hub.alpha[1]["id"])
    assert old_hub._record_digest(now) == digest, ref


def test_a_hub_that_never_had_the_old_type_installs_the_new_one_as_it_is(tmp_path, modules_dir):  # noqa: F811
    version_one(modules_dir)
    version_two(modules_dir)
    r = root(tmp_path)
    h = Hub(None, pack=str(r))
    h.install(str(r))
    assert h.record_type("Beta") is not None and h.record_type("Alpha") is None and h.type_renames() == {}


def test_a_second_rename_of_the_same_type_keeps_both_names_reading(old_hub, modules_dir):  # noqa: F811
    upgrade(old_hub, modules_dir)
    old_hub.retype_records(M(old_hub, "lee"), {"Gamma": "Beta"})
    assert old_hub.renamed_type("Alpha") == "Gamma" and old_hub.renamed_type("Beta") == "Gamma"
    assert old_hub.former_types("Gamma") == ["Alpha", "Beta"]


def test_a_bad_replaces_types_is_refused_in_words(tmp_path, modules_dir):  # noqa: F811
    d = version_one(modules_dir)
    for text, message in [
            ('replaces_types = { Beta = "Alpha" }', "Beta is not a type this module ships"),
            ('replaces_types = { Alpha = "Alpha" }', "the old id is a type id the module no longer ships"),
            ('replaces_types = { Alpha = "Other 1" }', "the old id is a type id the module no longer ships"),
            ('replaces_types = 3', "replaces_types is an object"),
    ]:
        shutil.copytree(d, tmp_path / "bad", dirs_exist_ok=True)
        base = (d / "module.toml").read_text()
        (tmp_path / "bad" / "module.toml").write_text(base.replace('requires = []', f'requires = []\n{text}'))
        with pytest.raises(ValueError, match=message):
            packmod._load(tmp_path / "bad", "module", None, False)
        shutil.rmtree(tmp_path / "bad")


def test_a_connector_says_it_the_same_way(tmp_path):
    c = tmp_path / "widget"
    (c / "types").mkdir(parents=True)
    (c / "connector.toml").write_text(
        '[connector]\nrequires_core = "1"\nid = "widget"\nname = "Widget"\nversion = "2"\nneeds = []\n'
        'summary = "x"\nreplaces_types = { WidgetPart = "WidgetItem" }\n')
    (c / "types" / "WidgetPart.toml").write_text('id = "WidgetPart"\nextends = "Record"\n[[field]]\nname = "name"\n')
    got = packmod._load(c, "connector", None, False)
    assert got.replaces_types == {"WidgetPart": "WidgetItem"}


def test_the_comments_a_file_has_sent_stay_sent_under_the_new_type(old_hub, modules_dir):  # noqa: F811
    ref = f"Alpha/{old_hub.alpha[0]['id']}"
    old_hub.db.file_comments.insert({"_id": f"{ref}|file|abc", "ref": ref, "field": "file", "key": "k", "sent_key": "abc",
                                     "thread": "k", "by": "lee", "sent_to": [], "at": "2026-12-15T09:00:00"})
    upgrade(old_hub, modules_dir)
    new = f"Beta/{old_hub.alpha[0]['id']}"
    assert old_hub.db.file_comments.get(f"{new}|file|abc")["ref"] == new
    assert not old_hub.db.file_comments.get(f"{ref}|file|abc")


def test_a_limit_on_a_record_holds_for_it_and_what_is_under_it_under_its_new_type(old_hub, modules_dir):  # noqa: F811
    """What is beside a record says which limit it is under by a ref (#682): by the new one after the upgrade."""
    h, first = old_hub, old_hub.alpha[0]["id"]
    tag = 'id = "Tag"\nlabel = "Tag"\nplural = "Tags"\nkey = "TG"\nscheme = "alpha-data"\nextends = "Record"\ntitle = "{name}"\nowner = ["Alpha", "Tag"]\n' \
          '[[field]]\nname = "name"\nrequired = true\n'
    h.approve(M(h, "kai"), "type", "Tag", h.propose("type", M(h, "lee"), tag)["version"])
    made = lambda name, at: f"Tag/{h.create_record(M(h, 'lee'), 'Tag', {'name': name, 'owned_by': {'reference': at}})['id']}"   # noqa: E731
    under = made("Under the first", f"Alpha/{first}")
    low = made("Under that", under)
    own = made("With a limit of its own", under)
    h.write_limit(M(h, "lee"), f"Alpha/{first}", "see", ["lee"], [])
    h.write_limit(M(h, "lee"), own, "see", ["lee", "kai"], [])
    assert h.kept_from(M(h, "kai"), f"Alpha/{first}") and len(h.search_records(M(h, "kai"), "Alpha")) == 2
    seen, was = [], type(h)._limits_ready
    marks = lambda: [(h.db.records.get(low) or {}).get("limit"), (h.db.records.get(own) or {}).get("limit_above")]   # noqa: E731
    with pytest.MonkeyPatch.context() as mp:   # as the rename leaves them, before anything is worked out anew
        mp.setattr(type(h), "_limits_ready", lambda self: (seen.append(marks()), was(self))[1])
        upgrade(h, modules_dir)
    assert seen and seen[-1] == marks() == [f"Beta/{first}", [f"Beta/{first}"]] and h.db.records.get(f"Beta/{first}")["limit"] == f"Beta/{first}" and h.limit_marks_problems() == []
    assert h.kept_from(M(h, "kai"), f"Beta/{first}") and h.kept_from(M(h, "kai"), f"Alpha/{first}") and not h.kept_from(M(h, "lee"), f"Beta/{first}")
    assert len(h.search_records(M(h, "kai"), "Beta")) == 2 and len(h.search_records(M(h, "lee"), "Beta")) == 3 and h.search_records(M(h, "kai"), "Tag") == []
