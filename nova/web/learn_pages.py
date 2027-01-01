"""Learn Nova: the list of lessons, the offer of one on Your work, and the page that plays one (``nova/learn.py``, ``lesson_player.py``)."""
from __future__ import annotations

import html

from .. import learn, specifications
from ..hub import NotFound
from . import lesson_player, prefix as prefixmod, viewport
from .records_pages import Download

e = html.escape


def _finished(x: learn.Lesson, done: set) -> str:
    return ' <span class="loz done">Finished</span>' if x.id in done else ""


def _in_step(those: list, step: learn.Step, done: set, called: str = "") -> str:
    """The lessons of one step of a part, the finished ones marked; each by its title, or ``called``."""
    rows = "".join(f'<li><a href="/learn/{e(x.id)}">{e(called or x.title)}</a>{_finished(x, done)}</li>' for x in those if x.part[1] == step.id)
    return f'<ul class="flow-lessons">{rows}</ul>' if rows else ""


def _box(name: str, said: str, cls: str = "") -> str:
    return f'<li{f" class={chr(34)}{cls}{chr(34)}" if cls else ""}><b>{name}</b><span>{said}</span></li>'


# the picture of setting Nova up, by step: the invented example of the lessons
_PICTURE = {
    "config": '<ul class="flow-parts">' + "".join(_box(*x) for x in (
        ("Record types", "Repair"), ("Workflows", "how a repair moves"), ("Screens, views", "Report a repair"), ("Groups", "Caretakers"))) + "</ul>",
    "specification": '<ul class="flow-parts flow-four">' + "".join(_box(*x) for x in (
        ("Record specification", "what the space holds"), ("Workflow specification", "how each type moves", "under"),
        ("Screen specification", "what people see", "under"), ("Permission specification", "who may do what", "under"))) + "</ul>"
                     + '<ul class="flow-parts">' + _box(specifications.KINDS[specifications.SPACE].label, "Repairs: all four together") + "</ul>",
    "spaces": '<div class="flow-space"><p><b>Repairs</b><span>a name and one pick</span></p><ul class="flow-parts">'
              + "".join(_box(*x) for x in (("Repairs", "each one a record"), ("Dashboard", "how they stand"))) + "</ul></div>",
    "execution": '<ol class="flow-line">' + "".join(_box(*x) for x in (
        ("Monday, 8:00", "Nova makes the weekly safety check"), ("Reported", "a caretaker takes it"),
        ("Being repaired", "the caretaker repairs it"), ("Checked", "the coordinator looks"))) + "</ol>",
    "result": '<div class="flow-result"><p><b>3</b><span>open repairs</span></p><ul>'
              + "".join(f'<li><span>{name}</span><i class="w{n}" aria-hidden="true"></i> {n}</li>'
                        for name, n in (("Reported", 2), ("Being repaired", 1), ("Checked", 5))) + "</ul></div>",
}


