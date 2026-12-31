"""What a chat asked that waits for one yes (``nova/chat_asks.py``): a box on the page it is about, Yes and No, and a line in the
person's own "Waiting for you". The box says who gains and who loses in Nova's words; a model's note stands apart, marked."""

from __future__ import annotations

import html
import re

from .. import chat_asks, specification_set, specifications
from ..hub import NotFound
from ..limits import SEE

e = html.escape


class AskPages:
    def ask_routes(self, R):
        R("GET", r"/asks/(?P<aid>[\w-]+)", self.page_ask)
        R("POST", r"/asks/(?P<aid>ask-[0-9a-f]+)/(?P<verb>yes|no)", self.post_ask)

    def page_ask(self, req, aid):
        """The page of what has no page of its own yet: the box every page carries (:meth:`asks_box`) is all of it."""
        if aid not in [r["_id"] for r in chat_asks.waiting(self.hub, req["me"], req.get("path"))]:
            raise NotFound("there is no such request")
        return self.layout(req, "Asked in a chat", "")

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
        said = (f'<p class="muted chat-words">The chat’s words, not Nova’s (a model wrote them):</p>'
                f'<blockquote class="chat-words">{e(str(note))}</blockquote>') if note else ""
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
        if kind == "space":   # the words of the page that approves it
            payload = hub.space_permissions_asked(me, a["ref"], a["to"], None, a["move"], {})
            return self._space_changed(me, {"key": a["ref"], "payload": payload})
        if kind == "specset":
            return self._set_asked(me, a)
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
        rows = "".join(f"<li><b>{e(hub.setting_label(k))}:</b> {e(str(hub.organization.get(k) or 'not set'))} → {e(str(v))}</li>" for k, v in a["changes"].items())
        return f'<ul class="plain">{rows}</ul>'

    def _set_asked(self, me, a: dict) -> str:
        """Every part of a set in the words of the page that approves it, read from a write that is tried and undone."""
        hub = self.hub

        def told(ref: str) -> str:
            all_ = self._set_parts(me, ref)
            named = specification_set.named(hub, ref)
            new = "".join(f"<li>{e(specifications.KINDS[p.partition('/')[0]].label)}: {self._new_or_copy(me, p)}</li>" for p in all_)
            return (f'<p>Yes writes these and sends them for approval together. Another policy owner approves them.</p>'
                    f'<ul class="plain">{new}</ul>' + self._set_list(me, ref, all_, named) + self._set_who(me, named)
                    + self._set_flows(me, named))

        out = chat_asks.tried(hub, me, a["parts"], told)
        return re.sub(r"</?a\b[^>]*>", "", out)   # none of them is there yet to be opened

    def _new_or_copy(self, me, ref: str) -> str:
        """That a part is new, and of which in force it says the same."""
        hub = self.hub
        kind = ref.partition("/")[0]
        lists = specifications.lists(kind, hub.records.read(*ref.split("/", 1)))
        same = [r for r in specifications.in_force_of(hub, kind) if not self._record_closed(me, r)
                and specifications.lists(kind, specifications.says(hub, r)) == lists]
        words = f"new, and it says what {e(str(specifications.says(hub, same[0]).get('name')))} says" if same else "new"
        return words
