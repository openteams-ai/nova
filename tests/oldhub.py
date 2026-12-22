"""A database set up before the overlay's files were kept in it, as tests need one: its install names no files on the
track and no copy is kept, so the hub reads the folder, as it did, until it keeps a copy of its own."""

from nova import overlay_store
from nova.track import Track


def install_as_before(hub, path, monkeypatch, **kwargs):
    real = Track.append

    def append(self, actor, action, subject="", **kw):
        if action == "organization.installed":
            kw["data"] = {k: v for k, v in kw["data"].items() if k not in ("files", "folder")}
        return real(self, actor, action, subject, **kw)

    with monkeypatch.context() as m:
        m.setattr(Track, "append", append)
        hub.install(str(path), **kwargs)
    overlay_store.prune(hub.db, set())
    hub.db.del_setting(overlay_store.IN_FORCE)


def as_old_seed(seed):
    """A directory seed rewritten as one saved before the overlay's files were kept: its install names none, no copy is
    in it, and its chain and manifest agree again. Returns it."""
    from test_seed_trust import put_rows, reseal, rows
    events = rows(seed, "events")
    for e in events:
        if e["action"] == "organization.installed":
            e["data"] = {k: v for k, v in e["data"].items() if k not in ("files", "folder")}
    put_rows(seed, "settings", [d for d in rows(seed, "settings") if d["_id"] != overlay_store.IN_FORCE])
    (seed / f"{overlay_store.COLLECTION}.jsonl").unlink()
    import json
    said = json.loads((seed / "manifest.json").read_text())
    said["collections"].pop(overlay_store.COLLECTION)
    said["collections"]["settings"] -= 1
    reseal(seed, events, manifest={"collections": said["collections"]})
    return seed


def pinned(seed) -> list:
    """The arguments that pin ``seed``: what a load of a seed whose overlay holds code is given."""
    from pathlib import Path

    from nova import seed as seedmod
    return ["--sha256", seedmod.pin_of(Path(seed))]
