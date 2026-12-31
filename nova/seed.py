"""A seed: a hub's whole state saved as data, to start a new hub from.

``nova seed save <dir>`` writes what ``nova backup`` writes (every collection as JSON Lines and every stored file, from
one snapshot), without the anchors, and a ``manifest.json``: the core's data contract, each module's, connector's and
the overlay's id, version and digest as they were put into force, when it was saved, and a digest of the seed's
contents. ``nova seed save --hdf5 <file>`` writes the same contents as one HDF5 file (``seed_h5.py``), with the same
digest. A policy owner downloads such a file, without credentials, from the organization's settings page (``export``).
``nova seed load <dir or file>`` puts a seed into a new, empty database. ``nova seed check`` shows a seed is
whole, and ``nova seed convert`` turns one form into the other, both without a database.

A seed never carries a secret, and the track is sealed with the hub's. So a load **re-signs the track** under the new
hub's secret: every event keeps its content and its hash (the chain is the seed's own) and gets a new seal and, where it
is an electronic signature, a new signature over the same words. Then one event (``seed.loaded``) says from which seed
and with what versions the track was loaded and that its signatures were carried and re-keyed, and the track is anchored
afresh.

The chain, the content hashes and the digest are not keyed: they show a seed is whole and agrees with itself, which
catches damage and careless edits. **Whoever can write a seed can change anything in it, a signer's name included, and
make them agree again**, and a load seals the result as this hub's own. To know a seed is the one that was saved, pin it:
``seed save`` and ``seed check`` print its sha256, and ``seed load --sha256`` refuses any other before reading it.

**A seed carries the organization's overlay** (the copy kept in its database, ``nova/overlay_store.py``), and a load runs
it: no folder of it need be there. A load takes, in this order, the overlay named by ``--overlay``; else the seed's own;
else (a seed that carries none) the one ``NOVA_OVERLAY`` names, or Nova's own of the same name. **A seed's own overlay
with code in it (``scripts/``) is loaded only when the seed is pinned** (``--sha256``, ``NOVA_SEED_SHA256``): the code is
whatever whoever wrote the seed put there, and the pin is what says it is the seed meant.

**A seed carries the modules it runs** (the copies kept in its database, ``nova/module_store.py``), so an organization moves
to a Nova that comes with another version of a module, or without it, and goes on running its own. A copy runs only where
the newest event that names a module's files names this one, its bytes are those, and one of these lets it in: the seed is
pinned; a publisher this Nova trusts signed exactly these files (``module_package.read_kept``); or they are the files that
come with this Nova. Of an unpinned seed no other copy is kept, and of a pinned one only those that are whole and that its
track names. Where a module's copy is not let in, this Nova's own files run if they are what was put into force, else the
module does not run until it is reviewed and upgraded; and a seed with a module that this Nova does not come with, or comes
with at an older version, is refused. That is looked at before anything is written or run, and again in the loaded database
before its track is signed again (``_modules``, ``_let_in``, ``_keep_modules``). A copy that does not read here (it asks for a
core this is not) counts as none, as an overlay that does not read is not run; one that needs a library this Nova does not
have, or was written for a core older than this one still runs, is loaded and does not run, as in a database that is kept
through an update of Nova: people come in, see why, and upgrade it. Connectors are only ever Nova's own.

The people keep the Tapas names they had. Only where a load names an owner (``--owner``) does that change: the owner's
Tapas name on this host is linked to that member, who must be a policy owner and a member admin, every other member's
Tapas name is cleared, and every credential and access request the seed carried is ended (``link_owner``). Or a load makes
the owner a member of their own (``--new-owner``, ``nova/seed_owner.py``): the seed's people are switched off, with their
names on whatever they did, and their open work and the records they keep go to the owner; a seed that has the owner as a
member of their own already is loaded as it is.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import sys
import tempfile
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from . import cli
from . import connectors
from . import definitions
from . import module_package
from . import module_store
from . import org_key
from . import overlay_store
from . import pack as packmod
from . import seed_owner
from . import specifications
from . import type_keys
from .contract import CORE_CONTRACT, TooOldToRun, check_still_runs
from .hub import Hub
from .integrations import tapas
from .store import OWN_LOAD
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

    def unnamed(self, collections: dict, index: list) -> list[str]:
        """What is in the directory that neither the manifest nor the list of files names."""
        named = {MANIFEST, "files/index.json", *(f"{n}.jsonl" for n in collections),
                 *(f"files/{e['file']}" for e in index)}
        found = (p.relative_to(self.src).as_posix() for p in self.src.rglob("*") if p.is_file())
        return sorted(p for p in found if p not in named)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def pin_of(src: Path) -> str:
    """The sha256 that pins a seed: an HDF5 file's own; a directory's over every file's place and bytes, the manifest
    among them. Nothing is parsed to make it."""
    def sha(p: Path) -> str:
        with open(p, "rb") as fh:
            return hashlib.file_digest(fh, "sha256").hexdigest()
    if src.is_file():
        return sha(src)
    return digest_of((p.relative_to(src).as_posix(), sha(p)) for p in src.rglob("*") if p.is_file())


def verify_pin(src: Path, pin: str) -> None:
    """Refuse a seed that is not the one pinned, before any of it is read as a seed."""
    if src.is_dir():
        if bad := cli._irregular(src):
            raise SystemExit(f"{src}/ is not loaded:\n  - " + "\n  - ".join(bad))
    elif not src.is_file():
        raise SystemExit(f"there is no seed at {src}")
    got = pin_of(src)
    if got != pin.strip().lower():
        raise SystemExit(f"{said(src)} is not the seed that was pinned: its sha256 is {got}, not {pin}. It is not loaded.")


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


# What a seed downloaded from the pages never carries: credentials and their hashes, sign-in and setup codes, sessions,
# and the counts kept against guessing them. These collections are written empty.
CREDENTIAL_COLLECTIONS = frozenset({"tokens", "passphrases", "setup_codes", "sessions", "signin_failures",
                                    "portal_codes", "portal_sessions", "portal_counts", "portal_submits"})


# What no seed carries, for it is this server's and not the organization's: when each agent's worker was last seen here, and
# what chats asked that still waits for a yes (nova/chat_asks.py).
SERVER_COLLECTIONS = frozenset({"agent_workers", "chat_asks"})


def without_credentials(name: str, doc: dict) -> dict | None:
    """``doc`` of the collection ``name`` as it may leave in a download, or None: not at all. A member loses the hash
    of their Tapas identity (it is kept again at their next MCP call), a sign-in message its code."""
    from .db import utcnow
    if name in CREDENTIAL_COLLECTIONS:
        return None
    if name == "members" and "tapas_hash" in doc:
        return {k: v for k, v in doc.items() if k != "tapas_hash"}
    if name == "outbox" and doc.get("purpose") == "sign-in":
        unsent = doc.get("status") in ("queued", "sending", "failed")
        return {**doc, "body": "A sign-in code (removed from an export).",
                **({"status": "withdrawn", "done_at": utcnow()} if unsent else {})}
    return doc


def _write(store, dest: Path, hdf5: bool, keep=None) -> dict:
    """The seed of ``store``'s hub written into ``dest``; returns its manifest. ``keep``: ``cli._dump_to``."""
    from .db import utcnow

    def carried(name: str, doc: dict) -> dict | None:
        if name in SERVER_COLLECTIONS or name == "settings" and doc.get("_id") == org_key.SETTING:   # (nor who holds the key here: nova/org_key.py)
            return None
        if name == "settings" and str(doc.get("_id")).startswith(specifications.FORM_DRAFT):   # (nor what a person has typed in a form)
            return None
        return keep(name, doc) if keep else doc
    if hdf5:
        from . import seed_h5
        sink = seed_h5.Sink(dest)
    else:
        sink = cli._DirSink(dest)
    try:
        dumped = cli._dump_to(store, sink, carried)
        manifest = {"format": SEED_FORMAT, "core": CORE_CONTRACT, **_put_in_force(store), "saved_at": utcnow(),
                    "head": dumped["head"], "collections": dumped["collections"], "files": dumped["files"],
                    **({"left_out": "credentials"} if keep else {}),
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


def export_name(hub) -> str:
    """What a downloaded seed is called: the organization and the time in its own zone."""
    plain = unicodedata.normalize("NFKD", hub.organization.get("name") or "").encode("ascii", "ignore").decode()
    slug = re.sub(r"[^a-z0-9]+", "-", plain.lower()).strip("-")[:60] or "organization"
    return f"{slug}-{hub.engine.now():%Y-%m-%d-%H%M}.h5"


def export(hub, member: dict) -> tuple[bytes, str]:
    """The whole state of this serving hub as an HDF5 seed without credentials, for ``member`` to download: the file's
    bytes and its name. Only a person who is a policy owner. Built beside the state from one snapshot, removed once
    read, and recorded on the track after it is made, so the file's own track ends before the record of it and verifies
    where it is loaded."""
    from .hub import Denied, Invalid
    from . import seed_h5
    org = f"organization:{hub.organization.get('id', 'main')}"
    if member.get("kind") != "person":
        hub.track.append(member, "access.denied", org, data={"relation": "policy_owner", "what": "export everything"})
        raise Denied("only a person exports everything")
    hub.require(member, "policy_owner", "organization:main", "export everything")
    try:
        seed_h5._h5py()
    except SystemExit as exc:
        raise Invalid(str(exc)) from None
    state = hub.state_dir
    if state:
        state.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="export-", dir=state) as tmp:
        path = Path(tmp) / "seed.h5"
        manifest = _write(hub.db, path, True, without_credentials)
        data = path.read_bytes()
    name = export_name(hub)
    hub.track.append(member, "organization.exported", org,
                     data={"seed": manifest["digest"], "file": name, "events": manifest["head"]["seq"],
                           "documents": sum(manifest["collections"].values()), "files": manifest["files"]})
    return data, name


