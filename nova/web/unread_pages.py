"""What an agent wrote into a record and nobody has read (``nova/agent_writes.py``): the note on its page, with "I have read it", and the label
beside it in a list; and on the page of a package, all that it holds and nobody has read, said with one press (#770)."""

from __future__ import annotations

import html

from .. import acting, agent_writes, visibility
from ..hub import Conflict, Denied, HubError, Invalid, NotFound

e = html.escape

FOLDED_PAST = 30   # more than this many and each one's words are folded: their keys stay in sight


class UnreadPages:
    """Mixed into the web App."""

    def unread_routes(self, R):
        R("POST", r"/records/(?P<rtype>[A-Za-z][\w]*)/(?P<rid>[\w.-]+)/read", self.post_read)
        R("POST", r"/records/(?P<rtype>[A-Za-z][\w]*)/(?P<rid>[\w.-]+)/read-held", self.post_read_held)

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

    def unread_held(self, me: dict, rt, rec: dict, ref: str) -> str:
        """On a package's page: what it holds that an agent wrote into and nobody has read, and one button for those ``me`` may say it of.
        Each goes with the write shown here (its number and time), through the same ``mark_read`` as on its own page. Nothing to say: ""."""
        hub = self.hub
        if not rt.package or me.get("kind") != "person":
            return ""
        prt = hub.package_type_of(rt, rec)
        if hub.package_hold(prt, prt.state_of(rec) if prt.lifecycle else None) == "frozen":
            return ""   # nothing in it is said to be read by anybody (as on each one's own page)
        recs = agent_writes.held(hub, ref, prt)
        if not recs:
            return ""
        reach = hub.reach(me)
        mine, others, closed = [], [], []
        for at, kept in recs.items():
            if not hub.may_know_of(me, at, reach):
                closed.append(at)
            elif found := hub.unread_told(me, at, kept):   # (none where they are shown the revision in force, not the draft written into)
                (others if agent_writes.read_refusal(hub, me, at) else mine).append((at, kept, found))
        # (what a limit keeps from them is not there for them; of the rest that they may not open, only that there are some)
        more = bool(set(closed) - visibility.unsaid(hub, me, closed, ref)) if closed else False
        if not (mine or others or more):
            return ""
        out = [f'<section class="flash warning unread-held" id="unread-held" aria-label="{agent_writes.SAID}">'
               f'<p><b>{agent_writes.SAID}</b></p>']
        if mine:
            words = f"I have read what agents wrote in {'this' if len(mine) == 1 else f'these {len(mine)}'} {self._kinds_said(mine)}"
            sent = "".join(f'<input type="hidden" name="held" value="{e(at)}|{int(found["n"])}|{e(found["at"])}">' for at, _, found in mine)
            out.append(self._held_list(me, mine, reach)
                       + f'<form method="post" action="{e(self.record_href(ref))}/read-held">{sent}<button>{e(words)}</button></form>')
        if others:
            one = len(others) == 1
            out.append(f'<p class="unread-others">Somebody who may edit {"this one" if one else "these"} says they have read '
                       f'{"it" if one else "them"}:</p>' + self._held_list(me, others, reach))
        if more:
            out.append('<p class="muted">There are others you may not open.</p>')
        return "".join(out) + "</section>"

    def _kinds_said(self, rows: list) -> str:
        """``documents``: what these are, in one word where they are of one kind, else ``records``."""
        types = {ref.split("/", 1)[0] for ref, _, _ in rows}
        rt = self.hub.record_type_for_reading(types.pop()) if len(types) == 1 else None
        if len(rows) == 1:
            return self._lower(rt.label) if rt else "record"
        return self._lower(rt.plural) if rt else "records"

    def _held_list(self, me: dict, rows: list, reach) -> str:
        """Each by its key and title, linked, with who wrote into it, where and when, and the fields written. Past ``FOLDED_PAST``
        the keys stand in one line and the rest is folded."""
        hub, keys, items = self.hub, [], []
        for ref, rec, found in sorted(rows, key=lambda r: (len(hub.key_of(r[0]) or ""), hub.key_of(r[0]) or "", r[0])):
            key, title = hub.key_of(ref) or "", hub.short_title(hub.face_of(me, rec, reach))
            name = title if not key or key in title else f"{key} {title}"
            at = e(self.record_href(ref))
            keys.append(f'<a href="{at}">{e(key or title)}</a>')
            step = f' at “{e(found["step"])}”' if agent_writes.source_shown(hub, me, found, reach) else ""
            fields = ", ".join(agent_writes.labels_told(hub, me, rec, found))
            written = f" Written: {e(fields)}." if fields else ""
            items.append(f'<li><a href="{at}">{e(name)}</a><br><span class="muted">{e(found["by"])} wrote this{step}, '
                         f'{self._at(found["at"])}.{written}</span></li>')
        listed = f'<ul>{"".join(items)}</ul>'
        if len(rows) <= FOLDED_PAST:
            return listed
        return f'<p class="unread-keys">{", ".join(keys)}</p><details><summary>What was written in each</summary>{listed}</details>'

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

    def post_read_held(self, req, rtype, rid):
        """One press for all that a package's page listed (:meth:`unread_held`): ``mark_read`` for each, one after another, with the write
        that was shown. One that fails stays unread and is named; the others are marked all the same."""
        hub, me, ref = self.hub, req["me"], f"{rtype}/{rid}"
        rt = hub.record_type_for_reading(rtype)
        if rt is None or not rt.package:
            raise NotFound(f"there is no {ref}")
        if not acting.is_at_a_page(me):   # (said once, not of each: ``mark_read`` refuses every one of them)
            self._not_marked(req, ref, 403, '<p>only a person says they have read it</p>')
        sent = self.form(req).get("held") or []
        failed = []
        for one in sent if isinstance(sent, list) else [sent]:
            at, n, when = [*one.split("|"), "", ""][:3]
            if "/" not in at or hub.record_type_for_reading(at.partition("/")[0]) is None:
                continue
            # (the numbering begins again once somebody has read it: the time tells that write from the one shown)
            shown = (agent_writes.mark_of(hub.records.read(*at.split("/", 1))) or {}).get("at") == when
            try:
                hub.mark_read(me, at, int(n) if n.isdigit() and shown else -1)
            except HubError as exc:
                if not hub.may_know_of(me, at):
                    failed.append("One you may not open.")
                elif agent_writes.mark_of(rec := hub.records.read(*at.split("/", 1))):   # (else: somebody has said it since)
                    key, title = hub.key_of(at) or "", hub.short_title(hub.face_of(me, rec))
                    failed.append(f"{title if not key or key in title else f'{key} {title}'}: {exc}")
        if failed:
            self._not_marked(req, ref, 409, '<p>Not marked as read. The others that were listed are.</p>'
                             f'<ul>{"".join(f"<li>{e(x)}</li>" for x in failed)}</ul>')
        raise self._redirect(self.record_href(ref))

    def _not_marked(self, req, ref: str, code: int, said: str):
        from .server import Rendered
        body = (f'<div class="flash error" role="alert">{said}</div>'
                f'<p><a class="btn secondary" href="{e(self.record_href(ref))}">Back</a></p>')
        raise Rendered(code, self.layout(req, "Not marked as read", body))
