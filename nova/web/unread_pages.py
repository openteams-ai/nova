"""What an agent wrote into a record and nobody has read (``nova/agent_writes.py``): the note on its page, with "I have read it", and the label
beside it in a list."""

from __future__ import annotations

import html

from .. import agent_writes
from ..hub import Conflict, Denied, Invalid

e = html.escape


class UnreadPages:
    """Mixed into the web App."""

    def unread_routes(self, R):
        R("POST", r"/records/(?P<rtype>[A-Za-z][\w]*)/(?P<rid>[\w.-]+)/read", self.post_read)

    def unread_note(self, me: dict, rec: dict, ref: str) -> str:
        found = self.hub.unread_told(me, ref, rec)
        if not found:
            return ""
        button = ""
        if not agent_writes.read_refusal(self.hub, me, ref):
            button = (f'<form method="post" action="{e(self.record_href(ref))}/read" class="inline"><input type="hidden" name="n" '
                      f'value="{int(found["n"])}"><button class="secondary">I have read it</button></form>')
        # (the step it was written at, only where the run, its record and the step are theirs to see)
        step = f' at “{e(found["step"])}”' if agent_writes.source_shown(self.hub, me, found) else ""
        return (f'<div class="flash warning unread-note" role="note"><p><b>{agent_writes.SAID}</b></p>'
                f'<p>{e(found["by"])} wrote this{step}, {self._at(found["at"])}.</p>{button}</div>')

    def unread_label(self, me: dict, ref: str, rec: dict | None = None) -> str:
        """The small label beside a record in a list (``rec``: it as the list has it)."""
        if rec is not None and not agent_writes.mark_of(rec):
            return ""
        found = self.hub.unread_told(me, ref, rec)
        return f' <span class="loz moved unread-label" title="{agent_writes.SAID}">Not read yet</span>' if found else ""

    def post_read(self, req, rtype, rid):
        me, ref = req["me"], f"{rtype}/{rid}"
        n = self.form(req).get("n") or ""
        try:
            self.hub.mark_read(me, ref, int(n) if n.isdigit() else -1)
        except (Conflict, Denied, Invalid) as exc:
            from .server import Rendered
            body = (f'<div class="flash error" role="alert">{self.refusal_html(exc)}</div>'
                    f'<p><a class="btn secondary" href="{e(self.record_href(ref))}">Back</a></p>')
            raise Rendered(403 if isinstance(exc, Denied) else 409, self.layout(req, "Not marked as read", body)) from None
        raise self._redirect(self.record_href(ref))