def save(dest: Path, hdf5: bool = False) -> dict:
    """Write a seed of this hub's database into ``dest`` (a new, empty directory; with ``hdf5``, a new file); returns
    its manifest."""
    if hdf5:
        if dest.exists():
            raise SystemExit(f"{dest} is there already; save a seed into a new file")
    elif dest.exists() and any(dest.iterdir()):
        raise SystemExit(f"{dest}/ is not empty; save a seed into a new directory")
    with cli.database(read_only=True) as store:
        cli._refuse_half_a_load(store)
        if not cli._has_hub(store):
            raise SystemExit(f"there is no organization in the database {store.name}")
        return _write(store, dest, hdf5)


def _manifest(seed, src: Path) -> dict:
    """The manifest of an open seed, once it reads and names the format this Nova knows."""
    try:
        manifest = json.loads(seed.manifest_text())
    except ValueError:
        raise SystemExit(f"the manifest of {said(src)} is not readable: the seed is damaged") from None
    if manifest.get("format") != SEED_FORMAT:
        raise SystemExit(f"{said(src)} is not a seed this version of Nova can load (format "
                         f"{manifest.get('format')!r})")
    return manifest


def read(src: Path, overlay: str | None = None, pinned: bool = False) -> dict:
    """The seed's manifest, once it is shown fit to load: the right format, contents that are the ones saved, made by a core no
    newer than this one, modules that may run here and an overlay to run them under (``_runs_on``). All of it before anything
    is written or dropped, and before any code a seed carries is run. ``overlay``: the one named (``--overlay``); ``pinned``:
    the seed's sha256 was given and holds. Refuses, in words, otherwise."""
    if src.is_dir():
        cli._refuse_outside(src)
    with source(src) as seed:
        manifest = _manifest(seed, src)
        if seed.digest() != manifest.get("digest") or seed.stated_digest() not in (None, manifest.get("digest")):
            raise SystemExit(f"{said(src)} does not match its manifest's digest: a file of the seed was changed, added "
                             f"or lost, so it is not loaded")
        _not_newer(manifest)
        if problems := _refused_contents(seed, manifest):
            raise SystemExit(f"{said(src)} is not loaded:\n  - " + "\n  - ".join(problems))
        _runs_on(seed, manifest, src, overlay, pinned)
    return manifest


def _runs_on(seed, manifest: dict, src: Path, overlay: str | None, pinned: bool) -> str | None:
    """The folder of the overlay a load of this seed runs, None for the one it carries. Refused, before anything is written,
    where one of its modules (``_let_in``) or that overlay may not run here."""
    told = _told(checked(_held(seed, manifest, "events")))
    own, problem = _seed_overlay(seed, manifest, told)
    if problem:
        raise SystemExit(f"{said(src)} is not loaded: {problem}")
    with tempfile.TemporaryDirectory(prefix="nova-seed-modules-") as tmp:
        at = _let_in(src, _seed_modules(seed, manifest, told, Path(tmp))[0], pinned)
        if own and not overlay:
            _admit(src, own, pinned, at)
            return None
        where = overlay_path(seed, overlay)
        if where is None:
            raise SystemExit("this seed carries no overlay and there is none here by the name of the one it was made on: "
                             "name it with --overlay <path or name> (or NOVA_OVERLAY)")
        try:
            disk = packmod.load(where, run_code=False, modules_at=at).version
        except (FileNotFoundError, ValueError) as exc:
            raise SystemExit(f"the overlay {where} does not read: {exc}") from None
    ov = manifest.get("overlay") or {}
    if ov.get("version") is not None and packmod.version_key(disk) < packmod.version_key(ov["version"]):
        raise SystemExit(f"this seed was made on the overlay {ov.get('id')} at version {ov['version']}; the one "
                         f"at {where} is version {disk}: load it with newer code")
    if own:  # the overlay named takes the place of the seed's own, and a copy of it is kept
        try:
            overlay_store.read_folder(where)
        except overlay_store.Refused as exc:
            raise SystemExit(str(exc)) from None
    return where


def _told(events) -> list[dict]:
    """Of a track's events, in order, those that say what was put into force and which files that is: the overlay's, the
    modules', and what an older digest covered (``*.meaning_noted``)."""
    kinds = set(with_older(*Hub.FILES_EVENTS))
    return [e for e in events if str(e["action"]) in kinds or str(e["subject"]).startswith("module:")
            or str(e["action"]).endswith(".meaning_noted")]


