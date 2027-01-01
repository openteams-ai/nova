"""What a change says once on the next page (``say_next``), and the addresses a module's own pages once had (``MOVED`` in
its pack.py, ``nova/pack.py`` ``_moved``): each leads to what it became."""
from __future__ import annotations

import threading
import time

from ..hub import NotFound

SAID_FOR = 120  # seconds a message waits for the page that shows it
_said_lock = threading.Lock()


class ModulePages:
    """Mixed into the web App."""

    def module_page_routes(self, R) -> None:
        R("GET", r"/pages/(?P<mod>[a-z0-9-]+)/(?P<name>[a-z0-9-]+)", self.page_moved)

    # ------------------------------------------------------------------------------------------ what was just done
    def say_next(self, me, where: str, what) -> None:
        """Keep ``what`` for ``me`` to see once on their next load of ``where``, after a change redirects them there.
        It is kept here, never put in the address, so a link someone else makes cannot put words on the page as Nova's."""
        now = time.monotonic()
        with _said_lock:
            kept = self.__dict__.setdefault("_said", {})
            for k in [k for k, (_, at) in kept.items() if now - at > SAID_FOR]:
                kept.pop(k, None)
            kept[(me["id"], where)] = (what, now)

    def said_now(self, me, where: str):
        """What was kept for ``me`` on ``where``, once (None when nothing is, or it has waited too long)."""
        with _said_lock:
            got = self.__dict__.setdefault("_said", {}).pop((me["id"], where), None)
        return got[0] if got and time.monotonic() - got[1] <= SAID_FOR else None

    # ------------------------------------------------------------------------------------------ an old address
    def page_moved(self, req, mod, name):
        """What is there says who may see it; the old address's query is not carried over."""
        from .server import Redirect
        if (to := (getattr(self.hub.pack, "moved", None) or {}).get(f"/pages/{mod}/{name}")) is None:
            raise NotFound("there is no such page")
        raise Redirect(to)
