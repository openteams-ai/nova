"""A throwaway MongoDB with auth on, for the tests of what a database user may and may not do.

The test MongoDB (``scripts/test-mongo.sh``) runs without auth and so cannot show that. ``auth_mongo()`` starts a
``mongo:7.0`` container with a keyfile and a one-member replica set on a free port of 127.0.0.1, makes a root user, and
gives the caller ``shell(script, root=True)`` to make the roles and users a test needs. The caller skips where docker or
the image is not there (``need_docker()``)."""

from __future__ import annotations

import contextlib
import secrets
import shutil
import socket
import subprocess
import time

import pytest

IMAGE = "mongo:7.0"
ROOT_PASSWORD = "rootpw"


def docker(*args, check=True, timeout=120):
    return subprocess.run(["docker", *args], capture_output=True, text=True, check=check, timeout=timeout)


def need_docker() -> None:
    if not shutil.which("docker") or docker("image", "inspect", IMAGE, check=False).returncode:
        pytest.skip(f"needs docker and the {IMAGE} image")


class AuthMongo:
    def __init__(self, name: str, port: int):
        self.name, self.port = name, port

    def shell(self, script: str, *, root: bool = False, tries: int = 30) -> str:
        cmd = ["exec", self.name, "mongosh", "--quiet"] + (
            ["-u", "root", "-p", ROOT_PASSWORD, "--authenticationDatabase", "admin"] if root else []) + ["--eval", script]
        for _ in range(tries):
            got = docker(*cmd, check=False)
            if got.returncode == 0:
                return got.stdout
            time.sleep(1)
        raise AssertionError(f"mongosh did not run: {got.stderr[-300:]}")

    def url(self, user: str, password: str, database: str = "", query: str = "directConnection=true") -> str:
        return f"mongodb://{user}:{password}@127.0.0.1:{self.port}/{database}?{query}"


@contextlib.contextmanager
def auth_mongo():
    """A MongoDB with auth and a replica set (``rs0``), one root user (``root``, ``ROOT_PASSWORD``)."""
    need_docker()
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    name = f"nova-auth-mongo-{secrets.token_hex(3)}"
    try:
        # as many open files as the test MongoDB has (scripts/test-mongo.sh): each organization made is hundreds
        docker("run", "-d", "--name", name, "-p", f"127.0.0.1:{port}:27017", "--ulimit", "nofile=1048576:1048576",
               "--entrypoint", "bash", IMAGE, "-c",
               "openssl rand -base64 756 > /tmp/kf; chown mongodb:mongodb /tmp/kf; chmod 400 /tmp/kf; "
               "exec docker-entrypoint.sh mongod --replSet rs0 --keyFile /tmp/kf --bind_ip 0.0.0.0")
        server = AuthMongo(name, port)
        server.shell('rs.initiate({_id:"rs0",members:[{_id:0,host:"127.0.0.1:27017"}]})')
        server.shell('db=db.getSiblingDB("admin"); '
                     'for (let i = 0; i < 60 && !db.hello().isWritablePrimary; i++) sleep(500); '
                     f'db.createUser({{user:"root",pwd:"{ROOT_PASSWORD}",roles:["root"]}})')
        yield server
    finally:
        docker("rm", "-f", "-v", name, check=False)  # -v: the image's own volumes (its data) go with it
