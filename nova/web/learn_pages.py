"""Learn Nova: the page that plays a lesson (``nova/learn.py``, ``lesson_player.py``)."""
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
        R("GET", r"/learn/(?P<lid>[\w.-]+)", self.page_lesson)
        R("POST", r"/learn/(?P<lid>[\w.-]+)/finished", self.post_lesson_finished)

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
                f'<span id="lesson-after" hidden><a class="btn primary" href="/">To your work</a>'
                f'<button type="button" id="lesson-again">Start again</button></span>'
                f'<a class="btn subtle" id="lesson-leave" href="/">Leave</a></div></header>'
                f'<main id="lesson-stage" data-frame="{e(lesson_player.frame_path())}"></main>'
                f'<script type="application/json" id="lesson-given">{lesson_player.as_data(given)}</script>'
                f'<script src="{lesson_player.SCRIPT_PATH}"></script></body></html>')
        return viewport.around(page, prefixmod.taken(req["headers"]))

    def post_lesson_finished(self, req, lid: str) -> str:
        """The one thing a lesson tells Nova: this person finished it (``learn.finish``)."""
        learn.finish(self.hub, req["me"], self._lesson(lid).id)
        return ""
