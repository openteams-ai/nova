"""A space that code makes, where a second workflow specification is in force for the standard record specification (#785): the standard
workflow and screen specification go with the standard record specification, since code has nobody to ask; who may do what is as it was; the
chat and an import, which act for a person, ask which. All invented."""
import pytest

import specs
from builders.sbir import sbir_code
from conftest import M
from mcp_yard import call, ok, refused
from nova import approved, importer, permission_lines, specifications, written_for
from nova.hub import Invalid
from notes import notes  # noqa: F401 - a fixture ``dms`` stands on
from specs import SCREENS, WORKFLOWS
from test_action_limits import made, making, run_it
from test_dms_spaces import _old, _run_upgrade, dms  # noqa: F401 - a fixture
from test_module_starts_with import _install, hub as station  # noqa: F401 - a fixture
from test_reach_core import _world
from test_web import server  # noqa: F401 - a fixture ``notes`` stands on

STANDARD = {"permission_specification": permission_lines.STANDARD, "workflow_specification": f"{WORKFLOWS}/standard",
            "screen_specification": f"{SCREENS}/standard"}
SECOND = f"{WORKFLOWS}/second"


def second(hub) -> None:
    """Another workflow specification in force for the standard record specification."""
    with hub._definitions_change():
        approved.put(hub, [(WORKFLOWS, "second", {"name": "Second way", written_for.LINK: {"reference": written_for.STANDARD_RECORDS}})])
    hub._request_forgets()
    assert len(written_for.written_against(hub, WORKFLOWS, written_for.STANDARD_RECORDS)) == 2


def used(hub, ref: str) -> dict:
    rec = hub.records.read(*ref.split("/"))
    return {name: (rec.get(name) or {}).get("reference") for name in STANDARD}


def test_what_code_is_given_is_the_standard_three_and_only_for_the_standard_record_specification(hub):
    specs.lending(hub)
    second(hub)
    assert {n: v["reference"] for n, v in hub.space_defaults("Space").items()} == STANDARD
    loans = specs.approve(hub, specs.draft(hub, specs.RECORDS, name="Loans", types=specs.offers("EquipmentLoan")))
    theirs = specs.written_for(hub, loans)
    got = hub.space_defaults("Space", {"permission_specification": {"reference": theirs}})
    assert set(got) == {"permission_specification"}   # its own are those written for it, where there is one


def test_who_may_do_what_in_a_space_made_by_code_is_as_before_there_was_a_second(hub):
    specs.lending(hub)
    make = lambda name: f"Space/{hub.create_record(M(hub, 'rana'), 'Space', {**hub.space_defaults('Space'), 'name': name})['id']}"   # noqa: E731
    before = make("Before")
    second(hub)
    after = make("After")
    who = ("amara", "liam", "rana", "sam", "jo", "noor")
    table = lambda at: {(m, t): hub.may_create(M(hub, m), t, at) for m in who for t in ("EquipmentLoan", "Sketch")}   # noqa: E731
    see = lambda at: {(m, a): bool(hub.may(M(hub, m), a, at)) for m in who for a in ("view", "edit", "delete")}   # noqa: E731
    print("who | may | before | after")
    for (m, t), was in table(before).items():
        print(f"{m} | make {t} | {was} | {table(after)[m, t]}")
    for (m, a), was in see(before).items():
        print(f"{m} | {a} the space | {was} | {see(after)[m, a]}")
    assert table(before) == table(after) and see(before) == see(after)
    assert used(hub, before) == used(hub, after) == STANDARD


def test_an_action_makes_its_space_with_the_standard_three(hub):
    refs = _world(hub)
    second(hub)
    st = run_it(hub, refs, making(None))
    assert st["state"] == "done", st
    assert used(hub, f"Space/{made(hub)['id']}") == STANDARD


def test_the_chat_is_asked_which_and_told_the_choices_it_may_read(hub):
    specs.lending(hub)
    second(hub)
    said = refused(call(hub, "rana", "create_space", {"name": "Loft"}, sid="spaces"), "invalid", "Invalid")
    assert "name the workflow specification: several in force are written for its record specification" in said
    assert "Second way" in said and SECOND in said
    ok(call(hub, "rana", "create_space", {"name": "Loft", "workflow_specification": SECOND}, sid="spaces"))
    ref = next(f"Space/{r['id']}" for r in hub.records.search("Space", limit=None) if r.get("name") == "Loft")
    assert used(hub, ref) == {**STANDARD, "workflow_specification": SECOND}


def test_the_chat_writes_each_kind_for_a_record_specification_with_the_page_s_refusals_and_approves_none(hub):
    specs.lending(hub)
    for kind in (WORKFLOWS, SCREENS):
        tool = f"create_{kind.lower()}"
        said = refused(call(hub, "liam", tool, {"name": "Counter"}, sid="organization"), "invalid", "Invalid")
        assert "say which record specification it is written for" in said
        ok(call(hub, "liam", tool, {"name": "Counter", written_for.LINK: written_for.STANDARD_RECORDS}, sid="organization"))
        assert [r["status"] for r in hub.records.search(kind, limit=None) if r.get("name") == "Counter"] == [approved.DRAFT]


def test_an_import_is_asked_which_as_a_person_is(hub):
    specs.lending(hub)
    second(hub)
    spec = 'type = "Space"\nformat = "csv"\n[columns]\nname = "Name"\n'
    got = importer.run(hub, M(hub, "rana"), spec, b"Name\nLoft\n")
    assert not got["created"] and "name the workflow specification" in str(got), got
    assert not [r for r in hub.records.search("Space", limit=None) if r.get("name") == "Loft"]


def test_the_document_upgrade_makes_its_space_with_the_standard_three(dms):   # noqa: F811
    hub = dms
    second(hub)
    _old(hub, "Kept from before")
    made_, moved = _run_upgrade(hub)
    assert moved
    spaces = [r for r in made_ if str(r).startswith("Space/")]
    assert spaces and all(used(hub, s) == STANDARD for s in spaces), made_


def test_the_first_sbir_month_makes_its_spaces_with_the_standard_three(station):   # noqa: F811
    owner = _install(station, "dms", "sbir")
    second(station)
    code = sbir_code(station)
    cfg = code.config.settings(station)
    for which in ("space", "templates_space"):
        work = code.pages.ensure_space(station, owner, cfg, which=which)
        assert used(station, f"Space/{work['id']}") == STANDARD
