"""The top of a record's page (#610): the path to it, its title, one line about it and its actions.

Each thing is said once. The path says where the record is kept and ends in its key; the title does not say the state (the
workflow strip does) nor what the line under it says; the line names whom or what the record is about, with the first of the
facts its type gives and the rest under More. A warning (a hazard, information withheld) is under that line, in sight.
Edit is beside the title and everything done now and then is in the "…" menu: handing the work on, following, the workflow, why
something can't be done here, and, last and in red, what sets the record aside.
"""
from __future__ import annotations

import html
import re
import urllib.parse

from .. import doable
from .. import schema
from ..hub import Denied, NotFound
from ..groups import GROUP_TYPE
from ..people import MEMBER_KINDS, is_member_type
from ..setup_space import SETUP_REF, SETUP_TYPE

e = html.escape
FACTS = 4  # how many facts the line under the title says before More


def unsaid(title: str, said) -> str:
    """``title`` without the parts of it that are said right beside it (``said``: words, whatever their case): a part in brackets,
    or one after a semicolon or a middle dot, as "Visit Tue Dec 8; in workshop; note being drafted" where the strip says the
    note is being drafted. Its first part always stays, and a title never loses a word from inside a part."""
    drop = {" ".join(str(x).split()).casefold() for x in said if x}

    def left(parts: list[str]) -> list[str]:
        return [x for x in parts if " ".join(x.split()).casefold() not in drop]

    def brackets(m: re.Match) -> str:
        parts = re.split(r"[;,]\s+", m.group(3))
        keep = left(parts)
        return m.group(0) if keep == parts else f"{m.group(1)}{m.group(2)}{', '.join(keep)}{m.group(4)}" if keep else ""

    out = re.sub(r"(\s*)([(\[])([^()\[\]]*)([)\]])", brackets, title)
    first, *rest = re.split(r"(;\s+|\s+·\s+)", out)
    for sep, part in zip(rest[::2], rest[1::2]):
        first += sep + part if left([part]) else ""
    return first.strip() or title


