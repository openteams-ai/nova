"""Records a module ships (``records/<Type>/<id>.json``, nova/shipped.py): made when it is installed, brought up to date when it is
upgraded, left as they are when changed here, put aside when it goes. The organization is invented: a yard whose module has
checklists, and a second module, paint, that adds a step to one of them and ships one of its own."""

import html
import json
from pathlib import Path
from urllib.parse import urlencode

import pytest

from conftest import M, remove_module
from nova import definitions, shipped, specifications
from nova import pack as packmod
from nova.contract import CORE_CONTRACT
from nova.hub import Denied, Hub, Invalid
from nova.live import live_of
from nova.web.server import App

LAUNCH = "Checklist/yard-launch"
STEPS = [{"what": "Check the slip"}, {"what": "Wet the straps"}]
COAT = {"what": "Is the paint dry?"}


def write(path: Path, doc: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, indent=2))


def version(modules: Path, mid: str, n: str, **more) -> None:
    doc = json.loads((modules / mid / "module.json").read_text())
    write(modules / mid / "module.json", {**doc, "module": {**doc["module"], "version": n}, **more})


def launch(modules: Path, **fields) -> None:
    write(modules / "yard" / "records" / f"{LAUNCH}.json", {"name": "Before a launch", "steps": STEPS, **fields})


@pytest.fixture
def modules(tmp_path, monkeypatch):
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    d = tmp_path / "modules"
    monkeypatch.setattr(packmod, "MODULES_DIR", d)
    write(d / "yard" / "module.json", {
        "module": {"requires_core": CORE_CONTRACT, "id": "yard", "name": "Yard", "version": "1", "summary": "A yard's checklists."},
        "schemes": [{"id": "yard-data", "name": "Yard", "record_types": ["Checklist"]}]})
    write(d / "yard" / "types" / "Checklist.json", {
        "id": "Checklist", "key": "CHK", "label": "Checklist", "plural": "Checklists", "scheme": "yard-data", "title": "{name}",
        "field": [{"name": "name", "type": "string", "required": True}, {"name": "note", "type": "string"},
                  {"name": "see", "type": "reference", "target": ["Checklist"]},
                  {"name": "steps", "type": "table", "column": [{"name": "what", "type": "string"}]}]})
    launch(d)
    write(d / "yard" / "records" / "Checklist" / "yard-first.json", {"name": "First of all", "see": {"reference": LAUNCH}})
    write(d / "paint" / "module.json", {
        "module": {"requires_core": CORE_CONTRACT, "id": "paint", "name": "Paint", "version": "1", "summary": "Painting.", "requires": ["yard"]}})
    write(d / "paint" / "extends" / "records" / f"{LAUNCH}.json", {"steps": [COAT]})
    write(d / "paint" / "records" / "Checklist" / "paint-coat.json", {"name": "Before a coat"})
    return d


def the_yard(tmp_path, *extra) -> Path:
    d = tmp_path / "overlays" / "yardco"
    write(d / "pack.json", {
        "base": "base", "requires": ["yard", *extra],
        "organization": {"requires_core": CORE_CONTRACT, "id": "yardco", "kind": "yard", "name": "Yard Co", "timezone": "America/Halifax"},
        "groups": [{"id": "yard-lead", "name": "Yard lead", "description": "Runs the yard."},
                   {"id": "yard-hand", "name": "Yard hand", "description": "Works in it."}],
        "members": [{"id": "lee", "name": "Lee Fraser", "groups": ["yard-lead"], "owner": True},
                    {"id": "kai", "name": "Kai Murray", "groups": ["yard-lead"], "owner": True},
                    {"id": "ada", "name": "Ada Reid", "groups": ["yard-hand"]}],
        "access": {"schemes": {"yard-data": {"view": ["yard-lead", "yard-hand"], **{a: ["yard-lead"] for a in ("create", "edit", "delete", "move")}}},
                   "organization": {"policy_owner": ["yard-lead"], "member_admin": ["yard-lead"]}}})
    return d


