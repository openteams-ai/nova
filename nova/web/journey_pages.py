"""A record's History tab: its journey, nested (``Hub.record_journey``, nova/journey.py).

Across the top, the stages the record has been in, in order. Under it, one block per stage: when it got there and
how long it stayed; the work done there, each line marked by who did it (a person, an agent, or the workflow by
itself); and each move out of it, with what that move ran nested under it. What ran and was not needed, and the ways
out that were not taken, fold to one line each; what the reader may not see is one quiet line saying so.

The section fetches itself again while something is going on that no one here is doing (``data-live``: a job in the
queue or under way, an agent's work, a message on its way); the page's script swaps it in. Without the script, a
Refresh link.
"""
from __future__ import annotations

import html

from .. import package_history, schema
from ..hub import Invalid
from .holder import SPIN, agent_work_mark

e = html.escape


def span_words(seconds) -> str:
    """How long, in a few words: "41 s", "11 min", "2 h 5 min", "3 days"."""
    if seconds is None:
        return ""
    s = int(seconds)
    if s < 1:
        return "under a second"
    if s < 60:
        return f"{s} s"
    if s < 3600:
        return f"{s // 60} min"
    if s < 86400:
        h, m = s // 3600, s % 3600 // 60
        return f"{h} h {m} min" if m else f"{h} h"
    d = s // 86400
    return f"{d} day{'' if d == 1 else 's'}"


def _n(k: int, one: str, many: str) -> str:
    return f"{k} {one if k == 1 else many}"


