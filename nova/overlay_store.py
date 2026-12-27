"""The organization's overlay, kept in its database (collection ``overlay_files``), so Nova runs it wherever the database
goes and no folder on disk has to be there.

One document per distinct contents: ``{"_id": <files digest>, "folder": <the overlay's folder name>, "version": ...,
"kept_at": ..., "kept_by": ..., "files": [{"path": "types/Job.json", "data": <bytes>}, ...]}``. Paths are values, never
field names (they hold dots). The files digest is taken over every path and its bytes; it is what the signed track names
(``organization.installed``, ``upgraded`` and ``files_kept``), and it is worked out from the stored bytes every time they
are read: the ``_id`` is never taken at its word. The setting ``overlay_in_force`` names the copy in force and
``overlay_candidate`` the one a policy owner reviewed that waits to be upgraded to.

The hub unpacks a copy into ``<state>/overlays/<files digest>/<folder name>/`` (``unpack``) and reads it from there as it
would any overlay. What is unpacked is compared with the stored bytes at every open and put right. The folder name is kept
because it is the organization's default id and the prefix of its scripts' ids.

The database or a seed may be written by someone hostile, so every stored name and path is checked again before anything
is written from it: nothing leaves the folder it is unpacked into, and only plain files are made.

``nova/module_store.py`` keeps the modules in force the same way, with these functions: ``of`` is what the files are of, as
a refusal names it ("the overlay", "the dms module").
"""
from __future__ import annotations

import contextlib
import hashlib
import os
import secrets
import shutil
import stat
from pathlib import Path

from . import definitions
from .db import utcnow

COLLECTION = "overlay_files"
OVERLAY = "the overlay"
IN_FORCE, CANDIDATE = "overlay_in_force", "overlay_candidate"   # settings: the files digest of each
KEPT = "kept:"      # what ``pack`` and ``overlay`` say of a hub whose overlay came in its seed: no folder to go back to
MAX_BYTES = 8 * 1024 * 1024     # every file of an overlay (or a module) together, and so any one of them
MAX_FILES, MAX_PATH, MAX_NAME = 2000, 400, 128
GIT_FILES = (".gitignore", ".gitattributes", ".gitkeep")   # git's own, which hold no secret


class Refused(ValueError):
    """An overlay's or a module's files that are not kept, or a kept copy that does not read, said in words."""


def check_folder(name, of: str = OVERLAY) -> str:
    """The overlay's folder name (a module's is its id): one plain name, never a path."""
    if not isinstance(name, str) or not name or name in (".", "..") or len(name) > MAX_NAME \
            or any(c in name for c in "/\\\0") or not _utf8(name):
        raise Refused(f"{of}'s folder name {name!r} is not a folder name")
    return name


def check_hidden(path: str, folder: bool = False, of: str = OVERLAY) -> None:
    """Refuse a place inside the overlay or module (``/`` between its parts) with a part that starts with a dot, but for git's own
    files and the sidecar at the top: what is kept travels in every seed, backup and export, and a hidden file or folder
    (``.env``, ``.git``) is where secrets lie. Told from the name alone."""
    parts = path.split("/")
    if not folder and (parts == [definitions.SIDECAR] or parts[-1] in GIT_FILES):
        parts = parts[:-1]
    if any(p.startswith(".") for p in parts):
        raise Refused(f"{of}'s {'folder' if folder else 'file'} {path!r} is hidden (a name starting with a dot), "
                      f"so it is not kept: what is kept would travel in seeds and backups. Move it out of {of}'s "
                      f"folder")


def check_path(path, of: str = OVERLAY) -> str:
    """A file's place inside the overlay or module: relative, with ``/``, staying inside, and not something a digest leaves
    out."""
    if not isinstance(path, str) or not path or len(path) > MAX_PATH or "\0" in path or "\\" in path or not _utf8(path):
        raise Refused(f"{of}'s file name {path!r} is not one Nova keeps")
    parts = path.split("/")
    if any(p in ("", ".", "..") for p in parts):
        raise Refused(f"{of}'s file name {path!r} is not a path inside {of} (no absolute path, no ..)")
    if "__pycache__" in parts or path.endswith(".pyc") or definitions.SIDECAR in parts[1:]:
        raise Refused(f"{of}'s file {path!r} is compiled or cached, which is never kept")
    check_hidden(path, of=of)
    return path


def _utf8(text: str) -> bool:
    try:
        text.encode()
    except UnicodeEncodeError:
        return False
    return True


