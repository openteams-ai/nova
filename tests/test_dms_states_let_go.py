"""Document control's record types say no states; their workflows do (#768). An organization from before keeps each record's state,
what it means, and who may take which way on."""
import shutil
from pathlib import Path

import pytest

from builders import org as orgs
from conftest import M
from dmstree import doc, folder, space, template, ref, read
from nova import pack as packmod
from nova.hub import Denied, Invalid
from states_let_go import refused, stored_states, table
from test_dms_training import READ, _in_force, _morning, _one

BEFORE = Path(__file__).parent / "data" / "dms_before"
PEOPLE = ("rana", "sam", "amara", "liam")
STATES = ("active", "removed")
NEW = ("workflows/dms-folder.json", "gates/dms-folder-removable.json")


def module_files(to: Path, source: Path) -> None:
    for f in source.rglob("*.json"):
        shutil.copy(f, to / f.relative_to(source))


def old_org(hub, tmp_path, monkeypatch):
    """``hub`` as document control left it before its types let go: built here, never from a copy another test made."""
    now = packmod.MODULES_DIR
    shutil.copytree(now, tmp_path / "modules", ignore=shutil.ignore_patterns("__pycache__"))
    module_files(tmp_path / "modules" / "dms", BEFORE)
    for name in NEW:
        (tmp_path / "modules" / "dms" / name).unlink()
    monkeypatch.setattr(packmod, "MODULES_DIR", tmp_path / "modules")
    orgs.build_dms(hub)
    hub.set_roles(M(hub, "rana"), "sam", ["document-author", "agent-sponsor"])
    assert hub.module_version("dms") == "124"
    return now


def upgrade(hub, tmp_path, now) -> None:
    module_files(tmp_path / "modules" / "dms", now / "dms")
    for name in NEW:
        shutil.copy(now / "dms" / name, tmp_path / "modules" / "dms" / name)
    owners = [m["id"] for m in hub.members("person") if hub.is_policy_owner(m)]
    hub.approve_module_code(M(hub, owners[0]), "dms")
    hub.upgrade_module(M(hub, owners[-1]), "dms")


def test_each_folder_keeps_where_it_is_and_the_same_ways_for_the_same_people(hub, tmp_path, monkeypatch):
    now = old_org(hub, tmp_path, monkeypatch)
    where = space(hub)
    t = template(hub, "sam", "Bid pack", where)
    empty, full = folder(hub, "sam", "Empty", t), folder(hub, "sam", "Full", t)
    doc(hub, "sam", "Technical volume", full)
    gone = folder(hub, "sam", "Gone", where)
    hub.move_record(M(hub, "sam"), ref(gone), "removed", comment="Not needed")
    refs = [ref(x) for x in (empty, full, gone)]
    assert hub.record_type("DocumentFolder").lifecycle

    def said():
        edits = {(r, who): hub.may(M(hub, who), "edit", read(hub, r)) and hub.edit_by_refusal(
            M(hub, who), hub.type_for(hub.record_type("DocumentFolder"), read(hub, r)), r, read(hub, r)) is None
            for r in refs for who in PEOPLE}
        # the check of the type's move is the gate on the workflow's edge now: the same code, asked of the same move
        rows = {k: (state, [w[:10] + w[11:] for w in ways]) for k, (state, _, ways) in table(hub, refs, PEOPLE).items()}
        return rows, {(r, who): refused(hub, who, r, STATES) for r in refs for who in PEOPLE}, \
            stored_states(hub, refs), edits

    was = said()
    upgrade(hub, tmp_path, now)
    assert not hub.record_type("DocumentFolder").written is None
    after = said()
    # what is new: an active folder may go back to draft or be archived, and no folder counts as a piece of work
    for k, (state, ways) in after[0].items():
        assert {w[0] for w in ways} >= ({"draft", "archived"} if state[0] == "active" else set()), k
        after[0][k] = (state[:4] + (was[0][k][0][4],) + state[5:], [w for w in ways if w[0] not in ("draft", "archived")])
    for part in range(4):
        different = {k: (was[part][k], after[part][k]) for k in was[part] if was[part][k] != after[part][k]}
        for k, (a, b) in list(different.items())[:3]:
            print("DIFF", part, k, "\nWAS", a, "\nNOW", b)
        assert not different, part
    new = folder(hub, "sam", "New", t)
    assert read(hub, ref(new))["status"] == "active"


TRAINING = ("assigned", "overdue", "completed", "withdrawn")


def test_each_training_record_keeps_where_it_is_and_the_same_ways_for_the_same_people(hub, tmp_path, monkeypatch):
    now = old_org(hub, tmp_path, monkeypatch)
    documents = [_in_force(hub, title, ["noor"], training_days=5) for title in ("Eye wash", "Autoclave", "Spill kit")]
    refs = {"overdue": _one(hub, documents[0], "noor")["ref"]}
    hub.engine.tick(_morning(hub, 6))
    documents.append(_in_force(hub, "Waste", ["noor"], training_days=50))   # (asked after the morning: not late)
    refs["completed"] = _one(hub, documents[1], "noor")["ref"]
    hub.move_record(M(hub, "noor"), refs["completed"], "completed", signature=READ)
    refs["withdrawn"] = _one(hub, documents[2], "noor")["ref"]
    hub.update_record(M(hub, "rana"), documents[2], {"status": "draft", "revision_reason": "Revised"})
    refs["assigned"] = _one(hub, documents[3], "noor")["ref"]
    old = _one(hub, documents[2], "noor", revision=1)
    hub.engine.hub.update_record(M(hub, "rana"), documents[2], {"status": "review"})
    from conftest import item_for as item
    from test_module_workflows import open_run
    g = item(hub, open_run(hub, "dms-document", documents[2]), "approve")
    hub.engine.claim(M(hub, "amara"), g)
    hub.engine.decide(M(hub, "amara"), g, "approve")
    assert old["ref"] == refs["withdrawn"]
    assert {k: hub.records.read(*r.split("/", 1))["status"] for k, r in refs.items()} == {k: k for k in refs}
    who = ("noor", "jo", "rana", "amara", "billing-agent")

    def said():
        rows = {k: (state, [w[:5] + w[6:10] + w[11:] for w in ways]) for k, (state, _, ways) in table(hub, list(refs.values()), who).items()}
        return rows, {(r, w): refused(hub, w, r, TRAINING) for r in refs.values() for w in who}, stored_states(hub, list(refs.values())), {
            r: (rt := hub.type_for(hub.record_type("TrainingRecord"), rec)).is_final(rec["status"])
            for r in refs.values() for rec in [hub.records.read(*r.split("/", 1))]}

    was = said()
    upgrade(hub, tmp_path, now)
    after = said()
    for part in range(4):
        different = {k: (was[part][k], after[part][k]) for k in was[part] if was[part][k] != after[part][k]}
        for k, (a, b) in list(different.items())[:4]:
            print("DIFF", part, k, "\nWAS", a, "\nNOW", b)
        assert not different, part
    with pytest.raises((Denied, Invalid)):   # kept as it is: the evidence
        hub.update_record(M(hub, "rana"), refs["completed"], {"completed_on": "2020-01-01"})
    hub.move_record(M(hub, "noor"), refs["overdue"], "completed", signature=READ)
    assert hub.records.read(*refs["overdue"].split("/", 1))["status"] == "completed"