@pytest.fixture
def hub(tmp_path, modules):
    d = the_yard(tmp_path)
    h = Hub(tmp_path / "state", pack=str(d))
    h.install(str(d))
    return h


def the(hub, ref=LAUNCH) -> dict | None:
    return hub.records.read(*ref.split("/", 1))


def steps(hub, ref=LAUNCH) -> list[str]:
    return [s["what"] for s in the(hub, ref).get("steps") or []]


def upgrade(hub, mid="yard") -> dict:
    hub.approve_module_code(M(hub, "lee"), mid)
    return (hub.upgrade_module if mid in hub.installed_modules() else hub.install_module)(M(hub, "kai"), mid)


def versions(hub, ref=LAUNCH) -> int:
    return hub.db.record_versions.count({"type": ref.split("/")[0], "id": ref.split("/")[1]})


def lists(hub) -> set[str]:
    return {r["id"] for r in hub.records.search("Checklist", limit=None)}


# ------------------------------------------------------------------ installing
def test_what_a_module_ships_is_a_record_once_it_is_installed(hub):
    rec = the(hub)
    assert (rec["name"], steps(hub)) == ("Before a launch", ["Check the slip", "Wet the straps"])
    assert rec["meta"]["key"].startswith("CHK-") and hub.shipped_from(LAUNCH) == {"module": "yard", "version": "1"}
    assert the(hub, "Checklist/yard-first")["see"] == {"reference": LAUNCH}   # made after the one it points at
    assert hub.keep_shipped() == {"made": [], "updated": [], "aside": [], "waiting": []}
    made = hub.db.events.find_one({"action": "record.created", "subject": LAUNCH})
    assert made["actor"] == "hub"   # Nova's own act: nobody gains a right to it by installing the module


def test_one_shipped_in_a_later_state_is_made_there_as_its_file_says(tmp_path, modules):
    """The move there asks nobody, so a file may name the state (nova/begins_at.py); what it asks for is asked of a person's own."""
    kind = modules / "yard" / "types" / "Checklist.json"
    doc = json.loads(kind.read_text())
    write(kind, {**doc, "field": [*doc["field"], {"name": "status", "type": "choice", "choices": ["draft", "agreed"]},
                                  {"name": "agreed_on", "label": "Agreed on", "type": "date"}],
                 "lifecycle": {"field": "status", "initial": "draft",
                               "transition": [{"from": ["*"], "to": "agreed", "label": "Agree", "requires": ["agreed_on"]}]}})
    launch(modules, status="agreed")
    d = the_yard(tmp_path)
    h = Hub(tmp_path / "state", pack=str(d))
    h.install(str(d))
    assert the(h)["status"] == "agreed" and the(h, "Checklist/yard-first")["status"] == "draft"
    with pytest.raises(Invalid, match="to move a checklist to agreed, fill in Agreed on"):
        h.create_record(M(h, "lee"), "Checklist", {"name": "Mine", "status": "agreed"})


def test_opening_the_hub_again_writes_nothing(tmp_path, hub):
    before = hub.db.events.count({})
    again = Hub(tmp_path / "state")
    assert again.db.events.count({}) == before and versions(again) == 1


@pytest.mark.parametrize("bad, why", [
    ({"steps": STEPS}, "Name is required"),                      # the type's own checks
    ({"name": "x", "see": {"reference": "Checklist/nobody"}}, "does not exist")])
def test_a_record_that_does_not_pass_its_types_checks_refuses_the_whole_install(tmp_path, modules, bad, why):
    write(modules / "yard" / "records" / f"{LAUNCH}.json", bad)
    d = the_yard(tmp_path)
    h = Hub(tmp_path / "state", pack=str(d))
    with pytest.raises(Invalid) as no:
        h.install(str(d))
    assert why in str(no.value.problems) and h.db.get_setting("pack") is None and not h.db.records.count({})


@pytest.mark.parametrize("where, doc, why", [
    ("records/Checklist/launch.json", {"name": "x"}, "record ids start with 'yard-'"),
    ("records/Checklist/yard-x.json", {"id": "yard-x", "name": "x"}, "it holds the record's fields only, not id"),
    ("extends/records/Checklist/other-x.json", {"name": "x"}, "only adds rows to lists")])