class RecordHead:
    def head_routes(self, R):
        T, I = r"(?P<rtype>[A-Za-z][\w]*)", r"(?P<rid>[\w.-]+)"  # noqa: E741
        R("GET", rf"/records/{T}/{I}/not-allowed", self.page_not_allowed)
        R("GET", r"/items/(?P<iid>[\w-]+)/(?P<verb>take-over|release)", self.page_hand_on)

    def record_frame(self, me, rt, rec: dict, ref: str, *, title: str, line: str = "", warnings: str = "", actions: str = "") -> str:
        """The top of a record's page, for ``layout``'s ``frame``."""
        path = "".join(f'<li><a href="{e(href)}"{f" title={chr(34)}{e(tip)}{chr(34)}" if tip else ""}{" aria-current=page" if here else ""}>'
                       f'{e(words)}</a></li>' for href, words, tip, here in self.record_path(me, rt, rec, ref))
        from .records_pages import keep_dates
        head, limited = f"<h1>{keep_dates(title)}</h1>", self.limit_word(me, rt, ref)
        if limited:
            head = f'<div class="rec-title">{head}{limited}</div>'
        return (f'<nav class="crumbs" aria-label="Where it is kept"><ol>{path}</ol></nav>'
                f'<div class="pagehead">{head}{f"<div class=actions>{actions}</div>" if actions else ""}</div>'
                f'{line}{warnings}')

    # ------------------------------------------------------------------------------------------ the path
    def record_path(self, me, rt, rec: dict, ref: str) -> list[tuple[str, str, str, bool]]:
        """Where a record is kept, as ``(address, words, tooltip, whether it is this page)``: a part under its owner (its key) and
        the owner's section that lists it, but not whom it is about, whom the line under the title names; a record in a tree
        under its space and folders; any other under its type's list, after Setup where no space holds it. Last its own key, the address people quote for it. A
        person, a group and a definition are in Setup, under the list of their kind (a person is under the team in an organization with no
        such space), and their name is all a person and a group go by."""
        hub = self.hub
        if is_member_type(rt):
            kind = rec.get("kind")
            return [(f"/records/{SETUP_REF}", "Setup", "", False), (f"/records/{rt.id}", MEMBER_KINDS.get(kind, rt.plural), "", False)] if hub.found_in_setup(ref) else [("/team", "Team", "", False)]
        if ref.startswith(f"{GROUP_TYPE}/") and hub.found_in_setup(ref):   # (named by its name, as a person is)
            return [(f"/records/{SETUP_REF}", "Setup", "", False), (f"/records/{rt.id}", rt.plural, "", False)]
        if ref == SETUP_REF:
            return [(f"/records/{rt.id}", rt.plural, "", False)]
        if (of := hub.definition_of(ref)) or hub.found_in_setup(ref) and rt.id not in hub.types_in_no_space():
            home = [(f"/records/{SETUP_REF}", "Setup", "", False)] if hub.setup_type() is not None else []
            key = None if of or hub.module_at(ref) else hub.key_of(ref)
            return [*home, (f"/records/{rt.id}" if home or not of else self._page_of(of[0], "").rstrip("/"), rt.plural, "", False),
                    *([(f"/{key}", key, "Its key: this address opens it", True)] if key else [])]
        owner = hub.owner_of(rec)
        o = self._seen(me, owner) if owner and self._may_read(me, owner.split("/", 1)[0]) else None
        if o:
            ort, href = hub.record_type(owner.split("/", 1)[0]), self.record_href(owner)
            up = []
            if not self.is_subject_type(ort.id):
                up = [x[:3] for x in self.record_path(me, ort, o, owner)] if ort.part_of else []
                up = up if up and up[-1][1] == hub.key_shown(o) else [*up, (href, hub.key_shown(o) or hub.short_title(o), "")]
                up[-1] = (href, up[-1][1], hub.short_title(o))
            out = [*up, (f"{href}#part-{rt.id}", rt.plural, "")]
        else:
            ups = hub.ancestors(me, ref)
            in_space = bool(ups) and any(hub.is_a(ups[0]["resourceType"], sp) for sp in hub.space_types())
            top = ups[0] if ups else rec   # what no space holds is in Setup, and the way back starts there
            setup = not in_space and hub.found_where(top) == SETUP_REF
            out = [*(((f"/records/{SETUP_REF}", "Setup", ""),) if setup else ()),
                   *(() if in_space else ((f"/records/{rt.id}", rt.plural, ""),)),
                   *[(self.record_href(f"{a['resourceType']}/{a['id']}"), hub.short_title(a), hub.key_shown(a)) for a in ups]]
        key = hub.key_of(ref)
        return [*[(*x, False) for x in out], *([(f"/{key}", key, "Its key: this address opens it", True)] if key else [])]

    # ------------------------------------------------------------------------------------------ the line under the title
    def about_whom(self, me, rt, rec: dict) -> tuple[str | None, dict | None]:
        """Whom a record is about (a subject's ref) and, for a part of a record that is no subject (a visit's note), that record."""
        hub = self.hub
        owner = hub.owner_of(rec)
        if owner:
            t = owner.split("/", 1)[0]
            o = self._seen(me, owner) if self._may_read(me, t) else None
            if o is None:
                return None, None
            if self.is_subject_type(t):
                return owner, None
            subs = self._subjects_of(hub.record_type(t), o)
            return (subs[0][1] if subs and self._may_read(me, subs[0][1].split("/", 1)[0]) else None), o
        if self.is_subject_type(rt.id):
            return None, None
        subs = self._subjects_of(rt, rec)
        return (subs[0][1] if subs and self._may_read(me, subs[0][1].split("/", 1)[0]) else None), None

    def facts_of(self, rec: dict) -> list[tuple[str, object]]:
        return [(self.fact_label(k), v) for k, v in self.hub.facts(rec).items() if v not in (None, "")]

    def record_line(self, me, rt, rec: dict, ref: str, beside: str = "") -> tuple[str, list[str]]:
        """The line under the title, and the facts of the record itself it says (so that the title does not): whom the record is
        about, with the first facts its type gives and the rest under More; the record it is part of; ``beside``: what
        ``record_work_parts`` has to say beside a title (the state of a record with no strip, what it came from)."""
        hub = self.hub
        fact = lambda k, v: f'<span class="rl-fact"><span class="rl-k">{e(k)}</span> {self._fact_html(v)}</span>'  # noqa: E731
        subject, up = self.about_whom(me, rt, rec)
        items, more, said = [], [], []
        p = self._seen(me, subject) if subject else None
        if p:
            facts = self.facts_of(p)
            items.append(f'<a class="rl-name" href="{e(self.record_href(subject))}">'
                         f'{e(unsaid(hub.short_title(p), self._fact_words(facts)))}</a>')
            items += [fact(k, v) for k, v in facts[:FACTS]]
            more += [(k, self._fact_html(v)) for k, v in facts[FACTS:]]
        elif self.is_subject_type(rt.id):  # its own: the rest of them is in its Details
            facts = self.facts_of(rec)[:FACTS]
            items += [fact(k, v) for k, v in facts]
            said = self._fact_words(facts)
        if up:
            urt = hub.record_type(up["resourceType"])
            state = schema.first(up, urt.lifecycle["path"]) if urt.lifecycle else None
            items.insert(0, f'<span class="rl-fact"><span class="rl-k">Part of</span> <a href="{e(self.record_href(f"{urt.id}/{up["id"]}"))}">'
                            f'{e(unsaid(hub.short_title(up), self.state_words_of(urt, state)))}</a></span>')
            more += [(urt.label, self._status_of(urt, up)), ("Date", e(self._day(schema.record_date(urt, up) or "")) if urt.date else "")]
            more += [(k, f'<a href="{e(self.record_href(s))}">{e(hub.short_title(there) or s)}</a>')
                     for k, s in self._subjects_of(urt, up)[1:] for there in [self._seen(me, s)] if there]
        rows = "".join(f"<div><dt>{e(k)}</dt><dd>{v}</dd></div>" for k, v in more if v)
        rest = f'<details class="rl-more"><summary>More</summary><dl class="rl-rest">{rows}</dl></details>' if rows else ""
        if not (items or beside or rest):
            return "", said
        return f'<div class="rec-line">{"".join(items)}{beside}{rest}</div>', said

    @staticmethod
    def _fact_words(facts) -> list[str]:
        """A fact as a title may say it: "Born 1958-03-14", or the value alone."""
        return [x for k, v in facts if isinstance(v, (str, int)) for x in (f"{k} {v}", str(v))]

    @staticmethod
    def state_words_of(rt, st) -> list[str]:
        """The words a record's state goes by: its type's, its status's and its value's."""
        return [rt.state_label(st), rt.status_label(st), schema.state_words(st), str(st)] if st and rt.lifecycle else []

    def warnings_html(self, me, rt, rec: dict, ref: str) -> str:
        """What no one should miss about the record, or about whom it is about: each active record of an ``alert`` type there, and
        that something is withheld."""
        subject = self.about_whom(me, rt, rec)[0] or (ref if self.is_subject_type(rt.id) else None)
        if not subject:
            return ""
        rows = "".join(f'<p class="rec-alert" role="note"><span class="loz removed">{e(art.label if len(recs) == 1 else art.plural)}</span> '
                       + ", ".join(f'<a href="{e(self.record_href(f"{art.id}/{r["id"]}"))}">{e(self.hub.title(r))}</a>' for r in recs)
                       + "</p>" for art, recs in self.alerting(me, subject))
        return rows + self.withheld_banner(me, subject)

    # ------------------------------------------------------------------------------------------ the actions
    def follow_button(self, me, ref: str) -> str:
        """The record page's Follow or Unfollow: a plain form (people only; agents never follow)."""
        if me.get("kind") != "person":
            return ""
        on = self.hub.following.is_following(me, ref)
        return (f'<form method="post" action="/records/{e(ref)}/{"unfollow" if on else "follow"}" class="inline">'
                f'<button class="btn secondary" aria-pressed="{"true" if on else "false"}">'
                f'{doable.title("record.unfollow" if on else "record.follow")}</button></form>')

    def header_actions(self, me, rt, ref: str, rec: dict, url: str, parts: dict, *, editable: bool, change_kind: bool,
                       aside: str = "", edit_live: str | None = None, add: str = "", sign: bool = False,
                       file: tuple | None = None, holds_file: bool = False) -> str:
        """The actions of a record's header, the same for every kind: Edit, when the member may edit (outlined: the page's
        filled button is the main way on, in the workflow strip), before it ``add``, the page's one "Add" (``add_control``), and a "…"
        menu with what is done now and then, signing it among them (``sign``) while no one has. Where the page shows a file, Edit is
        "Edit details"; and where the file opens on a page of its own (``file``: ``main_file``), the way into it has Edit's place,
        named for what the reader may do there, and "Edit details" is first in the menu. ``edit_live``:
        the page's own Edit (a page edited together in the live editor), in the place of the plain one. ``parts``:
        ``record_work_parts``; ``aside``: the buttons of the moves that set the record aside."""
        edit = (edit_live or "").replace('class="btn primary"', 'class="btn secondary"') or (
            f'<a class="btn secondary" href="{url}?edit=1#edit" accesskey="e" aria-keyshortcuts="Alt+E">{"Edit details" if holds_file else "Edit"}</a>'
            if editable else "")
        many = len({h["step"] for h in parts["hand"]}) > 1  # two pieces of work of theirs: each names its own
        more = []
        if file:
            if edit:
                more.append(edit.replace(' class="btn secondary"', "", 1))
            edit = f'<a class="btn secondary rec-file-way" href="{e(file[2])}">{self.WAYS[file[1]][0]}</a>'
        more += [f'<a href="{h["href"]}" data-modal>{e(h["label"])}{f" ({e(h["title"])})" if many else ""}</a>' for h in parts["hand"]]
        if editable and rt.is_a("Booking") and schema.is_active(rt, rec):  # another time, member
            more.append(f'<a href="{url}/reschedule" data-modal>Move to another time…</a>')
        more += [self.draw_link(me, rt, rec), self.tab_link(me, rt, rec)]
        more.append(self.follow_button(me, ref))
        if rt.id in {*self.hub.space_types(), SETUP_TYPE} and not self.hub.deleted_mark(rec):
            more.append(self.pin_button(me, ref))
        if rt.stages:
            more.append(f'<a class="wfs-view" href="{url}/workflow" data-modal>View workflow</a>')
        more.append(self.limit_link(rt, ref))
        if parts["quiet"]:
            more.append(f'<a class="rw-not" href="{url}/not-allowed" data-modal>What I can’t do here, and why…</a>')
        if sign:   # (once someone has, the Signatures tab is there)
            more.append('<a href="?tab=signatures#tabs">Sign this version…</a>')
        more.append(self.like_link(me, rt, ref))
        more.append(f'<a href="{url}/export" data-modal>Export</a>')
        more += [self.reported_link(me, ref), self.why_link(me, rec)]
        if change_kind:
            more.append(f'<a href="{url}/kind" data-modal>Change type</a>')
        last = [aside, parts["aside"]]
        if self.hub.may(me, "delete", rec, reach=self.reach_of(me)) and not self.hub.is_gone(rec, rt) and not parts["aside"]:   # (its dialog says why one is not deleted now)
            last.append(f'<a class="danger" href="{url}/delete" data-modal>Delete…</a>')
        items = "".join(f"<li>{x}</li>" for x in more if x)
        end = "".join(f"<li>{x}</li>" for x in last if x)
        return add + edit + ('<details class="menu-pop rec-menu"><summary class="btn secondary" aria-label="More actions" title="More actions">…</summary>'
                       f'<ul class="plain toc">{items}{f"<li class=menu-end><ul class=plain>{end}</ul></li>" if end else ""}</ul></details>')

    # ------------------------------------------------------------------------------------------ the menu's own dialogs
    def hand_on_ways(self, me, item: dict, back: str = "") -> list[dict]:
        """How a member may hand a piece of work on, as links to its dialogs (``page_hand_on``): give it back once they have
        taken it, and give it to someone else, or take it over, for whoever may (``Engine.may_reassign``)."""
        eng, iid = self.hub.engine, item["id"]
        q = f"?_back={e(urllib.parse.quote(back, safe=''))}" if back else ""
        out = []
        by = eng.holder(item)
        if eng.may_reassign(me, item) and (by or eng.reassign_options(item)):  # (with nobody to pick there is nothing to send)
            label = ("Take it over…" if by and by != me["id"] and item.get("escalated") else
                     f"Move it from {self.member_name(by)} to someone else…" if by and by != me["id"] else "Give it to someone else…")
            out.append({"verb": "take-over", "label": label, "href": f"/items/{e(iid)}/take-over{q}"})
        if item["status"] == "claimed" and eng.eligibility(me, item)[0]:  # theirs: given back once taken (``Engine.release``)
            out.append({"verb": "release", "label": "Give it back…", "href": f"/items/{e(iid)}/release{q}"})
        return [{**x, "step": iid, "title": eng.what(eng.item_told(me, item))} for x in out]

    def page_hand_on(self, req, iid, verb, *, kept: dict | None = None, error=None):
        """The dialog that hands a piece of work on: to a named person, or back to the queue. It posts where its address is."""
        me, eng = req["me"], self.hub.engine
        item = {**eng.item(iid), "id": iid}
        kept = kept or {}
        back = self.safe_back(kept.get("_back") or req["query"].get("_back"))
        if error is None and (done := self._already_done(req, iid, back)) is not None:
            raise done
        ways = {x["verb"]: x for x in self.hand_on_ways(me, item)}
        if verb not in ways:  # (a refusal is theirs to read here only where the form is theirs to send)
            raise error or Denied("you have not taken this work, so there is nothing to give back" if verb == "release" else
                         "this work is not yours to give to someone else")
        hidden = (f'<input type="hidden" name="_back" value="{e(back)}">' if back else "") + self.drawn_for(item)
        cancel = back or f"/items/{iid}"
        said = eng.what(eng.item_told(me, item))
        err = (f'<div class="flash error" role="alert">{self.refusal_html(error, "That did not go through: ")}</div>' if error is not None else "")
        off = f'<a class="btn secondary" href="{e(cancel)}" data-modal-close>Cancel</a>'
        if verb == "release":
            title = "Give it back"
            form = (f'<form method="post" action="/items/{e(iid)}/release" class="card stack">{hidden}'
                    f'<label>Why you give it back <span class="muted">(optional)</span> <input name="note" value="{e(kept.get("note", ""))}"></label>'
                    f'<p class="muted">It goes back to everyone who can do it.</p>'
                    f'<div class="filters"><button class="primary">Give it back</button>{off}</div></form>')
        else:
            title = ways[verb]["label"].rstrip("…")
            ok = eng.eligibility(me, {**item, "status": "open", "claimed_by": None, "assignee": None})[0]
            form = self._reassign_form(me, item, hidden, ok, off=off, kept=kept)
        body = f'<div data-modal-body>{err}<p><b>{e(said)}</b></p>{form}</div>'
        return self.layout(req, title, body, crumbs=[(cancel, said), (None, title)])

    def page_not_allowed(self, req, rtype, rid):
        """What the reader can't do on a record, and why: each move of it and of its work, in the hub's own words."""
        me, hub, ref = req["me"], self.hub, f"{rtype}/{rid}"
        rt = hub.record_type_for_reading(rtype)
        if rt is None:
            raise NotFound(f"no record type {rtype}")
        rec = hub.read_record(me, ref, stored=True)
        rt = hub.type_for(rt, rec)
        st = schema.first(rec, rt.lifecycle["path"]) if rt.lifecycle else None
        url = e(self.record_href(ref))
        quiet = self.record_work_parts(req, ref, rt, rec, st, url)["quiet"]
        said = (f'<ul class="plain why-not">{"".join(quiet)}</ul>' if quiet else
                '<p class="muted">Nothing here is refused to you now.</p>')
        title = "What I can’t do here, and why"
        return self.layout(req, title, f'<div data-modal-body>{said}<div class="filters"><a class="btn secondary" href="{url}" data-modal-close>Close</a>'
                                       f'</div></div>', crumbs=[(self.record_href(ref), hub.short_title(rec)), (None, title)])
