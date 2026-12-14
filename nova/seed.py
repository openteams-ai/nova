"""A seed: a hub's whole state saved as data, to start a new hub from.

``nova seed save <dir>`` writes what ``nova backup`` writes (every collection as JSON Lines and every stored file, from
one snapshot), without the anchors, and a ``manifest.json``: the core's data contract, each module's, connector's and
the overlay's id, version and digest as they were put into force, when it was saved, and a digest of the seed's
contents. ``nova seed save --hdf5 <file>`` writes the same contents as one HDF5 file (``seed_h5.py``), with the same
digest. ``nova seed load <dir or file>`` puts a seed into a new, empty database.

A seed never carries a secret, and the track is sealed with the hub's. So a load **re-signs the track** under the new
hub's secret: every event keeps its content and its hash (the chain is the seed's own) and gets a new seal and, where it
is an electronic signature, a new signature over the same words. Before that each event's chain and content hash are
checked, so a seed whose events were changed after they were recorded is refused rather than sealed. Then one event
says the track was seeded, from which seed and with what versions, and the track is anchored afresh.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
from pathlib import Path

from . import cli
from . import pack as packmod
from .contract import CORE_CONTRACT
from .track import GENESIS, Track, hub_secret, with_older

SEED_FORMAT = "nova-seed/1"
MANIFEST = "manifest.json"
HUB = {"id": "hub", "kind": "automation", "name": "Nova"}


def _core_key(version: str) -> tuple:
    return tuple(int(x) for x in str(version).split("."))


def digest_of(parts) -> str:
    """One digest over (place, sha256 of its bytes) pairs, places as a directory seed names them, in the order a
    directory's paths sort (part by part). Every form of a seed uses it, so the same contents have the same digest."""
    h = hashlib.sha256()
    for place, sha in sorted(parts, key=lambda p: p[0].split("/")):
        h.update(f"{place}\0{sha}\n".encode())
    return h.hexdigest()


def contents_digest(src: Path) -> str:
    """One digest over every file of the seed but its manifest: each file's place and the digest of its bytes."""
    def parts():
        for p in src.rglob("*"):
            if p.is_file() and p.relative_to(src).as_posix() != MANIFEST:
                with open(p, "rb") as fh:
                    yield p.relative_to(src).as_posix(), hashlib.file_digest(fh, "sha256").hexdigest()
    return digest_of(parts())


class _Directory(cli._DirSource):
    """A directory seed, to be read: ``_DirSource`` with its manifest and digest. ``seed_h5.Source`` has the same
    methods for a single file."""

    def manifest_text(self) -> str:
        if not (self.src / MANIFEST).exists():
            raise SystemExit(f"there is no seed in {self.src}/ (no {MANIFEST}); `nova seed save` makes one")
        return (self.src / MANIFEST).read_text()

    def digest(self) -> str:
        return contents_digest(self.src)

    def stated_digest(self) -> str | None:
        """What the seed says its digest is, beside the manifest's: a directory says it nowhere else."""
        return None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def source(src: Path):
    """The seed at ``src``, open to be read: an HDF5 file (known by its first bytes), else a directory."""
    from . import seed_h5
    if seed_h5.is_hdf5(src):
        return seed_h5.Source(src)
    if src.is_file():
        raise SystemExit(f"{src} is not a seed: a seed is a directory, or an HDF5 file `nova seed save --hdf5` made")
    return _Directory(src)


def said(src: Path) -> str:
    """The seed as a message names it: a directory with its slash, a file without."""
    return f"{src}" if src.is_file() else f"{src}/"


def _put_in_force(store) -> dict:
    """What was put into force, from the track's events: ``{"overlay": {...}, "modules": {...}, "connectors": {...}}``,
    each with its version and digest. Read only: the seed is saved by a user that may hold no secret, so it reads the
    events as written (the load checks the chain, and seals them itself)."""
    def latest(kinds):
        """The data of the newest event of each subject among these kinds."""
        out = {}
        for ev in store.events.find({"action": {"$in": list(kinds)}}, sort="seq"):
            out[ev["subject"]] = ev["data"]
        return out

    def part(d):
        return {"version": d.get("version"), "digest": d.get("digest")}
    org = list(latest(with_older("organization.installed", "organization.upgraded")).values())[-1:]
    modules, connectors = latest(["module.installed", "module.upgraded"]), latest(["connector.installed",
                                                                                   "connector.upgraded"])
    return {"overlay": {"id": org[0].get("pack"), **part(org[0])} if org else {},
            "modules": {m: part(modules[f"module:{m}"]) for m in store.get_setting("modules", []) or []
                        if f"module:{m}" in modules},
            "connectors": {c: part(connectors[f"connector:{c}"]) for c in store.get_setting("connectors", []) or []
                           if f"connector:{c}" in connectors}}