def test_a_file_that_is_not_a_record_is_refused_when_the_module_is_read(modules, where, doc, why):
    write(modules / "yard" / where, doc)
    with pytest.raises(ValueError, match=why):
        packmod.load_module("yard", run_code=False)


def test_a_remark_in_a_shipped_record_does_not_change_the_module():
    assert definitions.is_definition(Path("records/Checklist/yard-launch.json"))
    assert definitions.is_definition(Path("extends/records/Checklist/yard-launch.json"))
    assert not definitions.is_definition(Path("records/yard-launch.json"))


# ------------------------------------------------------------------ upgrading
def test_one_nobody_changed_takes_the_new_text_as_a_new_version(hub, modules):
    launch(modules, steps=[*STEPS, {"what": "Cast off"}])
    version(modules, "yard", "2")
    assert hub.module_plan("yard")["records"] == [f"{LAUNCH}: takes the new text"]
    upgrade(hub)
    assert steps(hub)[-1] == "Cast off" and versions(hub) == 2 and hub.shipped_offer(LAUNCH) is None
    launch(modules)   # and the next takes a field out again
    write(modules / "yard" / "records" / "Checklist" / "yard-first.json", {"name": "First of all"})
    version(modules, "yard", "3")
    upgrade(hub)
    assert len(steps(hub)) == 2 and "see" not in the(hub, "Checklist/yard-first")


def test_one_changed_here_stays_and_is_offered_the_new_text(hub, modules):
    hub.update_record(M(hub, "lee"), LAUNCH, {"name": "Before every launch"})
    launch(modules, note="Two people.")
    version(modules, "yard", "2")
    assert hub.module_plan("yard")["records"] == [f"{LAUNCH}: changed here: it stays, and is offered the new text"]
    upgrade(hub)
    assert the(hub)["name"] == "Before every launch" and "note" not in the(hub)
    offer = hub.shipped_offer(LAUNCH)
    assert (offer["version"], offer["data"]["name"], offer["data"]["note"]) == ("2", "Before a launch", "Two people.")
    hub.take_shipped(M(hub, "lee"), LAUNCH)
    assert (the(hub)["name"], the(hub)["note"]) == ("Before a launch", "Two people.") and hub.shipped_offer(LAUNCH) is None
    launch(modules, note="Three people.")   # taken, so it is the module's again
    version(modules, "yard", "3")
    upgrade(hub)
    assert the(hub)["note"] == "Three people."


def test_keeping_ours_is_not_asked_again_until_the_module_has_another_text(hub, modules):
    hub.update_record(M(hub, "lee"), LAUNCH, {"name": "Ours"})
    launch(modules, note="Two people.")
    version(modules, "yard", "2")
    upgrade(hub)
    with pytest.raises(Denied):
        hub.keep_ours(M(hub, "ada"), LAUNCH)
    hub.keep_ours(M(hub, "lee"), LAUNCH)
    assert hub.shipped_offer(LAUNCH) is None and the(hub)["name"] == "Ours"
    launch(modules, note="Three people.")
    version(modules, "yard", "3")
    upgrade(hub)
    assert hub.shipped_offer(LAUNCH)["data"]["note"] == "Three people." and the(hub)["name"] == "Ours"


def test_one_deleted_here_is_not_made_again(hub, modules):
    hub.delete_record(M(hub, "lee"), LAUNCH, "We do not launch")
    launch(modules, note="Two people.")
    version(modules, "yard", "2")
    upgrade(hub)
    assert hub.deleted_mark(the(hub))["by"] == "lee" and "yard-launch" not in lists(hub)
    hub.restore_record(M(hub, "lee"), LAUNCH)
    assert "note" not in the(hub) and hub.shipped_offer(LAUNCH)["data"]["note"] == "Two people."


