"""Pages and calls for writing a record's text together: the live editor on the page, comments, and versions.

Generic: a type opts in with ``live = true`` on a markdown field (see README, "Writing together"). Every other record's
page has its comments too, below what it says (:meth:`LivePages.comments_section`). Nothing here knows any module's
types. The editor's script is ``assets.LIVE_JS``; the merging is ``nova.live``.

Permissions are the hub's: joining, every change, and every comment are checked as the signed-in member. Anyone who
may read a record may comment on it (no grant of its own: a comment changes nothing the record says); a thread is
resolved by whoever started it or by someone who may change the record.
"""

from __future__ import annotations

import html
import json
import urllib.parse
from datetime import timedelta

from .. import clock, history, keep, schema, visibility
from ..hub import Denied, Invalid, NotFound
from ..live import COMMENT_EDGES, COMMENT_SHAPE, live_fields, live_of, names
from ..view_records import is_view_type
from .. import expr, markup
from .. import decimals
from . import source_words
from .holder import agent_work_mark, live_attrs

e = html.escape
T = r"(?P<rtype>[A-Za-z][\w]*)"
I = r"(?P<rid>[\w.-]+)"
F = r"(?P<field>[A-Za-z_][\w.]*)"


class LivePages:
    def live_routes(self, R) -> None:
        base = rf"/api/live/{T}/{I}/{F}"
        R("POST", base + r"/join", self.api_live_join)
        R("GET", base + r"/state", self.api_live_state)
        R("POST", base + r"/ops", self.api_live_ops)
        R("GET", base + r"/poll", self.api_live_poll)
        R("POST", base + r"/caret", self.api_live_caret)
        R("POST", base + r"/leave", self.api_live_leave)
        R("POST", base + r"/done", self.api_live_done)
        R("POST", rf"/api/records/{T}/{I}/title", self.api_record_title)
        R("POST", rf"/records/{T}/{I}/comments", self.post_comment)
        R("POST", rf"/records/{T}/{I}/comments/(?P<cid>c-[0-9a-f]+)/(?P<verb>reply|resolve|reopen|delete)",
          self.post_comment_verb)
        R("POST", rf"/records/{T}/{I}/comments/(?P<cid>c-[0-9a-f]+)/replies/(?P<reply>r-[0-9a-f]+)/delete",
          self.post_reply_delete)
        R("POST", rf"/records/{T}/{I}/comments/(?P<cid>c-[0-9a-f]+)/suggestions/(?P<sid>r-[0-9a-f]+)/"
                  r"(?P<verb>accept|reject)", self.post_suggestion)
        R("GET", r"/api/mentions/candidates", self.api_mention_candidates)
        R("GET", r"/api/links/suggest", self.api_link_suggest)
        R("GET", r"/api/choices", self.api_choices)
        R("GET", r"/api/sources/suggest", self.api_source_suggest)
        R("GET", r"/api/mentions/(?P<mid>mn-[0-9a-f]+)", self.api_mention)
        R("POST", r"/api/mentions/(?P<mid>mn-[0-9a-f]+)/(?P<verb>reply|suggest)", self.api_mention_verb)
        R("POST", r"/api/mentions/(?P<mid>mn-[0-9a-f]+)/sources", self.api_mention_sources)
        R("GET", rf"/records/{T}/{I}/compare", self.page_compare)
        R("POST", rf"/records/{T}/{I}/restore", self.post_restore)

    @property
    def live(self):
        return live_of(self.hub)

    # ------------------------------------------------------------------ the editor's calls (JSON)
    def api_live_join(self, req, rtype, rid, field):
        return self.live.join(req["me"], f"{rtype}/{rid}", field)

    def api_live_state(self, req, rtype, rid, field):
        return self.live.watch(req["me"], f"{rtype}/{rid}", field)

    def api_live_ops(self, req, rtype, rid, field):
        b = self.body_json(req)
        try:
            base = int(b.get("base", -1))
        except (TypeError, ValueError):
            raise Invalid("base is the sequence number the change was made on") from None
        return self.live.submit(req["me"], f"{rtype}/{rid}", field, str(b.get("cid", "")), base, b.get("op"),
                                caret=b.get("caret"))

    def api_live_poll(self, req, rtype, rid, field):
        q = req["query"]
        try:
            since, pv = int(q.get("since", 0)), int(q.get("pv", -1))
            wait = min(float(q.get("wait", 25)), 25.0)
        except ValueError:
            raise Invalid("since, pv and wait are numbers") from None
        return self.live.poll(req["me"], f"{rtype}/{rid}", field, since, pv=pv, wait=wait)

    def api_live_caret(self, req, rtype, rid, field):
        b = self.body_json(req)
        try:
            at, end, seq = int(b.get("at", 0)), int(b.get("end", b.get("at", 0))), int(b.get("seq", 0))
        except (TypeError, ValueError):
            raise Invalid("at, end and seq are numbers") from None
        return self.live.caret(req["me"], f"{rtype}/{rid}", field, at, end, seq)

    def api_live_leave(self, req, rtype, rid, field):
        return self.live.leave(req["me"], f"{rtype}/{rid}", field)

    def api_live_done(self, req, rtype, rid, field):
        return self.live.done(req["me"], f"{rtype}/{rid}", field)

    def api_record_title(self, req, rtype, rid):
        """The editor's title box: the record's ``title`` field, saved as it is typed (a version of its own; the live
        session takes it in when it next saves). The hub checks the write, as for any edit."""
        rt = self.hub.record_type(rtype)
        if not rt or not self._title_field(rt):
            raise NotFound(f"{schema.a_an(rtype)} has no title to change here")
        v = " ".join(str(self.body_json(req).get("title", "")).split())
        if not v or len(v) > 200:
            raise Invalid("a title is 1 to 200 characters")
        ref = f"{rtype}/{rid}"
        # the record is opened as anyone opens it (the grant to read it, and reach: not a member is refused, as a
        # missing record is) before the typed title is compared with anything: whoever may not read it learns
        # nothing from whether the title they typed is the one it has
        rec = self.hub.read_record(req["me"], ref)
        if rec.get("title") != v:
            self.hub.update_record(req["me"], ref, {"title": v})
        return {"ok": True, "title": v}

    @staticmethod
    def _title_field(rt):
        return next((f for f in rt.fields if f["path"] == "title" and f["type"] in ("string", "text")), None)

    def _publish_move(self, rt, st):
        """The move the editor's main button makes, Confluence-style "Publish": the first move a person makes from
        the state a new record starts in, when the record is still in it and the move needs nothing more."""
        lc = rt.lifecycle
        if not lc or st != lc.get("initial"):
            return None
        for t in lc.get("transition", []):
            if schema.leaves(rt.lifecycle, t, st) and t["to"] != st and t["by"] != "workflow" \
                    and not t["asks"] and not t["comment"] and not self._undoing(t):
                return {"to": t["to"], "label": t["label"]}
        return None

    # ------------------------------------------------------------------ on the record's page
    def live_parts(self, req, rt, rec, ref, st, tab, may_write, locked) -> dict:
        """What a page-layout record adds to its page: the live editor on its text, a banner for a record under
        release control, read-and-sign, and the comments. Empty for a type that has none of these."""
        me, hub = req["me"], self.hub
        lc = rt.lifecycle
        out = {"rec": rec, "banner": "", "after": "", "article": "", "edit": None}
        lf = live_fields(rt)
        banner = []
        # a record being revised: who may only read it reads the version in use; who writes it may look at either
        used = hub.in_use_version(me, ref) if lc and lc.get("in_use") and tab == "details" else None
        show = req["query"].get("show")
        if used:
            reading_used = show == "in-use" or not may_write and (show != "current" or not hub.sees_draft(me, ref))
            when = str(used["at"])[:10]
            toggle = ""
            if may_write:
                toggle = ('<div class="seg" role="group" aria-label="Which version">'
                          f'<a href="?show=in-use"{" aria-current=true" if reading_used else ""}>'
                          f'{e(lc["in_use"].capitalize())}</a>'
                          f'<a href="?show=current"{"" if reading_used else " aria-current=true"}>'
                          f'{e(str(st).capitalize())}</a></div>')
            if reading_used:
                out["rec"] = {**used["data"], "meta": rec.get("meta")}
                banner.append(f'<p><b>A new revision is being written</b> ({e(str(st))}). This is the '
                              f'{e(lc["in_use"])} version, in use since {e(when)}: work from it until the new one is '
                              f'{e(lc["in_use"])}.</p>')
            else:
                banner.append(f'<p>You are reading the <b>{e(str(st))}</b>. Everyone else works from the '
                              f'{e(lc["in_use"])} version of {e(when)} until this one is {e(lc["in_use"])}.</p>')
            banner.append(toggle)
            out["reading_used"] = reading_used
        # who is editing it now
        everyone = self.live.editing(ref) if lf else []
        now = [m for m in everyone if m["id"] != me["id"]]
        live_now = ""
        if lf and tab == "details":
            ppl = names([m["name"] for m in now])
            live_now = (f'<p class="live-now" data-live-now aria-live="polite"{"" if now else " hidden"}>'
                        + (f'{self._live_faces(now)} <b>{e(ppl)}</b> {"is" if len(now) == 1 else "are"} editing this '
                           f'page now.' if now else "") + '</p>')
        # read and sign: a signature the type asks of its readers, in the state the record is in
        sign = self._read_and_sign(me, rt, rec, ref, st) if tab == "details" and not out.get("reading_used") else ""
        if banner or sign:
            out["banner"] = (f'<section class="page-banner" aria-label="About this version">{"".join(banner)}'
                             f'{sign}</section>')
        out["banner"] += live_now
        if not lf or tab != "details" or out.get("reading_used"):
            if tab == "details" and not out.get("reading_used"):  # a page with no live text: its comments below it
                out["after"] = self.comments_section(req, me, rt, rec, ref)
            return out
        f = lf[0]
        why = None
        if not may_write:
            why = "You may read this page and comment on it, but not change it."
        elif locked:
            why = f"It is {st}: it is not edited."
        url = f"/records/{e(rt.id)}/{e(rec['id'])}"
        out["article"] = (f' data-live="{e(json.dumps({"ref": ref, "field": f["path"], "may": why is None, "active": bool(everyone), "me": me["id"], "url": f"/records/{rt.id}/{rec["id"]}",
                                                         **self._editor_extras(me, rt, rec, ref, st),
                                                         "colors": [self.AV_COLORS[i % len(self.AV_COLORS)] for i in range(8)]}, default=decimals.jsonable))}"')
        if why is None:
            out["edit"] = (f'<a class="btn primary" href="{url}?edit=1#edit" data-live-edit accesskey="e" '
                           f'aria-keyshortcuts="Alt+E">Edit</a>')
            titles = sorted({hub.title(r) for r in hub.records.search(rt.id, limit=300, **hub._reach_arg(me, [rt.id]))})
            out["after"] = ('<datalist id="live-titles">' + "".join(f'<option value="{e(t)}">' for t in titles)
                            + "</datalist>")
        out["after"] = self._comments_panel(req, me, rt, rec, ref) + out["after"]
        return out

    def _editor_extras(self, me, rt, rec, ref, st) -> dict:
        out = {}
        if self._title_field(rt):
            out["title"] = str(rec.get("title") or "")
        mv = self._publish_move(rt, st)
        if mv and self.hub.move_refusal(me, rt, ref, schema.put(dict(rec), rt.lifecycle["path"], mv["to"]),
                                        rt.transition(st, mv["to"])):
            mv = None  # a move this person may not make is not the button they are offered
        if mv:
            out["publish"] = mv
        return out

    def _live_faces(self, people) -> str:
        return "".join(self._av(m["id"]) for m in people)

    def _read_and_sign(self, me, rt, rec, ref, st) -> str:
        rt = self.hub.signing_type(rt.id, rec)
        asks = [g for g in rt.signatures if g.get("readers") and (not g["states"] or st in g["states"])
                and not g.get("moves_to")]
        if not asks or me.get("kind") != "person":
            return ""
        sigs = self.hub.signatures(me, ref)
        out = []
        for g in asks:
            here = [s for s in sigs if s["meaning"] == g["meaning"] and s["current"] and s["valid"]]
            mine = next((s for s in here if s["by"] == me["id"]), None)
            may = not g["roles"] or set(g["roles"]) & set(me["roles"]) or self.hub.key_for(me, g["roles"])
            if mine:
                out.append(f'<p class="signed"><span class="loz success">signed</span> You signed “{e(g["meaning"])}” '
                           f'for this version, {e(mine["at"][:10])}.</p>')
            elif may:
                out.append(f'<form method="post" action="/records/{e(rt.id)}/{e(rec["id"])}/sign" class="read-sign">'
                           f'<input type="hidden" name="meaning" value="{e(g["meaning"])}">'
                           f'<input type="hidden" name="seen" value="{self.hub._record_digest(rec)}">'
                           f'<p>Read it, then sign: “{e(g["meaning"])}”.</p>{self._sign_prompt(me)}'
                           f'<button class="primary">Read and sign</button></form>')
            if here and self.hub.may(me, "edit", rec, reach=self.reach_of(me)):
                who = names([self._member_name(s["by"]) for s in here][:12])
                out.append(f'<p class="muted">Signed for this version by {len(here)}: {e(who)}'
                           + ("…" if len(here) > 12 else "") + '.</p>')
        return "".join(out)

    def _kind(self, mid) -> str:
        try:
            return self.hub.member(mid)["kind"]
        except NotFound:
            return ""

    def _member_name(self, mid) -> str:
        try:
            return self.hub.member(mid)["name"]
        except NotFound:
            return str(mid)

    def _actor_name(self, aid) -> str:
        """Who saved a version, in the History tab's words: a member by name, a workflow (``workflow:<id>@v<n>``) by its title (its
        id when it is gone), the clock's work and Nova's own by theirs."""
        aid = str(aid)
        if aid.startswith("workflow:"):
            wid, _, ver = aid[len("workflow:"):].partition("@v")
            try:
                return f"the {self.hub.workflow(wid, int(ver) if ver.isdigit() else None)[0].title or wid} workflow"
            except Exception:  # noqa: BLE001 - a workflow since removed
                return f"the {wid} workflow"
        return self.hub.actor_words(aid) or self._member_name(aid)

    # ------------------------------------------------------------------ comments
    @staticmethod
    def _comment_refused(req) -> tuple[dict, str]:
        """What was typed in a comment that was refused, and why as HTML ("" and none otherwise), for its box to be drawn with it."""
        said = req.get("_comment") or {}
        return said.get("typed") or {}, f'<div class="flash error" role="alert">{said["why"]}</div>' if said.get("why") else ""

    @staticmethod
    def _comment_box(name: str, ask: str, helps: str, help_id: str, ref: str, typed: dict) -> str:
        """The box a comment is written in: one line until it is pressed or holds something, then its help and its button too
        (``.c-new`` in ``assets.py``). ``typed``: what a refused one held, with the keyboard in it."""
        body = str(typed.get("body") or "")
        return (f'<label><span class="visually-hidden">{e(name)}</span><textarea name="body" rows="3" required data-at="{e(ref)}" '
                f'placeholder="{e(ask)}" aria-describedby="{help_id}"{" autofocus" if body else ""}>\n{e(body)}</textarea></label>'
                f'<small id="{help_id}">{e(helps)}</small>')

    def _may_comment(self, me: dict, rec: dict, ref: str) -> bool:
        """Whether the record's comments have their boxes for the reader: it is not deleted, and the lists that hold for it let them comment."""
        return self.hub.deleted_mark(rec) is None and bool(self.hub.may(me, "comment", ref))

    def _comments_panel(self, req, me, rt, rec, ref) -> str:
        """The comments on a page-layout record, all in one section below its text: the threads (``threads_html``), and the box
        to start one. Nothing stands beside the text."""
        typed, why = self._comment_refused(req)
        said, url = self.threads_html(me, rt, rec, ref), f"/records/{e(rt.id)}/{e(rec['id'])}"
        new = "" if not self._may_comment(me, rec, ref) else (   # deleted: no comment is made on it until it is restored
               f'{why}<form method="post" action="{url}/comments" class="stack c-new" id="c-new" data-leave-guard>'
               + "".join(f'<input type="hidden" name="{k}" value="{e(str(typed.get(k) or ""))}">' for k in ("quote", "before", "after"))
               + (f'<p class="c-on muted">On: “{e(str(typed["quote"]))}”</p>' if typed.get("quote") else '<p class="c-on muted" hidden></p>')
               + self._comment_box("Your comment" if typed.get("quote") else "Comment on the page", "Write a comment…",
                                   "To comment on some words of the text, select them and choose Comment. "
                                   + self.mention_help(ref, "page"), "c-new-help", ref, typed)
               + f'<div class="filters"><button class="secondary">Comment</button>'
               f'<button type="button" class="secondary" data-c-cancel{"" if typed.get("quote") else " hidden"}>Comment on the whole page instead</button>'
               f'</div></form>')
        return self._comments_part("page-comments", "c-page-h", said, new)

    def comments_section(self, req, me, rt, rec, ref) -> str:
        """The comments on any record's page that has no live text, all in one section headed "Comments": the threads
        (``threads_html``), and one box to start one, which is all there is where nobody commented. A comment is always on the
        record, never on a file it holds, so the form asks nothing but the words (and ``@``). For a person who may read the
        record: anyone who reads it may comment, and mention a person or an agent."""
        said = self.threads_html(me, rt, rec, ref)
        if not said:
            return ""
        typed, why = self._comment_refused(req)
        form = "" if not self._may_comment(me, rec, ref) else (
                f'{why}<form method="post" action="/records/{e(rt.id)}/{e(rec["id"])}/comments" class="stack c-new" data-leave-guard>'
                + self._comment_box("Comment", "Write a comment…", self.mention_help(ref, "record"), "c-rec-help", ref, typed)
                + '<div class="filters"><button class="secondary">Comment</button></div></form>')
        return self._comments_part("page-comments record-comments", "c-rec-h", said, form)

    @staticmethod
    def _comments_part(cls: str, hid: str, said: str, form: str) -> str:
        """The section: its heading is for a screen reader alone while nobody commented, and with no form either (a deleted record)
        there is no section."""
        none = said == '<div id="threads"></div>'
        return "" if none and not form else (
            f'<section class="{cls}" id="comments" aria-labelledby="{hid}">'
            f'<h2 id="{hid}"{" class=visually-hidden" if none else ""}>Comments</h2>{said}{form}</section>')

    def threads_html(self, me, rt, rec, ref) -> str:
        """What was said on a record: the open threads, oldest first, then those resolved, folded away. On a page with live text
        the threads on its words come first (each shows its words, and links up to them), then those on the whole page (a workflow's
        send-back note is one). A thread stored on a file, before a comment was always on the record, is shown as a comment on the record
        with a muted line saying which file it was about. A question an agent has says how far it is, with its thread, or first of
        all when it was asked in a file or in the text (``_asked``); while one is open the threads keep themselves current
        (``page_record_threads``). Empty for whoever may not read them."""
        from .. import visibility
        on_page = rt.layout == "page" and bool(live_fields(rt))
        if not on_page:
            if me.get("kind") != "person" or (visibility.withheld(rec) or {}).get("whole"):
                return ""
            try:
                cs = self.live.comments(me, ref)
            except (Denied, NotFound):
                return ""
        else:
            cs = self.live.comments(me, ref)  # a thread stored on a file reads as a comment on the record
        plain = " ".join(markup.plain(v, 10 ** 7) for f in rt.fields if f["type"] == "markdown"
                         for v in schema.get(rec, f["path"]) if isinstance(v, str))
        url = f"/records/{e(rt.id)}/{e(rec['id'])}"
        may_write = bool(self.hub.may(me, "edit", rec, reach=self.reach_of(me)))
        closed = self.hub.deleted_mark(rec) is not None   # deleted: no comment is made on it until it is restored
        asked, loose = self._asked(me, ref, cs)

        mute = closed or not self._may_comment(me, rec, ref)

        def threads(some):
            return ('<ul class="plain threads">' + "".join(
                self._thread_html(me, c, ref=ref, url=url, may_write=may_write, plain=plain, closed=closed, mute=mute,
                                  asked=asked.get(c["id"], "")) for c in some) + "</ul>")
        opened = [c for c in cs if not c["resolved"]]
        done = [c for c in cs if c["resolved"]]
        if on_page:
            opened.sort(key=lambda c: not (c["quote"] and not c.get("file")))
        said = (("" if on_page else self._held_replies_html(ref)) + loose
                + (threads(opened) if opened else "")
                + (f'<details><summary>Resolved ({len(done)})</summary>{threads(done)}</details>' if done else ""))
        return f'<div id="threads"{live_attrs(said, f"/records/{ref}/threads")}>{said}</div>'

    PUT_ASIDE_FOR = 14  # days it is said that an agent put aside what it was asked in a file or in the text

    def _asked(self, me, ref: str, cs: list[dict]) -> tuple[dict[str, str], str]:
        """The marks of what agents were asked on the record and have not answered (``Hub.mention_state``): by the thread it was
        asked in, and a list of the rest (asked in a file or in the text). One an agent put aside is said until a person says
        something after it in the thread. A question on a field ``me`` may not read is not told of."""
        said = {c["id"]: max((r["at"] for r in c["replies"] if not r.get("agent")), default="") for c in cs}
        since = (clock.instant() - timedelta(days=self.PUT_ASIDE_FOR)).strftime("%Y-%m-%d")
        by, loose = {}, []
        for row in self.hub.db.mentions.find({"ref": ref, "kind": "agent", "answered": False}, sort=[("at", 1), ("_id", 1)]):
            at = row.get("anchor") or ""
            aside = row["declined_at"] if row.get("declined") else ""
            if aside and aside < said.get(at, since) or self.mentions.field_hidden(me, row) or (st := self.hub.mention_state(row)) is None:
                continue
            mark = agent_work_mark(st["state"], self._member_name(st["agent"]), why=st["why"])
            if at in said:
                by[at] = f'{by.get(at, "")} {mark}'
            else:
                where = f'in {e(row["file"])}' if row.get("file") else "in the text"
                loose.append(f'<li><span class="muted">Asked {where}:</span> {mark}</li>')
        return by, f'<ul class="plain c-asked">{"".join(loose)}</ul>' if loose else ""

    def _held_replies_html(self, ref: str) -> str:
        """The answers an agent gave to comments inside a file that are not in the file yet (it is open, or could not take
        them): the words, and when they will be written or why they were not."""
        rows = [r for r in self.hub.db.office_replies.find({"ref": ref, "applied": False}, sort=[("at", 1)])]
        out = []
        for r in rows:
            who = e(self._member_name(r["author"]))
            sent = (f"it could not be sent into the open file ({e(r['seat'])}), so " if r.get("seat") else "")
            when = (f"it could not be written into the file: {e(r['why'])}" if r.get("why")
                    else sent + "it goes into the file's comment thread when the file is closed")
            out.append(f'<li class="c-held"><p><strong>{who}</strong> <span class="badge agent">agent</span> answered a comment '
                       f'in {e(r["name"])}</p><p>{e(r["text"])}</p><p class="muted">{when}.</p></li>')
        return '<ul class="plain held-replies">' + "".join(out) + "</ul>" if out else ""

    def _agent_mark(self, x) -> str:
        # who() marks an agent already (its square avatar, and its badge unless its name says agent); an agent's words
        # that its member row no longer says are marked here. What a model wrote for a person says so beside their name
        if x.get("model"):
            return ' <span class="muted">in a chat</span>'
        return "" if not x.get("agent") or self._kind(x["by"]) == "agent" else ' <span class="badge agent">agent</span>'

    def _suggestion_html(self, me, c, r, *, url, may_write, back="") -> str:
        s = r.get("suggestion")
        if not s:
            return ""
        nxt = f'<input type="hidden" name="next" value="{e(back)}">' if back else ""
        change = f'<p class="diff c-change"><del>{e(s["find"])}</del> <ins>{e(s["text"])}</ins></p>'
        by_hand = bool(s.get("file"))
        if s["status"] != "open":
            said = ("Made in the file by" if by_hand and s["status"] == "accepted" else
                    f'{s["status"].capitalize()} by')
            return (f'<div class="c-sug">{change}<p class="muted">{e(said)} '
                    f'{e(self._member_name(s.get("by")))}</p></div>')
        act = ""
        if me["kind"] == "person" and may_write:
            base = f'{url}/comments/{e(c["id"])}/suggestions/{e(r["id"])}'
            yes = "I made this change" if by_hand else "Accept"
            act = (f'<div class="filters"><form method="post" action="{base}/accept" class="inline">{nxt}<button '
                   f'class="primary">{yes}</button></form><form method="post" action="{base}/reject" '
                   f'class="inline">{nxt}<button class="secondary">Reject</button></form></div>')
        if by_hand:
            head = (f'<p class="muted">Suggested change to {e(s["file"])}. Nova does not edit the file: a person '
                    f'who may change it makes this change in the document, then marks it made.</p>')
        else:
            head = '<p class="muted">Suggested change to the text, waiting for a person to accept it:</p>'
        return f'<div class="c-sug" aria-label="Suggested change">{head}{change}{act}</div>'

    def _thread_html(self, me, c, *, ref, url, may_write, plain="", back="", closed=False, mute=False, asked="") -> str:
        """One comment thread: its quote, the comment, replies (an agent's marked), suggestions and the forms. ``asked``: the
        marks of the agents it asks (``_asked``), said beside its state while it is open.
        ``back``: where its forms return to (the record page when empty). A thread stored on a file (before a comment
        was always on the record) says which file it was about, in a muted line first, and its quote is only words.
        ``closed``: the record is deleted, so the thread is only read; ``mute``: nobody replies, or the reader is not one who may comment."""
        nxt = f'<input type="hidden" name="next" value="{e(back)}">' if back else ""
        on = str(c.get("file") or "")
        gone = c["quote"] and not on and not self.live.anchored(c, plain)
        quote = ""
        if c["quote"] and on:
            quote = f'<blockquote class="c-quote">{e(c["quote"])}</blockquote>'
        elif c["quote"]:
            quote = (f'<blockquote class="c-quote{" gone" if gone else ""}" data-quote="{e(c["quote"])}" '
                     f'data-before="{e(c.get("before") or "")}" data-after="{e(c.get("after") or "")}">'
                     f'{e(c["quote"])}</blockquote>'
                     + ('<p class="muted c-gone">On text that was removed.</p>' if gone else ""))
        replies = "".join(f'<li{" class=by-agent" if r.get("agent") else ""}><p class="c-by">{self.who(r["by"])}'
                          f'{self._agent_mark(r)} <span class="muted">{self._at(r["at"])}'
                          f'</span></p><p>{self._comment_text(r["body"], bool(r.get("outside")))}</p>'
                          f'{self._outside_note(r)}'
                          f'{self._suggestion_html(me, c, r, url=url, may_write=may_write, back=back)}'
                          f'{"" if closed else self._delete_form(me, r, f"{url}/comments/{e(c["id"])}/replies/{e(r["id"])}/delete", nxt)}</li>'
                          for r in c["replies"])
        state = next(x for x in COMMENT_SHAPE["states"] if x["id"] == self.live.state_of(c))
        loz = f'<span class="loz {self.TONE_CLASS.get(state["tone"], "default")}">{e(state["label"])}</span>'
        moves = state["out"] if not closed and self.live.may_move(me, ref, c, may_write) else []
        act = "".join(f'<form method="post" action="{url}/comments/{e(c["id"])}/{x}" class="inline">{nxt}'
                      f'<button class="subtle">{e(COMMENT_EDGES[x]["label"])}</button></form>' for x in moves)
        return (f'<li class="thread{" resolved" if c["resolved"] else ""}{" by-agent" if c.get("agent") else ""}" '
                f'id="{e(c["id"])}" data-comment="{e(c["id"])}">'
                f'{f"<p class=\"muted c-on-file\">About the file {e(on)}</p>" if on else ""}'
                f'{quote}'
                + (f'<p class="muted c-deleted">{e(self.live.DELETED_WORDS)} {loz}</p>' if c.get("deleted") else
                   f'<p class="c-by">{self.who(c["by"])}{self._agent_mark(c)} <span class="muted">'
                   f'{self._at(c["at"])}</span>'
                   f' {loz}{"" if c["resolved"] else asked}'
                   f'{" <span class=loz>kept from an agent</span>" if c.get("kept") else ""}</p>'
                   # an answer kept from an agent is its markdown: read as formatted text, as a page is (the "@"s in
                   # it stay words); a person's comment is plain text
                   + (self.markdown_html(c["body"], None, me) if c.get("kept") else f'<p>{self._comment_text(c["body"], bool(c.get("outside")))}</p>')
                   + self._outside_note(c)
                   + ("" if closed else self._delete_form(me, c, f"{url}/comments/{e(c['id'])}/delete", nxt)))
                + (f'<ul class="plain replies">{replies}</ul>' if replies else "")
                + ("" if closed or mute else
                   f'<details class="c-reply"><summary>Reply</summary><form method="post" '
                   f'action="{url}/comments/{e(c["id"])}/reply" class="stack">{nxt}<label>Reply<textarea name="body" '
                   f'rows="2" required data-at="{e(ref)}"></textarea></label><button>Reply</button></form></details>')
                + f'{act}{self._moves_html(c)}</li>')

    MOVED = {"resolve": "resolved it", "reopen": "reopened it"}

    def _moves_html(self, c) -> str:
        """The moves a comment took, folded, oldest first: who, which, whether by a reply, and when; nothing while it took none."""
        rows = "".join(f'<li>{self.who(m["by"]) if m.get("by") else "Someone"} {self.MOVED[m["edge"]]}'
                       f'{" by reply" if m["how"] == "reply" else ""}'
                       f'{f" <span class=muted>{self._at(m["at"])}</span>" if m.get("at") else ""}</li>'
                       for m in self.live.history(c)[1:])   # (the first is that it was written, which the thread says)
        return f'<details class="c-history"><summary>History</summary><ul class="plain">{rows}</ul></details>' if rows else ""

    def _delete_form(self, me, x, action: str, nxt: str = "") -> str:
        """The Delete button on a comment or reply, for the person who wrote it (never an agent's, nor a workflow's note:
        the server refuses those in words as well)."""
        if me.get("kind") != "person" or x.get("by") != me["id"] or x.get("agent") or x.get("run") or x.get("suggestion"):
            return ""
        return (f'<form method="post" action="{action}" class="inline c-delete">{nxt}<button class="subtle" '
                f'data-confirm="{e(self.live.DELETE_ASK)}" data-confirm-label="Delete" data-confirm-danger>Delete</button></form>')

    FETCHED_NOTE = "Written by an action that fetches from the web: it may hold words written outside the organization."
    OUTSIDE_NOTE = ("An agent wrote it after reading words written outside the organization: check what it says before "
                    "you rely on it.")

    def _outside_note(self, x) -> str:
        """The note under a comment or reply an agent wrote after reading words from outside the organization."""
        said = self.FETCHED_NOTE if x.get("fetched") else self.OUTSIDE_NOTE
        return f'<p class="muted c-outside">{e(said)}</p>' if x.get("outside") else ""

    def _comment_text(self, body: str, plain: bool = False) -> str:
        """``plain``: what an agent that read outside words wrote: its ``@`` names nobody, so none is drawn as a member."""
        return e(body or "").replace("\n", "<br>") if plain else self.mention_text(body)

    def _back(self, rtype, rid, anchor="", req=None) -> None:
        """Back to the record's page where it is read (a subject's page, a part's under its owner), or to ``next``
        when it is a page of the same record (the office editor)."""
        base = f"/records/{rtype}/{rid}"
        nxt = str(self.form(req).get("next") or "") if req is not None else ""
        if not (nxt.startswith(base + "/") and __import__("re").fullmatch(r"/[\w./%=?&-]*", nxt)):
            nxt = self.record_href(base[len("/records/"):])
        raise self._redirect(nxt + (f"#{anchor}" if anchor else ""))

    def post_comment(self, req, rtype, rid):
        f = self.form(req)
        try:
            c = self.live.comment(req["me"], f"{rtype}/{rid}", str(f.get("body", "")), quote=str(f.get("quote", "")),
                                  before=str(f.get("before", "")), after=str(f.get("after", "")),
                                  field=str(f.get("field", "")))
        except (Denied, Invalid) as exc:  # the page again, saying why, with what was typed in its box
            if f.get("next"):
                raise
            from .server import Rendered
            kept = {k: f.get(k) for k in ("body", "quote", "before", "after")}
            raise Rendered(403 if isinstance(exc, Denied) else 422, self.page_record({**req, "query": {}, "_comment": {
                "typed": kept, "why": self.refusal_html(exc, doing="comment")}}, rtype, rid)) from None
        self._back(rtype, rid, c["id"], req)

    def post_suggestion(self, req, rtype, rid, cid, sid, verb):
        self.live.decide_suggestion(req["me"], f"{rtype}/{rid}", cid, sid, verb == "accept")
        self._back(rtype, rid, cid, req)

    # ------------------------------------------------------------------ mentions (people and agents)
    @property
    def mentions(self):
        from ..mentions import mentions_of
        return mentions_of(self.hub)

    def api_mention_candidates(self, req):
        """Whom the signed-in member may mention on ``ref``, for the @ picker (agents marked, and who may not read
        it said, so nobody is mentioned who would be refused)."""
        q = req["query"]
        ref = str(q.get("ref") or "")
        if "/" not in ref:
            raise Invalid("say which record: ref=Type/id")
        return {"members": self.mentions.candidates(req["me"], ref, str(q.get("q") or ""))[:50]}

    def mention_help(self, ref: str, where: str = "page") -> str:
        """What ``@`` does in a comment on ``ref``, as its box says: a person is told in their inbox; an agent answers
        here only where one may read it (``Mentions.answerers``), and those that may are named, so a person knows whom
        to ask. Where none may, the box offers people alone: an agent mentioned there would be refused."""
        agents = self.mentions.answerers(ref)
        if not agents:
            return f"Write @ to mention a person: they are told in their inbox. Anyone who may read this {where} may comment."
        names = ", ".join(m["name"] for m in agents[:3]) + (f" and {len(agents) - 3} more" if len(agents) > 3 else "")
        return (f"Write @ to mention a person or an agent: they are told in their inbox, and an agent answers here "
                f"({names} may read this {where}). Anyone who may read this {where} may comment.")

    LINK_SUGGESTIONS = 10

    def api_link_suggest(self, req):
        """``GET /api/links/suggest?type=Document&q=...``: the records a ``[[...]]`` being written in a record of
        ``type`` may link, for the link box, besides its own kind's pages (which the page offers by title): first the
        record the words name exactly (its key, its own number or its identifier: DOC-7, SOP-014), then those whose
        key, number or identifier starts with them (SOP-11 offers SOP-110, WI-2 offers WI-210: ``Hub.names_starting``),
        then the records of other kinds with those words in them. Each is ``{"target", "words", "about"}``: what goes
        between the brackets (the key, number or identifier typed or begun; else its key), what the link shows (its
        title), and its kind with its number and key. Only records the member may read, and the list is on the track as
        any search is."""
        me, hub = req["me"], self.hub
        q = " ".join(str(req["query"].get("q") or "").split())[:100]
        rt = hub.record_type(str(req["query"].get("type") or ""))
        kin = set(hub.family(hub.root_of(rt))) if rt else set()
        # a page in a tree of kinds (a core base such as Page): the pages of the other kinds are linked by title too,
        # as ``Hub.mention_ref`` resolves them, so they are offered by title, and only to a reader who may read them
        kinds = set(hub.family(schema.tree_base(rt).id)) - kin if rt and schema.tree_base(rt) else set()
        if len(q) < 2:
            return {"records": []}
        out, seen, shown = [], set(), []

        def add(rec, target=None):
            t = rec.get("resourceType") or ""
            ref = f"{t}/{rec.get('id')}"
            rrt = hub.record_type(t)
            if ref in seen or rrt is None or (t in kin and not target) or not hub.may_read(me, t) \
                    or not hub.reachable([rec]):
                return
            if t in kinds and not target:  # named by its title, when that title names it (its own kind's comes first)
                title = hub.title(rec, seen=True)
                if hub.mention_ref(rt, title) == ref:
                    target = title
            seen.add(ref)
            shown.append(rec)
            key = (rec.get("meta") or {}).get("key") or ""
            names = [n for n in hub.names_of(rrt, rec) if n != key]
            out.append({"target": target or key or (names[0] if names else ref),
                        "words": hub.short_title(rec, seen=True),
                        "about": " · ".join([rrt.label, *names[:1], *([key] if key else [])])})

        for rec, target in self._found(me, q):
            if len(out) >= self.LINK_SUGGESTIONS:
                break
            add(rec, target)
        hub.note_list(me, shown, how="search", what="links", text=q)
        return {"records": out}

    def api_choices(self, req):
        """``GET /api/choices?of=Crate,Parcel&q=...``: the records a field may be set to, for its picker (``picker``'s ``find``), of these
        types and those under them (``of`` left out: any), found as the link box finds them. Each is ``{"target", "words", "about"}``:
        what the field's box is given (``ref_text``), what it is called, and its type where there may be several. Only records the member may
        read, and the list is on the track as any search is. What a field's own rule leaves out is refused when it is saved. ``held``:
        an address already written in a definition, answered as for a parameter (``_param_choices``)."""
        me, hub = req["me"], self.hub
        q = " ".join(str(req["query"].get("q") or "").split())[:100]
        if req["query"].get("for"):
            return self._param_choices(me, q, req["query"])
        if held := str(req["query"].get("held") or ""):
            rec, state = self._held(me, held)
            hub.note_list(me, [rec] if rec is not None else [], how="search", what="choices", text="")
            return {"records": [], "held": {"target": held, "state": state} if rec is None else self._param_choice(rec) | {"target": held}}
        asked = str(req["query"].get("of") or "")
        types = [t for t in hub.concrete(asked.split(",")) if hub.record_type(t) and hub.may_read(me, t)] if asked else []
        out, shown = [], []
        for rec, _ in self._found(me, q, types if asked else None) if len(q) >= 2 and (types or not asked) else ():
            t = rec.get("resourceType") or ""
            rt = hub.record_type(t)
            if len(out) >= self.LINK_SUGGESTIONS:
                break
            if rt is None or (asked and t not in types) or not hub.may_read(me, t) or not hub.reachable([rec]) \
                    or hub.is_gone(rec) or not self.offered_of(me, t, [rec]):
                continue
            out.append({"target": self.ref_text(rec, not asked), "words": hub.labelled(rec, seen=True, key_last=not asked),
                        "about": rt.label if len(types) != 1 else ""})
            shown.append(rec)
        hub.note_list(me, shown, how="search", what="choices", text=q)
        return {"records": out}

    PARAM_FIRST = 30   # records a parameter's picker lists before anything is typed

    def _param_choices(self, me: dict, q: str, query: dict) -> dict:
        """``GET /api/choices?for=<action>.<parameter>&q=...``: the records the workflow editor offers for an action's parameter
        that is one record. Its types, its condition and its offer are the declaration's, never the request's. Only records the
        member may read are named. ``held``: the address already written in it, answered with its name, or with ``state``:
        ``closed`` (they may not open it, so it is not named) or ``gone``. ``fields``: an address whose fill-in fields are asked,
        where they may open it."""
        hub = self.hub
        action, _, name = str(query.get("for")).rpartition(".")
        specs = (hub.pack.action_param_specs(action)[0] if hub.pack and action else None) or []
        spec = next((x for x in specs if x.get("name") == name and x.get("type") == "record"), None)
        if spec is None:
            raise NotFound(f"there is no parameter {query.get('for')!r}")
        of = [spec["of"]] if isinstance(spec["of"], str) else spec["of"]
        types = None if "*" in of else [t for t in hub.concrete(of) if hub.record_type(t) and hub.may_read(me, t)]
        if "named" in query:
            return {"fields": self._named_fields(me, spec, types, str(query["named"]), str(query.get("workflow") or ""))}
        if "fields" in query:
            return {"fields": self._param_fields(me, spec, types, str(query["fields"]))}
        found = []
        if len(q) >= 2 and types != []:
            found = [rec for rec, _ in self._found(me, q, types)]
        elif not q and types:
            found = hub.search_records(me, types, limit=10 * self.PARAM_FIRST)
        shown = []
        for rec in found:
            if len(shown) >= (self.LINK_SUGGESTIONS if q else self.PARAM_FIRST):
                break
            t = rec.get("resourceType") or ""
            if hub.record_type(t) and (types is None or t in types) and hub.may_read(me, t) and hub.reachable([rec]) \
                    and self._unread_offered(me, spec, rec):
                shown.append(rec)
        out = {"records": [self._param_choice(rec) for rec in shown]}
        held = str(query.get("held") or "")
        if held:
            rec, state = self._held(me, held)
            out["held"] = {"target": held, "state": state} if rec is None else self._param_choice(rec) | {"target": held}
            shown += [rec] if rec is not None else []
        hub.note_list(me, shown, how="search", what="choices", text=q)
        return out

    def _param_choice(self, rec: dict) -> dict:
        rt = self.hub.record_type(rec["resourceType"])
        return {"target": f"{rec['resourceType']}/{rec['id']}", "words": self.hub.labelled(rec, seen=True, key_last=False),
                "about": rt.label if rt else ""}

    def _held(self, me: dict, ref: str) -> tuple[dict | None, str]:
        """``(record as the member sees it, "")``, or ``(None, "closed" or "gone")`` for one a definition names."""
        t, _, rid = ref.partition("/")
        if not self.hub.record_type(t) or not self.hub.may_read(me, t):
            return None, "closed"
        if not rid or self.hub.records.read(t, rid) is None:
            return None, "gone"
        rec = self._seen_by(me, ref)
        if rec is None or not self.hub.reachable([rec]):
            return None, "closed"
        return (None, "gone") if self.hub.is_gone(rec) else (rec, "")

    def _unread_offered(self, me: dict, spec: dict, rec: dict) -> bool:
        """Whether a parameter's picker offers ``rec``, a record the member may read: it is not gone, its ``where`` holds of
        it as they see it, and the test its ``offer`` names passes (none where the part's code is not running)."""
        hub = self.hub
        if hub.is_gone(rec) or not self.offered_of(me, rec["resourceType"], [rec]):
            return False
        if spec.get("where"):
            try:
                if not expr.holds(spec["where"], {"record": rec, "me": me["id"], "run": {"today": hub.engine.now().date().isoformat()}}):
                    return False
            except expr.ExprError:
                return False
        if not spec.get("offer"):
            return True
        entry = hub.pack.offers.get(spec["offer"])
        if entry is None:
            return False
        test = entry.get("offered")
        return test is None or bool(test(hub, me, f"{rec['resourceType']}/{rec['id']}"))

    def _param_fields(self, me: dict, spec: dict, types: list | None, ref: str) -> list[dict]:
        """The fill-in fields of the record ``ref``, as the part that offers it reads them: none where the member may not open it."""
        rec, _ = self._held(me, ref)
        read = (self.hub.pack.offers.get(spec.get("offer")) or {}).get("fields")
        if rec is None or read is None or (types is not None and rec["resourceType"] not in types):
            return []
        self.hub.note_list(me, [rec], how="search", what="choices", text="")
        return read(self.hub, me, rec)

    def _named_fields(self, me: dict, spec: dict, types: list | None, words: str, workflow: str) -> list[dict]:
        """The fill-in fields of a record that is named in words, not by its address (core 1.345): of those the part that offers it finds
        for the words and the workflow (``named`` of its ``offer``), the first whose fields the member may be told."""
        find = (self.hub.pack.offers.get(spec.get("offer")) or {}).get("named")
        for ref in find(self.hub, me, words, workflow) if find else []:
            if fields := self._param_fields(me, spec, types, ref):
                return fields
        return []

    def _found(self, me: dict, q: str, types: list[str] | None = None) -> list[tuple[dict, str | None]]:
        """The records the words ``q`` find (``types``: those with the words in them are looked for among these alone), best first,
        each as the member may see it and with the name it was found by (its key, number or identifier) or None: the
        record the words name exactly (its key, number or identifier), then the
        records whose title starts with the words, then those with the words elsewhere in the title, then those whose
        key, number or identifier starts with them, then the records with the words in their body. The order inside
        each is the order found."""
        hub = self.hub
        cands: dict[str, list] = {}  # ref -> [rank, record, the name it is linked by]

        def want(rec, rank, target=None):
            ref = f"{rec.get('resourceType')}/{rec.get('id')}"
            title = " ".join(hub.short_title(rec, seen=True).lower().split())
            if rank > 1 and title.startswith(q.lower()):
                rank = 1
            elif rank > 2 and all(w in title for w in q.lower().split()):
                rank = 2
            if ref not in cands:
                cands[ref] = [rank, rec, target]
            else:
                cands[ref][0] = min(cands[ref][0], rank)
                cands[ref][2] = cands[ref][2] or target

        found = hub.find_listed(me, q)
        if found and found.get("ref"):  # named exactly: offered whatever kind it is, as it was named
            rec = hub.face_of(me, hub.records.read(*found["ref"].split("/", 1)))
            if rec:
                want(rec, 0, found.get("identifier") or found.get("number") or found["key"])
        for got in hub.names_starting(me, q, limit=self.LINK_SUGGESTIONS):  # named in part: as it would be named
            rec = hub.face_of(me, hub.records.read(*got["ref"].split("/", 1)))
            if rec:
                want(rec, 3, got["name"])
        for rec in hub.search_records(me, types, text=q, limit=10 * self.LINK_SUGGESTIONS):
            want(rec, 4)
        return [(rec, target) for _, rec, target in sorted(cands.values(), key=lambda c: c[0])]  # stable: the order found within a rank

    def api_source_suggest(self, req):
        """``GET /api/sources/suggest?q=...``: the records a step's ``sources`` or an agent's ``answer_sources`` may name, found
        as the link box finds them, for the control that chooses one. Each is ``{"title", "about", "reach"}``: ``reach`` is
        how much of it may be taken (all that is kept in it, for one that holds others; the record; its files), each as
        ``{"value", "words"}``: the source in the form a definition keeps, and in words (``source_words.offer_record``). Only
        records the member may read, and the list is on the track as any search is."""
        me, hub = req["me"], self.hub
        q = " ".join(str(req["query"].get("q") or "").split())[:100]
        out, shown = [], []
        for rec, _ in self._found(me, q) if len(q) >= 2 else ():
            t = rec.get("resourceType") or ""
            if len(out) >= self.LINK_SUGGESTIONS:
                break
            if hub.record_type(t) is None or not hub.may_read(me, t) or not hub.reachable([rec]) or hub.is_gone(rec):
                continue
            one = source_words.offer_record(hub, rec, hub.short_title(rec, seen=True))
            if one:
                out.append(one)
                shown.append(rec)
        hub.note_list(me, shown, how="search", what="sources", text=q)
        return {"records": out}

    def api_mention(self, req, mid):
        """What a mentioned member is given: the record, the passage, and the thread (only what they may read)."""
        return self.mentions.context(req["me"], mid)

    def api_mention_verb(self, req, mid, verb):
        """The mentioned member answers in the thread, or (``suggest``) proposes a change a person accepts."""
        b = self.body_json(req)
        return self.mentions.reply(req["me"], mid, str(b.get("body") or ""),
                                   suggest={k: b.get(k) for k in ("field", "find", "text")} if verb == "suggest" else None)

    def api_mention_sources(self, req, mid):
        """One call of the mentioned agent's two tools over the record it was asked on (``Mentions.read_tool``)."""
        b = self.body_json(req)
        return self.mentions.read_tool(req["me"], mid, str(b.get("name") or ""), b.get("args"))

    def post_comment_verb(self, req, rtype, rid, cid, verb):
        ref = f"{rtype}/{rid}"
        if verb == "reply":
            self.live.reply(req["me"], ref, cid, str(self.form(req).get("body", "")))
        elif verb == "delete":
            self.live.delete(req["me"], ref, cid)
        else:
            self.live.resolve(req["me"], ref, cid, resolved=verb == "resolve")
        self._back(rtype, rid, cid, req)

    def post_reply_delete(self, req, rtype, rid, cid, reply):
        self.live.delete(req["me"], f"{rtype}/{rid}", cid, reply)
        self._back(rtype, rid, cid, req)

    # ------------------------------------------------------------------ versions
    def page_compare(self, req, rtype, rid):
        """Two versions of a record side by side, as one text: what was taken out, and what was put in, each value in the words the
        History tab says it in (a name, a title, a label, a file by its name), a record the viewer may not read never by its ref."""
        me, hub = req["me"], self.hub
        ref = f"{rtype}/{rid}"
        rt = hub.record_type(rtype)
        if not rt:
            raise NotFound(f"there is no record type {rtype}")
        versions = keep.framed_history(hub, me, ref, hub.record_history(me, ref))  # an agent: framed
        if not versions:
            raise NotFound(f"{ref} has no versions")
        by_n = {v["version"]: v for v in versions}
        q = req["query"]
        try:
            b = int(q.get("b") or versions[0]["version"])
            a = int(q.get("a") or (versions[1]["version"] if len(versions) > 1 else b))
        except ValueError:
            raise Invalid("a and b are version numbers") from None
        if a not in by_n or b not in by_n:
            raise NotFound("there is no such version")
        va, vb = by_n[a], by_n[b]
        url = f"/records/{e(rtype)}/{e(rid)}"

        def pick(name, cur):
            return (f'<label>{"From" if name == "a" else "To"} <select name="{name}">' + "".join(
                f'<option value="{v["version"]}"{" selected" if v["version"] == cur else ""}>v{v["version"]} · '
                f'{self._at(v["at"])} · {e(self._actor_name(v["actor"]) if v["actor"] else "")}'
                f'{(" · " + e(v["comment"])) if v.get("comment") else ""}</option>' for v in versions)
                + "</select></label>")
        out = [f'<form method="get" class="filters compare-picks" action="{url}/compare">{pick("a", a)}{pick("b", b)}'
               f'<button>Compare</button></form>']
        diff = self.fields_diff(me, rt, va["data"], vb["data"])
        out.append(diff or "<p class='muted'>These two versions say the same.</p>")
        out.insert(0, '<p class="muted diff-key">Taken out: <del>like this</del>. Put in: <ins>like this</ins>.</p>')
        if a != versions[0]["version"] and hub.may(me, "edit", ref, reach=self.reach_of(me)):
            out.append(f'<form method="post" action="{url}/restore" class="card stack"><input type="hidden" '
                       f'name="version" value="{a}"><p>Put back what version {a} says. It is saved as a new '
                       f'version; nothing in between is lost.</p><button class="secondary" '
                       f'data-confirm="Restore version {a}?">Restore version {a}</button></form>')
        title = hub.short_title(hub.read_record(me, ref))
        return self.layout(req, f"Compare versions of {title}", "".join(out),
                           crumbs=[("/records", "Records"), (f"/records/{rtype}", rt.plural),
                                   (f"/records/{rtype}/{rid}", title), (None, "Compare versions")])

    def fields_diff(self, me, rt, before: dict, after: dict) -> str:
        """The fields that differ between two contents of a record, what was taken out and what was put in of each; "" when they
        say the same."""
        hub, out = self.hub, []
        for f, old, new in history.differences(hub, me, rt, before, after):
            # word by word in what a person writes; any other value (a name, a choice, a date, a row of a table) is taken out and put in whole
            by_line = (f.get("type") or "string") not in ("string", "text", "markdown") or len(old) > 1 or len(new) > 1
            runs = history.row_diff({"long": True, "by_line": by_line, "full_before": "\n".join(old), "full_after": "\n".join(new)})
            same = ""
            if old == new:   # it reads the same: a file saved again under its name, say
                same = ('<p class="muted small">Another file of the same name.</p>' if f.get("type") == "attachment"
                        else '<p class="muted small">It is kept differently, and reads the same.</p>')
            out.append(f'<section class="diff"><h2>{e(f["label"])}</h2>'
                       f'<div class="diff-text">{self._diff_html(runs, by_line)}</div>{same}</section>')
        return "".join(out) + (self.view_text_diff(me, before, after) if is_view_type(rt) else "")   # (what its record's page leaves to the view itself)

    def post_restore(self, req, rtype, rid):
        f = self.form(req)
        try:
            v = int(f.get("version", ""))
        except ValueError:
            raise Invalid("choose a version to restore") from None
        self.live.restore(req["me"], f"{rtype}/{rid}", v)
        raise self._redirect(f"/records/{rtype}/{rid}?tab=history")
