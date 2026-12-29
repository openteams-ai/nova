"""The parts of a page that keep themselves current while an agent or an automation has work in them (#86), each fetched alone
by the page's script (``liveSections``): a record's workflow strip, what waits now on the records it holds, its Work tab, its comment threads, the board, All work and
Your work. Each is drawn by what draws it on its page and read as its page is; ``holder.live_attrs`` says when one is live."""

from __future__ import annotations

import hashlib
import html

from .. import clock, keep, schema

e = html.escape


class PartPages:
    def part_routes(self, R) -> None:
        rec = r"/records/(?P<rtype>[A-Za-z][\w]*)/(?P<rid>[\w.-]+)"
        R("GET", rec + "/strip", self.page_record_strip)
        R("GET", rec + "/waiting-now", self.page_record_waiting_now)
        R("GET", rec + "/pieces", self.page_record_pieces)
        R("GET", rec + "/work-rows", self.page_record_work_rows)
        R("GET", rec + "/started-from", self.page_record_started_from)
        R("GET", rec + "/threads", self.page_record_threads)
        R("GET", r"/items/(?P<iid>[\w-]+)/now", self.page_item_now)
        R("GET", r"/board/now", self.page_board_now)
        R("GET", r"/all-work/now", self.page_runs_now)
        R("GET", r"/your-work/now", self.page_inbox_now)

    def part(self, req, build, also=None):
        """What a part asked for alone is answered with: ``build()``'s HTML, and 304 when the asker has it. Its ETag is in two
        halves: what was last written anywhere (that someone looked is not), whose workers run, who asks and the minute, so that one who asks again and again
        while nothing happens is answered without anything being built; and what the HTML says, so that what happens elsewhere
        changes nothing on the page. ``also``: what else it goes by, that no event tells of."""
        from .server import Rendered
        hub = self.hub
        moved = (req["me"].get("id"), req["path"], sorted(req["query"].items()), hub.db.events.max("seq", {"action": {"$ne": "record.viewed"}}, default=0), hub.workers_now(), also,
                 clock.instant().strftime("%Y-%m-%dT%H:%M"))
        first = hashlib.sha256(repr(moved).encode()).hexdigest()[:16]
        asked = [t.strip().removeprefix("W/").strip('"') for t in (req["headers"].get("if-none-match") or "").split(",")]
        for t in asked:
            if t.partition(".")[0] == first:
                raise Rendered(304, "", headers={"ETag": f'"{t}"'})
        body = build().encode()
        said = hashlib.sha256(body).hexdigest()[:24]
        head = {"ETag": f'"{first}.{said}"'}
        if any(t.partition(".")[2] == said for t in asked):
            raise Rendered(304, "", headers=head)
        return ({"Content-Type": "text/html; charset=utf-8", **head}, body)

    def _part_record(self, req, rtype: str, rid: str):
        """The record a part of a page is of, read as its page reads it (and refused as it is): ``(ref, its type, the record)``."""
        from ..hub import Invalid
        me, hub, ref = req["me"], self.hub, f"{rtype}/{rid}"
        rt = hub.record_type(rtype)
        if not rt or rtype in hub.member_types():
            raise Invalid(f"there is no record type {rtype}")
        rec = keep.framed_for(hub, me, hub.read_record(me, ref, stored=True))
        return ref, hub.type_for(rt, rec), rec

    def page_record_strip(self, req, rtype, rid):
        """The workflow strip alone, or, for a type with no lifecycle, the line under the title that says where its work is.
        ``at``: what the page it goes into was opened at (``record_work_parts``)."""
        ref, rt, rec = self._part_record(req, rtype, rid)

        def build() -> str:
            st, url, parts = self._work_parts_of(req, ref, rt, rec)
            if rt.stages:
                return self.workflow_strip(req["me"], ref, rt, rec, st, url, parts, opened=str(req["query"].get("at") or "") or None)
            return parts["head"] or '<div class="rec-status" id="strip"></div>'
        return self.part(req, build)

    def _work_parts_of(self, req, ref: str, rt, rec: dict) -> tuple:
        """``record_work_parts`` as the record's page asks for it: ``(its state, its address, the parts)``."""
        lc = rt.lifecycle
        st = schema.first(rec, lc["path"]) if lc else None
        url = e(self.record_href(ref)) if rt.part_of else f"/records/{e(ref)}"
        used = self.hub.in_use_version(req["me"], ref) if lc and lc.get("in_use") and rt.layout != "page" else None
        return st, url, self.record_work_parts(req, ref, rt, rec, st, url, in_force=lc["in_use"] if used else None,
                                               beside=self._draft_name(req["me"], rt, rec, ref, st) if used else "")

    def page_record_pieces(self, req, rtype, rid):
        """The work on the record done in pieces, alone: its sub-tasks, and what goes on side by side."""
        ref, rt, rec = self._part_record(req, rtype, rid)
        return self.part(req, lambda: self._work_parts_of(req, ref, rt, rec)[2]["pieces"] or '<div id="pieces"></div>')

    def page_record_work_rows(self, req, rtype, rid):
        """The rows of the record's Work tab alone (``RecordWork.work_rows``)."""
        me = req["me"]
        ref, _, _ = self._part_record(req, rtype, rid)
        return self.part(req, lambda: self.work_rows(req, me, ref, self.hub.engine.runs(mentions=ref, member=me, work=True), alone=True))

    def page_record_started_from(self, req, rtype, rid):
        """The records made from this one, alone (``WorkPanel.started_from``)."""
        me = req["me"]
        ref, rt, _ = self._part_record(req, rtype, rid)
        return self.part(req, lambda: self.started_from(me, ref, rt, skip=self.back_sections(me, ref)[1])
                         or '<section id="started-from"></section>')

    def page_record_waiting_now(self, req, rtype, rid):
        """What waits now on the records this one holds, alone (``RecordHeld.waiting_now``). ``listed``: those of them the page it goes
        into lists, whose own rows there say that they wait."""
        ref, _, _ = self._part_record(req, rtype, rid)
        listed = {x for x in str(req["query"].get("listed") or "").split(",") if x}
        return self.part(req, lambda: self.waiting_now(req["me"], ref, listed) or '<section class="waiting-now" id="waiting-now"></section>')

    def page_record_threads(self, req, rtype, rid):
        """The comment threads of the record alone (``LivePages.threads_html``)."""
        ref, rt, rec = self._part_record(req, rtype, rid)
        given = [(r["id"], r.get("seen")) for r in self.hub.db.mentions.find({"ref": ref, "answered": False}, sort=[("_id", 1)])]
        return self.part(req, lambda: self.threads_html(req["me"], rt, rec, ref) or '<div id="threads"></div>', also=given)

    def page_item_now(self, req, iid):
        """The status of a piece of work alone (``item_now_html``)."""
        item, _ = self._item_for(req["me"], iid)
        return self.part(req, lambda: self.item_now_html(item))

    def page_board_now(self, req):
        """The board alone, with the filters its address has (``board_html``)."""
        return self.part(req, lambda: self.board_html(req))

    def page_runs_now(self, req):
        """The list of All work alone, with the filters its address has (``runs_html``)."""
        return self.part(req, lambda: self.runs_html(req))

    def page_inbox_now(self, req):
        """The lists of Your work alone (``inbox_html``)."""
        return self.part(req, lambda: self.inbox_html(req["me"]))