def test_one_the_new_version_is_without_is_put_aside_or_stays_when_changed_here(hub, modules):
    hub.update_record(M(hub, "lee"), "Checklist/yard-first", {"name": "Ours", "see": None})
    for name in ("yard-launch", "yard-first"):
        (modules / "yard" / "records" / "Checklist" / f"{name}.json").unlink()
    version(modules, "yard", "2")
    upgrade(hub)
    assert lists(hub) == {"yard-first"} and hub.shipped_from("Checklist/yard-first") is None


@pytest.mark.parametrize("own", [False, True], ids=["the type is the module's", "the organization changed the type"])
def test_one_that_needs_a_new_field_has_it_with_the_upgrade_or_waits_until_the_field_is_approved(hub, modules, own):
    if own:
        here = {**json.loads(hub._active_row("type", "Checklist")["source"]), "plural": "Lists to check"}
        hub.approve(M(hub, "kai"), "type", "Checklist", hub.propose("type", M(hub, "lee"), json.dumps(here))["version"])
    kind = json.loads((modules / "yard" / "types" / "Checklist.json").read_text())
    write(modules / "yard" / "types" / "Checklist.json", {**kind, "strict": True, "field": [*kind["field"], {"name": "who", "type": "string"}]})
    launch(modules, who="The yard lead")
    version(modules, "yard", "2")
    out = upgrade(hub)
    if own:   # the module's text of the type is proposed, and the record that needs it waits
        assert "who" not in the(hub) and [r for r, _ in hub.shipped_waiting("yard")] == [LAUNCH]
        [p] = [p for p in out["proposed"] if p["kind"] == "type"]
        hub.approve(M(hub, "lee"), "type", "Checklist", p["version"])
    assert the(hub)["who"] == "The yard lead" and hub.shipped_waiting("yard") == []


def test_an_overlay_s_upgrade_makes_what_it_ships_in_its_one_step(hub, tmp_path, monkeypatch):
    write(tmp_path / "overlays" / "yardco" / "records" / "Checklist" / "slip-day.json", {"name": "On the day"})
    hub.review_pack(M(hub, "lee"))
    with monkeypatch.context() as m:
        def fails(actor):
            assert the(hub, "Checklist/slip-day")["name"] == "On the day"   # made already, and undone with the rest
            raise ValueError("it stops here")
        m.setattr(hub, "walk_unwalked", fails)
        with pytest.raises(Invalid, match="nothing was changed: ValueError: it stops here"):
            hub.upgrade_pack(M(hub, "kai"))
    assert the(hub, "Checklist/slip-day") is None and not hub.db.shipped_records.exists({"_id": "Checklist/slip-day"})
    hub.upgrade_pack(M(hub, "kai"))
    assert the(hub, "Checklist/slip-day")["name"] == "On the day"


def test_going_back_an_upgrade_puts_back_what_it_wrote(hub, modules):
    launch(modules, note="Two people.")
    version(modules, "yard", "2")
    upgrade(hub)
    out = hub.roll_back_module(M(hub, "lee"), "yard", "Too many people")
    assert out["records"] == [LAUNCH] and "note" not in the(hub) and versions(hub) == 3
    assert hub.shipped_offer(LAUNCH)["version"] == "2"   # it stays as it was, and may still be taken


# ------------------------------------------------------------------ a second module, and removing one
def test_what_a_second_module_adds_leaves_with_it(hub, modules):
    hub.update_record(M(hub, "lee"), LAUNCH, {"name": "Ours"})   # changed here: it takes the addition all the same
    upgrade(hub, "paint")
    assert steps(hub) == ["Check the slip", "Wet the straps", "Is the paint dry?"] and "paint-coat" in lists(hub)
    hub.update_record(M(hub, "lee"), LAUNCH, {"steps": [{"what": "Look up"}, *the(hub)["steps"]]})
    remove_module(hub, M(hub, "lee"), "paint")
    assert steps(hub) == ["Look up", "Check the slip", "Wet the straps"] and the(hub)["name"] == "Ours"
    assert "paint-coat" not in lists(hub) and "yard-launch" in lists(hub)
    assert "paint module was removed" in hub.deleted_said(the(hub, "Checklist/paint-coat"))["why"]
    upgrade(hub, "paint")   # installed again: both are back
    assert steps(hub)[-1] == "Is the paint dry?" and "paint-coat" in lists(hub)