class JourneyPages:
    STEP_WORDS = {"queued": "in the queue", "running": "under way", "done": "done",
                  "failed": "did not go through", "held": "waiting"}

    def journey_url(self, ref: str) -> str:
        """Where the History section alone is fetched from: the record's flat address (a part's too)."""
        return f"/records/{ref}/journey"

    def page_record_journey(self, req, rtype, rid):
        """The History section alone, for the page's script to fetch while it is live: read as the page is, with an
        ETag that changes only when the journey could have (``Hub.record_journey_token``), so a page that asks again
        and again is answered 304 without anything being built."""
        me, ref = req["me"], f"{rtype}/{rid}"
        rt, tag = self._alone(req, ref, lambda: self.hub.record_journey_token(me, ref))
        url = e(self.record_href(ref)) if rt.part_of else f"/records/{e(rtype)}/{e(rid)}"
        body = self._journey_html(me, rt, ref, url)
        return ({"Content-Type": "text/html; charset=utf-8", "ETag": tag}, body.encode())

    def _alone(self, req, ref: str, token):
        """What a section of a record's page asked for alone begins with: refused as the page is, and answered 304 when the
        asker already has it as it is (``token()``). The record's type, and the ETag to answer with."""
        from .server import Rendered
        rtype = ref.partition("/")[0]
        rt = self.hub.record_type(rtype)
        if not rt or rtype in self.hub.member_types():
            raise Invalid(f"there is no record type {rtype}")
        self.hub.read_record(req["me"], ref)  # refuses as the page does
        tag = '"' + token() + '"'
        asked = (req["headers"].get("if-none-match") or "").strip()
        if asked and tag in [t.strip().removeprefix("W/") for t in asked.split(",")]:
            raise Rendered(304, "", headers={"ETag": tag})
        return rt, tag

    # ------------------------------------------------------------------------------------------ the section
    def _journey_html(self, me, rt, ref: str, url: str) -> str:
        j = self.hub.record_journey(me, ref)
        stages = j["stages"]
        named = [st for st in stages if st["kind"] != "none"]
        strip = ""
        if len(named) > 1:
            strip = ('<ol class="jr-strip" aria-label="The stages it has been in, in order">' + "".join(
                f'<li{" class=now" if st["now"] else ""}><a href="#jr-{e(st["key"])}">{self._stage_loz(rt, st)}</a></li>'
                for st in named) + "</ol>")
        body = "".join(self._stage_html(me, rt, st) for st in stages)
        if not any(st["lines"] or st["moves"] for st in stages) and len(stages) < 2 and not stages[0]["entered"]:
            body = ""
        live = ""
        if j["live"]:
            live = (f'<p class="jr-live"><span class="muted small">Some of this is still going on.</span> '
                    f'<a href="{url}?tab=history&amp;hv=stages#journey">Refresh</a></p>')
        # the keys are the marks the lines carry: the avatar's shape for who did it, the gear for what no one did
        key = lambda kind, word: f'<span class="jr-k"><span class="av {kind}" aria-hidden="true"></span> {word}</span>'
        legend = ('<p class="jr-legend muted small">' + key("person", "a person") + key("agent", "an agent")
                  + key("service", "a service")
                  + '<span class="jr-k"><span class="jr-mark auto" aria-hidden="true">⚙\ufe0e</span> automation</span>'
                    '</p>') if body else ""
        rec = self.hub.records.read(*ref.split("/", 1)) or {}
        # the token says when to fetch again; the version, when the page around the section has gone stale
        attrs = f' data-at="{e(j["token"])}" data-version="{e(str((rec.get("meta") or {}).get("versionId", "")))}"'
        if j["live"]:
            attrs += f' data-live="{e(self.journey_url(ref))}"'
        if j["busy"]:
            attrs += " data-busy"
        inner = (strip + legend + f'<ol class="timeline jr-stages">{body}</ol>' + live) if body \
            else "<p class='muted'>Nothing has happened to it yet. Its first move will show here.</p>"
        return f'<section id="journey" class="jr" aria-label="How it got here"{attrs}>{inner}</section>'

    def _clock(self, ts, day=None) -> str:
        """A time inside a stage: the hour alone on the day the stage began (its heading says the day), else whole."""
        whole = self._at(ts)
        if day and whole[:10] == day and len(whole) > 11:
            return f'<time title="{whole}">{whole[11:]}</time>'
        return whole

    def _stage_loz(self, rt, st: dict) -> str:
        tone = self.TONE_CLASS.get(st["tone"] or "", None) or self._state_tone(st["state"], rt)
        return f'<span class="loz {tone}">{e(st["label"])}</span>'

    def _by(self, by: dict | None) -> str:
        """Who did it, marked by what they are: a person or an agent by their avatar and name (an agent's says so)."""
        if not by or by.get("kind") == "automatic" or not by.get("id"):
            return ""
        return self.who(by["id"])

    def _stage_html(self, me, rt, st: dict) -> str:
        head = self._stage_loz(rt, st) if st["kind"] != "none" else (
            '<span class="muted">Before its first stage</span>' if rt.lifecycle else '<span class="muted">Activity</span>')
        when = f'<span class="jr-when muted small">{self._at(st["at"])}</span>' if st["at"] else ""
        if st["now"]:
            took = '<span class="jr-took muted small">where it is now</span>'
        elif st["seconds"] is not None:
            took = f'<span class="jr-took muted small">for {e(span_words(st["seconds"]))}</span>'
        else:
            took = ""
        ent = st.get("entered")
        how = ""
        if ent:
            words = {"created": "created", "filed": "filed", "started": "started"}.get(ent["how"], "created")
            how = f'<span class="jr-how muted small">{e(words)}'
            if ent.get("by") and ent["by"]["kind"] != "automatic":
                how += f' by {e(ent["by"]["name"])}'
            if ent.get("from") and ent.get("label"):
                how += f' from {self.record_link(ent["from"])} (“{e(ent["label"])}”)'
            elif ent.get("work"):
                how += f' with “{e(ent["work"])}”'
            if ent.get("said"):
                how += f': {e(ent["said"])}'
            how += "</span>"
        # on the rail, in place of a dot: who or what put it in this stage, by the legend's marks
        by, dot = st.get("by"), ""
        if by and by.get("kind") == "automatic":
            dot = ('<span class="jr-dot auto" title="Moved here by automation" aria-hidden="true">'
                   '<span class="jr-mark auto">⚙\ufe0e</span></span>')
        elif by and by.get("id"):
            dot = (f'<span class="jr-dot" title="{e("Made" if ent else "Moved here")} by {e(by["name"])}" '
                   f'aria-hidden="true">{self._av(by["id"])}</span>')
        day = self._at(st["at"])[:10] if st["at"] else None
        # in the order it happened: a move that did not end the stage (a send-back's next pass starting) stands among
        # the lines it came before, the one that ended it last
        among: dict = {}
        for m in st["moves"]:
            if m.get("place") is not None:
                among.setdefault(m["place"], []).append(m)
        inner = ""
        run: list = []
        for i, ln in enumerate(st["lines"] + [None]):
            for m in among.get(i, []):
                inner += (f'<ul class="plain jr-lines">{"".join(run)}</ul>' if run else "") \
                    + self._move_html(me, rt, m, day)
                run = []
            if ln is not None:
                run.append(self._line_html(rt, ln, day))
        inner += f'<ul class="plain jr-lines">{"".join(run)}</ul>' if run else ""
        inner += "".join(self._move_html(me, rt, m, day) for m in st["moves"] if m.get("place") is None)
        if not inner:
            inner = '<p class="muted small jr-none">Nothing was done here.</p>' if not st["now"] else ""
        return (f'<li class="jr-stage{" now" if st["now"] else ""}{" by" if dot else ""}" id="jr-{e(st["key"])}">'
                f'<details open data-key="{e(st["key"])}"><summary>{dot}{head} {when} {took} {how}</summary>'
                f'{inner}</details></li>')

    # ------------------------------------------------------------------------------------------ lines
    def _line_html(self, rt, ln: dict, day=None) -> str:
        kind = ln["kind"]
        at = lambda ts: f' <span class="jr-at muted small">{self._clock(ts, day)}</span>' if ts else ""
        looked = self._looked_html(ln["retrievals"], day) if kind in ("edit", "package") and ln.get("retrievals") else ""
        if kind == "fold":
            n = ln["count"]
            if ln["what"] == "not-needed":
                items = "".join(f"<li>{e(t)}</li>" for t in ln["titles"])
                return (f'<li class="jr-line"><details class="jr-fold"><summary>{e(_n(n, "step", "steps"))} not '
                        f'needed here</summary><ul>{items}</ul></details></li>')
            words = (f'{_n(n, ln["classes"] + " step", ln["classes"] + " steps")}' if ln["what"] == "step"
                     else f'{_n(n, "change", "changes")} to {ln["classes"]} fields')
            return f'<li class="jr-line tl-hidden muted">{e(words)}, not shown to you</li>'
        if kind == "edit":
            if ln.get("placed"):
                text = ("Placed" if ln["placed"] == 1 else f"Placed {ln['placed']} times") \
                    + (", changing " + ", ".join(ln["changed"]) if ln["changed"] else "") \
                    + (" and fields you may not read" if ln["unread"] else "")
            elif ln["changed"]:
                text = "Changed " + ", ".join(ln["changed"]) + (" and fields you may not read" if ln["unread"] else "")
            elif ln["unread"]:
                text = "Changed fields you may not read"
            else:
                text = "Saved with no change to what it says"
            if ln.get("comment"):
                text += f": {ln['comment']}"
            return (f'<li class="jr-line jr-edit"><span class="jr-mark" aria-hidden="true">✎</span> {e(text)} '
                    f'<span class="jr-who">{self._by(ln["by"])}</span>{at(ln["at"])}{looked}</li>')
        if kind in ("relocated", "rekeyed"):
            return (f'<li class="jr-line jr-edit"><span class="jr-mark" aria-hidden="true">→</span> '
                    f'{"Moved" if kind == "relocated" else "Key changed"} from {e(ln["from"])} to {e(ln["to"])} <span class="jr-who">{self._by(ln["by"])}</span>'
                    f'{at(ln["at"])}</li>')
        if kind in ("assigned", "reported"):
            return (f'<li class="jr-line jr-edit"><span class="jr-mark" aria-hidden="true">→</span> '
                    f'{"Given" if kind == "assigned" else "Reporter changed"} to {e(ln["to"])} <span class="jr-who">{self._by(ln["by"])}</span>{at(ln["at"])}</li>')
        if kind == "stayed":
            return (f'<li class="jr-line jr-edit"><span class="jr-mark" aria-hidden="true">→</span> '
                    f'{e(ln["text"])}: {e(ln["why"])} <span class="jr-who">{self._by(ln["by"])}</span>{at(ln["at"])}</li>')
        if kind in ("listed", "drafts"):
            return (f'<li class="jr-line jr-edit"><span class="jr-mark" aria-hidden="true">→</span> '
                    f'{e(ln["text"])} <span class="jr-who">{self._by(ln["by"])}</span>{at(ln["at"])}</li>')
        if kind in ("deleted", "restored"):
            why = f': {e(ln["why"])}' if ln.get("why") else ""
            return (f'<li class="jr-line jr-edit"><span class="jr-mark" aria-hidden="true">{"×" if kind == "deleted" else "↺"}</span> '
                    f'{kind.capitalize()}{why} <span class="jr-who">{self._by(ln["by"])}</span>{at(ln["at"])}</li>')
        if kind == "signature":
            return (f'<li class="jr-line jr-edit"><span class="jr-mark" aria-hidden="true">✎</span> '
                    f'Signed {e(repr(ln["meaning"]))} by {e((ln["by"] or {}).get("name") or "someone")}'
                    f'{at(ln["at"])}</li>')
        if kind == "package":
            m, note = ln["move"], ln["move"]["note"]
            to = f' <span class="jr-arrow" aria-label="to">→</span> {e(m["to_label"])}' if m["to"] else ""
            said = package_history.words({**m, "package": ln["package"], "covers": ln["covers"]}, self._lower(rt.label))
            words = self._through({**ln["package"], "words": said}, to)
            wrote = (f'<p class="jr-handnote small"><span class="muted">Note from</span> {self._by(note["by"]) or "someone"}: '
                     f'{e(note["text"])}</p>' if note else "")
            return (f'<li class="jr-line jr-edit jr-package"><span class="jr-mark" aria-hidden="true">📦</span> <span>{words}</span> '
                    f'<span class="jr-who">{self._by(ln["by"])}</span>{at(ln["at"])}{wrote}{looked}</li>')
        if kind == "note":
            title = f'“{e(ln["title"])}”'
            said = {"began": "began" + (" again" if ln.get("again") else ""), "finished": "finished",
                    "cancelled": "was cancelled", "stopped": "was stopped"}[ln["what"]]
            text = f"{title} {said}"
            if ln.get("why"):
                text += f": {e(ln['why'])}"
            return (f'<li class="jr-line jr-note muted"><span class="jr-mark" aria-hidden="true">·</span> {text} '
                    f'<span class="jr-who">{self._by(ln.get("by"))}</span>{at(ln["at"])}</li>')
        if kind == "handover":
            what = ln["what"]
            name = lambda p, alt="someone": e((p or {}).get("name") or alt)  # noqa: E731
            who = name(ln["by"], "someone" if what != "passed" else "an agent")
            title = f'<b>{e(ln["title"])}</b>'
            mark, said = {
                "asked-again": ("↺", f"{who} asked the agent again on {title}"),
                "passed": ("↑", f"{who} passed this to people on {title}"),
                "claimed": ("→", f"{who} took {title}"),
                "released": ("←", f"{who} gave {title} back"),
                "late": ("!", f"{title} missed its deadline" + (f" (late {ln['level']} times)" if ln.get("level", 1) > 1
                                                                 else "")),
                "passed-on": ("→", f"{who} passed {title} on" + (f" to {name(ln.get('to'))}" if ln.get("to") else "")),
            }.get(what, ("→", ""))
            if what == "switched-off":  # not "gave it back": the person went off, and the work went with the choice made
                gone = name(ln.get("from"), "Its holder")
                where = f"to {name(ln.get('to'))}" if ln.get("to") else "back to the queue"
                mark, said = "←", f"{gone} was switched off: {title} went {where}"
            elif what == "reassigned":
                was, now = ln.get("from"), ln.get("to")
                mark = "→"
                said = (f"{who} gave {title} to {name(now)}" if not was else
                        f"{who} moved {title} from {name(was)} to {name(now)}" if now else
                        f"{who} moved {title} from {name(was)} back to the queue")
            why = f': “{e(ln["note"][:2000])}”' if ln.get("note") else ""
            return (f'<li class="jr-line jr-note"><span class="jr-mark" aria-hidden="true">{mark}</span> '
                    f'{said}{why}{at(ln["at"])}</li>')
        return self._work_html(ln, day)

    SPIN = SPIN

    def _work_html(self, ln: dict, day=None) -> str:
        status, what, by = ln["status"], ln["what"], ln.get("by")
        going = ln.get("going") or {"state": ""}   # what agents have of it now
        spin = self.SPIN if going["state"] in ("queued", "running") else ""
        title = f'<b>{e(ln["title"])}</b>'
        took = f', after {e(span_words(ln["seconds"]))}' if ln.get("seconds") else ""
        cls, said, who = "person", "", self._by(by)
        if what == "automatic":
            cls = "auto"
        elif by and by.get("kind") == "agent":
            cls = "agent"
        if what == "wait":
            cls = "auto"
            said = {"done": f'over{took}', "timed-out": f'ended without it{took}', "waiting": "waiting",
                    "failed": "did not go through", "cancelled": "stopped with its work",
                    "withdrawn": "no longer needed"}.get(status, status)
            took = ""
        elif status == "done":
            said = "decided" if what == "decision" else "done"
            if ln.get("via_move"):
                said += " by making the move below"
            if ln.get("chose"):
                said += f': “{e(ln["chose"])}”'
            if ln.get("signed"):
                said += ", signed"
            if ln.get("approved_by"):
                said += f', approved by {e(ln["approved_by"])}'
        elif status == "failed":
            said = '<span class="ra-word bad">did not go through</span>'
            if ln.get("error"):
                said += f' <span class="muted small">{e(str(ln["error"])[:200])}</span>'
        elif status in ("queued", "running"):
            said = agent_work_mark(status, words=self.STEP_WORDS[status])
        elif status == "waiting" and ln.get("later"):   # an action that is not done: how far it says it is
            said = e(ln["later"])
        elif status == "open":
            # who it is waiting for: the one it is assigned to, else whoever of the role takes it
            to = ln.get("assigned")
            said = "to do" + (f', for {e(to["name"])}' if to else f', for the {e(ln["for"])}' if ln.get("for") else "")
            said += "" if to else ", no one has taken it"
            if ln.get("people") or ln.get("unseen"):  # once per person: who each piece is with, and how many are left
                said = spin + f'to do, for {self._people_said(ln)}'
            elif going["state"] == "queued":  # in an agent's queue: it takes the work by itself
                said = agent_work_mark("queued", words=f'{self.STEP_WORDS["queued"]}, for {self._names(going["by"])}')
            elif going["state"]:
                said = f'to do, for {e(self._names(going["by"]))}'
        elif status == "taken":
            said = "to do, taken" if cls != "agent" else agent_work_mark("running", words="being worked on") if going["state"] != "no-worker" else "taken"
            if ln.get("people") or ln.get("unseen"):
                said = spin + f'to do, taken by {self._people_said(ln)}'
        elif status == "held":
            said = "waiting for approval"
        elif status == "withdrawn":
            said = "no longer needed"
        elif status == "cancelled":
            said = "not done: its work was stopped"
        if what != "wait" and ln.get("people") and status in ("open", "taken") and ln.get("of", 0) > 1:
            said += f' ({ln["still"]} of {ln["of"]} still to do)'
        if status in ("open", "taken", "held") and ln.get("since"):
            said += f', open since {e(ln["since"])}'
        if going["state"] == "no-worker":
            said += ". " + agent_work_mark("no-worker", self._names(going["by"]), why=going["why"])
        mark = {"auto": '<span class="jr-mark auto" aria-hidden="true">⚙\ufe0e</span>'}.get(cls, "")
        if what == "wait":
            mark = '<span class="jr-mark auto" aria-hidden="true">◷</span>'
        tail = f'{took}' if status == "done" else ""
        when = ln.get("done_at") or ln.get("at")
        at = f' <span class="jr-at muted small">{self._clock(when, day)}{e(tail)}</span>' if when else ""
        going = " jr-going" if ln.get("going") or status in ("queued", "running", "taken") and cls != "person" else ""
        passed, p = "", ln.get("passed")
        if p and not p["up"]:  # someone who gave it back, said under the work it left open (passed up: its own line)
            why = f': “{e(p["note"][:300])}”' if p.get("note") else ""
            if p.get("off"):  # its holder was switched off: not "gave it back"
                passed = (f'<span class="jr-passed muted small">{self._by(p["off"])} was switched off; the work went '
                          f'back to the queue at {self._clock(p["at"], day)}{why}</span>')
            else:
                passed = (f'<span class="jr-passed muted small">{self._by(p["by"])} gave it back'
                          f' at {self._clock(p["at"], day)}{why}</span>')
        thoughts = "".join(self._thought_html(t, len(ln.get("thoughts") or []) > 1) for t in ln.get("thoughts") or [])
        looked = self._looked_html(ln["retrievals"], day) if ln.get("retrievals") else ""
        refused = "".join(self._refusal_html(r, day) for r in ln.get("refusals") or [])
        outside = (f'<span class="jr-outside muted small">'
                   f'{e(self.outside_words(ln["outside"], (ln.get("by") or {}).get("name"), said=True))}</span>'
                   if ln.get("outside") else "")
        given = ln.get("frames") or []
        given = (f'<span class="jr-frames muted small">given the Frame{"" if len(given) == 1 else "s"} {e(", ".join(given))}</span>'
                 if given else "")
        if status in ("open", "taken", "held") and said:
            title += ":"  # the work, then where it stands: "Review the draft: to do, for the reviewer role"
        return (f'<li class="jr-line jr-work jr-{cls} jr-{e(status)}{going}">{mark}{title} '
                f'<span class="jr-said">{said}</span> <span class="jr-who">{who}</span>{at}{passed}{given}{outside}{refused}'
                f'{thoughts}{looked}</li>')

    LOOKED_SHOWN = 300   # calls listed under one piece of work: a step that works through a long list can make thousands
    OUTSIDE_MARKS = {"search": "Outside search", "fetch": "Outside page", "mcp": "Outside tool"}
    # why a call brought nothing back, by the status the track has of it
    NOT_BACK = {"refused": "Nova refused the call", "blocked": "Nova does not allow that address",
                "error": "it answered with an error", "unavailable": "this server could not make the call"}

    def _doc_link(self, d: dict) -> str:
        """A document as the version read: its key and title, and its file where that has a name of its own; a link only where the
        viewer was given one."""
        name = str(d.get("file") or "")
        words = e(f'{d["key"]} {d["title"]}' + (f" ({name})" if name and name.rpartition(".")[0] != d["title"] else ""))
        return f'<a href="{e(d["href"])}">{words}</a>' if d.get("href") else words

    def _outside_look(self, o: dict, status) -> str:
        """A call an agent made to the outside: a web search, a page it asked for, or a tool of an outside server. Marked as
        that; one that brought nothing back says so, never that something was read. The address of a page that answered is a
        link when it is http or https, opened in a new tab; any other is words."""
        ok = status == "ok"
        if o["kind"] == "search":
            said = f'{"Searched" if ok else "Tried to search"} the web for “{e(o["query"] or "")}”'
        elif o["kind"] == "fetch":
            url = e(o["url"] or "")
            link = (f'<a href="{e(o["href"])}" target="_blank" rel="noopener noreferrer nofollow">{url}'
                    f'<span aria-hidden="true"> ↗</span><span class="visually-hidden"> (opens in a new tab)</span></a>'
                    if o.get("href") else url)
            said = (f"Tried to read {link}" if not ok else f"Opened {link}, which held nothing to read" if not o["read"]
                    else f"Read {link}" + (f', from character {o["start"]:,} on' if o.get("start") else ""))
        else:
            tool = f' ({e(o["tool"].replace("_", " "))})' if o.get("tool") else ""
            said = f'{"Asked" if ok else "Tried to ask"} {e(o.get("server") or "an outside tool")}{tool}'
        return (f'<span class="loz default">{self.OUTSIDE_MARKS[o["kind"]]}</span> {said}'
                + ("" if ok else f': {self.NOT_BACK.get(status, "nothing came back")}'))

    def _sources_look(self, c: dict) -> str:
        """A search or a read of the organization's documents, in words. That there are documents the viewer may not read is said, not which
        or how many, and then the query is not shown."""
        docs, unseen, read = c.get("documents") or [], bool(c.get("unseen")), c["tool"] == "sources_read"
        if c.get("status") == "refused":
            return f'Tried to {"read a document" if read else "search the documents"}: Nova refused the call'
        first, last = c.get("span") or [next((p.get("n") for d in docs for p in d.get("passages") or []), None)] * 2
        # which passages a read gave, counted from 1 for people (the agent's own numbers start at 0)
        which = "" if not read or first is None else (
            f", passage {first + 1}" if first == last else f", passages {first + 1} to {last + 1}")
        parts = []
        for d in docs:
            ps = [p for p in d.get("passages") or [] if p.get("where")]
            place = f' ({"from " if read and first != last else ""}{e("; ".join(dict.fromkeys(p["where"] for p in ps)))})' if ps else (
                ' <span class="muted">(place not recorded)</span>' if not d.get("placed") else "")
            parts.append(self._doc_link(d) + place + which + (' <span class="loz success">cited</span>' if d.get("cited") else ""))
        if unseen:
            parts.append("documents you may not read")
        what = ", ".join(parts[:-1]) + " and " + parts[-1] if len(parts) > 1 else "".join(parts)
        if read:
            if not parts:
                return ("Asked for a document whose file its model is not given" if c.get("status") == "withheld"
                        else "Asked for a document that is not among those it may read here")
            return f"Read {what}"
        head = (f"Searched for “{e(c['query'])}”" if c.get("query")
                else "Searched the documents (query not shown)" if c.get("query_hidden") else "Searched the documents")
        if not parts:
            return f"{head}: nothing came back"
        n = int(c.get("found") or 0) or sum(len(d.get("passages") or []) for d in docs) or len(docs)
        return f'{head}: {"passages" if unseen else schema.counted(n, "passage")} from {what}'

    def _looked_html(self, calls: list[dict], day=None) -> str:
        """What an agent looked up in the step, folded under the line: each call in words, in the order made, each document a
        link to the version read, and under them what Nova keeps of what came from outside."""
        items = "".join(
            f'<li>{self._outside_look(c["outside"], c.get("status")) if c.get("outside") else self._sources_look(c)} '
            f'<span class="jr-at muted small">{self._clock(c["at"], day)}</span></li>' for c in calls[:self.LOOKED_SHOWN])
        key, more = e(f'looked-{calls[0]["at"]}'), len(calls) - self.LOOKED_SHOWN
        notes = [f"The first {self.LOOKED_SHOWN} are listed; {more:,} more {'is' if more == 1 else 'are'} on the track."] if more > 0 else []
        back = {c["outside"]["kind"] for c in calls if c.get("outside") and c.get("status") == "ok"}
        if back:
            notes.append("Nova keeps no copy of what came from outside" + (
                ", nor the words an outside tool was asked with" if "mcp" in back else "")
                + ("; a page may have changed since." if "fetch" in back else "."))
        said = f'<p class="muted small">{" ".join(notes)}</p>' if notes else ""
        return (f'<details class="jr-looked" data-key="{key}"><summary>Looked up ({len(calls):,})</summary>'
                f'<ul class="jr-looked-list" data-scroll-key="{key}">{items}</ul>{said}</details>')

    @staticmethod
    def _names(people: list[dict]) -> str:
        """Names in a list: "Priya", "Priya and Daniel", "Priya, Daniel and Chloe"."""
        names = [str(p.get("name") or "") for p in people if p.get("name")]
        return ", ".join(names[:-1]) + " and " + names[-1] if len(names) > 1 else "".join(names)

    def _people_said(self, ln: dict) -> str:
        """Whom the pieces of work done once per person are with: the names the viewer may see, and the pieces they
        may not see counted, never named."""
        said = e(self._names(ln.get("people") or []))
        n = int(ln.get("unseen") or 0)
        if not n:
            return said
        more = f'{n} piece{"s" if n > 1 else ""} of work you may not see'
        return f"{said} and {more}" if said else more

    ORDINALS = ("first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth", "ninth", "tenth")

    def _refusal_html(self, r: dict, day=None) -> str:
        """An agent's answer the hub refused, under the work it was for: whose, which of its answers, and why."""
        n = r.get("attempt") or 1
        nth = self.ORDINALS[n - 1] if 0 < n <= len(self.ORDINALS) else f"answer {n}"
        who = (r.get("by") or {}).get("name") or "the agent"
        why = "; ".join(r.get("problems") or []) or "it did not pass Nova's checks"
        return (f'<span class="jr-refused muted small">Nova refused {e(who)}’s {e(nth)} answer at '
                f'{self._clock(r["at"], day)}: {e(why)}</span>')

    def _thought_html(self, t: dict, several: bool) -> str:
        """What the model thought on one attempt, folded: still coming (with the spinner), or how it ended. The page
        keeps it open, and scrolled to its end, while it is fetched again."""
        took = span_words(t["seconds"]) if t.get("seconds") else "under a second"
        said = {None: f'{self.SPIN}Thinking now',
                "answered": f"Thought for {took}, then answered",
                "escalated": f"Thought for {took}, then passed it to a person",
                "failed": f"Thought for {took}; then its model failed",
                "looped": f"Went round in a loop after {took}, and was stopped",
                "stopped": f"Thought for {took}, and stopped before it answered"}.get(t["end"], f"Thought for {took}")
        if t.get("refused"):
            said += "; the answer was not taken"
        # the words are the thinking's size, not the answer's: said beside the thought, in brackets
        size = f'{t["words"]:,} words' + (" so far" if t["going"] else "")
        if f"Thought for {took}" in said:
            said = said.replace(f"for {took}", f"for {took} ({size})", 1)
            size = ""
        head = (f"Attempt {t['attempt']}: " if several else "") + said
        model = f' · {e(t["model"])}' if t.get("model") else ""
        cut = (f'<p class="muted small">{t["cut"]:,} characters from the middle are left out.</p>'
               if t.get("cut") else "")
        return (f'<details class="jr-think{" going" if t["going"] else ""}{" looped" if t["end"] == "looped" else ""}" '
                f'data-key="think-{e(t["key"])}"><summary>{head} <span class="muted small">{size}{model}</span>'
                f'</summary>{cut}<pre class="jr-think-text" data-scroll-key="think-{e(t["key"])}">{e(t["text"])}</pre>'
                f'</details>')

    # ------------------------------------------------------------------------------------------ moves
    def _move_html(self, me, rt, m: dict, day=None, nested: bool = False) -> str:
        how, status = m["how"], m["status"]
        loz = f'<span class="loz {self._state_tone(m["to"], rt)}">{e(m["to_label"])}</span>' \
            if m.get("to_label") else ""
        to = f'<span class="jr-arrow" aria-label="to">→</span> {loz}' if loz else ""
        if how == "hand":
            name = f'<b>{e(m["label"])}</b>' if m.get("label") else "<b>Moved</b>"
            tag = '<span class="jr-tag">by hand</span>'
        elif how == "auto":
            name, tag = "<b>Moved</b>", '<span class="jr-tag">automation</span>'
        else:
            name = f'<b>{e(m["label"])}</b>' if m.get("label") else "<b>Moved on</b>"
            tag = ""
        if loz and how != "auto" and " ".join(str(m.get("label") or "").split()).casefold() \
                == " ".join(m["to_label"].split()).casefold():
            name, to = loz, ""  # named by the state it enters ("Proposed", into Proposed): the word once, not twice
        said = {"going": f'<span class="jr-word going">{self.SPIN}under way</span>',
                "failed": '<span class="ra-word bad">did not go through</span>',
                "fell-back": '<span class="jr-word">went there instead</span>'}.get(status, "")
        who = self._by(m.get("by"))
        at = f'<span class="jr-at muted small">{self._clock(m["at"], day)}</span>' if m.get("at") else ""
        extra, wrote_fold = [], ""
        values = m.get("values") or []
        if len(values) > 2:  # a move that wrote a lot: one line to open
            items = "".join(f"<li>{e(label)}: {e(str(v))}</li>" for label, v in values)
            wrote_fold = (f'<details class="jr-fold"><summary>{len(values)} fields filled in'
                          f'{" (and fields you may not read)" if m.get("unread") else ""}</summary>'
                          f'<ul>{items}</ul></details>')
        elif values:
            extra.append("with " + "; ".join(f"{e(label)}: {e(str(v))}" for label, v in values)
                         + (" (and fields you may not read)" if m.get("unread") else ""))
        elif m.get("unread"):
            extra.append("with fields you may not read")
        if m.get("signed"):
            extra.append(f'signed {e(repr(m["signed"]["meaning"]))} by '
                         f'{e((m["signed"]["by"] or {}).get("name") or "someone")}')
        if m.get("comment"):
            extra.append(e(m["comment"]))
        wrote = f'<p class="jr-wrote muted small">{"; ".join(extra)}</p>' if extra else ""
        if m.get("note"):  # the Note given with the answer that took this move, and who wrote it
            wrote += (f'<p class="jr-handnote small"><span class="muted">Note from</span> '
                      f'{self._by(m["note"]["by"]) or "someone"}: {e(m["note"]["text"])}</p>')
        ran = [{"state": s["status"], "title": s["title"], "error": s.get("error"), "said": s.get("said"),
                "message": s.get("message"),
                "message_id": s.get("message_id"), "message_why": s.get("message_why"),
                "started": s.get("started") or [], "hidden": False, "retried": s.get("retried") or [],
                "ms": s.get("ms"), "since": s.get("since")} for s in m.get("steps") or []]
        ran += [{"hidden": True}] * int((m.get("hidden") or {}).get("count") or 0)
        steps = self._ran_list_html(me, ran)
        folds = ""
        nn = m.get("not_needed")
        if nn:
            folds += (f'<details class="jr-fold"><summary>{e(_n(nn["count"], "step", "steps"))} not needed</summary>'
                      f'<ul>{"".join(f"<li>{e(t)}</li>" for t in nn["titles"])}</ul></details>')
        then = "".join(self._move_html(me, rt, t, day, nested=True) for t in m.get("then") or [])
        if then:
            then = f'<div class="jr-then"><p class="muted small">Then, by automation:</p>{then}</div>'
        return (f'<div class="jr-move jr-{e(how)} jr-{e(status)}{" nested" if nested else ""}">'
                f'<div class="jr-move-head"><span class="jr-rail" aria-hidden="true">↓</span> {name} {to} {tag} '
                f'{said} <span class="jr-who">{who}</span> {at}</div>{wrote}{steps}{wrote_fold}{folds}{then}</div>')
