"""What a chat asked that waits for one yes (``nova/chat_asks.py``): a box on the page it is about, Yes and No, and a line in the
person's own "Waiting for you". The box says who gains and who loses in Nova's words; a model's note stands apart, marked."""

from __future__ import annotations

import html

from .. import chat_asks, schema
from ..limits import SEE

e = html.escape


class AskPages:
    def ask_routes(self, R):
        R("POST", r"/asks/(?P<aid>ask-[0-9a-f]+)/(?P<verb>yes|no)", self.post_ask)

    def post_ask(self, req, aid, verb):
        raise self._redirect(chat_asks.answer(self.hub, req["me"], aid, verb == "yes"))

    def asks_box(self, req) -> str:
        me = req.get("me")
        if not me or req.get("method") != "GET" or not req.get("cookie_session"):
            return ""
        return "".join(self._ask(me, row) for row in chat_asks.waiting(self.hub, me, req.get("path")))

    def asks_of_mine(self, me) -> str:
        """A line for each thing my own chat asked that still waits."""
        rows = [r for r in chat_asks.waiting(self.hub, me) if r["by"] == me["id"]]
        lines = "".join(f'<li><a href="{e(r["about"])}">{e(chat_asks.KINDS[r["kind"]].title)}: asked in your chat, waiting for a yes</a></li>'
                        for r in rows)
        return f'<h2>Asked in your chat ({len(rows)})</h2><ul class="plain">{lines}</ul>' if rows else ""

    def _ask(self, me, row) -> str:
        args = row["args"]
        note = args.get("why") or args.get("reason")
        said = (f'<p class="muted">The chat’s note (a model wrote it):</p><blockquote>{e(str(note))}</blockquote>') if note else ""
        buttons = "".join(f'<form method="post" action="/asks/{e(row["_id"])}/{verb}" class="inline">'
                          f'<button class="{cls}">{words}</button></form> '
                          for verb, cls, words in (("yes", "primary", "Yes, do it"), ("no", "btn secondary", "No")))
        return (f'<section class="card stack chat-ask" role="group" aria-label="Asked in a chat"><h2>{e(chat_asks.KINDS[row["kind"]].title)}: '
                f'asked in {e(self.member_name(row["by"]))}’s chat</h2>{self._ask_told(me, row["kind"], args)}{said}'
                f'<p class="muted">Nothing changes until somebody says yes.</p><div class="filters">{buttons}</div></section>')

    def _ask_told(self, me, kind: str, a: dict) -> str:
        hub, name = self.hub, self.member_name
        groups = lambda ids: e(", ".join(hub._role_name(g) for g in ids))   # noqa: E731
        if kind == "limit":   # the panel's own words for the same choice
            ref = a["ref"]
            told = hub.limits_told(me, ref, reach=self.reach_of(me))
            who = self._limits_now(told)
            who[a["kind"]] = None if a["lift"] else (tuple(a["people"]), tuple(a["groups"]))
            parts, _ = self._limit_told(hub.read_record(me, ref, stored=True), me, ref, told, who)
            on = "Nobody is limited any more." if a["lift"] else (
                f"{'Seeing' if a['kind'] == SEE else 'Changing'} it is limited to {self._limit_names([name(p) for p in a['people']])}"
                f"{' and the groups ' + groups(a['groups']) if a['groups'] else ''}.")
            return f'<p>{on}</p>{parts["follows"]}{parts[a["kind"]]}'
        who = chat_asks._member(hub, a.get("member"))
        if kind == "groups":
            now = set(who.get("roles") or [])
            gains, loses = sorted(set(a["roles"]) - now), sorted(now - set(a["roles"]))
            return "".join(f"<p><b>{e(who.get('name', ''))} {word}:</b> {groups(ids)}</p>" for word, ids in (("gains", gains), ("loses", loses)) if ids)
        if kind == "status":
            return f"<p><b>{e(who.get('name', ''))}</b> {'can sign in again' if a['status'] == 'active' else 'can no longer sign in'}.</p>"
        if kind == "sponsor":
            return f"<p>The sponsor of <b>{e(who.get('name', ''))}</b> changes from {e(name(who.get('sponsor')) or 'nobody')} to {e(name(a['sponsor']))}.</p>"
        if kind == "add":
            held = f", who gains: {groups(a['roles'])}" if a["roles"] else ", in no group"
            return f"<p>Adds <b>{e(a['name'])}</b> ({e(a['kind'])}, {e(a['id'])}){held}.</p>"
        if kind == "stuck":
            x = chat_asks._stuck(hub, me, a)
            return f"<p><b>{e(name(a['person']))}</b> gains a place on the limit of {e(schema.mid_sentence(x.label))} {e(x.key)}.</p>"
        rows = "".join(f"<li><b>{e(hub.setting_label(k))}:</b> {e(str(hub.organization.get(k) or 'not set'))} → {e(str(v))}</li>" for k, v in a["changes"].items())
        return f'<ul class="plain">{rows}</ul>'