def check_files(files, of: str = OVERLAY) -> list[tuple[str, bytes]]:
    """``[(path, bytes)]`` in the order of the paths, from a list of them or of ``{"path", "data"}``: each path checked,
    none twice, none both a file and a folder, and neither too many nor too much."""
    if not isinstance(files, list) or not files:
        raise Refused(f"{of} holds no files")
    if len(files) > MAX_FILES:
        raise Refused(f"{of} holds {len(files)} files; Nova keeps at most {MAX_FILES}")
    out, total = {}, 0
    for entry in files:
        if isinstance(entry, dict):
            entry = (entry.get("path"), entry.get("data"))
        path, data = entry
        check_path(path, of)
        if not isinstance(data, bytes):
            raise Refused(f"{of}'s file {path!r} holds no bytes")
        if path in out:
            raise Refused(f"{of}'s file {path!r} is there twice")
        total += len(data)
        if total >= MAX_BYTES:
            raise Refused(f"{of}'s files are {MAX_BYTES // (1024 * 1024)} MB or more together: too big to keep in "
                          f"the database (is there something in its folder that is not {of}'s?)")
        out[path] = data
    for path in out:
        parts = path.split("/")
        if any("/".join(parts[:i]) in out for i in range(1, len(parts))):
            raise Refused(f"{of}'s file {path!r} is inside another file")
    return sorted(out.items(), key=lambda kv: kv[0].encode())


def digest_of(files: list[tuple[str, bytes]]) -> str:
    """The files digest: every path and its bytes, in the order of the paths, each with its length before it, so no two
    sets of files make the same words."""
    h = hashlib.sha256()
    for path, data in sorted(files, key=lambda kv: kv[0].encode()):
        name = path.encode()
        h.update(len(name).to_bytes(8, "big") + name + len(data).to_bytes(8, "big") + data)
    return h.hexdigest()


def read_folder(folder, name: str | None = None, of: str = OVERLAY) -> tuple[str, list[tuple[str, bytes]]]:
    """``(folder name, [(path, bytes)])`` of an overlay (or a module, whose name is its id: ``name``) on disk: the files its
    digest covers (``definitions._files``) and the sidecar ``nova overlay convert`` leaves. A hidden file or folder
    (``check_hidden``), a link, anything that is not a plain file or folder, and too much are refused in words; nothing is
    opened before that is seen, and a hidden folder is not gone into."""
    folder = Path(folder).resolve()
    name = check_folder(folder.name if name is None else name, of)

    def unreadable(exc):
        raise Refused(f"{name}: {exc.filename} cannot be read ({exc.strerror})")

    total = 0
    for top, folders, names in os.walk(folder, onerror=unreadable):  # a link to a folder is listed, never gone into
        folders[:] = [f for f in folders if f != "__pycache__"]
        for child in folders + names:
            p = Path(top) / child
            if p.suffix == ".pyc" or child == "__pycache__":
                continue
            try:
                check_hidden(p.relative_to(folder).as_posix(), folder=child in folders, of=of)
            except Refused as exc:
                raise Refused(f"{name}: {exc}") from None
            st = os.lstat(p)
            if not (stat.S_ISDIR(st.st_mode) or stat.S_ISREG(st.st_mode)):
                what = "a link" if stat.S_ISLNK(st.st_mode) else "not a regular file"
                raise Refused(f"{name}: {p.relative_to(folder).as_posix()} is {what}: {of}'s files are kept in the "
                              f"database, so it holds plain files and folders only")
            total += st.st_size if stat.S_ISREG(st.st_mode) else 0
    if total >= 2 * MAX_BYTES:  # before any of it is read; the exact limit is held to what is kept (check_files)
        raise Refused(f"{name}: its folder holds {total // (1024 * 1024)} MB: too big to keep in the database")
    paths = list(definitions._files(folder))
    if (folder / definitions.SIDECAR).is_file():
        paths.append(folder / definitions.SIDECAR)
    files = []
    try:
        for p in paths:
            fd = os.open(p, os.O_RDONLY | os.O_NOFOLLOW)
            with os.fdopen(fd, "rb") as fh:
                files.append((p.relative_to(folder).as_posix(), fh.read(MAX_BYTES)))
    except OSError as exc:
        raise Refused(f"{name}: {exc.filename} cannot be read ({exc.strerror})") from None
    return name, check_files(files, of)


def files_in(doc, of: str = OVERLAY) -> list[tuple[str, bytes]]:
    """``[(path, bytes)]`` of a kept copy, every path checked again. What their digest is, the caller works out
    (``digest_of``)."""
    if not isinstance(doc, dict) or not isinstance(doc.get("files"), list) \
            or not all(isinstance(f, dict) for f in doc["files"]):
        raise Refused(f"the kept copy of {of} is not there, or is not a list of files")
    return check_files(doc["files"], of)


def contents(doc) -> tuple[str, list[tuple[str, bytes]]]:
    """``(folder name, [(path, bytes)])`` of a kept copy of the overlay, every name and path checked again
    (``files_in``)."""
    files = files_in(doc)
    return check_folder(doc.get("folder")), files


