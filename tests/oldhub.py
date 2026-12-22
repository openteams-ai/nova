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
