"""Learn Nova: the list of lessons, the offer of one on Your work, and the page that plays one (``nova/learn.py``, ``lesson_player.py``)."""
from __future__ import annotations

import html

from .. import learn
from ..hub import NotFound
from . import lesson_player, prefix as prefixmod, viewport
from .records_pages import Download

e = html.escape


class LearnPages:
    """The lessons (``App``)."""

    def learn_routes(self, R) -> None:
        R("GET", r"/learn", self.page_learn)
        R("POST", r"/learn/not-now", self.post_lesson_not_now)
        R("GET", r"/learn/(?P<lid>[\w.-]+)", self.page_lesson)
        R("POST", r"/learn/(?P<lid>[\w.-]+)/finished", self.post_lesson_finished)

    def page_learn(self, req) -> str:
        """Every lesson there is here, those about what this person may do first, and which of them this person finished: that is on this page alone, and theirs."""
        me, done = req["me"], learn.finished(self.hub, req["me"])
        every = learn.lessons(self.hub)
        mine = [x for x in every if learn.may(self.hub, me, x)]
        more = [x for x in every if x not in mine]

        def cards(those) -> str:
            return '<ul class="lessons">' + "".join(
                f'<li class="card"><h2><a href="/learn/{e(x.id)}">{e(x.title)}</a>{" <span class=\'loz done\'>Finished</span>" if x.id in done else ""}'
                f'</h2><p>{e(x.summary)} <span class="muted">About {x.minutes} minutes.</span></p></li>' for x in those) + "</ul>"
        return self.layout(req, "Learn Nova", '<p>Each lesson shows Nova\'s own pages with invented work in them, and you do the steps there, '
                           'or press Play to watch it. Nothing you do in a lesson is kept, and only you see which ones you finished.</p>'
                           + cards(mine) + ('<h2>More</h2><p class="muted">What people in other groups do here.</p>' + cards(more) if more else ""))

    def lesson_offer(self, me: dict) -> str:
        """A card on Your work for a person nothing waits for: a lesson, until they finished them all or press "Not now"."""
        it = learn.offered(self.hub, me)
        if it is None:
            return ""
        return ('<section class="card" aria-labelledby="lesson-offer"><h2 id="lesson-offer">Learn Nova</h2>'
                f'<p>New to Nova? The lesson "{e(it.title)}" takes about {it.minutes} minutes. It is practice: nothing you do in it is kept.</p>'
                f'<form class="inline" method="post" action="/learn/not-now"><a class="btn primary" href="/learn/{e(it.id)}">Take the lesson</a>'
                '<a class="btn" href="/learn">All lessons</a><button class="subtle">Not now</button></form></section>')

    def post_lesson_not_now(self, req) -> str:
        """The offer is put away for good; Learn Nova stays in the person's own menu."""
        from .server import Redirect
        learn.put_offer_away(self.hub, req["me"])
        raise Redirect("/")

    def _lesson(self, lid: str) -> learn.Lesson:
        found = learn.lesson(self.hub, lid)
        if found is None:
            raise NotFound(f"no lesson {lid}")
        return found

    def page_lesson(self, req, lid: str) -> Download:
        """A lesson, on a page of its own: nothing of Nova's own page is around it, as the frame shows Nova. All the lesson needs is
        sent with it, so from here on the browser works alone."""
        it = self._lesson(lid)
        theme = self.hub.preferences(req["me"]["id"]).get("theme")
        theme = theme if theme in ("light", "dark") else ""
        given = {**learn.to_play(it), "theme": theme, "finished": f"/learn/{it.id}/finished"}
        page = (f'<!doctype html><html lang="en"{f" data-theme={theme}" if theme else ""}><head><meta charset="utf-8">'
                f'<meta name="viewport" content="width=device-width, initial-scale=1"><title>{e(it.title)} · Learn Nova</title>'
                f'<link rel="icon" type="image/svg+xml" href="/static/nova.svg"><link rel="stylesheet" href="/static/app.css">'
                f'<style>{lesson_player.PLAYER_CSS}</style></head><body class="lesson">'
                f'<header class="lesson-bar"><div class="lesson-head"><h1>{e(it.title)}</h1><span class="badge">Practice</span>'
                f'<span class="muted" id="lesson-count"></span>'
                f'<span class="muted lesson-note">Everyone and everything below is invented, and nothing you do here is kept.</span></div>'
                f'<div class="lesson-words"><p id="lesson-say" role="status"></p><p id="lesson-aside" role="status"></p></div>'
                f'<div class="lesson-acts"><button type="button" id="lesson-back">Back</button>'
                f'<button type="button" id="lesson-show">Show me</button>'
                f'<button type="button" class="primary" id="lesson-next" hidden>Next</button>'
                f'<button type="button" id="lesson-play">Play</button>'
                f'<span id="lesson-after" hidden><a class="btn primary" href="/learn">More lessons</a>'
                f'<button type="button" id="lesson-again">Start again</button></span>'
                f'<a class="btn subtle" id="lesson-leave" href="/learn">Leave</a></div></header>'
                f'<main id="lesson-stage" data-frame="{e(lesson_player.frame_path())}" data-pace="{lesson_player.PACE}"></main>'
                f'<script type="application/json" id="lesson-given">{lesson_player.as_data(given)}</script>'
                f'<script src="{lesson_player.SCRIPT_PATH}"></script></body></html>')
        return viewport.around(page, prefixmod.taken(req["headers"]))

    def post_lesson_finished(self, req, lid: str) -> str:
        """The one thing a lesson tells Nova: this person finished it (``learn.finish``)."""
        learn.finish(self.hub, req["me"], self._lesson(lid).id)
        return ""