def test_an_addition_is_kept_through_the_owners_upgrade(hub, modules):
    upgrade(hub, "paint")
    launch(modules, steps=[STEPS[0]])
    version(modules, "yard", "2")
    upgrade(hub)
    assert steps(hub) == ["Check the slip", "Is the paint dry?"]


def test_rows_are_taken_out_once_and_only_as_they_were_put_in():
    data = {"steps": [{"a": 1}, {"a": 2}, {"a": 1}]}
    assert shipped.without_rows(data, {"steps": [{"a": 1}]}) == {"steps": [{"a": 1}, {"a": 2}]}
    assert shipped.without_rows(data, {"steps": [{"a": 3}]}) == data
    assert shipped.without_rows({"steps": [{"a": 1}]}, {"steps": [{"a": 1}]}) == {}
    assert shipped.with_rows({}, {"steps": [{"a": 1}]}) == {"steps": [{"a": 1}]}


def test_the_organizations_own_file_stands_over_the_modules(tmp_path, modules):
    d = the_yard(tmp_path)
    write(d / "records" / f"{LAUNCH}.json", {"name": "The yard's own"})
    h = Hub(tmp_path / "state", pack=str(d))
    h.install(str(d))
    assert the(h)["name"] == "The yard's own" and h.shipped_from(LAUNCH)["module"] == ""


# ------------------------------------------------------------------ beside what Nova keeps itself
DOCK = "Dock/yard-north"
STANDARD = {"rules": {"reference": f"RecordSpecification/{specifications.STANDARD}"}}


PERMITTED = {"rules": {"reference": f"PermissionSpecification/{specifications.STANDARD}"}}
EITHER = pytest.mark.parametrize("named", [STANDARD, PERMITTED], ids=["names a record specification", "names a permission specification"])


def of(named: dict) -> str:
    """The type of the specification that a shipped space names."""
    return named["rules"]["reference"].partition("/")[0]


def docks(modules: Path, **more) -> None:
    """The yard's docks are spaces, set up by the kinds of records they take, and it ships the first of them, set up by Nova's own first
    specification of that kind; and it has a gate."""
    write(modules / "yard" / "types" / "Dock.json", {
        "id": "Dock", "key": "DOCK", "label": "Dock", "plural": "Docks", "scheme": "yard-data", "title": "{name}", "space": True,
        "field": [{"name": "name", "type": "string", "required": True}, *([
            {"name": "rules", "label": "What it takes", "type": "reference", "target": [of(more)], "required": True}] if more else [])]})
    write(modules / "yard" / "gates" / "yard-noted.json", {
        "id": "yard-noted", "title": "It has a note", "about": "record", "types": ["Checklist"], "must": "record.note != ''", "message": "Write a note first."})
    if more:
        write(modules / "yard" / "records" / f"{DOCK}.json", {"name": "North dock", **more})


@pytest.fixture
def bare(tmp_path, modules, monkeypatch):
    """The same organization with nothing in it that has spaces, so without a specification either, until the yard brings its docks."""
    doc = json.loads((Path(packmod.BASE_DIR) / "base.json").read_text())
    write(tmp_path / "base" / "base.json", {**doc, "requires": []})
    monkeypatch.setattr(packmod, "BASE_DIR", tmp_path / "base")
    d = the_yard(tmp_path)
    h = Hub(tmp_path / "state", pack=str(d))
    h.install(str(d))
    assert h.space_types() == [] and h.record_type("RecordSpecification") is None
    return h


