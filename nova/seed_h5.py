"""A seed as one HDF5 file (``nova seed save --hdf5``; ``seed.py`` says what a seed is), format ``nova-seed-h5/1``.

Layout, readable with h5py, HDFView or h5dump without Nova or MongoDB:

* root attributes ``format`` and ``digest``;
* ``/manifest``: one UTF-8 string, the seed's manifest as JSON;
* ``/collections/<name>``: a one-dimensional dataset of UTF-8 strings, one document a row in MongoDB canonical extended
  JSON (every BSON type comes back as it was), ordered by ``_id``; attribute ``count``;
* ``/files/<n>``: a stored file's bytes as ``uint8``; attributes ``id``, ``sha256``, ``size`` and ``metadata``
  (extended JSON). ``n`` is the file's number in the order of the ids, six digits.

The digest is the one the same contents have as a directory: each collection counts as ``<name>.jsonl`` (each row and a
newline), each file as ``files/<name>``, and the list of files as ``files/index.json``.

The collection datasets are chunked and gzip'd (level 4). HDF5 keeps the text of variable-length strings in a heap that
its filters do not reach, so that compresses the rows' references only; the files are stored as they are (most are
already compressed). Nothing records a time, so two saves of one database differ in ``saved_at`` alone. h5py is imported
only here, and only when such a file is written or read.
"""

from __future__ import annotations

import hashlib
import os
import re
from pathlib import Path

from . import cli
from . import seed as seedmod

FORMAT = "nova-seed-h5/1"
SIGNATURE = b"\x89HDF\r\n\x1a\n"
LIBVER = ("v110", "v110")  # fixed, whatever the library; HDF5 1.x needs it for over 64 KiB of attributes
BATCH = 1000
_NAME = re.compile(r"[a-z][a-z0-9_]*")
_NUMBER = re.compile(r"[0-9]{6,}")


def _h5py():
    try:
        import h5py
    except ImportError:
        raise SystemExit("an HDF5 seed needs h5py, which is not installed: pip install 'nova[hdf5]' (Nova's image has "
                         "it)") from None
    return h5py


def is_hdf5(path: Path) -> bool:
    """Whether ``path`` is a file that starts with HDF5's signature. Needs no h5py."""
    if not path.is_file():
        return False
    with open(path, "rb") as fh:
        return fh.read(len(SIGNATURE)) == SIGNATURE


class Sink:
    """Where ``cli._dump_to`` writes a seed as one file. It is made under a ``.part`` name and renamed when finished."""

    def __init__(self, dest: Path):
        self.h5py = _h5py()
        self.dest, self.part = dest, dest.with_name(dest.name + ".part")
        dest.parent.mkdir(parents=True, exist_ok=True)
        self.f = self.h5py.File(self.part, "w", libver=LIBVER, track_times=False)
        self.collections = self.f.create_group("collections", track_times=False)
        self.files = self.f.create_group("files", track_times=False)
        self.parts = []  # (place in a directory seed, sha256), for the digest

    def collection(self, name: str, rows) -> int:
        ds = self.collections.create_dataset(name, shape=(0,), maxshape=(None,), chunks=(256,),
                                             dtype=self.h5py.string_dtype(), compression="gzip", compression_opts=4,
                                             track_times=False)
        sha, n, batch = hashlib.sha256(), 0, []

        def flush():
            nonlocal n, batch
            if batch:
                ds.resize((n + len(batch),))
                ds[n:] = batch
                n, batch = n + len(batch), []
        for row in rows:
            sha.update(row.encode() + b"\n")
            batch.append(row)
            if len(batch) >= BATCH:
                flush()
        flush()
        ds.attrs["count"] = n
        self.parts.append((f"{name}.jsonl", sha.hexdigest()))
        return n

    def file(self, number: int, entry: dict, data: bytes) -> None:
        from bson import json_util
        ds = self.files.create_dataset(f"{number:06d}", data=memoryview(data).cast("B"), dtype="u1",
                                       track_times=False)
        ds.attrs["id"] = entry["id"]
        ds.attrs["sha256"] = entry["sha256"]
        ds.attrs["size"] = entry["size"]
        ds.attrs["metadata"] = json_util.dumps(entry["metadata"], json_options=cli._json_options())
        self.parts.append((f"files/{entry['file']}", entry["sha256"]))

    def index(self, index: list) -> None:
        self.parts.append(("files/index.json", hashlib.sha256(cli._index_text(index).encode()).hexdigest()))

    def digest(self) -> str:
        return seedmod.digest_of(self.parts)

    def finish(self, manifest: str, digest: str) -> None:
        self.f.create_dataset("manifest", data=manifest, dtype=self.h5py.string_dtype(), track_times=False)
        self.f.attrs["format"] = FORMAT
        self.f.attrs["digest"] = digest
        self.f.close()
        os.replace(self.part, self.dest)

    def abort(self) -> None:
        self.f.close()
        self.part.unlink(missing_ok=True)


