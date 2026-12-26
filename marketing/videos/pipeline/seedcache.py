"""The organization a video starts from, kept as a seed, so a second take does not set it up again (build.py --seed-cache FOLDER).

A setup is `nova init`, the directions' people and their [load]: the documents and the template are filed, reviewed and released one
by one, which takes minutes. The first build with the option keeps what that made as a seed (`nova seed save`), and the next one with
the same setup starts from it (`nova init --seed`, pinned to the sha256 the save printed). Everything after the setup is done afresh
each time: the organization settings, the passphrases, the scenes.

A seed fits only the setup it was made from. Its folder's name is a hash of all that shapes one: the directions' [org], [[people]],
theme and [load], every file [load] names, and Nova's and the overlay's own files. Another setup is made anew and kept beside it.

A seed holds what was loaded, so a final build's holds real documents: the folder is refused inside any git repository, and only
its owner may read it. Pure Python (no browser or product imports), so the product's own tests can read it.
"""
from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
PIN = "sha256.txt"


def _files(folder: Path) -> str:
    """One hash of a folder's files: their paths in it and their bytes."""
    h = hashlib.sha256()
    for p in sorted(x for x in folder.rglob("*") if x.is_file() and "__pycache__" not in x.parts):
        h.update(f"{p.relative_to(folder)}\0{hashlib.sha256(p.read_bytes()).hexdigest()}\n".encode())
    return h.hexdigest()


def key(directions: dict, plan: dict, overlay: str) -> str:
    """The setup's name. `plan`: loading.plan()'s, whose paths stand for the files under them, never for where they are."""
    own = ROOT / "overlays" / overlay
    parts = {"org": directions.get("org"), "people": directions.get("people"), "theme": directions.get("theme"),
             "load": {k: {**v, "path": _files(Path(v["path"]))} if isinstance(v, dict) else v for k, v in plan.items()},
             "overlay": _files(own if own.is_dir() else Path(overlay)), "nova": [_files(ROOT / d) for d in ("nova", "modules")]}
    return hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()[:16]


class Cache:
    def __init__(self, folder: Path, directions: dict, plan: dict, overlay: str):
        folder = folder.expanduser().resolve()
        if repo := next((p for p in (folder, *folder.parents) if (p / ".git").exists()), None):
            raise SystemExit(f"--seed-cache {folder}: that is inside the git repository {repo}. A seed holds the documents that were "
                             "loaded: keep it outside any repository")
        folder.mkdir(parents=True, exist_ok=True)
        folder.chmod(0o700)
        self.dir = folder / key(directions, plan, overlay)

    def found(self) -> tuple[Path, str] | None:
        """(the seed, the sha256 it was saved with), or None. The pin is written last, so a save cut short is not a seed."""
        pin = self.dir / PIN
        return (self.dir / "seed", pin.read_text().strip()) if pin.is_file() else None

    def keep(self, hub) -> None:
        """Save `hub`'s organization (hub.ScratchHub), as it is now, as this setup's seed."""
        shutil.rmtree(self.dir, ignore_errors=True)
        self.dir.mkdir()
        (self.dir / PIN).write_text(hub.save_seed(self.dir / "seed") + "\n")