# ------------------------------------------------------------------------------------------------ the overlay it carries
@dataclass
class _Carried:
    """The overlay a seed carries: the copy its track says was in force, checked."""
    folder: str
    files: list                       # [(path, bytes)]
    digest: str

    @property
    def has_code(self) -> bool:
        return any(path.endswith(".py") for path, _ in self.files)


def _kept_overlay(events, setting, find) -> tuple[_Carried | None, str]:
    """The overlay the newest event that names files says was in force, out of ``events`` (the track's, in any order),
    the setting ``overlay_in_force`` and ``find(digest)`` (the kept document): ``(it, "")``; ``(None, "")`` where the
    track names none (saved before the overlay's files were kept); ``(None, what is wrong)`` where the files held are not
    the ones named. The digest is worked out from the files themselves."""
    kinds, newest = set(with_older(*Hub.FILES_EVENTS)), None
    for row in events:
        if row.get("action") in kinds and (newest is None or row["seq"] > newest["seq"]):
            newest = row
    data = (newest or {}).get("data") or {}
    named = data.get("files")
    if not named:
        return None, ""
    body = {k: newest.get(k) for k in ("at", "actor", "actor_kind", "action", "subject", "run_id", "cause", "data", "prev")}
    if Track._hash(body) != newest.get("hash"):
        return None, f"its event {newest['seq']}, which names the overlay, was changed after it was recorded"
    if setting != named:
        return None, "its setting overlay_in_force does not name the overlay its track put into force"
    doc = find(named)
    if doc is None:
        return None, f"it does not hold the overlay its track put into force (files {str(named)[:12]})"
    try:
        folder, files = overlay_store.contents(doc)
    except overlay_store.Refused as exc:
        return None, f"the overlay it holds does not read: {exc}"
    if overlay_store.digest_of(files) != named or folder != data.get("folder"):
        return None, "the overlay it holds is not the one its track put into force"
    return _Carried(folder, files, named), ""


def _seed_overlay(seed, manifest: dict, told: list) -> tuple[_Carried | None, str]:
    """``_kept_overlay`` of an open seed, without a database. ``told``: what its track says (``_told``)."""
    def find(digest):
        return next((d for d in _held(seed, manifest, overlay_store.COLLECTION) if d.get("_id") == digest), None)
    return _kept_overlay(told, _settings(seed).get(overlay_store.IN_FORCE), find)


def _held(seed, manifest: dict, name: str):
    """The documents a seed holds of a collection it may not have."""
    return _rows(seed, name) if name in (manifest.get("collections") or {}) else iter(())


def _admit(src: Path, own: _Carried, pinned: bool, at: dict[str, Path]) -> None:
    """A seed's own overlay, about to be what runs: code in it only from a pinned seed; it reads; and every module and
    connector it names is Nova's own (a name is never a path to someone else's), or a module whose copy was let in (``at``:
    where that is unpacked). Nothing of it is run here."""
    if own.has_code and not pinned:
        raise SystemExit(f"{said(src)} carries its own overlay with code in it (scripts/), which a load would run, so it "
                         f"is loaded only when it is pinned to the seed you mean: `nova seed check {src}` prints its "
                         f"sha256; give it as --sha256 (or NOVA_SEED_SHA256). Or name an overlay of your own to run in "
                         f"its place: --overlay <path or name>.")
    with tempfile.TemporaryDirectory(prefix="nova-seed-overlay-") as tmp:
        try:
            where = overlay_store.unpack(Path(tmp), own.folder, own.files)
            p = packmod.load(str(where), run_code=False, run_modules=False, in_force=True, modules_at=at)
        except (FileNotFoundError, ValueError) as exc:
            raise SystemExit(f"the overlay {said(src)} carries does not read: {exc}") from None
        let_in = {d.resolve() for d in at.values()} | {d.resolve() for m in p.modules if (d := packmod.module_folder(m.id))}
        foreign = [f"module {m.id}" for m in p.modules if m.dir.resolve() not in let_in]
        tops = {d.resolve() for d in connectors.CONNECTORS_DIRS}
        foreign += [f"connector {c.id}" for c in p.connectors if c.dir.resolve().parent not in tops]
        if foreign:
            raise SystemExit(f"{said(src)} is not loaded: its overlay names what is not Nova's own: {', '.join(foreign)}")


# ------------------------------------------------------------------------------------------------ the modules it carries
@dataclass
class _Module:
    """An installed module of a seed: what its track put into force, the copy of exactly that which the seed holds, and what
    comes with this Nova under that name."""
    id: str
    version: str = ""                                   # in force, as the track says; "" when it says none is
    files: str = ""                                     # the files digest the track names
    at: Path | None = None                              # the copy, unpacked: it is what was put into force, and reads here
    wrong: str = ""                                     # why there is none
    signer: module_package.Publisher | None = None      # who signed the copy, of those this Nova trusts
    unsigned: str = "it did not come in a signed package"   # why nobody did
    lacks: str = ""                                     # why the copy does not run here though it may
    shipped: str | None = None                          # the version that comes with this Nova; None: it does not
    broken: str = ""                                    # why that one does not read
    same: bool = False                                  # the copy is, file for file, what comes with this Nova
    says_the_same: bool = False                         # what comes with this Nova is what was put into force

    def let_in_by(self, pinned: bool) -> str:
        """What lets the copy run: that it is Nova's own, its signature or the pin; "" when nothing does."""
        if self.at is None:
            return ""
        return "nova" if self.same else "signature" if self.signer else "pin" if pinned else ""

    def refusal(self) -> str:
        """Why the seed cannot be loaded without the copy; "" where what comes with this Nova takes its place."""
        if self.broken:
            return f"it installs the module {self.id}, and the one that comes with this Nova does not read: {self.broken}"
        if self.shipped is None:
            return f"it installs the module {self.id}, which is not one of Nova's"
        if packmod.version_key(self.shipped) < packmod.version_key(self.version):
            return (f"it was made with the {self.id} module at version {self.version}, and this Nova comes with version "
                    f"{self.shipped}")
        return ""


def _seed_modules(seed, manifest: dict, told: list, tmp: Path) -> tuple[list[_Module], set[str]]:
    """``_modules`` of an open seed, without a database."""
    return _modules(told, _settings(seed).get("modules"), _held(seed, manifest, module_store.COLLECTION), tmp)