def save(dest: Path, hdf5: bool = False) -> dict:
    """Write a seed of this hub's database into ``dest`` (a new, empty directory; with ``hdf5``, a new file); returns
    its manifest."""
    from .db import utcnow
    if hdf5:
        if dest.exists():
            raise SystemExit(f"{dest} is there already; save a seed into a new file")
    elif dest.exists() and any(dest.iterdir()):
        raise SystemExit(f"{dest}/ is not empty; save a seed into a new directory")
    with cli.database(read_only=True) as store:
        if not cli._has_hub(store):
            raise SystemExit(f"there is no organization in the database {store.name}")
        if hdf5:
            from . import seed_h5
            sink = seed_h5.Sink(dest)
        else:
            sink = cli._DirSink(dest)
        try:
            dumped = cli._dump_to(store, sink)
            force = _put_in_force(store)
            dumped.pop("database", None)
            dumped.pop("at", None)
            manifest = {"format": SEED_FORMAT, "core": CORE_CONTRACT, **force, "saved_at": utcnow(),
                        "head": dumped["head"], "collections": dumped["collections"], "files": dumped["files"],
                        "digest": sink.digest() if hdf5 else contents_digest(dest)}
            text = json.dumps(manifest, indent=2)
            if hdf5:
                sink.finish(text, manifest["digest"])
            else:
                (dest / MANIFEST).write_text(text)
        except BaseException:
            if hdf5:
                sink.abort()  # no half-written file is left under any name
            raise
    return manifest


def read(src: Path, overlay: str | None = None) -> dict:
    """The seed's manifest, once it is shown fit to load: the right format, contents that are the ones saved, and made
    by code no newer than this (the core's data contract, each module and the overlay). Refuses, in words, otherwise."""
    with source(src) as seed:
        try:
            manifest = json.loads(seed.manifest_text())
        except ValueError:
            raise SystemExit(f"the manifest of {said(src)} is not readable: the seed is damaged") from None
        if manifest.get("format") != SEED_FORMAT:
            raise SystemExit(f"{said(src)} is not a seed this version of Nova can load (format "
                             f"{manifest.get('format')!r})")
        if seed.digest() != manifest.get("digest") or seed.stated_digest() not in (None, manifest.get("digest")):
            raise SystemExit(f"{said(src)} does not match its manifest's digest: a file of the seed was changed, added "
                             f"or lost, so it is not loaded")
        _not_newer(manifest)
        where = overlay_path(seed, overlay)
    ov = manifest.get("overlay") or {}
    if where is not None and ov.get("version") is not None:
        try:
            disk = packmod.load(where, run_code=False).version
        except (FileNotFoundError, ValueError) as exc:
            raise SystemExit(f"the overlay {where} does not read: {exc}") from None
        if packmod.version_key(disk) < packmod.version_key(ov["version"]):
            raise SystemExit(f"this seed was made on the overlay {ov.get('id')} at version {ov['version']}; the one "
                             f"at {where} is version {disk}: load it with newer code")
    return manifest


def _not_newer(manifest: dict) -> None:
    """Refuse a seed made with a core or a module newer than the code here."""
    try:
        newer = _core_key(manifest.get("core") or "0") > _core_key(CORE_CONTRACT)
    except ValueError:
        raise SystemExit(f"the seed's core version {manifest.get('core')!r} is not a version: it is damaged") from None
    if newer:
        raise SystemExit(f"this seed was made by a newer Nova (data contract {manifest['core']}; this one keeps "
                         f"{CORE_CONTRACT}): load it with that Nova or a later one")
    for mid, m in (manifest.get("modules") or {}).items():
        try:
            disk = packmod.load_module(mid, run_code=False).version
        except (FileNotFoundError, ValueError) as exc:
            raise SystemExit(f"the seed was made with the {mid} module and it is not here to run: {exc}") from None
        if packmod.version_key(disk) < packmod.version_key(m.get("version") or "0"):
            raise SystemExit(f"this seed was made with the {mid} module at version {m['version']}; this Nova has "
                             f"version {disk}: load it with newer code")


