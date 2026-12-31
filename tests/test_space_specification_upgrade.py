"""The upgrade after which a space names one space specification (#791, ``nova/specification_link.py``): nobody may do more, or less, than
before, or nothing is changed. All invented: the test organization and the yard of ``tests/specs.py``, set up as from before."""
import pytest

import access_records
import specs
from conftest import M
from nova import permission_lines as lines, schema, specification_link, specification_pick, specifications
from nova.web.server import App
from specs import RECORDS, WORKFLOWS, approve, as_before_791, draft
from test_access_same import differences, world
from test_by_space import specification
from test_seed_export import cookie, exported, restore, target  # noqa: F401 (a fixture)

SPEC = specifications.SPACE
FIELD = "space_specification"


@pytest.fixture
def old(hub, monkeypatch):
    """The test organization as from before, with spaces that follow several sets."""
    with monkeypatch.context() as not_yet:
        not_yet.setattr(specification_link, "join", lambda hub: False)
        records, places = world(hub)   # (first: it puts the organization of the document tests in place of what is there)
        as_before_791(hub)
    narrow = specification(hub, "Narrow", Space={"view": ["everyone"], "create": ["everyone"], "edit": ["everyone"]})
    flows = approve(hub, draft(hub, WORKFLOWS, name="Ours"))
    for name, says in (("Narrow one", {"permission_specification": narrow}), ("Narrow two", {"permission_specification": narrow}),
                       ("Own flows", {"workflow_specification": flows}), ("Plain one", {})):
        given = {k: {"reference": v} for k, v in says.items()}
        at = hub.create_record(M(hub, "rana"), "Space", {"name": name, **hub.space_defaults("Space"), **given})
        records[f"{name} space"] = f"Space/{at['id']}"
    hub.old_world = records, places
    assert not specifications.linked(hub)
    return hub


def answers(hub) -> tuple:
    records, places = hub.old_world
    places = {**places, "a space": ("Space", {"name": "One more", **hub.space_defaults("Space")})}
    hub._request_forgets()
    return access_records.table(hub, records, places), specification_pick.table(hub)


def named(hub) -> dict[str, str]:
    rows = [hub.records.read("Space", r["id"]) for r in hub.records.search("Space", limit=None)]
    return {r["name"]: specifications.says(hub, schema.ref_of(r[FIELD]))["name"] for r in rows}


def test_everybody_may_do_with_everything_what_they_could_before(old):
    tried, table = answers(old)
    assert specification_link.join(old)
    tried_after, table_after = answers(old)
    # (but how many of the new records there are)
    assert [x for x in differences(tried, tried_after) if f"counted, {SPEC}:" not in x] == []
    assert specification_pick.differences(table, {k: v for k, v in table_after.items() if k in table}) == []
    assert specifications.linked(old) and not any(old.record_type("Space").field(n) for n in specs.THREE)
    names = named(old)
    assert names["Plain one"] == "Standard"
    assert names["The open one"] == "Standard, with the usual workflows and the usual screens"   # it named neither
    assert names["Narrow one"] == names["Narrow two"] == "Narrow"
    assert names["Own flows"] == "Standard, with the workflows of Ours and the screens of Standard"


def test_twice_is_once(old):
    assert specification_link.join(old)
    seq, made = old.db.events.max("seq"), old.records.search(SPEC, limit=None)
    assert specification_link.join(old)
    assert old.db.events.max("seq") == seq and old.records.search(SPEC, limit=None) == made


def test_where_one_answer_would_differ_nothing_is_changed_and_the_policy_owners_are_told(old, monkeypatch):
    real = specification_link._combo
    monkeypatch.setattr(specification_link, "_combo", lambda hub, space: (f"{RECORDS}/standard", lines.STANDARD, "", "")
                        if space.get("name") == "Narrow one" else real(hub, space))
    before = answers(old)
    was = old.records.search("Space", limit=None)
    assert not specification_link.join(old)
    assert old.records.search("Space", limit=None) == was and not specifications.linked(old)
    assert answers(old)[1] == before[1]
    assert old.db.events.count({"action": specification_link.NOT_DONE}) == 1


def test_an_exported_organization_is_upgraded_when_it_is_imported(old, target, tmp_path, monkeypatch):  # noqa: F811
    before = specification_pick.table(old)
    with monkeypatch.context() as not_yet:
        not_yet.setattr(specification_link, "join", lambda hub: False)
        path, _ = exported(App(old, dev=True), cookie("rana"), tmp_path)
    there = restore(path, monkeypatch, tmp_path, target())
    assert specifications.linked(there)
    there._request_forgets()
    after = specification_pick.table(there)
    assert specification_pick.differences(before, {k: v for k, v in after.items() if k in before}) == []


def test_the_module_that_brings_the_field_has_nothing_to_ask_of_a_type_nova_changed(old):
    assert specification_link.join(old)
    plan = old.module_plan("spaces")
    assert "type Space" in plan["same"] + plan["remarked"]
    assert "type Space" not in plan["kept"] + plan["pending"]