def _modules(told: list, installed, held, tmp: Path) -> tuple[list[_Module], set[str]]:
    """Each installed module, looked at without running any of it, and the ids of the documents in ``held`` (the copies a
    seed holds) that are whole and that an event names: their bytes make the digest it says. ``told``: what the track says
    (``_told``), its chain checked; ``tmp``: a folder the copies in force are unpacked under. A copy is a module's only
    when the newest event that names its files names this one, and its definitions and its code are the ones that were
    signed into force, which is what the hub asks before it runs it."""
    if bad := _not_names({"modules": installed}):
        raise SystemExit(f"the seed is not loaded: {bad[0]}")
    aliases, newest, named, ever = dict(packmod.legacy_digests()), {}, {}, set()
    for e in told:
        action, data = str(e["action"]), e["data"] if isinstance(e["data"], dict) else {}
        if action.endswith(".meaning_noted") and data.get("digest") and data.get("meaning_digest"):
            aliases[str(data["digest"])] = data["meaning_digest"]
        mid = str(e["subject"]).removeprefix("module:")
        if mid == e["subject"] or not _NAME.fullmatch(mid):
            continue
        files = data.get("files") if isinstance(data.get("files"), str) else ""
        if files:
            ever.add(f"{mid}@{files}")
        if action in (*Hub.MODULE_EVENTS, "module.files_kept"):
            named[mid] = files
            if action != "module.files_kept":
                newest[mid] = action, data
    out = {}
    for mid in installed or []:
        action, force = newest.get(mid, ("", {}))
        out[mid] = m = _Module(mid)
        if action in ("", "module.removed"):
            m.wrong = "its track says the module was removed" if action else "its track does not say it was put into force"
            continue
        m.version, m.files = str(force.get("version") or "0"), named[mid]
        m.wrong = f"it holds no copy of the one put into force{f' (files {m.files[:12]})' if m.files else ''}"
    whole, copies = set(), {}
    for doc in held:
        did = doc.get("_id") if isinstance(doc, dict) else None
        if type(did) is not str or did not in ever:
            continue
        mid, _, digest = did.partition("@")
        m = out.get(mid)
        ours = m is not None and m.files == digest
        try:
            files = module_store.files_of(doc, mid, digest)
        except module_store.Refused as exc:
            if ours:
                m.wrong = f"the copy it holds does not read ({exc})"
            continue
        whole.add(did)
        if ours:
            copies[mid] = files, doc.get("package")
    for m in out.values():
        force = newest.get(m.id, ("", {}))[1]

        def in_force(p):
            return packmod.digest_is(str(force.get("digest") or ""), p.digest, p.byte_digest, aliases) \
                and force.get("pack_py_sha256", "") == p.module_sha256
        if m.id in copies:
            _look_at_copy(m, *copies[m.id], in_force, tmp)
        where = packmod.module_folder(m.id)
        if where is not None:
            try:
                p = packmod.load_module(str(where), run_code=False)
                m.shipped, m.says_the_same = p.version, in_force(p)
                m.same = m.at is not None and module_store.digest_of(module_store.read_folder(where, m.id)) == m.files
            except module_store.Refused:
                pass  # it holds what Nova does not keep, so it is not the copy
            except (FileNotFoundError, ValueError) as exc:
                m.broken = str(exc)
    return list(out.values()), whole


def _look_at_copy(m: _Module, files: list, package, in_force, tmp: Path) -> None:
    """Whether a whole copy is the module as it was put into force, who signed it, and what it lacks here."""
    try:
        where = module_store.unpack(tmp, m.id, files)
        p = packmod.load_module(str(where), run_code=False)
    except Exception as exc:  # noqa: BLE001 - whatever hostile definitions raise; what they need of the core is here too
        m.wrong = f"the copy it holds does not read here ({exc or type(exc).__name__})"
        return
    if not in_force(p):
        m.wrong = "the copy it holds is not what its track says was put into force"
        return
    m.at, m.wrong = where, ""
    if package is not None:
        try:
            m.signer, m.unsigned = module_package.read_kept(package, files).publisher, ""
        except module_package.Refused as exc:
            m.unsigned = str(exc)
    try:
        check_still_runs(f"the module {m.id}", p.organization.get("requires_core"))
        m.lacks = module_package.without_libraries(m.id, p.organization.get("libraries"))
    except TooOldToRun as exc:
        m.lacks = str(exc)


def _let_in(src: Path, modules: list[_Module], pinned: bool) -> dict[str, Path]:
    """Where the copies that may run are unpacked, by module. The seed is refused where it cannot do without one that may
    not: this Nova does not come with the module, or comes with an older one."""
    problems = []
    for m in modules:
        if m.let_in_by(pinned) or not (why := m.refusal()):
            continue
        problems.append(f"{why}: " + (
            f"the copy the seed holds runs only when the seed is pinned to the one you mean (`nova seed check {src}` prints "
            f"its sha256; give it as --sha256, or NOVA_SEED_SHA256) or a publisher this Nova trusts signed it ({m.unsigned})"
            if m.at else f"{m.wrong}. Load it with a Nova that comes with the module, at that version or a later one"))
    if problems:
        raise SystemExit(f"{said(src)} is not loaded:\n  - " + "\n  - ".join(problems))
    return {m.id: m.at for m in modules if m.let_in_by(pinned)}


def _keep_modules(store, src: Path, pinned: bool, tmp: Path) -> tuple[list[_Module], dict[str, Path]]:
    """Judge the modules again, as they now are in the loaded database (the file may have changed since it was read), and
    leave there only copies that may be there: those let in, and from a pinned seed any other that is whole and that its
    track names (the one before, a package that waits). Before the track is signed again: from then on it vouches for
    whatever copy it names. Returns the modules and where the copies let in are unpacked."""
    told = _told(checked(Track(store, "").rows_after(0)))
    modules, whole = _modules(told, store.get_setting("modules"), store.db[module_store.COLLECTION].find({}), tmp)
    at = _let_in(src, modules, pinned)
    running = {f"{m.id}@{m.files}": m for m in modules if m.id in at}
    store[module_store.COLLECTION].delete({"_id": {"$nin": sorted(whole if pinned else running)}})
    for did, m in running.items():
        if not pinned and not m.signer:  # nobody trusted signed it, so it is not left saying that somebody did
            store[module_store.COLLECTION].update({"_id": did}, {"$unset": {"package": ""}})
    return modules, at


def _not_newer(manifest: dict) -> None:
    """Refuse a seed made with a core newer than the code here. (Its modules: ``_let_in``.)"""
    try:
        newer = _core_key(manifest.get("core") or "0") > _core_key(CORE_CONTRACT)
    except ValueError:
        raise SystemExit(f"the seed's core version {manifest.get('core')!r} is not a version: it is damaged") from None
    if newer:
        raise SystemExit(f"this seed was made by a newer Nova (data contract {manifest['core']}; this one keeps "
                         f"{CORE_CONTRACT}): load it with that Nova or a later one")


_PLAIN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*")  # a name, never a path
_NAME = re.compile(r"[a-z][a-z0-9_-]*")             # a module's or a connector's


def _settings(seed) -> dict:
    """The seed's settings by key."""
    from bson import json_util
    rows = (json_util.loads(line, json_options=cli._json_options()) for line in seed.lines("settings") if line.strip())
    return {doc.get("_id"): doc.get("value") for doc in rows}


def overlay_path(seed, overlay: str | None) -> str | None:
    """The folder to load the seed on, when not on the overlay it carries, whose code then runs: the one named
    (``--overlay``, else ``NOVA_OVERLAY``), else the one in the overlays directories that has the name of the folder the
    seed's overlay was in. A place the seed states is never used. None where none is found."""
    named = overlay or os.environ.get("NOVA_OVERLAY")
    if named:
        return cli._resolve_overlay(named)
    try:
        name = Path(str(_settings(seed).get("pack") or "").removeprefix(overlay_store.KEPT)).name
    except (OSError, ValueError):
        return None
    if not _PLAIN.fullmatch(name):
        return None
    found = {(top / name).resolve() for top in packmod.OVERLAYS_DIRS if definitions.has_unit_file(top / name, "pack")}
    return str(found.pop()) if len(found) == 1 else None


