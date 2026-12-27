"""Load the seed NOVA_SEED names when the database is empty (scripts/tapas-start.sh, before ``nova init``).

One rule, whether mongod runs in the pod or the database is outside it: the database is looked at first. Only an empty
one is seeded; one that holds anything is left as it is, and nothing is fetched for it.

NOVA_SEED is a path relative to the app's home folder (as the start script was given it, ``argv[2]``; it may be read
only), or ``s3://<bucket>/<key>``, fetched with rclone into ``argv[1]`` (a folder under scratch, removed after a load
that worked). A key that ends in ``/`` is a folder of files; any other names one file. The bucket is reached with the
NOVA_BACKUP_S3_ENDPOINT, _REGION, _PATH_STYLE, _KEY_ID and _SECRET settings. rclone is told them in its environment:
never on a command line, and nothing here prints one.

The seed is loaded by ``nova seed load`` (--sha256 NOVA_SEED_SHA256, when set, so that only that seed is loaded; and
--owner NOVA_SEED_OWNER, when set, which links NOVA_TAPAS_OWNER to that member, so it needs both; or --new-owner, when
NOVA_SEED_NEW_OWNER is 1, which makes NOVA_TAPAS_OWNER a member of their own). It runs on the overlay
the seed carries; only a seed that carries none is run on the one NOVA_OVERLAY names (``nova seed load`` reads it
itself), so a setting left in place never takes the seed's own overlay away. A seed whose overlay holds code is loaded
only with NOVA_SEED_SHA256 set, and the modules it carries run without it only where a publisher this Nova trusts signed
them or they are the image's own. A load that fails leaves the database empty, so the next start tries again.

Exit code: 0 the seed was loaded; 10 the database is not empty, so it was not; anything else, the start must stop (a
database that holds half a load among them).
"""

from __future__ import annotations

import os
import secrets
import shutil
import subprocess
import sys
from pathlib import Path

from nova import cli

SKIPPED = 10
REMOTE = "novaseed"
# what rclone may see of this start's environment, besides the bucket's own settings below: never NOVA_SECRET and the rest
PASSED_ON = ("PATH", "HOME", "TMPDIR", "XDG_CACHE_HOME", "XDG_CONFIG_HOME", "RCLONE_CACHE_DIR", "HTTP_PROXY",
             "HTTPS_PROXY", "NO_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "no_proxy", "all_proxy",
             "SSL_CERT_FILE", "SSL_CERT_DIR")


class Refused(Exception):
    """The words the start stops with."""


def owner_asked(environ) -> list[str]:
    """What ``nova seed load`` is told of the owner, by the settings, or Refused in words where they make no sense."""
    member, new = environ.get("NOVA_SEED_OWNER", ""), environ.get("NOVA_SEED_NEW_OWNER", "").strip()
    if new not in ("", "0", "1"):
        raise Refused("NOVA_SEED_NEW_OWNER is 1 (the owner is a member of their own) or 0")
    asked = [name for name, on in (("NOVA_SEED_OWNER", member), ("NOVA_SEED_NEW_OWNER", new == "1")) if on]
    if len(asked) == 2:
        raise Refused("NOVA_SEED_OWNER and NOVA_SEED_NEW_OWNER are both set: the owner is one of the seed's people, or a "
                      "member of their own, so set one of them")
    if asked and not environ.get("NOVA_TAPAS_OWNER", "").strip():
        raise Refused(f"{asked[0]} is set and NOVA_TAPAS_OWNER is not: there is no Tapas name to "
                      f"{'link to that member' if member else 'know the owner by'}, so set both or neither")
    return [f"--owner={member}"] if member else ["--new-owner"] if asked else []


def say(words: str) -> None:
    print(f"nova start: {words}", flush=True)


def check_name(spec: str) -> None:
    """NOVA_SEED's shape, before anything is read or fetched."""
    if spec.startswith("s3://"):
        bucket, slash, _ = spec[len("s3://"):].partition("/")
        if not bucket or not slash:
            raise Refused(f"NOVA_SEED={spec}: write it s3://<bucket>/<key>, or s3://<bucket>/<folder>/")
    elif "://" in spec or spec.startswith("/") or ".." in spec.split("/"):
        raise Refused(f"NOVA_SEED={spec}: it is a path inside the app's home folder (not absolute, no ..), or "
                      f"s3://<bucket>/<key>")


