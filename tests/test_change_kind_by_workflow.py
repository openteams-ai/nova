"""A workflow says who changes the kind of a record (#783, ``change_kind_by``), as a record type said it before. Invented: the
notices and by-laws of ``tests/test_instead_of.py``, whose keeper alone makes a notice a by-law."""
import json

import pytest

from conftest import M, say_access
from nova import pack as packmod
from nova.hub import Denied
from test_instead_of import BYLAW, NOTICE, flow, problems_of, write
from test_module_workflows import install

KEPT = {"Notice": {"fields": ["keeper"]}}
FLOW = flow("notice-kept", "Notice", {"event": "notice.posted"}, "A notice was posted")
SAYING = {**FLOW, "change_kind_by": KEPT}
PLAIN = {k: v for k, v in BYLAW.items() if k != "instead_of"}


def town_of(hub, tmp_path, monkeypatch, notice, says):
    root = tmp_path / "modules"
    monkeypatch.setattr(packmod, "MODULES_DIR", root)
    write(root, "notice", [notice, PLAIN], [says])
    install(hub, "notice")
    say_access(hub, "notices", {a: ["everyone"] for a in ("view", "create", "edit", "delete", "move")})
    hub.root = root
    return hub


def upgrade(hub):
    write(hub.root, "notice", [NOTICE, PLAIN], [SAYING], version="2")
    hub.approve_module_code(M(hub, "amara"), "notice")
    hub.upgrade_module(M(hub, "rana"), "notice")


def approve(hub, doc):
    p = hub.propose_workflow(M(hub, "rana"), json.dumps(doc), "a change")
    hub.approve_workflow(M(hub, "amara"), doc["id"], p["version"])


def change(hub, who) -> str:
    """``who`` makes a by-law of a notice sam keeps: "Notice" refused, or what it is now."""
    rec = hub.create_record(M(hub, "sam"), "Notice", {"title": "Parking", "keeper": "sam"})
    try:
        return hub.change_kind(M(hub, who), f"Notice/{rec['id']}", "Bylaw")["resourceType"]
    except Denied as refused:
        assert "may not change the kind of this notice: only the keeper may" in str(refused)
        return "Notice"


def test_the_workflow_says_it_for_the_type_and_a_version_without_it_says_nothing(hub, tmp_path, monkeypatch):
    town_of(hub, tmp_path, monkeypatch, NOTICE, SAYING)
    assert [hub.record_type(t).change_kind_by for t in ("Notice", "Bylaw")] == [{"fields": ["keeper"], "roles": []}] * 2
    assert (change(hub, "rana"), change(hub, "sam")) == ("Notice", "Bylaw")
    approve(hub, FLOW)
    assert change(hub, "rana") == "Bylaw"


@pytest.mark.parametrize("own", [False, True], ids=["the module's workflow", "a workflow of its own"])
def test_an_organization_keeps_who_changes_a_kind_over_the_upgrade_that_moves_it(hub, tmp_path, monkeypatch, own):
    town_of(hub, tmp_path, monkeypatch, {**NOTICE, "change_kind_by": KEPT["Notice"]}, FLOW)
    if own:
        approve(hub, {**FLOW, "title": "Ours"})
    assert change(hub, "rana") == "Notice"
    upgrade(hub)
    assert "change_kind_by" not in hub.record_type("Notice").doc
    assert (change(hub, "rana"), change(hub, "sam")) == ("Notice", "Bylaw")
    assert (hub.workflow("notice-kept")[0].change_kind_by == KEPT) is not own


def test_what_a_workflow_says_of_it_is_checked(hub, tmp_path, monkeypatch):
    town_of(hub, tmp_path, monkeypatch, NOTICE, SAYING)

    def refused(doc):
        return problems_of(lambda: hub.propose_workflow(M(hub, "rana"), json.dumps(doc), "x"))
    second = {**SAYING, "id": "notice-again", "title": "Again"}
    assert "the notice-kept workflow already says who changes the kind of a notice" in refused(second)
    for said, why in (({"Ordinance": {"fields": ["keeper"]}}, "there is no record type 'Ordinance'"),
                      ({"Notice": {"fields": ["title"]}}, "a member field of one value"),
                      ({"Notice": {"roles": ["nobody-such"]}}, "there is no group 'nobody-such'"),
                      ({"Notice": {}}, "an object of who may change")):
        assert why in refused({**SAYING, "change_kind_by": said})


def test_whoever_approves_it_reads_who_changes_a_kind_from_then_on(hub, tmp_path, monkeypatch):
    town_of(hub, tmp_path, monkeypatch, NOTICE, FLOW)

    def told(doc) -> list[str]:
        v = hub.propose_workflow(M(hub, "rana"), json.dumps(doc), "a change")["version"]
        return [x for x in hub.agent_impact("notice-kept", v) if "kind" in x]
    assert told(SAYING) == [f"Only the keeper may change the kind of {p}." for p in ("notices", "by-laws")]
    approve(hub, SAYING)
    assert told({**SAYING, "title": "Reworded"}) == []
    assert told(FLOW) == [f"Whoever may write {p} and the other kind may change their kind again." for p in ("notices", "by-laws")]
