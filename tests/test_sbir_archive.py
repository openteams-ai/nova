"""An agency, a folder and a month's batch are archived and brought back (#768), and an agency once marked as retired is archived by the
upgrade. Everything is invented."""
import importlib.util
import json

import pytest

from builders import sbir_own
from nova import approved, permission_lines as pl, plain
from test_sbir import firm, proposed, read, submissions  # noqa: F401 - firm is a fixture
from test_sbir_month_screen import OPEN, row, show

ARCHIVED = "archived"


def first(h, rtype: str) -> str:
    return f"{rtype}/{sorted(h.records.search(rtype, limit=None), key=lambda r: r['id'])[0]['id']}"


def move(h, who: str, ref: str, to: str):
    return h.move_record(h.member(who), ref, to, comment="why")


def refused(call) -> bool:
    try:
        call()
    except Exception:  # noqa: BLE001 - Denied or Invalid: either way nothing happened
        return True
    return False


def two_agencies(h):
    """Beside the firm's own, two with codes of their own."""
    for name, code in (("National Science Foundation", "NSF"), ("National Aeronautics and Space Administration", "NASA")):
        if not [r for r in h.records.search("Agency", limit=None) if r.get("identifier") == code]:
            h.create_record(h.member("priya"), "Agency", {"name": name, "identifier": code, "responsible": "priya"})


def only_view_of_agencies(h):
    """The managers may look at the agencies and no more."""
    lines = [dict(x) for x in pl.in_force(h, pl.STANDARD)]
    (line,) = [x for x in lines if "Agency" in x["types"]]
    for list_ in ("create", "edit", "move", "delete"):
        line[list_] = [g for g in line[list_] if g != "sbir-manager"]
    approved.put_again(h, pl.STANDARD, {"lines": lines}, "said")
    with h._definitions_change():
        pass


def test_an_agency_a_folder_and_a_batch_are_archived_and_brought_back_by_who_may_move_them(firm):
    h = firm
    batch = proposed(h)
    only_view_of_agencies(h)
    agency, folder = first(h, "Agency"), first(h, "DocumentFolder")
    for ref, back in ((agency, "active"), (folder, "active"), (batch, "released")):
        view = "daniel" if ref != batch else "sophie"
        for nobody in ("jacob", view):
            assert refused(lambda: move(h, nobody, ref, ARCHIVED)), (ref, nobody)
        assert h.may(h.member(view), "view", read(h, ref)) and not h.may(h.member("jacob"), "view", read(h, ref))
        move(h, "priya", ref, ARCHIVED)
        assert read(h, ref)["status"] == ARCHIVED
        for nobody in ("jacob", view):
            assert refused(lambda: move(h, nobody, ref, back)), (ref, nobody)
        move(h, "priya", ref, back)
        assert read(h, ref)["status"] == back, ref


def kept(h, ref: str) -> dict:
    """What a record holds besides where it is and what says when it was written."""
    return {k: v for k, v in read(h, ref).items() if k not in ("meta", "status")}


def test_a_batch_archived_and_brought_back_holds_the_same_and_nobody_changes_it_meanwhile(firm):
    h = firm
    batch = proposed(h)
    sub = f"SbirPackage/{submissions(h)[0]['id']}"
    signed = lambda: [x for x in h.db.signatures.find({"record": batch})] + [x for x in h.db.signatures.find({"ref": batch})]  # noqa: E731
    before, submitted, signatures = kept(h, batch), read(h, sub), signed()
    priya = h.member("priya")
    move(h, "priya", batch, ARCHIVED)
    for change in ({"title": "Another"}, {"status": "draft"}, {"status": "review"}):
        assert refused(lambda: h.update_record(priya, batch, change)), change
    assert refused(lambda: h.add_file(priya, "SbirBatch", b"x", name="more.txt", content_type="text/plain", record=batch))
    assert kept(h, batch) == before and signed() == signatures and read(h, sub) == submitted
    assert row(h, OPEN, "DEMO-C01-02")["Assigned to"] == "Nobody was assigned"   # not one still being decided
    move(h, "priya", batch, "released")
    assert kept(h, batch) == before and signed() == signatures and read(h, sub) == submitted


def own_settings(h, name: str):
    """What the organization's own copy of the action asks for topics: it is given each record with whether it is finished."""
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), sbir_own.MODULE / "own" / f"{name}.py")
    code = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(code)
    asked = json.loads((sbir_own.MODULE / "own" / f"{name}.json").read_text())["asks"]["Agency"]
    rows = []
    for r in h.records.search("Agency", limit=None):
        rt = h.type_for(h.record_type("Agency"), r)
        rows.append({"finished": rt.is_marked(rt.state_of(r), "finished"), "fields": {k: v for k, v in r.items() if k in asked}})
    nova = type("Nova", (), {"records": type("R", (), {"find": staticmethod(lambda *a, **k: rows)})})
    return code.settings({"organization": {}}, nova)["agencies"]