def _refused_contents(seed, manifest: dict) -> list[str]:
    """What a seed may not hold, found before anything is written: a part the manifest does not name, or a module or a
    connector that is not named by a plain name. (Which modules may run here: ``_let_in``.)"""
    counts = manifest.get("collections") or {}
    problems = [bad for name in counts if (bad := cli._collection_problem(name))]
    if problems:
        return problems
    index = seed.index()
    if len(index) != manifest.get("files"):
        problems.append(f"it lists {len(index)} file(s), the manifest says {manifest.get('files')}")
    problems += [f"it holds {what}, which the seed does not name" for what in seed.unnamed(counts, index)]
    if said := type_keys.gone_in_force(_held(seed, manifest, "type_versions")):
        problems.append(said)
    return problems + _not_names(_settings(seed))


def _not_names(settings: dict) -> list[str]:
    """What is wrong with the modules and the connectors these settings list: each is a plain name, never a path."""
    return [f"its {key} are not a list of names: {ids!r}" for key in ("modules", "connectors")
            if (ids := settings.get(key) or []) and not (
                isinstance(ids, list) and all(isinstance(i, str) and _NAME.fullmatch(i) for i in ids))]


def checked(rows):
    """A seed's events, in the order they are given, each yielded once its chain, its content hash and, for a signed
    one, what it signed are shown to be there. Refuses (``SystemExit``) at the first that is not."""
    prev = GENESIS
    for row in rows:
        body = {k: row[k] for k in ("at", "actor", "actor_kind", "action", "subject", "run_id", "cause", "data",
                                    "prev")}
        if row["prev"] != prev:
            raise SystemExit(f"the seed's event {row['seq']} does not follow the event before it: the seed was "
                             f"changed after it was recorded, so it is not loaded")
        if Track._hash(body) != row["hash"]:
            raise SystemExit(f"the seed's event {row['seq']} was changed after it was recorded, so it is not loaded")
        if row["signature"] and (row["data"] or {}).get("signed") is None:
            raise SystemExit(f"the seed's event {row['seq']} has a signature and nothing it signed: it is damaged")
        yield row
        prev = row["hash"]


def resign(store, secret: str) -> int:
    """Seal every event of the track under ``secret`` (``mac``, and the signature of a signed event), in order, keeping
    each one's content and hash. An event whose chain or content hash does not hold is not sealed: the seed is damaged
    or was edited carelessly (the hashes are not keyed, so one edited with care agrees with itself; the pin is what
    tells them apart). Returns how many events there are."""
    from pymongo import UpdateOne
    track, n, ops = Track(store, secret), 0, []
    raw = store.db["events"]
    for row in checked(track.rows_after(0)):
        sets = {"mac": track.seal(row["hash"])}
        if row["signature"]:
            sets["signature"] = track.sign({**row["data"]["signed"], "by": row["actor"], "at": row["at"],
                                            "event_hash": row["hash"]})
        ops.append(UpdateOne({"_id": row["_id"]}, {"$set": sets}))
        n += 1
        if len(ops) >= 500:
            raw.bulk_write(ops, ordered=True)
            ops = []
    if ops:
        raw.bulk_write(ops, ordered=True)
    return n


def _rows(seed, name: str):
    """A collection's documents, read from a seed."""
    from bson import json_util
    for line in seed.lines(name):
        if line.strip():
            yield json_util.loads(line, json_options=cli._json_options())


def check(src: Path) -> tuple[dict, list[str]]:
    """What can be told of a seed without a database: every collection reads and has the manifest's count, every file
    has its size and checksum, the track's chain and content hashes hold and end where the manifest says, nothing is
    there that the seed does not name, and the whole matches the digest. Returns the manifest and what is wrong, part by
    part; nothing wrong is an empty list. A file that is no seed at all is refused (``SystemExit``)."""
    problems: list[str] = []
    if src.is_dir() and (bad := cli._irregular(src)):
        return {}, bad  # none of them is opened
    with source(src) as seed:
        manifest = _manifest(seed, src)
        counts = manifest.get("collections") or {}
        for name, want in sorted(counts.items()):
            if bad := cli._collection_problem(name):
                problems.append(bad)  # never opened: it could lead outside the seed
                continue
            n, last = 0, None
            try:
                rows = _rows(seed, name)
                for row in checked(rows) if name == "events" else rows:
                    n, last = n + 1, row
            except SystemExit as exc:
                problems.append(str(exc))
                continue
            except FileNotFoundError:
                problems.append(f"the {name} collection is missing")
                continue
            except Exception as exc:  # noqa: BLE001 - a damaged part says so in many ways
                problems.append(f"the {name} collection does not read ({type(exc).__name__}: {exc})")
                continue
            if n != want:
                problems.append(f"the {name} collection has {n} documents, the manifest says {want}")
            if name == "events":
                head = {"seq": last["seq"], "hash": last["hash"]} if last else {"seq": 0, "hash": ""}
                if head != manifest.get("head"):
                    problems.append(f"the track ends at event {head['seq']}, the manifest at "
                                    f"{(manifest.get('head') or {}).get('seq')}")
        try:
            index = seed.index()
            _check_files(seed, index, manifest, problems)
            problems += [f"it holds {what}, which the seed does not name" for what in seed.unnamed(counts, index)]
            if seed.digest() != manifest.get("digest") or seed.stated_digest() not in (None, manifest.get("digest")):
                problems.append("the contents do not match the manifest's digest: a part was changed, added or lost")
        except SystemExit as exc:
            problems.append(str(exc))
        except Exception as exc:  # noqa: BLE001
            problems.append(f"the list of files does not read ({type(exc).__name__}: {exc})")
        if not problems:  # parts that read: then whether the overlay it carries is the one its track names
            try:
                if problem := _seed_overlay(seed, manifest, _told(_held(seed, manifest, "events")))[1]:
                    problems.append(problem)
                problems += _not_names(_settings(seed))
            except Exception as exc:  # noqa: BLE001
                problems.append(f"the overlay it carries does not read ({type(exc).__name__}: {exc})")
    return manifest, problems


def _check_files(seed, index: list, manifest: dict, problems: list) -> None:
    if len(index) != manifest.get("files"):
        problems.append(f"the seed lists {len(index)} file(s), the manifest says {manifest.get('files')}")
    for e in index:
        if bad := cli._name_problem(e):
            problems.append(bad)
            continue  # such a name is never opened: it could lead outside the seed
        try:
            data = seed.file_bytes(e)
        except FileNotFoundError:
            problems.append(f"file {e['id']} is missing")
            continue
        except SystemExit as exc:
            problems.append(str(exc))
            continue
        if len(data) != e["size"]:
            problems.append(f"file {e['id']} has {len(data)} bytes, its size is given as {e['size']}")
        if hashlib.sha256(data).hexdigest() != e["sha256"]:
            problems.append(f"file {e['id']} does not match its checksum")