def overlay_path(seed, overlay: str | None) -> str | None:
    """The overlay to load the seed on: the one named, else the one the seed's own settings point at (or, where that
    place is gone, one of that name in the overlays directories). None where none is found."""
    if overlay:
        return cli._resolve_overlay(overlay)
    from bson import json_util
    try:
        for line in seed.lines("settings"):
            doc = json_util.loads(line, json_options=cli._json_options()) if line.strip() else {}
            if doc.get("_id") == "pack" and isinstance(doc.get("value"), str):
                stored = Path(doc["value"])
                if stored.is_dir():
                    return str(stored)
                return str(packmod.find(stored.name))
    except (OSError, FileNotFoundError, ValueError):
        return None
    return None


def resign(store, secret: str) -> int:
    """Seal every event of the track under ``secret`` (``mac``, and the signature of a signed event), in order, keeping
    each one's content and hash. An event whose chain or content hash does not hold is not sealed: the seed was
    changed after it was recorded. Returns how many events there are."""
    from pymongo import UpdateOne
    track, prev, n, ops = Track(store, secret), GENESIS, 0, []
    raw = store.db["events"]
    for row in track.rows_after(0):
        body = {"at": row["at"], "actor": row["actor"], "actor_kind": row["actor_kind"], "action": row["action"],
                "subject": row["subject"], "run_id": row["run_id"], "cause": row["cause"], "data": row["data"],
                "prev": row["prev"]}
        if row["prev"] != prev:
            raise SystemExit(f"the seed's event {row['seq']} does not follow the event before it: the seed was "
                             f"changed after it was recorded, so it is not loaded")
        if track._hash(body) != row["hash"]:
            raise SystemExit(f"the seed's event {row['seq']} was changed after it was recorded, so it is not loaded")
        sets = {"mac": track.seal(row["hash"])}
        if row["signature"]:
            signed = (row["data"] or {}).get("signed")
            if signed is None:
                raise SystemExit(f"the seed's event {row['seq']} has a signature and nothing it signed: it is damaged")
            sets["signature"] = track.sign({**signed, "by": row["actor"], "at": row["at"], "event_hash": row["hash"]})
        ops.append(UpdateOne({"_id": row["_id"]}, {"$set": sets}))
        prev, n = row["hash"], n + 1
        if len(ops) >= 500:
            raw.bulk_write(ops, ordered=True)
            ops = []
    if ops:
        raw.bulk_write(ops, ordered=True)
    return n


def load(args, src: Path, manifest: dict, overlay: str | None = None) -> dict:
    """Load a seed (already read) into this database, which must be empty; seal its track, record where it came from,
    anchor it, open the hub (the upgrades Nova runs as it opens run) and verify. Returns the verified result. A load
    that fails anywhere after writing began, a track that does not verify included, leaves the database empty again."""
    sd = cli.state_dir(args)
    with source(src) as seed:
        where = overlay_path(seed, overlay)
    if where is None:
        raise SystemExit("the overlay this seed was made on is not found here: name it with --overlay <path or name>")
    sd.mkdir(parents=True, exist_ok=True)
    secret = hub_secret(sd)  # made here (state/.secret) when there is none: the seed never carries one
    with cli.database() as store:
        if not cli._is_empty(store):
            raise SystemExit(f"the database {store.name} is not empty: a seed is loaded only into a new, empty "
                             f"database (name another with --database)")
        name = store.name
        track = Track(store, secret, cli._anchor_store(sd))
        stale = bool(track.anchors) and track.has_anchors()  # anchors of a track this database does not have
    try:
        with cli.database() as store:
            with source(src) as seed:
                cli._load_from(store, seed, manifest)
            resign(store, secret)
            store.del_setting("track_verified")  # sealed by the old secret: a result this hub did not write
            store.set_setting("pack", where)
            store.set_setting("overlay", where)
            Track(store, secret, cli._anchor_store(sd)).append(
                HUB, "track.seeded", "track",
                data={"seed": manifest["digest"], "saved_at": manifest.get("saved_at"), "core": manifest["core"],
                      "loaded_with_core": CORE_CONTRACT, "events": manifest["head"]["seq"],
                      "overlay": manifest.get("overlay"), "modules": manifest.get("modules"),
                      "connectors": manifest.get("connectors")})
        hub = cli.build_hub(args)  # the upgrades Nova runs as it opens (names, a pack's UPGRADES, sweeps) run now
        hub.track.anchor()
        v = hub.verify()
        if stale:
            print(f"warning: {hub.track.anchors} holds anchors of a track this database did not have, so the track "
                  f"here will not verify against them: use a state folder of its own, or move them aside.")
        if not v["ok"]:
            print(f"the track does NOT verify ({v['events']} events):", file=sys.stderr)
            for p in v["problems"]:
                print("  -", p, file=sys.stderr)
            raise SystemExit(1)
    except BaseException:
        _empty_again(sd, stale)
        raise
    print(f"seeded the database {name} from {said(src)} (seed {manifest['digest'][:12]}): the track's "
          f"{manifest['head']['seq']} events are sealed under this hub's secret, and one more says so.")
    _say_upgrades(hub, manifest)
    print(f"track verifies: {v['events']} events; head {v['head']['seq']} {v['head']['hash'][:16]}")
    return v


