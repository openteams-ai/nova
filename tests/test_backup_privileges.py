"""``nova backup`` runs as MongoDB's ``backup`` role and nothing more (``NOVA_BACKUP_DATABASE``, docs/tapas.md): checked
against a real MongoDB with auth on, with a user that holds only that role. It reads the database and the anchors
(from the anchors database, as its own user may), makes no index and writes nothing."""

import json

import pymongo
import pytest

from auth_mongo import auth_mongo
from conftest import workshop_overlay
from nova import cli
from nova.hub import Hub

pytestmark = pytest.mark.integration   # docker


@pytest.fixture(scope="module")
def server():
    with auth_mongo() as s:
        s.shell('const a=db.getSiblingDB("nova_anchors"); a.createCollection("anchors"); '
                'a.createRole({role:"anchorsAppend",privileges:[{resource:{db:"nova_anchors",collection:"anchors"},'
                'actions:["find","insert"]}],roles:[]}); '
                'a.createUser({user:"anchors",pwd:"anchorspw",roles:["anchorsAppend"]}); '
                'const n=db.getSiblingDB("admin"); '
                'n.createUser({user:"app",pwd:"apppw",roles:[{role:"readWrite",db:"novabk"}]}); '
                'n.createUser({user:"bk",pwd:"bkpw",roles:[{role:"backup",db:"admin"}]})', root=True)
        yield s


def test_backup_as_the_backup_user_reads_the_database_and_the_anchors_and_writes_nothing(server, tmp_path, monkeypatch):
    q = "authSource=admin&replicaSet=rs0&directConnection=true"
    app = server.url("app", "apppw", "novabk", q)
    backup = server.url("bk", "bkpw", "novabk", q)
    anchors = server.url("anchors", "anchorspw", "nova_anchors")
    state = tmp_path / "state"
    monkeypatch.delenv("NOVA_DATABASE_NAME", raising=False)
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    monkeypatch.setenv("NOVA_ANCHORS", anchors)
    # the app's own user makes the organization
    monkeypatch.setenv("NOVA_DATABASE", app)
    hub = Hub(state, pack=workshop_overlay())
    from builders import workshop
    workshop.build(hub, workshop_overlay())   # with records to back up
    hub.track.anchor()
    head = hub.track.head()["seq"]

    admin = pymongo.MongoClient(app, serverSelectionTimeoutMS=5000)["novabk"]
    before = {c: admin.command("dbHash")["collections"].get(c) for c in admin.list_collection_names()}
    indexes = {c: sorted(i["name"] for i in admin[c].list_indexes()) for c in admin.list_collection_names()}

    # the old way, a full open that makes indexes, is what the backup user may not do
    from nova.db import open_database
    with pytest.raises(pymongo.errors.OperationFailure) as refused:
        monkeypatch.setenv("NOVA_DATABASE", backup)
        open_database()
    assert refused.value.code == 13

    # backup as that user, with the anchors read through their own user
    dest = tmp_path / "backup"
    monkeypatch.setenv("NOVA_DATABASE", backup)
    cli.main(["--state", str(state), "backup", str(dest)])
    manifest = json.loads((dest / "backup.json").read_text())
    assert manifest["head"]["seq"] == head and manifest["anchors"] is True
    assert manifest["collections"]["events"] == head
    assert (dest / "track.anchors").read_text().strip()
    assert len((dest / "track.anchors").read_text().splitlines()) == len(hub.track.anchors.lines())

    # nothing was written or made: the same documents, the same indexes, the same track
    assert {c: admin.command("dbHash")["collections"].get(c) for c in admin.list_collection_names()} == before
    assert {c: sorted(i["name"] for i in admin[c].list_indexes()) for c in admin.list_collection_names()} == indexes
    assert hub.track.head()["seq"] == head