@pytest.mark.parametrize("action", ["collect", "load-export"])
def test_the_own_actions_leave_out_an_archived_agency(firm, action):
    h = firm
    two_agencies(h)
    codes = own_settings(h, action)
    agency = next(r for r in h.records.search("Agency", limit=None) if r.get("identifier") == codes[0] and not r.get("part_of"))
    move(h, "priya", f"Agency/{agency['id']}", ARCHIVED)
    assert own_settings(h, action) == [c for c in codes if c != codes[0]]


def test_an_agency_still_marked_as_retired_is_not_asked_for_topics(firm):
    """Where the upgrade could not archive it: the organization's own workflow is about agencies."""
    h = firm
    two_agencies(h)
    config = h._lib.config
    codes, _ = config.followed_split(h, [])
    agency = next(r for r in h.records.search("Agency", limit=None) if r.get("identifier") == codes[0] and not r.get("part_of"))
    h.db.records.c.update_one({"_id": f"Agency/{agency['id']}"}, {"$set": {"data.retired": True}})
    assert config.followed_split(h, [])[0] == [c for c in codes if c != codes[0]]


def test_the_upgrade_archives_the_retired_agencies_as_one_more_version(firm):
    h = firm
    two_agencies(h)
    agencies = sorted(h.records.search("Agency", limit=None), key=lambda r: r["id"])
    gone, stays = f"Agency/{agencies[0]['id']}", f"Agency/{agencies[1]['id']}"
    h.db.records.c.update_one({"_id": gone}, {"$set": {"data.retired": True}})   # as the version before left it
    versions = {ref: read(h, ref)["meta"]["versionId"] for ref in (gone, stays)}
    done = h.db.get_setting("pack_upgrades_done") or []
    h.db.set_setting("pack_upgrades_done", [u for u in done if u != "sbir-8-archive-retired-agencies"])
    (told,) = [x for x in h.run_pack_upgrades() if x["upgrade"] == "sbir-8-archive-retired-agencies"]
    assert told["archived"] == 1 and "retired_and_not_archived" not in told
    assert (read(h, gone)["status"], "retired" in read(h, gone)) == (ARCHIVED, False)
    assert read(h, gone)["meta"]["versionId"] == str(int(versions[gone]) + 1) and read(h, stays)["meta"]["versionId"] == versions[stays]
    move(h, "priya", gone, "active")   # and it is a record like any other from here
    h.update_record(h.member("priya"), stays, {"notes": "Still followed"})


def test_the_upgrade_names_the_retired_agencies_of_an_organization_whose_own_workflow_is_about_them(firm):
    """Nova gives such a type no "plain": the upgrade says which agencies are left, and does not wait for ever."""
    h = firm
    two_agencies(h)
    ref = plain.standard(h)
    said = approved.in_force(h, ref)[0]["data"]
    lines = [r for r in said["workflows"] if r["type"] != "Agency"]
    approved.put_again(h, ref, {**{k: v for k, v in said.items() if k not in ("meta", approved.STATUS)}, "workflows": lines}, "said")
    with h._definitions_change():
        pass
    own = {"id": "agencies", "title": "Agencies of ours", "record": "Agency", "usual": True, "start": {"to": "followed"},
           "state": [{"id": "followed", "label": "Followed", "terminal": True}]}
    version = h.propose_workflow(h.member("sophie"), json.dumps(own))["version"]
    h.approve_workflow(h.member("daniel"), "agencies", version)
    gone = f"Agency/{sorted(h.records.search('Agency', limit=None), key=lambda r: r['id'])[0]['id']}"
    h.db.records.c.update_one({"_id": gone}, {"$set": {"data.retired": True}})
    h.db.records.c.update_many({"type": "Agency"}, {"$unset": {"workflow": "", "data.meta.workflow": "", "data.status": ""}})   # as before plain
    h.db.set_setting(plain.GIVEN, [t for t in h.db.get_setting(plain.GIVEN) if t != "Agency"])
    plain.keep(h)
    done = h.db.get_setting("pack_upgrades_done")
    h.db.set_setting("pack_upgrades_done", [u for u in done if u != "sbir-8-archive-retired-agencies"])
    (told,) = [x for x in h.run_pack_upgrades() if x["upgrade"] == "sbir-8-archive-retired-agencies"]
    assert (told["archived"], told["retired_and_not_archived"]) == (0, h.key_of(gone))


def test_the_gate_that_keeps_a_batch_released_lets_it_be_archived_and_brought_back(firm):
    """The code of the gate sbir-stays-released, which an organization's own workflow may name."""
    h = firm
    check = next(m.module for m in h.pack.modules if m.id == "sbir").CHECKS["sbir.final-once-released"]
    released = read(h, proposed(h))
    archived = {**released, "status": ARCHIVED}
    assert check(archived, h, before=released) == [] and check(released, h, before=archived) == []
    assert check({**released, "status": "draft"}, h, before=archived), "a closed batch is not revised"
