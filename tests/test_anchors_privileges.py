"""The anchors database's user may only insert and find: checked against a real MongoDB with auth on.

The test MongoDB runs without auth and so cannot show this. A throwaway ``mongo:7.0`` container is started with a
keyfile and a replica set, on a free port of 127.0.0.1, with the collection made by root and a user whose role holds
only ``find`` and ``insert`` on it. The test skips where docker or the image is not there."""

import pymongo
import pytest

from auth_mongo import auth_mongo
from nova.anchors import MongoAnchors

pytestmark = pytest.mark.integration   # docker


@pytest.fixture(scope="module")
def anchors_url():
    with auth_mongo() as server:
        server.shell('const a=db.getSiblingDB("nova_anchors"); a.createCollection("anchors"); '
                     'a.createRole({role:"anchorsAppend",privileges:[{resource:{db:"nova_anchors",'
                     'collection:"anchors"},actions:["find","insert"]}],roles:[]}); '
                     'a.createUser({user:"anchors",pwd:"anchorspw",roles:["anchorsAppend"]})', root=True)
        yield server.url("anchors", "anchorspw", "nova_anchors")


def test_the_insert_and_find_user_appends_reads_and_sets_aside_and_nothing_else(anchors_url):
    a = MongoAnchors(anchors_url)
    assert not a.exists()
    a.append({"seq": 1, "hash": "aa"})
    a.append({"seq": 2, "hash": "bb"})
    assert a.lines() == [{"seq": 1, "hash": "aa"}, {"seq": 2, "hash": "bb"}] and a.exists()
    assert "marker at line 3" in a.set_aside(lambda place: {"aside": "t", "mac": "m"})
    coll = a.collection
    for what in (lambda: coll.update_one({"_id": 1}, {"$set": {"line": {}}}), lambda: coll.delete_one({"_id": 1}),
                 lambda: coll.delete_many({}), lambda: coll.drop(), lambda: coll.create_index("line.seq"),
                 lambda: coll.database.client.drop_database("nova_anchors"),
                 lambda: coll.database.client["nova_other"]["x"].insert_one({"a": 1})):
        with pytest.raises(pymongo.errors.OperationFailure) as refused:
            what()
        assert refused.value.code == 13  # not authorized
    assert len(a.lines()) == 3


def test_a_cut_track_is_detected_by_anchors_only_the_insert_user_can_write(anchors_url, tmp_path, monkeypatch):
    from conftest import workshop_overlay
    from nova.hub import Hub
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    monkeypatch.setenv("NOVA_ANCHORS", anchors_url)
    hub = Hub(tmp_path / "state", pack=workshop_overlay())
    hub.install(workshop_overlay())
    before = len(hub.track.anchors.lines())
    hub.track.anchor()
    head = hub.track.verify()["head"]["seq"]
    assert len(hub.track.anchors.lines()) == before + 1
    hub.db.events.delete({"seq": {"$gt": head - 3}})
    v = hub.track.verify()
    assert not v["ok"] and any("anchored" in p for p in v["problems"])