def convert(src: Path, dest: Path) -> dict:
    """A directory seed written as an HDF5 file at ``dest``, or an HDF5 one as a directory: the same manifest and the
    same contents, so the same digest. Only a seed that passes ``check`` is converted; returns its manifest."""
    from . import seed_h5
    manifest, problems = check(src)
    if problems:
        raise SystemExit(f"{said(src)} does not pass the check, so it is not converted:\n  - " + "\n  - ".join(problems))
    to_file = src.is_dir()
    if dest.exists() and (to_file or dest.is_file() or any(dest.iterdir())):
        raise SystemExit(f"{dest} is there already; convert into a new {'file' if to_file else 'directory'}")
    with source(src) as seed:
        text = seed.manifest_text()
        sink = seed_h5.Sink(dest) if to_file else cli._DirSink(dest)
        try:
            for name in sorted(manifest["collections"]):
                sink.collection(name, (line.rstrip("\n") for line in seed.lines(name) if line.strip()))
            index, number = seed.index(), -1
            for e in index:  # a file with no name of its own keeps its number, the others follow the one before
                number = number + 1 if e["file"] == e["id"] else int(e["file"].removeprefix("file-"))
                sink.file(number, e, seed.file_bytes(e))
            sink.index(index)
            if to_file:
                sink.finish(text, manifest["digest"])
            else:
                (dest / MANIFEST).write_text(text)
        except BaseException:
            if to_file:
                sink.abort()
            raise
    return manifest


def _owner_asked(args) -> tuple[str | None, str]:
    """The member ``--owner`` names (None with ``--new-owner``: a member of their own) and the owner's Tapas name, or two
    empty strings when neither is asked. The name is ``--tapas-name``, else ``NOVA_TAPAS_OWNER``. Refused here, before anything
    is written."""
    who, new = getattr(args, "owner", None), bool(getattr(args, "new_owner", False))
    if new and who is not None:
        raise SystemExit("--owner and --new-owner do not go together: the owner is one of the seed's people, or a member of "
                         "their own")
    if who is None and not new:
        if getattr(args, "tapas_name", None):
            raise SystemExit("--tapas-name is for --owner (name the member it is linked to) or --new-owner")
        return "", ""
    name = (getattr(args, "tapas_name", None) or tapas.owner_name()).strip()
    if not name:
        raise SystemExit("a new owner is asked for this seed and no Tapas name to know them by: set NOVA_TAPAS_OWNER (or "
                         "give --tapas-name)" if new else
                         "an owner is named for this seed and no Tapas name to link to them: set NOVA_TAPAS_OWNER (or "
                         "give --tapas-name)")
    if not tapas.is_name(name):
        raise SystemExit(f"{name!r} is not a Tapas name (lower-case letters, digits and dashes): "
                         "it would sign no one in")
    return None if new else who.strip(), name


def owner_member(hub, said: str) -> dict:
    """The member ``--owner`` means: the one with that id, else the only one with that name as the Team page shows it.
    A person who is switched on, a policy owner and a member admin, so that whoever is linked can run the organization;
    anything else is refused in words."""
    rows = hub.db.members.find(fields=["id", "name", "kind", "status"])
    found = [r for r in rows if r["id"] == said] or [r for r in rows if r["name"].casefold() == said.casefold()]
    if not found:
        raise SystemExit(f"the seed has no member {said!r} (neither an id nor a name), so no owner can be linked")
    if len(found) > 1:
        raise SystemExit(f"more than one member of the seed is named {said!r}: name one by id "
                         f"({', '.join(sorted(r['id'] for r in found))})")
    member = found[0]
    if member["kind"] != "person":
        raise SystemExit(f"{member['name']} (member {member['id']}) is not a person, so cannot be the owner")
    if member["status"] != "active":
        raise SystemExit(f"{member['name']} (member {member['id']}) is switched off, so cannot be the owner")
    missing = seed_owner.lacks(hub, member["id"])
    if missing:
        able = sorted(m["id"] for m in hub.members("person") if m["status"] == "active" and not seed_owner.lacks(hub, m["id"]))
        raise SystemExit(f"{member['name']} (member {member['id']}) is not {' or '.join(missing)}, so cannot be the "
                         f"owner: the owner is both. " + (f"In this seed: {', '.join(able)}." if able else
                         "No one in this seed is: give someone those groups where it was saved, and save it again."))
    return member


def _end_carried(hub) -> dict:
    """Every way in, and every choice or request tied to a Tapas name, that a seed carried from where it was saved,
    ended: tokens revoked (a Bearer token signs in before Tapas's headers are looked at); sign-in sessions, setup codes
    and passphrases, the portal's sign-ins and access requests deleted. Returns how many of each."""
    db = hub.db
    return {"tokens": db.tokens.update({"revoked": 0}, {"$set": {"revoked": 1}}, many=True),
            "sessions": db.sessions.delete({}),
            "setup_codes": db.setup_codes.delete({}),
            "passphrases": db.passphrases.delete({}),
            "portal_sessions": db.portal_sessions.delete({}),
            "portal_codes": db.portal_codes.delete({}),
            "access_requests": db.access_requests.delete({})}


def link_owner(hub, said: str, tapas_name: str) -> str:
    """Link ``tapas_name`` to the member ``said`` names and take every other member's Tapas name (and the hash kept of
    it) away: the names a seed carries are the old host's. The owner's own old hash goes too, and so does every
    credential, picker choice and access request the seed carried (``_end_carried``), the owner's among them. Recorded as
    one ``member.linked_at_seed`` event; returns what happened in words."""
    member = owner_member(hub, said)
    mid = member["id"]
    with hub.db:
        rows = hub.db.members.find(fields=["id", "external_id", "tapas_hash"])
        old = next(r for r in rows if r["id"] == mid).get("external_id")
        cleared = [{"member": r["id"], "tapas_id": r.get("external_id")}
                   for r in sorted(rows, key=lambda r: r["id"])
                   if r["id"] != mid and (r.get("external_id") or r.get("tapas_hash"))]
        for who in [mid, *(c["member"] for c in cleared)]:
            hub.db.members.update({"_id": who}, {"$unset": {"external_id": "", "tapas_hash": ""}})
        hub.db.members.set(mid, {"external_id": tapas_name})
        # the organization's owner is the linked member: whoever runs this host may not be the owner the seed carried
        held = hub.authz.read(obj="organization:main", relation="owner")
        owner_from = sorted(t[2].removeprefix("member:") for t in held if t[2].startswith("member:") and t[2] != f"member:{mid}")
        gone = [t for t in held if t[2] != f"member:{mid}"]
        if gone:
            hub.authz.delete(gone)
        if f"member:{mid}" not in {t[2] for t in held}:
            hub.authz.write([("organization:main", "owner", f"member:{mid}")])
        ended = _end_carried(hub)
        hub.track.append(HUB, "member.linked_at_seed", f"member:{mid}",
                         data={"tapas_id": tapas_name, "was": old, "cleared": cleared, "owner_from": owner_from, "ended": ended})
    return (f"linked the Tapas name {tapas_name} to {member['name']} (member {mid}); the Tapas names of "
            f"{len(cleared)} other member(s) were cleared\nended what the seed carried: "
            + ", ".join(f"{n} {k.replace('_', ' ')}" for k, n in ended.items()))