class Source:
    """A seed file, open to be read. Refuses a file that is not laid out as above, or that points outside itself (a
    link, external storage or a virtual dataset would have a load read some other file). A stored file is held as it is,
    every byte of its size in the file, so that reading it takes no more memory than the file has bytes."""

    def __init__(self, path: Path):
        self.h5py = _h5py()
        self.path = path
        self.f = None
        self._names = None  # file id -> its dataset's name, made when first asked

    def __enter__(self):
        try:
            self.f = self.h5py.File(self.path, "r")
            self._check_layout()
        except SystemExit:
            self.close()
            raise
        except Exception as exc:  # h5py says a damaged file in many ways
            self.close()
            raise self._damaged(exc) from None
        return self

    def __exit__(self, *exc):
        self.close()
        return False

    def close(self) -> None:
        if self.f is not None:
            self.f.close()
            self.f = None
        self._names = None

    def _damaged(self, why) -> SystemExit:
        return SystemExit(f"{self.path} cannot be read: the seed is damaged ({why})")

    def _own(self, group, name: str, kind):
        """The member ``name`` of ``group``, held in this file itself."""
        if not isinstance(group.get(name, getlink=True), self.h5py.HardLink):
            raise SystemExit(f"{self.path} has a link where its data should be, so it is not loaded")
        obj = group[name]
        if not isinstance(obj, kind) or (kind is self.h5py.Dataset and (obj.external or obj.is_virtual)):
            raise SystemExit(f"{self.path} is not laid out as a seed (at {obj.name}), so it is not loaded")
        return obj

    def _check_layout(self) -> None:
        if self.f.attrs.get("format") != FORMAT:
            raise SystemExit(f"{self.path} is not a seed this version of Nova can load (format "
                             f"{self.f.attrs.get('format')!r})")
        if set(self.f) != {"manifest", "collections", "files"}:
            raise SystemExit(f"{self.path} is not laid out as a seed (it holds {sorted(self.f)}), so it is not loaded")
        manifest = self._own(self.f, "manifest", self.h5py.Dataset)
        if manifest.shape != () or self.h5py.check_string_dtype(manifest.dtype) is None:
            raise SystemExit(f"{self.path} is not laid out as a seed (at /manifest), so it is not loaded")
        collections = self._own(self.f, "collections", self.h5py.Group)
        files = self._own(self.f, "files", self.h5py.Group)
        for name in collections:
            ds = self._own(collections, name, self.h5py.Dataset)
            if not _NAME.fullmatch(name) or ds.ndim != 1 or self.h5py.check_string_dtype(ds.dtype) is None:
                raise SystemExit(f"{self.path} is not laid out as a seed (at {ds.name}), so it is not loaded")
            made = ds.id.get_create_plist()
            if any(made.get_filter(i)[0] != self.h5py.h5z.FILTER_DEFLATE for i in range(made.get_nfilters())):
                raise SystemExit(f"{self.path}: {ds.name} has a filter a seed does not use, so it is not loaded")
            if ds.attrs.get("count") != len(ds):
                raise SystemExit(f"{self.path}: {ds.name} has {len(ds)} rows and says {ds.attrs.get('count')}: a row "
                                 f"was added or lost, so the seed is not loaded")
        ids = set()
        for name in files:
            ds = self._own(files, name, self.h5py.Dataset)
            # one name a number (``000001``, never ``0000001`` too)
            if not _NUMBER.fullmatch(name) or name != f"{int(name):06d}" or ds.ndim != 1 or ds.dtype != "uint8":
                raise SystemExit(f"{self.path} is not laid out as a seed (at {ds.name}), so it is not loaded")
            # not chunked, so never filtered (a filter needs chunks); and no byte of it left unwritten
            size = int(ds.attrs.get("size", -1))
            if ds.chunks is not None or size != len(ds) or size > cli.MAX_STORED or ds.id.get_storage_size() != size:
                raise SystemExit(f"{self.path}: {ds.name} is not stored as a seed stores a file (as it is, all {size} "
                                 f"bytes it is said to have), so it is not loaded")
            if ds.attrs.get("id") in ids:
                raise SystemExit(f"{self.path} holds the file {ds.attrs.get('id')} twice, so it is not loaded")
            ids.add(ds.attrs.get("id"))

    def manifest_text(self) -> str:
        return self.f["manifest"].asstr()[()]

    def stated_digest(self) -> str:
        return str(self.f.attrs.get("digest"))

    def unnamed(self, collections: dict, index: list) -> list[str]:
        """The collections the manifest does not name (every file dataset is in the list of files by being there)."""
        return sorted(f"/collections/{n}" for n in self.f["collections"] if n not in collections)

    def lines(self, name: str):
        if name not in self.f["collections"]:
            raise SystemExit(f"{self.path} has no {name} collection: the seed is damaged")
        rows = self.f["collections"][name]
        for at in range(0, len(rows), BATCH):
            for row in rows.asstr()[at:at + BATCH]:
                if not row:  # a row never written reads as empty, and there could be any number of them
                    raise SystemExit(f"{self.path}: {rows.name} has a row that holds nothing: the seed is damaged")
                yield row

    def _numbered(self) -> list[tuple[int, str]]:
        return sorted((int(name), name) for name in self.f["files"])

    def index(self) -> list:
        """The list of files as a directory seed's ``files/index.json`` holds it."""
        from bson import json_util
        out = []
        for number, name in self._numbered():
            a = self.f["files"][name].attrs
            out.append({"id": a["id"], "file": cli._file_name(number, a["id"]), "size": int(a["size"]),
                        "sha256": a["sha256"],
                        "metadata": json_util.loads(a["metadata"], json_options=cli._json_options())})
        return out

    def file_bytes(self, entry: dict) -> bytes:
        if self._names is None:
            self._names = {self.f["files"][name].attrs["id"]: name for _, name in self._numbered()}
        name = self._names.get(entry["id"])
        if name is None:
            raise SystemExit(f"{self.path} has no file {entry['id']}: the seed is damaged")
        return self._bytes(name)

    def _bytes(self, name: str) -> bytes:
        return self.f["files"][name][()].tobytes()

    def digest(self) -> str:
        """The digest of what is in the file now (not the one it says), each part read as a directory would hold it."""
        try:
            index = self.index()
            parts = [("files/index.json", hashlib.sha256(cli._index_text(index).encode()).hexdigest())]
            for name in self.f["collections"]:
                sha = hashlib.sha256()
                for row in self.lines(name):
                    sha.update(row.encode() + b"\n")
                parts.append((f"{name}.jsonl", sha.hexdigest()))
            for (_, name), entry in zip(self._numbered(), index):
                parts.append((f"files/{entry['file']}", hashlib.sha256(self._bytes(name)).hexdigest()))
        except Exception as exc:  # a changed chunk, a lost attribute: h5py and the parsers say it in many ways
            raise self._damaged(exc) from None
        return seedmod.digest_of(parts)