def find(db, digest) -> dict | None:
    return db[COLLECTION].get(digest) if isinstance(digest, str) and digest else None


def put(db, collection: str, _id: str, files: list[tuple[str, bytes]], says: dict, version: str, by: str) -> None:
    """The document ``_id`` of ``collection`` holds these files and ``says`` whose they are (in the caller's transaction).
    One that does already stays as it was kept; one that does not (damaged) is written again."""
    have = db[collection].get(_id)
    try:
        same = have is not None and files_in(have) == files and all(have.get(k) == v for k, v in says.items())
    except Refused:
        same = False
    if not same:
        db[collection].replace({"_id": _id, **{k: v for k, v in says.items() if v}, "version": str(version),
                                "kept_at": utcnow(), "kept_by": by, "files": [{"path": p, "data": d} for p, d in files]})


def keep(db, folder: str, files: list[tuple[str, bytes]], version: str, by: str, source: str | None = None) -> str:
    """Keep these files (``put``) and return their digest."""
    digest = digest_of(files)
    put(db, COLLECTION, digest, files, {"folder": check_folder(folder), "source": source or None}, version, by)
    return digest


def prune(db, keeping: set) -> None:
    """Drop every copy but those named."""
    db[COLLECTION].delete({"_id": {"$nin": sorted(d for d in keeping if d)}})


# ------------------------------------------------------------------------------------------------------- on disk
def _private_folder(d: Path) -> None:
    """``d`` as a folder of this user's own (0700); a link or a file in its place is taken away."""
    if d.is_symlink() or (d.exists() and not d.is_dir()):
        d.unlink()
    d.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(d, 0o700)


def write(dest: Path, files: list[tuple[str, bytes]], mode: int = 0o644, folders: int = 0o755, of: str = OVERLAY) -> None:
    """Write checked files under ``dest``: each a new plain file (nothing already there is followed or written over)."""
    for path, _ in files:
        check_path(path, of)  # again, at the one place a stored name becomes a place on disk, before any folder is made
    made = set()
    for d in (dest, *(dest / "/".join(p.split("/")[:i]) for p, _ in files for i in range(1, p.count("/") + 1))):
        if d not in made:
            d.mkdir(mode=folders, parents=True, exist_ok=True)
            os.chmod(d, folders)
            made.add(d)
    for path, data in files:
        fd = os.open(dest / path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode)
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)


def _matches(target: Path, files: list[tuple[str, bytes]]) -> bool:
    """Whether what is unpacked at ``target`` is exactly these files: every one with its bytes, nothing else, no link."""
    want = dict(files)
    folders = {"/".join(p.split("/")[:i]) for p in want for i in range(1, p.count("/") + 1)}
    if target.is_symlink() or not target.is_dir():
        return False
    seen = 0
    for top, dirs, names in os.walk(target):
        for child in dirs + names:
            p = Path(top) / child
            rel, st = p.relative_to(target).as_posix(), os.lstat(p)
            if stat.S_ISDIR(st.st_mode):
                if rel not in folders:
                    return False
                os.chmod(p, 0o700)
                continue
            data = want.get(rel)
            if data is None or not stat.S_ISREG(st.st_mode) or st.st_size != len(data) or p.read_bytes() != data:
                return False
            seen += 1
    os.chmod(target, 0o700)
    return seen == len(want)


@contextlib.contextmanager
def _locked(path: Path):
    """One process at a time (an advisory lock on ``path``), where the system has them."""
    try:
        import fcntl
    except ImportError:
        yield
        return
    with open(os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600), "rb+") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)


def unpack(root: Path, folder: str, files: list[tuple[str, bytes]], of: str = OVERLAY) -> Path:
    """The folder ``<root>/<files digest>/<folder>`` holding exactly these files, made or put right. Several processes may
    ask at once: one at a time looks and writes, and a folder is made whole beside its place before it is moved in."""
    check_folder(folder, of)
    files = check_files(list(files), of)
    root = Path(root).resolve()
    digest = digest_of(files)
    base = root / digest
    _private_folder(root)
    with _locked(root / f"{digest}.lock"):
        _private_folder(base)
        target = base / folder
        if not _matches(target, files):
            new, old = root / f".new-{secrets.token_hex(8)}", root / f".old-{secrets.token_hex(8)}"
            write(new, files, mode=0o600, folders=0o700, of=of)
            if os.path.lexists(target):
                os.rename(target, old)
            os.rename(new, target)
            if old.is_symlink() or old.is_file():
                old.unlink()
            elif old.exists():
                shutil.rmtree(old, ignore_errors=True)
    return target