def rclone_env(environ) -> dict[str, str]:
    """The environment rclone gets: the bucket as a remote of its own, made of environment variables."""
    key_id, secret = environ.get("NOVA_BACKUP_S3_KEY_ID"), environ.get("NOVA_BACKUP_S3_SECRET")
    if not key_id or not secret:
        raise Refused("NOVA_SEED is in a bucket, and NOVA_BACKUP_S3_KEY_ID and NOVA_BACKUP_S3_SECRET are not both set "
                      "(they are Tapas secrets)")
    endpoint = environ.get("NOVA_BACKUP_S3_ENDPOINT", "")
    env = {k: environ[k] for k in PASSED_ON if k in environ}
    remote = {
        "TYPE": "s3",
        "PROVIDER": "Other" if endpoint else "AWS",
        "ACCESS_KEY_ID": key_id,
        "SECRET_ACCESS_KEY": secret,
        "ENDPOINT": endpoint,
        "REGION": environ.get("NOVA_BACKUP_S3_REGION", ""),
        "FORCE_PATH_STYLE": "true" if environ.get("NOVA_BACKUP_S3_PATH_STYLE") == "1" else "false",
    }
    env.update({f"RCLONE_CONFIG_{REMOTE.upper()}_{k}": v for k, v in remote.items() if v})
    env["RCLONE_CONFIG"] = "/dev/null"  # no file: the remote is the variables above
    return env


def fetch(spec: str, into: Path) -> Path:
    """The seed at an s3:// address, downloaded into ``into``: a folder for a key ending in ``/``, else one file, which
    keeps its name."""
    bucket, _, key = spec[len("s3://"):].partition("/")
    folder = not key or key.endswith("/")
    name = key.rstrip("/").rsplit("/", 1)[-1] or "seed"
    if name in (".", ".."):
        raise Refused(f"NOVA_SEED={spec}: the key must end in a name")
    dest = into / name
    env = rclone_env(os.environ)
    into.mkdir(parents=True)
    say(f"fetching the seed {spec}")
    try:
        done = subprocess.run(["rclone", "copy" if folder else "copyto", f"{REMOTE}:{bucket}/{key}", str(dest)], env=env)
    except OSError as exc:
        raise Refused(f"the seed could not be fetched: rclone did not run ({exc.strerror})") from None
    if done.returncode != 0:
        raise Refused(f"the seed could not be fetched from {spec} (rclone ended with {done.returncode}; its words are "
                      f"above)")
    if folder:
        if not dest.is_dir() or not any(dest.iterdir()):
            raise Refused(f"there is no seed at {spec}: the folder is empty or not there")
    elif not dest.is_file():
        raise Refused(f"there is no file at {spec} (a seed that is a folder is named with a / at its end)")
    return dest


def clear(store) -> None:
    """Empty the database, collection by collection: the app's own database user may not drop a database. ``locks``,
    where the writer's lease and a load's mark are, stays."""
    for name in store.db.list_collection_names():
        if not name.startswith("system.") and name != "locks":
            store.db.drop_collection(name)


def load(seed: Path) -> None:
    """``nova seed load``. One that fails empties the database itself; one that was killed leaves its mark, and only then,
    the mark being this start's own, is what it left taken out here. Anything else is never touched."""
    pin = os.environ.get("NOVA_SEED_SHA256")
    command = ["nova", "seed", "load", str(seed)] + (["--sha256", pin] if pin else []) + owner_asked(os.environ)
    token = secrets.token_hex(16)
    done = subprocess.run(command, stderr=subprocess.PIPE, text=True, env={**os.environ, "NOVA_SEED_LOAD_TOKEN": token})
    sys.stderr.write(done.stderr)
    sys.stderr.flush()
    if done.returncode == 0:
        return
    with cli.database() as store:
        if (store.load_mark() or {}).get("token") == token:
            clear(store)
            store.release_load(token)
            say(f"the database {store.name} is emptied of the half-loaded seed: the next start tries again")
    raise Refused(f"`nova seed load` ended with {done.returncode} (its words are above)")


def seed(spec: str, scratch: Path, home: str) -> int:
    check_name(spec)
    shutil.rmtree(scratch, ignore_errors=True)  # what an earlier start left when it failed
    with cli.database(read_only=True) as store:
        if store.load_mark():
            raise Refused(f"{store.unfinished_load()} (On Tapas: see that no other copy of the app is starting, empty "
                          f"the database NOVA_DATABASE names, then start the app again; NOVA_SEED is loaded then.)")
        if not cli._is_empty(store):
            say(f"the database {store.name} is not empty: the seed NOVA_SEED names is skipped (nothing is "
                f"overwritten), and Nova starts on what the database holds")
            return SKIPPED
    owner_asked(os.environ)   # refused before anything is fetched
    if spec.startswith("s3://"):
        source = fetch(spec, scratch)
    else:
        source = Path(home) / spec
        if not home or not source.exists():
            raise Refused(f"there is no seed at {source} (NOVA_SEED={spec}, under the app's home folder)")
    say(f"loading the seed {spec}")
    load(source)
    shutil.rmtree(scratch, ignore_errors=True)
    say("the seed is loaded: `nova init` is not run")
    return 0


def main(argv: list[str]) -> int:
    scratch, home = Path(argv[1]), argv[2]
    try:
        return seed(os.environ["NOVA_SEED"], scratch, home)
    except Refused as why:
        say(str(why))
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
