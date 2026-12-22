"""``scripts/laptop-dms-load.py`` loads a folder of files as approved, in-force controlled documents into any organization:
it holds no data and no longer asks that the organization was set up as a demo. It needs two different people who may
write (a keeper in the document-author group, an approver in the document-controller group)."""

import importlib.util
from pathlib import Path

import pytest

import station

from nova import cli
from nova.hub import Hub

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "laptop-dms-load.py"


@pytest.fixture
def loader():
    spec = importlib.util.spec_from_file_location("laptop_dms_load", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def organization(tmp_path, monkeypatch):
    """An organization that is not a demo: set up by ``nova init --owner``, with two people added who may write."""
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    monkeypatch.delenv("NOVA_ANCHORS", raising=False)
    state = tmp_path / "state"
    cli.main(["--state", str(state), "init", "--overlay", str(station.OVERLAY), "--owner", "Olivia Owner"])
    hub = Hub(state)
    for mid, groups in (("kay", ["document-author"]), ("ced", ["document-controller"]), ("ruth", ["station-member"])):
        hub._create_member({"id": "test", "kind": "installer"}, {"id": mid, "kind": "person", "name": mid.title(), "roles": groups})
    assert hub.is_demo() is False
    return state, hub


def folder_of_files(tmp_path, hub):
    folder = tmp_path / "files" / "Quality"
    folder.mkdir(parents=True)
    (folder / "Handbook.docx").write_bytes(
        next(m.module for m in hub.pack.modules if m.id == "dms").lib.word_write.document("A handbook.\n\nSecond paragraph."))
    return tmp_path / "files"


def test_the_loader_files_and_approves_documents_in_an_organization_that_is_not_a_demo(loader, organization, tmp_path, capsys):
    state, hub = organization
    folder = folder_of_files(tmp_path, hub)
    code = loader.main([str(folder), "--keeper", "kay", "--approver", "ced", "--state", str(state), "--no-warm"])
    assert code == 0, capsys.readouterr()
    hub = Hub(state)
    (doc,) = hub.records.search("Document", limit=None)
    assert doc["title"] == "Handbook" and doc["status"] == "released" and doc["keeper"] == "kay"
    assert {s["name"] for s in hub.records.search("DocumentSpace", limit=None)} == {"Loaded documents"}
    assert "from the folder" in doc["change_summary"].lower()
    assert "demo" not in doc["change_summary"].lower()
    code = loader.main([str(folder), "--keeper", "kay", "--approver", "ced", "--state", str(state), "--no-warm"])   # idempotent
    assert code == 0 and len(Hub(state).records.search("Document", limit=None)) == 1


def test_the_loader_refuses_people_who_are_not_allowed_to_write(loader, organization, tmp_path):
    state, hub = organization
    folder = folder_of_files(tmp_path, hub)
    with pytest.raises(SystemExit) as exc:
        loader.main([str(folder), "--keeper", "ruth", "--approver", "ced", "--state", str(state), "--no-warm"])
    assert "ruth" in str(exc.value) and "document-author" in str(exc.value)
    with pytest.raises(SystemExit) as exc:
        loader.main([str(folder), "--keeper", "kay", "--approver", "kay", "--state", str(state), "--no-warm"])
    assert "two different people" in str(exc.value)
    assert Hub(state).records.search("Document", limit=None) == []
