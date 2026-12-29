"""The throwaway MongoDB (tests/auth_mongo.py) leaves nothing behind on the machine."""

import pytest
import json

from auth_mongo import auth_mongo, docker

pytestmark = pytest.mark.integration   # docker


def test_the_throwaway_server_takes_its_volumes_with_it():
    with auth_mongo() as server:
        mounts = json.loads(docker("inspect", "-f", "{{json .Mounts}}", server.name).stdout)
        volumes = [m["Name"] for m in mounts if m["Type"] == "volume"]
        assert volumes  # the image declares them (/data/db, /data/configdb)
    assert docker("inspect", server.name, check=False).returncode != 0
    assert [v for v in volumes if docker("volume", "inspect", v, check=False).returncode == 0] == []
