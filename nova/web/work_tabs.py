"""The tabs of Your work (#754): beside what is with the person stand the pages that cross all spaces, the board, the list of all work and the
calendar. ``work_tabs`` is the one answer to which of them somebody has: the row on each of the pages and the left panel both ask it. Mixed into
the web App."""
from __future__ import annotations

import html

e = html.escape
ACROSS = ("/your-work", "/board", "/runs", "/schedule")   # the addresses that are Your work's in the left panel, whoever has a tab for them ("/" is too)


class WorkTabs:
    """Mixed into the web App."""

    def work_tabs(self, me) -> dict[str, str]:
        """What the member has under Your work, each address with its name in the order of the tabs. Your work itself is the first, always there: at
        ``/your-work`` for whoever sets up an organization with nothing in it yet, whose first page is Setup."""
        own = self._has_own()
        tabs = {"/" if own or not self._sets_up(me) else "/your-work": "Your work"}
        if own:
            tabs |= {"/board": "Board", "/runs": "All work"}
        if me and self.hub.of_base("Booking"):   # everyone opens the calendar; what they may not read shows as Busy
            tabs["/schedule"] = "Schedule"
        return tabs

    def work_row(self, me, at: str = "") -> str:
        """The row of tabs, above the heading of each of the pages, so that it stands in one place on all of them. ``at``: the page's address, Your
        work's own when left out. "" for somebody who has Your work alone."""
        tabs = self.work_tabs(me)
        if len(tabs) == 1:
            return ""
        at = at or next(iter(tabs))
        return ('<nav class="tabs work-tabs" aria-label="Your work">'
                + "".join(f'<a href="{e(h)}" data-name="{e(name)}"{" aria-current=page" if h == at else ""}>{e(name)}</a>' for h, name in tabs.items()) + "</nav>")