def load(args, src: Path, manifest: dict, overlay: str | None = None, pinned: bool = False) -> dict:
    """Load a seed (already read) into this database, which must be empty; seal its track, record where it came from,
    anchor it, open the hub (the upgrades Nova runs as it opens run) and verify. Returns the verified result. A load
    that fails anywhere after writing began, a track that does not verify included, leaves the database empty again.
    With ``args.owner``, a Tapas name is linked to that member first (``link_owner``); with ``args.new_owner``, the owner is
    made a member of their own (``seed_owner.make_owner``)."""
    owner, tapas_name = _owner_asked(args)
    sd = cli.state_dir(args)
    with source(src) as seed:
        where = _runs_on(seed, manifest, src, overlay, pinned)
    if where is None and os.environ.get("NOVA_OVERLAY"):
        print("NOVA_OVERLAY is not used: the seed carries its own overlay (name one with --overlay to run that instead)")
    sd.mkdir(parents=True, exist_ok=True)
    secret = hub_secret(sd)  # made here (state/.secret) when there is none: the seed never carries one
    # named by whoever must know whether a mark left behind is this load's (scripts/tapas_seed.py)
    token = os.environ.get("NOVA_SEED_LOAD_TOKEN") or secrets.token_hex(16)
    with cli.database() as store:
        name = store.name
        if not store.claim_load(token):  # before the look: of two loads at once, one goes on
            raise SystemExit(store.unfinished_load())
        try:
            if not cli._is_empty(store):
                raise SystemExit(f"the database {store.name} is not empty: a seed is loaded only into a new, empty "
                                 f"database (name another with --database)")
            track = Track(store, secret, cli._anchor_store(sd))
            stale = bool(track.anchors) and track.has_anchors()  # anchors of a track this database does not have
        except BaseException:
            store.release_load(token)
            raise
    own = OWN_LOAD.set(token)  # this load's own hub may open the marked database
    try:
        with cli.database() as store, tempfile.TemporaryDirectory(prefix="nova-seed-modules-") as tmp:
            with source(src) as seed:
                cli._load_from(store, seed, manifest)
            modules, at = _keep_modules(store, src, pinned, Path(tmp))
            resign(store, secret)
            store.del_setting("track_verified")  # sealed by the old secret: a result this hub did not write
            store.del_setting(org_key.SETTING)  # nobody here was given the key of the organization it was saved from
            if where is None:
                folder = _run_own(store, src, pinned, at)
                stated = overlay_store.KEPT + folder   # never a path the seed states
                store.set_setting("pack", stated)
                store.set_setting("overlay", stated)
            else:
                store.set_setting("pack", where)
                store.set_setting("overlay", where)
            signed = store.db["events"].count_documents({"signature": {"$nin": [None, ""]}})
            Track(store, secret, cli._anchor_store(sd)).append(
                HUB, "seed.loaded", "track",
                # the signatures are the seed's word: each was made again here, under this hub's secret
                data={"seed": manifest["digest"], "sha256": pin_of(src), "pinned": pinned,
                      "signatures_carried_and_rekeyed": signed,
                      "saved_at": manifest.get("saved_at"), "core": manifest["core"],
                      "loaded_with_core": CORE_CONTRACT, "events": manifest["head"]["seq"],
                      "overlay": manifest.get("overlay"), "modules": manifest.get("modules"),
                      "connectors": manifest.get("connectors"),
                      # the copies of modules that came in it and run here, and what let each in
                      "copies": {m.id: {"version": m.version, "files": m.files, "by": m.let_in_by(pinned),
                                        **({"publisher": m.signer.id, "key": m.signer.key} if m.signer else {})}
                                 for m in modules if m.id in at}})
            if where is not None:
                _keep_named(store, secret, cli._anchor_store(sd), where, at)
        hub = cli.build_hub(args)  # the upgrades Nova runs as it opens (names, a pack's UPGRADES, sweeps) run now
        linked = (seed_owner.make_owner(hub, tapas_name, _end_carried) if owner is None else
                  link_owner(hub, owner, tapas_name) if getattr(args, "owner", None) is not None else "")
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
        with cli.database() as store:
            store.release_load(token)
    except BaseException:
        _empty_again(sd, stale, token)
        raise
    finally:
        OWN_LOAD.reset(own)
    print(f"seeded the database {name} from {said(src)} (seed {manifest['digest'][:12]}): the track's "
          f"{manifest['head']['seq']} events are sealed under this hub's secret, and one more says so.")
    if linked:
        print(linked)
    _say_modules(hub, modules, pinned)
    _say_upgrades(hub, manifest)
    print(f"track verifies: {v['events']} events; head {v['head']['seq']} {v['head']['hash'][:16]}")
    return v


def _run_own(store, src: Path, pinned: bool, at: dict[str, Path]) -> str:
    """Make the overlay the loaded database holds what runs, checked again as it now is there (the file may have changed
    since it was read); returns its folder name. From a seed that was not pinned nothing else of an overlay is kept:
    no reviewed files waiting, and no older copy."""
    events = store.db["events"].find({"action": {"$in": list(with_older(*Hub.FILES_EVENTS))}})
    own, problem = _kept_overlay(events, store.get_setting(overlay_store.IN_FORCE),
                                 lambda digest: overlay_store.find(store, digest))
    if own is None:
        raise SystemExit(f"{said(src)} is not loaded: {problem or 'its track names no overlay'}")
    _admit(src, own, pinned, at)
    if not pinned:
        overlay_store.prune(store, {own.digest})
        store.del_setting(overlay_store.CANDIDATE)
    # a folder a seed states a copy was read from is never used
    store.db[overlay_store.COLLECTION].update_many({}, {"$unset": {"source": ""}})
    return own.folder


def _keep_named(store, secret: str, anchors, where: str, at: dict[str, Path]) -> None:
    """What a seed is loaded on is the folder at ``where``, never a copy of an overlay the seed holds: those are dropped
    and, where its track names the files that were in force, a copy of the folder is kept in their place, under the folder
    name the organization's overlay has. Where that says and runs what was put into force (the signed install or upgrade's
    digest and code), the track says these are the files in force; anything else waits for review and upgrade, as any
    change does. A copy the seed holds of exactly those files of the folder stays as it was kept."""
    store.del_setting(overlay_store.IN_FORCE)
    store.del_setting(overlay_store.CANDIDATE)
    track = Track(store, secret, anchors)

    def newest(kinds):
        rows = track.trusted({"action": {"$in": with_older(*kinds)}}, sort=[("seq", -1)], limit=1)
        return rows[0]["data"] if rows else {}
    named, trusted = newest(Hub.FILES_EVENTS), newest(("organization.installed", "organization.upgraded"))
    if not named.get("files"):
        overlay_store.prune(store, set())
        return  # saved before the files were kept: the hub keeps a copy as it opens, when the folder is what is in force
    try:
        folder = overlay_store.check_folder(named.get("folder"))
        files = overlay_store.read_folder(where)[1]
        with tempfile.TemporaryDirectory(prefix="nova-seed-overlay-") as tmp:
            p = packmod.load(str(overlay_store.unpack(Path(tmp), folder, files)), run_code=False, run_modules=False,
                             in_force=True, modules_at=at)
    except overlay_store.Refused as exc:
        raise SystemExit(str(exc)) from None
    overlay_store.prune(store, {overlay_store.digest_of(files)})
    digest = overlay_store.keep(store, folder, files, p.version, "hub")
    store.set_setting(overlay_store.IN_FORCE, digest)
    if digest == named["files"]:
        return
    aliases = dict(packmod.legacy_digests())
    for r in track.trusted({"action": {"$regex": r"\.meaning_noted$"}}):
        d = r["data"] or {}
        if d.get("digest") and d.get("meaning_digest"):
            aliases[d["digest"]] = d["meaning_digest"]
    if packmod.digest_is(trusted.get("digest") or "", p.digest, p.byte_digest, aliases) \
            and trusted.get("pack_py_sha256") in (None, p.module_sha256):
        track.append(HUB, "organization.files_kept", f"organization:{p.organization.get('id', p.id)}",
                     data={"pack": p.id, "version": p.version, "files": digest, "folder": folder})


