#!/usr/bin/env python3
"""The laptop Mongo's users (docs/tapas-laptop.md), made as root and safe to run again.

    laptop-mongo-users.py check|users|verify|reset|names <config dir> <host:port>

Passwords are read from 0600 files in the config dir and never printed. The demo's database is `nova` unless the config
dir's `database` file names another (``laptop-data.sh db``); its anchors are then in `<name>_anchors`. The users keep
their rights on every demo database named so far (`databases`), so switching back finds the old demo as it was.
  nova          readWrite on each demo database                  (NOVA_DATABASE)
  nova_anchors  find + insert only on each one's anchors          (NOVA_ANCHORS)
  nova_backup   the built-in `backup` role                       (NOVA_BACKUP_DATABASE)
  root          for the laptop's own restores and admin
"""
import sys
from pathlib import Path

import pymongo
from pymongo.errors import OperationFailure, PyMongoError

ANCHOR_ROLE = "novaAnchorsAppendOnly"


def secret(conf: Path, name: str) -> str:
    return (conf / f"{name}.secret").read_text().strip()


def client(conf: Path, hostport: str, user: str, name: str) -> pymongo.MongoClient:
    return pymongo.MongoClient(
        host=hostport.split(":")[0], port=int(hostport.split(":")[1]), username=user, password=secret(conf, name),
        authSource="admin", directConnection=True, serverSelectionTimeoutMS=4000)


def upsert_user(admin, name, pwd, roles):
    if admin.system.users.find_one({"user": name, "db": "admin"}):
        admin.command("updateUser", name, pwd=pwd, roles=roles)
    else:
        admin.command("createUser", name, pwd=pwd, roles=roles)


def anchors_of(db: str) -> str:
    return "nova_anchors" if db == "nova" else f"{db}_anchors"


def database(conf: Path) -> str:
    """The demo database the laptop's Nova uses now: `nova` unless the `database` file names another."""
    f = conf / "database"
    return f.read_text().strip() if f.exists() else "nova"


def databases(conf: Path) -> list[str]:
    """Every demo database named so far, the current one last (the users keep their rights on each)."""
    f = conf / "databases"
    seen = [n for n in (f.read_text().split() if f.exists() else []) if n]
    return [n for n in dict.fromkeys(["nova", *seen]) if n != database(conf)] + [database(conf)]


def make_users(conf: Path, hostport: str) -> None:
    c = client(conf, hostport, "root", "mongo-root")
    admin = c["admin"]
    dbs = databases(conf)
    privileges = [{"resource": {"db": anchors_of(d), "collection": "anchors"}, "actions": ["find", "insert"]} for d in dbs]
    if admin.system.roles.find_one({"role": ANCHOR_ROLE, "db": "admin"}):
        admin.command("updateRole", ANCHOR_ROLE, privileges=privileges, roles=[])
    else:
        admin.command("createRole", ANCHOR_ROLE, privileges=privileges, roles=[])
    # the collection is made as root: the anchors user may not create one
    for d in dbs:
        if "anchors" not in c[anchors_of(d)].list_collection_names():
            c[anchors_of(d)].create_collection("anchors")
    upsert_user(admin, "nova", secret(conf, "mongo-nova"), [{"role": "readWrite", "db": d} for d in dbs])
    upsert_user(admin, "nova_anchors", secret(conf, "mongo-anchors"), [{"role": ANCHOR_ROLE, "db": "admin"}])
    upsert_user(admin, "nova_backup", secret(conf, "mongo-backup"), [{"role": "backup", "db": "admin"}])
    print(f"mongo users: nova, nova_anchors, nova_backup, root (demo database {database(conf)})")


def verify(conf: Path, hostport: str) -> bool:
    ok = True
    db = database(conf)
    adb = anchors_of(db)

    def expect(label, fn, fails):
        nonlocal ok
        try:
            fn()
            got = False
        except OperationFailure:
            got = True
        except PyMongoError as e:
            print(f"mongo {label}: {type(e).__name__}")
            ok = False
            return
        if got != fails:
            ok = False
        print(f"mongo {label}: {'ok' if got == fails else 'WRONG'}")

    try:
        pymongo.MongoClient(host=hostport.split(":")[0], port=int(hostport.split(":")[1]), directConnection=True,
                            serverSelectionTimeoutMS=4000).list_database_names()
        print("mongo unauthenticated: WRONG (allowed)")
        ok = False
    except OperationFailure:
        print("mongo unauthenticated: refused")
    a = client(conf, hostport, "nova", "mongo-nova")
    expect("nova writes nova", lambda: a[db]["_probe"].insert_one({"x": 1}), fails=False)
    a[db]["_probe"].drop()
    expect("nova writes anchors", lambda: a[adb]["anchors"].insert_one({"x": 1}), fails=True)
    b = client(conf, hostport, "nova_anchors", "mongo-anchors")
    expect("anchors insert", lambda: b[adb]["anchors"].insert_one({"probe": True}), fails=False)
    expect("anchors find", lambda: b[adb]["anchors"].find_one(), fails=False)
    expect("anchors delete", lambda: b[adb]["anchors"].delete_many({"probe": True}), fails=True)
    expect("anchors update", lambda: b[adb]["anchors"].update_many({}, {"$set": {"x": 1}}), fails=True)
    expect("anchors drop", lambda: b[adb].drop_collection("anchors"), fails=True)
    expect("anchors writes nova", lambda: b[db]["x"].insert_one({}), fails=True)
    k = client(conf, hostport, "nova_backup", "mongo-backup")
    expect("backup reads", lambda: list(k[adb]["anchors"].find().limit(1)), fails=False)
    expect("backup writes", lambda: k[db]["x"].insert_one({}), fails=True)
    r = client(conf, hostport, "root", "mongo-root")
    r[adb]["anchors"].delete_many({"probe": True})  # tidy up the probe row (root only)
    return ok


def reset_demo(conf: Path, hostport: str) -> None:
    """Drop Nova's database and its anchors (root only), and make the anchors collection again. The users stay."""
    c = client(conf, hostport, "root", "mongo-root")
    db = database(conf)
    adb = anchors_of(db)
    c.drop_database(db)
    c.drop_database(adb)
    c[adb].create_collection("anchors")
    print(f"dropped databases {db} and {adb}; the users and the replica set stay")


def main() -> int:
    cmd, conf, hostport = sys.argv[1], Path(sys.argv[2]), sys.argv[3]
    if cmd == "check":  # root can sign in
        client(conf, hostport, "root", "mongo-root").admin.command("ping")
        client(conf, hostport, "root", "mongo-root").admin.command("usersInfo", 1)
        return 0
    if cmd == "users":
        make_users(conf, hostport)
        return 0
    if cmd == "reset":
        reset_demo(conf, hostport)
        return 0
    if cmd == "verify":
        return 0 if verify(conf, hostport) else 1
    if cmd == "names":  # the demo database and its anchors, for laptop-data.sh
        print(database(conf), anchors_of(database(conf)))
        return 0
    if cmd == "exists":  # whether the database named after it holds anything yet
        return 0 if client(conf, hostport, "root", "mongo-root")[sys.argv[4]].list_collection_names() else 1
    return 2


if __name__ == "__main__":
    sys.exit(main())