def _empty_again(sd: Path, stale: bool) -> None:
    """After a load that failed: the database, empty when it began, has its collections dropped, so no half-loaded seed
    is left behind. Collections and not the database, which Nova's own user (MongoDB's ``readWrite``) may not drop.
    Anchors this load wrote are set aside first, or the next load would not verify against them; where there were
    anchors before it (``stale``) they are left as they are. A failure here is said, and the load's own is raised."""
    try:
        with cli.database(read_only=True) as store:  # opened with no index made: that would make collections again
            try:
                if not stale:
                    cli._set_aside_anchors(store, sd)
            finally:
                for name in store.db.list_collection_names():
                    if not name.startswith("system."):
                        store.db.drop_collection(name)
                print(f"the database {store.name} is empty again.", file=sys.stderr)
    except Exception as exc:  # noqa: BLE001
        print(f"warning: the half-loaded database could not be cleared ({exc}): drop its collections before loading "
              f"again.", file=sys.stderr)


def _say_upgrades(hub, manifest: dict) -> None:
    """Where the code here is newer than the seed's: the core's upgrades have run (as they do whenever Nova opens); a
    module's or the overlay's new version waits for a policy owner and a second to review it, as ever."""
    if _core_key(manifest["core"]) < _core_key(CORE_CONTRACT):
        print(f"the seed was made by core {manifest['core']} and this is {CORE_CONTRACT}: the upgrades Nova runs as "
              f"it opens have run.")
    for mid, m in (manifest.get("modules") or {}).items():
        disk = packmod.load_module(mid, run_code=False).version
        if packmod.version_key(disk) > packmod.version_key(m.get("version") or "0"):
            print(f"the {mid} module here is version {disk}, the seed's is {m['version']}: a policy owner puts it in "
                  f"force with `nova module upgrade {mid} --as <policy owner>` after another reviews it.")
    ov = manifest.get("overlay") or {}
    if hub.pack and ov.get("version") is not None and packmod.version_key(hub.pack.version) > packmod.version_key(ov["version"]):
        print(f"the overlay here is version {hub.pack.version}, the seed's is {ov['version']}: `nova overlay upgrade "
              f"--as <policy owner>` puts it in force after another reviews it.")


def cmd_seed_save(args):
    dest = Path(args.dest)
    manifest = save(dest, args.hdf5)
    print(f"saved a seed to {said(dest)}: the track up to event {manifest['head']['seq']}, "
          f"{sum(manifest['collections'].values())} documents and {manifest['files']} file(s); seed "
          f"{manifest['digest'][:12]}. No secret and no anchors are in it: a load seals the track under the new "
          f"hub's secret.")


def cmd_seed_load(args):
    src = Path(args.src)
    manifest = read(src, getattr(args, "overlay", None))
    previous = os.environ.get("NOVA_DATABASE_NAME")
    if args.database:
        os.environ["NOVA_DATABASE_NAME"] = args.database
    try:
        load(args, src, manifest, getattr(args, "overlay", None))
    finally:
        if args.database:
            if previous is None:
                os.environ.pop("NOVA_DATABASE_NAME", None)
            else:
                os.environ["NOVA_DATABASE_NAME"] = previous