def _empty_again(sd: Path, stale: bool, token: str) -> None:
    """After a load that failed: the database, empty when it began, has its collections dropped, so no half-loaded seed
    is left behind, while the mark on it is still this load's; ``locks`` stays. Collections and not the database, which
    Nova's own user (MongoDB's ``readWrite``) may not drop.
    Anchors this load wrote are set aside first, or the next load would not verify against them; where there were
    anchors before it (``stale``) they are left as they are. A failure here is said, and the load's own is raised."""
    try:
        with cli.database(read_only=True) as store:  # opened with no index made: that would make collections again
            if (store.load_mark() or {}).get("token") != token:
                print(f"the database {store.name} is left as it is: this load's mark is gone from it, so it is no longer "
                      f"this load's to empty.", file=sys.stderr)
                return
            try:
                if not stale:
                    cli._set_aside_anchors(store, sd)
            finally:
                for name in store.db.list_collection_names():
                    if not name.startswith("system.") and name != "locks":
                        store.db.drop_collection(name)
                store.forget_cache()
                store.release_load(token)
                print(f"the database {store.name} is empty again.", file=sys.stderr)
    except Exception as exc:  # noqa: BLE001
        print(f"warning: the half-loaded database could not be cleared ({exc}): drop its collections before loading "
              f"again.", file=sys.stderr)


def _by(m: _Module, pinned: bool) -> str:
    """What lets a module's copy run, as a reason; "" when nothing does."""
    by = m.let_in_by(pinned)
    return f"signed by {m.signer.name}" if by == "signature" else \
        {"nova": "its files are the ones that come with this Nova", "pin": "the seed is pinned"}.get(by, "")


def modules_said(src: Path) -> list[str]:
    """For ``nova seed check``: each module of a sound seed, its version there, and whether the copy the seed holds would
    run on this Nova and why, or what would run in its place."""
    with source(src) as seed, tempfile.TemporaryDirectory(prefix="nova-seed-modules-") as tmp:
        manifest = _manifest(seed, src)
        modules = _seed_modules(seed, manifest, _told(_held(seed, manifest, "events")), Path(tmp))[0]
    out = []
    for m in modules:
        if refusal := m.refusal():
            instead = f"the seed is not loaded: {refusal}"
        elif m.says_the_same:
            instead = f"version {m.shipped}, which comes with this Nova and is what was put into force, runs"
        else:
            instead = f"it does not run until version {m.shipped}, which comes with this Nova, is reviewed and put in force"
        if by := _by(m, False):
            words = f"the copy in the seed runs ({by})"
        elif m.at:
            words = f"the copy in the seed runs when the seed is pinned ({m.unsigned}). Not pinned, {instead}"
        else:
            words = f"{m.wrong}, so {instead}"
        out.append(f"{m.id}{f', version {m.version}' if m.version else ''}: {words}" + (f". But {m.lacks}" if m.lacks else ""))
    return out


def _say_modules(hub, modules: list[_Module], pinned: bool) -> None:
    """After a load: the modules that run from the copy in the seed, what one of them lacks here, and which version came with
    this Nova and waits, or is not offered. (One that does not run was said as the hub opened: ``cli.build_hub``.)"""
    for m in modules:
        if (by := m.let_in_by(pinned)) and by != "nova":
            print(f"the {m.id} module is the copy in the seed, version {m.version} ({_by(m, pinned)})")
        if by and m.lacks and m.lacks not in hub.module_problems.get(m.id, ""):
            print(f"but {m.lacks}")
        if other := hub.module_other_version(m.id):
            print(f"the {m.id} module: {other['words']}" + (
                f". A policy owner reviews it (`nova module review {m.id} --as <policy owner>`) and another puts it in force "
                f"(`nova module upgrade {m.id} --as <policy owner>`)" if other["waits"] else ""))


def _say_upgrades(hub, manifest: dict) -> None:
    """Where the code here is newer than the seed's: the core's upgrades have run (as they do whenever Nova opens); the
    overlay's new version waits for a policy owner and a second to review it, as ever."""
    if _core_key(manifest["core"]) < _core_key(CORE_CONTRACT):
        print(f"the seed was made by core {manifest['core']} and this is {CORE_CONTRACT}: the upgrades Nova runs as "
              f"it opens have run.")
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
          f"hub's secret.\nTo load only this seed: nova seed load {dest} --sha256 {pin_of(dest)}")


def cmd_seed_check(args):
    src = Path(args.seed)
    manifest, problems = check(src)
    if problems:
        print(f"{said(src)} is NOT sound:", file=sys.stderr)
        for p in problems:
            print("  -", p, file=sys.stderr)
        raise SystemExit(1)
    print(f"{said(src)} is sound: seed {manifest['digest'][:12]}, {sum(manifest['collections'].values())} documents, "
          f"{manifest['files']} file(s), and a track of {manifest['head']['seq']} events whose chain holds.\n"
          f"That shows it is whole and agrees with itself, not who wrote it. Its sha256, to pin it with `nova seed load "
          f"--sha256`: {pin_of(src)}")
    if words := modules_said(src):
        print("Its modules, on this Nova:\n  - " + "\n  - ".join(words))


def cmd_seed_convert(args):
    src, dest = Path(args.src), Path(args.dest)
    manifest = convert(src, dest)
    print(f"converted {said(src)} to {said(dest)}: seed {manifest['digest'][:12]}, the same as before.")


def pin_asked(args) -> str | None:
    """The sha256 the seed is pinned to: ``--sha256``, else ``NOVA_SEED_SHA256``."""
    given = getattr(args, "sha256", None)
    return given if given is not None else os.environ.get("NOVA_SEED_SHA256") or None


def cmd_seed_load(args):
    src = Path(args.src)
    pin = pin_asked(args)
    if pin is not None:
        verify_pin(src, pin)
    manifest = read(src, getattr(args, "overlay", None), pinned=pin is not None)
    previous = os.environ.get("NOVA_DATABASE_NAME")
    if args.database:
        os.environ["NOVA_DATABASE_NAME"] = args.database
    try:
        load(args, src, manifest, getattr(args, "overlay", None), pinned=pin is not None)
    finally:
        if args.database:
            if previous is None:
                os.environ.pop("NOVA_DATABASE_NAME", None)
            else:
                os.environ["NOVA_DATABASE_NAME"] = previous
