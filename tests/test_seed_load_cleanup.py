"""A seed load that fails leaves the database empty, as MongoDB's ``readWrite`` role, which may not drop a database,
and nothing more (the app's own user): checked against a real MongoDB with auth on."""

import pymongo
import pytest

from auth_mongo import auth_mongo
from conftest import workshop_overlay
from nova import cli
from nova import seed as seedmod
from nova.hub import Hub
from test_seed import SECRET_TWO, seeded  # noqa: F401
from oldhub import pinned

pytestmark = pytest.mark.integration   # docker

QUERY = "authSource=admin&replicaSet=rs0&directConnection=true"


@pytest.fixture(scope="module")
def server():
    with auth_mongo() as s:
        s.shell('db.getSiblingDB("admin").createUser({user:"app",pwd:"apppw",'
                'roles:[{role:"readWrite",db:"novaload"}]})', root=True)
        yield s


@pytest.fixture
def app(server, seeded, monkeypatch, tmp_path):  # noqa: F811  (the seed is made first, on the test database)
    """The app user's own view of its database, with Nova pointed at it under the second secret. Emptied after."""
    url = server.url("app", "apppw", "novaload", QUERY)
    monkeypatch.setenv("NOVA_DATABASE", url)
    monkeypatch.setenv("NOVA_DATABASE_NAME", "novaload")
    monkeypatch.setenv("NOVA_SECRET", SECRET_TWO)
    client = pymongo.MongoClient(url, serverSelectionTimeoutMS=5000)
    yield client["novaload"]
    for name in client["novaload"].list_collection_names():
        client["novaload"].drop_collection(name)
    client.close()


def _left(db) -> list:
    """What is left but ``locks``, which holds no mark of a load."""
    assert not db["locks"].find_one({"_id": "seed-load"})
    return [n for n in db.list_collection_names() if not n.startswith("system.") and n != "locks"]


def _load(how, seeded, state):  # noqa: F811
    if how == "load":
        cli.main(["--state", str(state), "seed", "load", str(seeded["seed"]), *pinned(seeded["seed"])])
    else:
        cli.main(["--state", str(state), "init", "--overlay", workshop_overlay(), "--seed", str(seeded["seed"])])


def _stop(*a, **k):
    raise RuntimeError("stopped here")


def _not_verified(self, *a, **k):
    return {"ok": False, "events": 1, "problems": ["made to fail"], "head": {"seq": 1, "hash": "0" * 64}}


@pytest.mark.parametrize("how", ["load", "init"])
@pytest.mark.parametrize("where", ["loading", "opening", "verifying"])
def test_a_load_that_fails_leaves_the_database_empty_and_can_be_run_again(
        app, seeded, tmp_path, monkeypatch, capsys, how, where):  # noqa: F811
    with pytest.raises(pymongo.errors.OperationFailure) as refused:  # what the app user may not do
        app.client.drop_database("novaload")
    assert refused.value.code == 13
    state = tmp_path / "state-app"
    with monkeypatch.context() as broken:
        if where == "loading":
            broken.setattr(seedmod, "resign", _stop)
        elif where == "opening":
            broken.setattr(cli, "build_hub", _stop)
        else:
            broken.setattr(Hub, "verify", _not_verified)
        with pytest.raises(SystemExit if where == "verifying" else RuntimeError):
            _load(how, seeded, state)
    said = capsys.readouterr()
    assert "seeded the database" not in said.out and "novaload is empty again" in said.err
    assert _left(app) == []
    _load(how, seeded, state)  # the same state folder: nothing the failed load anchored is in the way
    assert "track verifies" in capsys.readouterr().out


def test_anchors_that_were_there_before_a_failed_load_are_left_as_they_are(
        app, seeded, tmp_path, capsys):  # noqa: F811
    state = tmp_path / "state-app"
    state.mkdir()
    kept = next(p for p in seeded["state"].iterdir() if "anchors" in p.name)
    (state / kept.name).write_bytes(kept.read_bytes())
    with pytest.raises(SystemExit):
        _load("load", seeded, state)
    said = capsys.readouterr()
    assert "does NOT verify" in said.err and "move them aside" in said.out
    assert _left(app) == []
    assert [p.name for p in state.iterdir() if "anchors" in p.name] == [kept.name]
    assert (state / kept.name).read_bytes().startswith(kept.read_bytes())