def written_once(hub, named: dict = STANDARD) -> bool:
    """The dock, the specification it is set up by and the records of the module's definitions: one version of each."""
    assert the(hub, DOCK)["rules"] == named["rules"] and hub.shipped_waiting("yard") == []
    assert hub.db.events.count({"action": "record.created", "subject": DOCK}) == 1
    # (Standard of who may do what is written again for each type that comes: only the dock and what it brings are written once)
    others = [named["rules"]["reference"]] if of(named) == "RecordSpecification" else []
    return [versions(hub, r) for r in (DOCK, *others, "TypeDefinition/Dock", "GateDefinition/yard-noted")] == [1] * (3 + len(others))


@EITHER
def test_what_nova_keeps_itself_is_there_before_what_an_organization_starts_with(tmp_path, modules, named):
    docks(modules, **named)
    d = the_yard(tmp_path)
    h = Hub(tmp_path / "state", pack=str(d))
    h.install(str(d))
    assert written_once(h, named)
    again = Hub(tmp_path / "state")
    if of(named) == "RecordSpecification":
        assert written_once(again, named)
        return
    # a space that names its permission specification itself is given, at the next start, a space specification that names it (#791):
    # one version more of the dock and of its type, once
    was = [versions(again, r) for r in (DOCK, "TypeDefinition/Dock", "GateDefinition/yard-noted")]
    spec = the(again, DOCK)["space_specification"]["reference"]
    assert specifications.says(again, spec)["permission_specification"] == named["rules"] and was == [2, 2, 1]
    once_more = Hub(tmp_path / "state")
    assert [versions(once_more, r) for r in (DOCK, "TypeDefinition/Dock", "GateDefinition/yard-noted")] == was
    assert once_more.shipped_waiting("yard") == [] and once_more.db.events.count({"action": "record.created", "subject": DOCK}) == 1


@EITHER
def test_and_before_what_a_module_ships_that_is_upgraded(bare, modules, named):
    docks(modules, **named)
    version(modules, "yard", "2")
    upgrade(bare)
    assert written_once(bare, named)


@EITHER
def test_and_before_what_one_that_is_put_in_later_ships(bare, modules, named):
    """The paint shop's shed is the first space there is."""
    write(modules / "paint" / "types" / "Shed.json", {
        "id": "Shed", "key": "SHED", "label": "Shed", "plural": "Sheds", "scheme": "yard-data", "title": "{name}", "space": True,
        "field": [{"name": "name", "type": "string", "required": True},
                  {"name": "rules", "label": "What it takes", "type": "reference", "target": [of(named)], "required": True}]})
    write(modules / "paint" / "records" / "Shed" / "paint-shed.json", {"name": "Paint shed", **named})
    upgrade(bare, "paint")
    assert the(bare, "Shed/paint-shed")["rules"] == named["rules"] and bare.shipped_waiting("paint") == []
    assert versions(bare, "Shed/paint-shed") == 1 and (of(named) != "RecordSpecification" or versions(bare, named["rules"]["reference"]) == 1)


def test_and_before_one_that_waited_for_an_approval(bare, modules):
    hub = bare
    docks(modules)
    version(modules, "yard", "2")
    upgrade(hub)
    here = {**json.loads(hub._active_row("type", "Dock")["source"]), "plural": "Our docks"}
    hub.approve(M(hub, "kai"), "type", "Dock", hub.propose("type", M(hub, "lee"), json.dumps(here))["version"])
    assert hub.record_type("RecordSpecification") is None
    docks(modules, **STANDARD)
    version(modules, "yard", "3")
    [p] = [p for p in upgrade(hub)["proposed"] if p["kind"] == "type"]
    assert the(hub, DOCK) is None and [r for r, _ in hub.shipped_waiting("yard")] == [DOCK]
    hub.approve(M(hub, "lee"), "type", "Dock", p["version"])
    assert the(hub, DOCK)["rules"] == STANDARD["rules"] and versions(hub, DOCK) == 1