class LearnPages:
    """The lessons (``App``)."""

    def learn_routes(self, R) -> None:
        R("GET", r"/learn", self.page_learn)
        R("POST", r"/learn/not-now", self.post_lesson_not_now)
        R("GET", r"/learn/setup", self.page_learn_setup)
        R("POST", r"/learn/(?P<lid>[\w.-]+)/not-now", self.post_lesson_put_away)
        R("GET", r"/learn/(?P<lid>[\w.-]+)", self.page_lesson)
        R("POST", r"/learn/(?P<lid>[\w.-]+)/finished", self.post_lesson_finished)

    def page_learn(self, req) -> str:
        """Every lesson there is here, those about what this person may do first, and which of them this person finished: that is on this page
        alone, and theirs. The lessons of a part stand together under its steps: first for whoever one of them is theirs by what it shows,
        further down for everyone else."""
        me, done = req["me"], learn.finished(self.hub, req["me"])
        every = learn.lessons(self.hub)
        mine = [x for x in every if not x.part and learn.may(self.hub, me, x)]
        more = [x for x in every if not x.part and x not in mine]

        def cards(those) -> str:
            return '<ul class="lessons">' + "".join(
                f'<li class="card"><h2><a href="/learn/{e(x.id)}">{e(x.title)}</a>{_finished(x, done)}'
                f'</h2><p>{e(x.summary)} <span class="muted">About {x.minutes} minutes.</span></p></li>' for x in those) + "</ul>"
        first, later = "", ""
        for pid, part in learn.PARTS.items():
            those = learn.of_part(every, pid)
            if not those:
                continue
            mine_too = learn.theirs(self.hub, me, those)
            over, *steps = part.steps
            band = "".join(f'<li><h3 class="flow-head">{e(step.name)}</h3>{_in_step(those, step, done)}</li>' for step in steps)
            drawn = (f'<section class="learn-part" aria-labelledby="part-{pid}"><h2 id="part-{pid}">{e(part.title)}</h2>'
                     f'<p><a href="{part.page}">See how the five steps fit together</a></p>{_in_step(those, over, done)}'
                     f'<ol class="flow-band">{band}</ol></section>')
            first, later = (first + drawn, later) if mine_too else (first, later + drawn)
        words = ('<p>Each lesson shows Nova\'s own pages with invented work in them, and you do the steps there, '
                 'or press Play to watch it. Nothing you do in a lesson is kept, and only you see which ones you finished.</p>')
        others = ('<h2>Using Nova</h2>' if first else "") + cards(mine)
        under = (cards(more) if more else "") + later
        return self.layout(req, "Learn Nova", words + first + others
                           + ('<h2>More</h2><p class="muted">What people in other groups do here.</p>' + under if under else ""))

    def page_learn_setup(self, req) -> str:
        """Setting Nova up, as one picture of an invented example, with the lessons under each step."""
        done = learn.finished(self.hub, req["me"])
        part = learn.PARTS["setup"]
        those = learn.of_part(learn.lessons(self.hub), "setup")
        over, *steps = part.steps
        runs = {"execution": '<p class="flow-over flow-runs">It runs every Monday</p>'}   # (before its first step, where they stand one under another)
        columns = "".join(
            f'{runs.get(step.id, "")}<section class="flow-col" id="setup-{step.id}" aria-labelledby="setup-{step.id}-h"><h2 class="flow-head" id="setup-{step.id}-h">'
            f'{e(step.name)}</h2><p>{e(step.say)}</p>{_PICTURE[step.id]}{_in_step(those, step, done)}</section>' for step in steps)
        body = ('<p>An example: somebody reports that something is broken at a community centre, a caretaker repairs it, and the '
                f'coordinator looks at it.</p>{_in_step(those, over, done, "See it as a lesson")}<div class="flow"><div class="flow-grid">'
                f'<p class="flow-over flow-set">You set it up</p>{columns}</div></div>')
        return self.layout(req, "How Nova fits together", body, crumbs=[("/learn", "Learn Nova")], wide=True)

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

    def learn_this(self, req) -> str:
        """The small "Learn this" of the page that is being read, for who it is offered to there (``learn.to_learn``): "" for everyone else."""
        path = req.get("path") or "/"
        return self.learn_link(req.get("me"), path, path) if req.get("method") == "GET" else ""

    def learn_link(self, me: dict | None, place: str, back: str) -> str:
        """"Learn this" for ``me`` at ``place``, and "Not now" beside it, which without the page's script leads ``back``."""
        it = learn.to_learn(self.hub, me, place)
        if it is None:
            return ""
        of = f'<span class="visually-hidden">: the lesson “{e(it.title)}”</span>'
        return (f'<span class="learn-this" data-learn-this><a href="/learn/{e(it.id)}">Learn this{of}</a>'
                f'<form method="post" action="/learn/{e(it.id)}/not-now">'
                f'<input type="hidden" name="_back" value="{e(back)}">'
                f'<button>Not now{of}</button></form><span role="status"></span></span>')

    def post_lesson_put_away(self, req, lid: str) -> str:
        """"Not now" beside "Learn this": the link is not shown to this person again. The page's script sends it without leaving the page;
        without the script, it leads back."""
        from .server import Redirect
        learn.put_away(self.hub, req["me"], self._lesson(lid).id)
        if req["headers"].get("x-modal"):
            return ""
        raise Redirect(self.safe_back(self.form(req).get("_back")) or "/")

    def _lesson(self, lid: str) -> learn.Lesson:
        found = learn.lesson(self.hub, lid)
        if found is None:
            raise NotFound(f"no lesson {lid}")
        return found

    def page_lesson(self, req, lid: str) -> Download:
        """A lesson, on a page of its own: nothing of Nova's own page is around it, as the frame shows Nova. All the lesson needs is
        sent with it, so from here on the browser works alone."""
        it = self._lesson(lid)
        following = learn.after(self.hub, it)
        real = it.real if it.real and learn.may(self.hub, req["me"], it) else ""
        onward = ((f'<a class="btn primary" href="/learn/{e(following.id)}">Next: {e(following.title)}</a>' if following else "")
                  + (f'<a class="btn" href="{e(real)}">Do it for real</a>' if real else "")
                  + f'<a class="btn{"" if following else " primary"}" href="/learn">More lessons</a>')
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
                f'<span id="lesson-after" hidden>{onward}'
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
