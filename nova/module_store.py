"""The files of the modules in force, kept in the organization's database (collection ``module_files``), so the version put
into force goes on running when an update of Nova brings another, or none; and those of a module's package that was added and
waits to be put in force. The overlay's files are kept the same way, and by the same functions (``nova/overlay_store.py``).

One document per distinct contents of a module: ``{"_id": "<module>@<files digest>", "module": ..., "version": ...,
"kept_at": ..., "kept_by": ..., "files": [{"path": "types/Notice.json", "data": <bytes>}, ...]}``, and for files that came in a
package (``nova/module_package.py``) ``"package": {"manifest": <bytes>, "signature": <bytes>, "sha256": "<of the package>"}``:
the exact bytes of its ``manifest.json`` and ``signature.json``, so who signed these files can be checked again where they go.
The files digest is taken over every path and its bytes; it is what the signed track names (``module.installed``,
``upgraded`` and ``files_kept``, and ``module.added`` for a package), and it is worked out from the stored bytes every time
they are read: neither the ``_id`` nor the ``module`` is taken at its word. No setting says which copy is in force or waits:
only the track does.

The hub unpacks a copy into ``<state>/modules/<files digest>/<module>/`` (``overlay_store.unpack``) and reads and runs it from
there. The copy in force, the one before it and the package that waits are kept (``Hub._prune_module``); a removed module's
are dropped, for nothing reads them: its records are read by the definitions in the database.
"""
from __future__ import annotations

import re
from pathlib import Path

from . import overlay_store
from .overlay_store import Refused, digest_of

__all__ = ["COLLECTION", "Refused", "contents", "digest_of", "files_of", "find", "keep", "prune", "read_folder", "unpack"]
COLLECTION = "module_files"


def _of(mid: str) -> str:
    return f"the {mid} module"


def read_folder(folder, mid: str) -> list[tuple[str, bytes]]:
    """``[(path, bytes)]`` of the module ``mid`` on disk, held to what is held to an overlay (``overlay_store.read_folder``):
    no hidden file or folder, no link, nothing but plain files, and not too much."""
    return overlay_store.read_folder(folder, mid, _of(mid))[1]


def find(db, mid: str, digest) -> dict | None:
    return db[COLLECTION].get(f"{mid}@{digest}") if isinstance(digest, str) and digest else None


def contents(db, mid: str, digest: str) -> list[tuple[str, bytes]]:
    """``[(path, bytes)]`` of the copy of ``mid`` whose files digest is ``digest`` (``files_of``)."""
    return files_of(find(db, mid, digest), mid, digest)


def files_of(doc, mid: str, digest: str) -> list[tuple[str, bytes]]:
    """``[(path, bytes)]`` of a kept copy, every path checked again. Refused unless it is there, is the module ``mid``'s, and its
    bytes make exactly ``digest``."""
    files = overlay_store.files_in(doc, _of(mid))
    if doc.get("module") != mid or digest_of(files) != digest:
        raise Refused("its files are not those put into force")
    return files


def keep(db, mid: str, files: list[tuple[str, bytes]], version: str, by: str, package: dict | None = None) -> str:
    """Keep these files (in the caller's transaction, ``overlay_store.put``) and return their digest. ``package``: what is kept
    of the package they came in; files kept already without it are written again with it."""
    digest = digest_of(files)
    overlay_store.put(db, COLLECTION, f"{overlay_store.check_folder(mid, _of(mid))}@{digest}", files,
                      {"module": mid, **({"package": package} if package else {})}, version, by)
    return digest


def prune(db, mid: str, keeping: set) -> None:
    """Drop every copy of ``mid`` but those with the digests named."""
    db[COLLECTION].delete({"_id": {"$regex": f"^{re.escape(mid)}@", "$nin": sorted(f"{mid}@{d}" for d in keeping if d)}})


def unpack(root: Path, mid: str, files: list[tuple[str, bytes]]) -> Path:
    """The folder ``<root>/<files digest>/<mid>`` holding exactly these files, made or put right."""
    return overlay_store.unpack(root, mid, files, _of(mid))