@pytest.mark.parametrize("ref", ["GateDefinition/yard-noted", "TypeDefinition/yard-new", "Setup/yard-setup", "RecordSpecification/yard-all"])
def test_nobody_ships_what_is_kept_in_setup(hub, modules, ref):
    """A definition comes as its own file and is a record because it is in force; what else is kept there comes into force by an approval."""
    docks(modules, **STANDARD)
    version(modules, "yard", "2")
    upgrade(hub)
    before = the(hub, ref)
    write(modules / "yard" / "records" / f"{ref}.json", {"name": "Ours", "status": "in-force"})
    version(modules, "yard", "3")
    upgrade(hub)
    [(waits, why)] = hub.shipped_waiting("yard")
    assert waits == ref and "they change only by a proposal that a second policy owner approves" in why
    assert the(hub, ref) == before and hub.shipped_offer(ref) is None and hub.shipped_from(ref) is None
    (modules / "yard" / "records" / f"{ref}.json").unlink()
    version(modules, "yard", "4")
    upgrade(hub)
    assert the(hub, ref) == before and not hub.db.shipped_records.exists({"_id": ref})


def test_a_record_that_was_there_before_the_module_stays_when_it_goes(hub, modules):
    hub.create_record(M(hub, "lee"), "Checklist", {"id": "paint-coat", "name": "Ours"})
    upgrade(hub, "paint")
    assert the(hub, "Checklist/paint-coat")["name"] == "Ours" and hub.shipped_offer("Checklist/paint-coat")["data"]["name"] == "Before a coat"
    remove_module(hub, M(hub, "lee"), "paint")
    assert "paint-coat" in lists(hub) and not hub.db.shipped_records.exists({"_id": "Checklist/paint-coat"})


def test_a_module_that_ships_one_does_not_go_in(hub, modules):
    write(modules / "paint" / "records" / "WorkflowDefinition" / "paint-first.json", {"name": "Ours"})
    with pytest.raises(Invalid) as no:
        upgrade(hub, "paint")
    assert "nobody ships workflows" in no.value.problems[0] and "paint" not in hub.installed_modules()


# ------------------------------------------------------------------ the pages
def page(hub, who, path, **post) -> tuple[int, str]:
    head = {"host": "nova.example.org", "origin": "http://nova.example.org", "cookie": f"nova_session={hub.start_session(M(hub, who))}"}
    if post:
        head["content-type"] = "application/x-www-form-urlencoded"
    code, _, said = App(hub, dev=False).handle("POST" if post else "GET", path, head, urlencode(post).encode())
    return code, html.unescape(said.decode())


def test_the_page_offers_the_newer_text_to_whoever_may_edit_the_record(hub, modules):
    hub.update_record(M(hub, "lee"), LAUNCH, {"name": "Ours"})
    launch(modules, note="Two people.")
    version(modules, "yard", "2")
    upgrade(hub)
    at = f"/records/{LAUNCH}"
    assert "has a newer text for this, in version 2" in page(hub, "lee", at)[1]
    assert "newer text" not in page(hub, "ada", at)[1] and page(hub, "ada", f"{at}/offered")[0] == 403
    said = page(hub, "lee", f"{at}/offered")[1]
    assert "Two people." in said and "Take the newer text" in said and "Keep ours" in said
    assert page(hub, "ada", f"{at}/offered", do="take")[0] == 403 and the(hub)["name"] == "Ours"
    assert page(hub, "lee", f"{at}/offered", do="take", _version="1")[0] == 409 and the(hub)["name"] == "Ours"
    assert page(hub, "lee", f"{at}/offered", do="take", _version=the(hub)["meta"]["versionId"])[0] == 303
    assert the(hub)["note"] == "Two people." and "newer text" not in page(hub, "lee", at)[1]


# ------------------------------------------------------------------ putting back an older version
def test_an_older_version_of_any_record_is_put_back_where_the_record_is_now(hub):
    lee = M(hub, "lee")
    hub.update_record(lee, LAUNCH, {"name": "Ours", "note": "New", "steps": [{"what": "Look up"}]})
    live_of(hub).restore(lee, LAUNCH, 1)
    assert (the(hub)["name"], steps(hub), versions(hub)) == ("Before a launch", ["Check the slip", "Wet the straps"], 3)
    assert "note" not in the(hub)
    with pytest.raises(Denied):
        live_of(hub).restore(M(hub, "ada"), LAUNCH, 2)
