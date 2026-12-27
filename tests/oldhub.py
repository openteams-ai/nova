"""A database set up before the overlay's files, and the modules', were kept in it, as tests need one: what puts them into
force names no files on the track and no copy is kept, so the hub reads the folders, as it did, until it keeps copies of its
own."""

from contextlib import contextmanager

from nova import module_store, overlay_store
from nova.track import Track

OVERLAY, MODULES = ("organization.installed",), ("module.installed", "module.upgraded")


@contextmanager
def before_copies(hub, monkeypatch, kinds=MODULES, unnamed=("files", "folder")):
    """What is put into force in here is put into force as before copies of ``kinds`` were kept: ``unnamed`` is what its event
    did not say yet."""
    real = Track.append

    def append(self, actor, action, subject="", **kw):
        if action in kinds:
            kw["data"] = {k: v for k, v in kw["data"].items() if k not in unnamed}
        return real(self, actor, action, subject, **kw)

    with monkeypatch.context() as m:
        m.setattr(Track, "append", append)
        yield
    hub.db[module_store.COLLECTION].delete({})


def install_as_before(hub, path, monkeypatch, **kwargs):
    with before_copies(hub, monkeypatch, OVERLAY + MODULES):
        hub.install(str(path), **kwargs)
    overlay_store.prune(hub.db, set())
    hub.db.del_setting(overlay_store.IN_FORCE)


def lose_copies(hub, *mids):
    """The copies of these modules (none named: of all) gone from the database, as from one that was damaged: a module then
    runs only from files that came with Nova, and only when they are what was put into force."""
    if not mids:
        hub.db[module_store.COLLECTION].delete({})
    for mid in mids:
        module_store.prune(hub.db, mid, set())


def as_old_seed(seed):
    """A directory seed rewritten as one saved before the overlay's files and the modules' were kept: its installs name none,
    no copy is in it, and its chain and manifest agree again. Returns it."""
    from test_seed_trust import put_rows, reseal, rows
    events = rows(seed, "events")
    for e in events:
        if e["action"] in OVERLAY + MODULES:
            e["data"] = {k: v for k, v in e["data"].items() if k not in ("files", "folder")}
    put_rows(seed, "settings", [d for d in rows(seed, "settings") if d["_id"] != overlay_store.IN_FORCE])
    (seed / f"{overlay_store.COLLECTION}.jsonl").unlink()
    import json
    said = json.loads((seed / "manifest.json").read_text())
    said["collections"].pop(overlay_store.COLLECTION)
    if said["collections"].pop(module_store.COLLECTION, None) is not None:
        (seed / f"{module_store.COLLECTION}.jsonl").unlink()
    said["collections"]["settings"] -= 1
    reseal(seed, events, manifest={"collections": said["collections"]})
    return seed


def pinned(seed) -> list:
    """The arguments that pin ``seed``: what a load of a seed whose overlay holds code is given."""
    from pathlib import Path

    from nova import seed as seedmod
    return ["--sha256", seedmod.pin_of(Path(seed))]
