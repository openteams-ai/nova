"""What an organization that has said nothing itself starts with when this module is installed (#753): tests/test_module_starts_with.py, for SBIR."""

import json
from pathlib import Path

import pytest

from nova.hub import Invalid
from test_module_starts_with import _install, _lists, hub  # noqa: F401 - hub is the fixture


def test_one_person_alone_gets_document_control_and_sbir_as_an_overlay_would_give_them(hub):  # noqa: F811
    owner = _install(hub, "dms", "sbir")
    groups = {r["id"]: r for r in hub.roles()}
    assert set(groups) == {"document-author", "document-controller", "sbir-lead", "sbir-manager", "sbir-sme", "sbir-analyst", "sbir-researcher", "sbir-reviewer"}
    assert sorted(owner["roles"]) == ["document-author", "document-controller", "sbir-lead", "sbir-manager", "sbir-sme"]   # not the agents' groups
    said = json.loads((Path(__file__).parent / "packs/dunmarrow/pack.json").read_text())["access"]
    for wid in ("sbir-batch", "sbir-solicitation", "sbir-submission", "sbir-page-changed"):
        assert _lists(hub, wid) == {k: sorted(v) for k, v in said["workflows"][wid]["exits"].items()}, wid
    assert _lists(hub, "dms-document") == {k: ["document-controller"] for k in ("approve", "return", "supersede", "keep")}
    view = hub.scheme_lists("documents")["view"]
    assert sorted(view) == ["everyone", "sbir-analyst", "sbir-reviewer"]   # what dms started with, and the groups SBIR made
    assert all(hub.may(owner, "create", t) for t in ("Document", "Template", "Agency"))
    assert hub.track.verify()["ok"]


def test_a_group_of_another_kind_than_the_module_needs_is_refused(hub):  # noqa: F811
    hub.db.roles.insert({"_id": "sbir-lead", "id": "sbir-lead", "name": "Leads", "description": "", "module": "", "people_only": 0, "agents_only": 0,
                         "made_by": "olivia-owner"})
    _install(hub, "dms")
    with pytest.raises(Invalid, match="another kind"):
        _install(hub, "sbir")
