"""A view open on somebody's screen follows the records (``view_live_assets.py``): the page asks whether anything may have
changed, and draws its widgets anew only then, by fetching itself. Mixed into the web App.

The question works out no widget. Its answer is one mark for the whole organization (``Hub.last_change``), sealed for this
reader and view: it moves with any write, so it names no record, type or number of writes, and what the reader then sees is
what opening the page shows them."""
from __future__ import annotations

import hashlib
import hmac
import secrets

_KEY = secrets.token_bytes(32)  # of this process: after a restart an open page is drawn once more


class ViewLive:
    """Mixed into the web App."""

    def view_mark(self, me: dict, vid: str) -> str:
        said = f"{me['id']}|{vid}|{self.hub.last_change()}|{self.hub.engine.now().date()}"  # "today" moves what views show
        return '"' + hmac.new(_KEY, said.encode(), hashlib.sha256).hexdigest()[:32] + '"'

    def view_followed(self, me: dict, vid: str, area: str, mark: str) -> str:
        """``area`` (a view's widgets as drawn) as a part of the page that follows the records. ``mark``: taken before they
        were worked out, so that no write falls between."""
        import html
        return (f'<div class="vw" data-view-live="/views/{html.escape(vid)}/changed" '
                f'data-view-tag="{html.escape(mark)}">{area}</div>')

    def get_view_changed(self, req, vid):
        """304 while the mark is the one asked with. Whether the reader may see the view is asked each time, as its page does."""
        from .server import Rendered
        me = req["me"]
        self._view_here(me, vid)
        tag = self.view_mark(me, vid)
        headers = {"ETag": tag, "Cache-Control": "no-store"}
        if (req["headers"].get("if-none-match") or "").strip().removeprefix("W/") == tag:
            raise Rendered(304, "", headers=headers)
        return ({"Content-Type": "text/plain; charset=utf-8", **headers}, b"")


def cell(classes: str, drawn: str, style: str = "") -> str:
    """One widget's box, with a digest of what is in it: only a box whose digest differs is put anew."""
    digest = hashlib.sha256(drawn.encode()).hexdigest()[:16]
    return f'<div class="{classes}" data-w="{digest}"{f" style={chr(34)}{style}{chr(34)}" if style else ""}>{drawn}</div>'
