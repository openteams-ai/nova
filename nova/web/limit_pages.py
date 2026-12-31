"""Who may see a record and who may change it, on its page (#682): the quiet word at its top when something limits it, and the panel where
its limits are read, set, changed and lifted; and, in Settings, the owner's way in to a record that nobody on its limit can open any more. What a limit is, who may set one and why one is refused is ``nova/limits.py``'s; this only
shows it and sends what was chosen. Mixed into the web App.

Nothing is saved that was not told first: who no longer sees or changes the record, who newly does, and whose open work goes back to its
group. With the script the panel tells it as it is filled in (``limit_assets.py``), without it the first Save does, and the second saves:
the form carries what was last told (``told``), and a choice it does not match is told, not saved."""
from __future__ import annotations

import hashlib
import html
import json

from .. import permission_lines, portal, schema, specifications
from ..access_edit import EVERYONE
from ..authz import IMPLIED
from ..hub import Conflict, Denied, Invalid, NotFound, _and
from ..limits import CHANGE, KINDS, NOVA, OWN_FIELDS, SEE, Limit, Told
from ..permissions import LIST
from .assets import ICONS
from .picker import from_attr

e = html.escape
AT_START = "_see"   # what the form of a new space calls who may see it
SHOWN = 12   # how many names a sentence has before the rest are folded

TITLE = "Who may see this"
STUCK = "Limits nobody can open"
LEGEND = {SEE: "Who may see it", CHANGE: "Who may change it"}
COVERS = {SEE: "This covers everything kept in it too, at every level.",
          CHANGE: "This is for the record itself, not for what is kept in it. Whoever may see it may still comment on it."}
LOSES = {SEE: "No longer see it", CHANGE: "No longer change it"}
GAINS = {SEE: "Newly see it", CHANGE: "Newly change it"}
KEPT = {SEE: "Nobody who sees it now is kept out by this.", CHANGE: "Nobody who changes it now is kept from that by this."}


def lock_svg() -> str:
    return f'<svg class="lock" viewBox="0 0 24 24" aria-hidden="true">{ICONS["locked"]}</svg>'


# beside a record in a list that a limit on seeing holds for: said to a screen reader, and in the pointer's tooltip
LOCK = f'<span class="row-lock" title="Limited: only some people may see it">{lock_svg()}<span class="visually-hidden"> Limited</span></span>'
ROWS = ("table", "list", "tree", "board", "calendar")   # the kinds of widget that show each record by its title


class LimitPages:
    def limit_routes(self, R):
        one = r"/records/(?P<rtype>[A-Za-z][\w]*)/(?P<rid>[\w.-]+)/limits"
        R("GET", one, self.page_limits)
        R("POST", one, self.post_limits)
        R("POST", one + "/told", self.post_limits_told)
        R("GET", r"/settings/limits", self.page_stuck_limits)
        R("POST", r"/settings/limits", self.post_stuck_limit)

    # ------------------------------------------------------------------------------------------ a limit in words
    def limit_who(self, x: Limit, *, links: bool = False) -> str:
        """The groups and then the people on a limit: "Legal and Emily Clark". With ``links``, as HTML, each a link."""
        names = {r["id"]: r["name"] for r in self.hub.roles()}
        groups = sorted(((names.get(g, g), f"/records/UserGroup/{g}") for g in x.groups), key=lambda n: n[0].casefold())
        people = sorted(((self.member_name(m), self.member_href(m)) for m in x.people), key=lambda n: n[0].casefold())
        return _and([f'<a href="{e(href)}">{e(name)}</a>' if links else name for name, href in (*groups, *people)]) or "nobody"

    def limit_on(self, x: Limit) -> str:
        """What a limit is on, as HTML: "the folder Contracts", its name a link; only what kind it is to a reader who may not open it."""
        rt = self.hub.record_type_for_reading(x.on.partition("/")[0])
        if self._record_closed(self.reader(), x.on):
            return self.record_link(x.on)
        return f'the {e(self._lower(rt.label if rt else "record"))} {self.record_link(x.on)}'

    # ------------------------------------------------------------------------------------------ on the record's page
    def limit_word(self, me: dict, rt, ref: str) -> str:
        """The word beside a record's title, a link to the panel: how many people a limit leaves, or that changes are limited. Empty when
        nothing limits it."""
        words = "" if self.hub.never_limited(rt) else self.limited_words(self.hub.limits_told(me, ref, reach=self.reach_of(me)), me)
        return (f'<a class="rec-limit" href="{e(self.limits_href(ref))}" data-modal>{lock_svg()}<span>{e(words)}</span></a>' if words else "")

    @staticmethod
    def limited_words(told: Told, me: dict) -> str:
        if not told.limited:
            return "Changes are limited" if told.change else ""
        people = told.people or frozenset()
        return "Limited to you" if people == {me["id"]} else f"Limited to {schema.counted(len(people), 'person', 'people')}"

    @staticmethod
    def limits_href(ref: str) -> str:
        """The panel's address, under the one that every record has: a type with pages of its own (``/customers/…``) has none there."""
        return f"/records/{ref}/limits"

    def limit_link(self, rt, ref: str) -> str:
        """The panel, in the record's menu: for whoever may open the record. Not for one that never has a limit."""
        return "" if self.hub.never_limited(rt) else f'<a href="{e(self.limits_href(ref))}" data-modal>{TITLE}…</a>'

    # ------------------------------------------------------------------------------------------ a lock beside a row
    def limits_on(self, me: dict, recs) -> dict[str, str]:
        """For the records of a list, each itself or by its reference: the mark of the nearest limit on seeing that holds for it, by reference,
        "" where none does (``Hub.limits_told_of``: one question for the whole list, and none again for a record already asked of for this
        page). A mark is only compared (``lock_beside``), never shown: it may name what the reader can't open."""
        local = getattr(self, "_local", None)
        held = getattr(local, "limits", None)
        if held is None or held[0] is not me:
            held = (me, {})
            if local is not None:
                local.limits = held
        refs = dict.fromkeys(r if isinstance(r, str) else f"{r['resourceType']}/{r['id']}" for r in recs if r)
        if new := [dict(zip(("resourceType", "id"), ref.split("/", 1))) for ref in refs if ref not in held[1]]:
            held[1].update(self.hub.limits_told_of(me, new, reach=self.reach_of(me)))
        return held[1]

    @staticmethod
    def lock_beside(on: dict, ref: str, within: str | None = None) -> str:
        """The lock beside a record in a list (``on``: ``limits_on``), where a limit begins to hold: none where it is the one that holds
        for ``within`` too, the row above or the record whose page the list is on, as that has said it."""
        return LOCK if on.get(ref) and on[ref] != on.get(within or "") else ""

    def widget_locks(self, me: dict, widgets: list[dict], within: str = "") -> None:
        """Beside which of the records that these computed widgets show a lock stands, kept on each (``row_lock``). ``within``: the
        record the view is of."""
        refs, recs = {}, [within]
        for w in widgets:
            if w.get("source") != "records" or w["kind"] not in ROWS:
                continue
            split, above, path = w.get("split") or {}, {}, []
            for depth, r in w.get("tree") or ():   # (a row of a tree is compared with the one it sits under)
                ref = f"{r.get('resourceType') or w['type']}/{r['id']}"
                path[depth:] = [ref]
                above[ref] = path[depth - 1] if depth and len(path) > depth else within
            rows = [*(r for _, r in w.get("tree") or ()), *(w.get("rows") or ()), *(split.get("unsectioned") or ()),
                    *(r for x in split.get("sections") or () for r in x["rows"]),
                    *(r for lane in [w.get("groups") or {}, w.get("days") or {}, *(w.get("lanes_of") or {}).values()] for rs in lane.values() for r in rs)]
            recs += [r if r.get("resourceType") else {**r, "resourceType": w["type"]} for r in rows]
            refs[id(w)] = above
        on = self.limits_on(me, recs) if refs else {}
        for w in widgets:
            if id(w) in refs:
                w["limits"] = (on, refs[id(w)], within)

    def row_lock(self, w: dict, r: dict) -> str:
        """What stands beside a row or card of a widget: the lock (``widget_locks``), and the label of one an agent wrote into that nobody
        has read (``unread_pages``)."""
        if w.get("source") != "records" or not r.get("id"):
            return ""
        ref = f"{r.get('resourceType') or w['type']}/{r['id']}"
        label = self.unread_label(self.reader(), ref, r)
        if "limits" not in w:
            return label
        on, above, within = w["limits"]
        return label + self.lock_beside(on, ref, above.get(ref, within))

    # ------------------------------------------------------------------------------------------ the panel
    def page_limits(self, req, rtype, rid, *, asked: dict | None = None, error: Exception | None = None, look: bool = False):
        """The panel. ``asked``: what was sent and not saved (``_limits_asked``), shown as it was typed; ``error``: why it was refused; ``look``:
        it is not saved yet, as what it changes was not told before."""
        me, hub = req["me"], self.hub
        ref = hub.resolve_ref(f"{rtype}/{rid}") or f"{rtype}/{rid}"
        rec = hub.read_record(me, ref, stored=True)
        rt = hub.type_for(hub.record_type_for_reading(ref.partition("/")[0]), rec)
        told = hub.limits_told(me, ref, reach=self.reach_of(me))
        href = self.record_href(ref)
        inner = (self._limit_form(me, rt, rec, ref, told, asked, error, look, self.safe_back(req["query"].get("_back"))) if told.may else
                 self._limits_read(me, rt, rec, ref, told))
        body = (f'<div data-modal-body><div class="limits"><p class="limit-of">{self.key_tag_of(rec)}{e(hub.short_title(rec))}</p>'
                f'{self._limit_seen_by(told)}{self._limits_above(told)}{inner}{f"<p>{why}</p>" if (why := self.why_link(me, rec)) else ""}</div></div>')
        return self.layout(req, TITLE, body, crumbs=[*self.location_crumbs(me, rt, ref), (href, hub.short_title(rec)), (None, TITLE)])

    def _limits_above(self, told: Told) -> str:
        """What limits it from further up, each a link to what it is on, and that there is one where the reader may not open that."""
        rows = [f"<li><p>{on[:1].upper()}{on[1:]}: {self.limit_who(x, links=True)}</p></li>" for x in told.above for on in [self.limit_on(x)]]
        if told.above_unnamed:
            rows.append("<li>" + ("Something further up that you may not open" if told.above_unnamed == 1 else
                                  f"{told.above_unnamed} things further up that you may not open") + "</li>")
        return (f'<section class="limit-above" aria-labelledby="limit-above-h"><h3 id="limit-above-h">Already limited by what it is kept in</h3>'
                f'<ul class="plain">{"".join(rows)}</ul><p class="muted">Whoever opens it has to be on each of these too.</p></section>') if rows else ""

    def _limit_everyone(self, rt, rec: dict, kind: str, told: Told) -> str:
        """Who may when nothing on the record limits it: "Everyone in the groups Legal and Office staff", as the permission specification says;
        for one that is limited from above, whoever that lets in."""
        if over := (len(told.above) + told.above_unnamed) if kind == SEE else 0:
            return f"Everyone the limit{'s' if over > 1 else ''} above let{'' if over > 1 else 's'} in"
        does, groups = f"{'see' if kind == SEE else 'change'} {self._limit_what(rt, rec)}", self._limit_groups(rt, rec, "view" if kind == SEE else "edit")
        if groups is None or len(groups) > SHOWN and EVERYONE not in groups:
            return f"Everyone who may {does}"
        return "Everyone here" if EVERYONE in groups else f"Everyone in the {self._limit_named(groups)}" if groups else f"Nobody: no group may {does}"

    def _limit_what(self, rt, rec: dict) -> str:
        """What the lists that hold for the record are about: "documents in Website"; the space isn't named to a reader who may not open it."""
        space = specifications.space_of(self.hub, rec)
        ref = f"{space['resourceType']}/{space['id']}" if space else ""
        there = f" in {self.hub.short_title(space)}" if space and ref != f"{rt.id}/{rec['id']}" and not self._record_closed(self.reader(), ref) else ""
        return f"{self._lower(rt.plural)}{there}"

    def list_groups(self, act: str, lists: str, rtype: str) -> list[str]:
        """The groups that a list lets do ``act`` with records of a type, as the authorizer reads it: those on it, and those on a list that says
        so too (whoever edits, views). A group nothing defines any more lets nobody in (``Hub.can``)."""
        hub, gone = self.hub, self.hub.undefined_role_ids()
        rel = permission_lines.relation_in(hub, act, lists, rtype)
        return sorted({g for r in (rel, *IMPLIED.get(("scheme", rel), ())) for g in hub._groups_on(lists, r) if g not in gone})

    def _limit_groups(self, rt, rec: dict, act: str) -> list[str] | None:
        """The groups that the permission specification lets do ``act`` here; None where more is asked than its lists (a view goes by its space)."""
        hub, reach = self.hub, self.reach_of(self.reader())
        if rt.id == hub.view_type():
            return None
        return self.list_groups(act, hub.lists_for(rt.id, rec, reach), rt.id)

    def _limit_named(self, groups: list[str]) -> str:
        named = self.hub.group_names()
        return f"group{'s' if groups[1:] else ''} {_and(sorted((named.get(g, g) for g in groups), key=str.casefold))}"

    def _limit_by(self, x: Limit | None) -> str:
        return (f'<p class="muted limit-by">Set by {e(self.member_name(x.by))}, {self._at(x.at)}{f": “{e(x.why)}”" if x.why else ""}</p>') if x else ""

    def _limit_seen_by(self, told: Told) -> str:
        """Who sees it now, by name, where something limits that: what the panel is opened for, so it is said first."""
        if told.people is None:
            return ""
        names = sorted((self.member_name(m) for m in told.people), key=str.casefold)
        return f'<div class="limit-now"><b>{schema.counted(len(names), "person sees", "people see")} it now:</b> {self._limit_names(names)}</div>'

    def _limit_under(self, me: dict, rec: dict) -> str:
        """Where what a limit only narrows is said: the permission specification that holds here."""
        return f'<p class="muted">A limit only leaves people out. Who may see and change things here to begin with is set in {self._limit_spec(me, rec)}.</p>'

    def _limit_spec(self, me: dict, rec: dict) -> str:
        spec = specifications.followed(self.hub, "PermissionSpecification", rec)
        return f"the permission specification {e(specifications.choice(self.hub, me, spec)) if self._record_closed(me, spec) else self.record_link(spec)}"

    def _limits_table(self, rt, rec: dict, told: Told) -> str:
        """Who may see it and who may change it, as a table of the two."""
        rows = "".join(f"<tr><th>{LEGEND[k]}</th><td><p>{self.limit_who(x, links=True) if x else e(self._limit_everyone(rt, rec, k, told))}</p>"
                       f'{f'<p class="muted">{e(OWN_FIELDS)}</p>' if k == SEE and told.by_fields else self._limit_by(x)}</td></tr>'
                       for k, x in ((SEE, told.see), (CHANGE, told.change)))
        return f'<table class="kv">{rows}</table>'

    def _limits_read(self, me: dict, rt, rec: dict, ref: str, told: Told) -> str:
        """The panel of someone who may not change the limits: who may, and why they may not say so."""
        return (f'{self._limits_table(rt, rec, told)}<p class="muted">{self._limit_not_yours(me, rt, rec, ref)}</p>{self._limit_under(me, rec)}'
                f'<div class="filters"><a class="btn secondary" href="{e(self.record_href(ref))}" data-modal-close>Close</a></div>')

    def _limit_not_yours(self, me: dict, rt, rec: dict, ref: str) -> str:
        """Why the reader may not limit it, and who may (HTML)."""
        stop, what = self.hub.may(me, "limit", rec).stopped, e(self._limit_what(rt, rec))
        if stop is None or (stop.rule, stop.act) != (LIST, "limit"):
            why = self.hub.limit_refusal(me, ref, SEE, [me["id"]])
            return f"You can’t change this. {e(' '.join(map(schema.sentence, why)))}"
        groups = self._limit_groups(rt, rec, "limit")
        if groups:
            return f"You can’t change this: only the {e(self._limit_named(groups))} may limit {what}."
        return f"Nobody may limit {what} yet: {self._limit_spec(me, rec)} has no group on that list." if groups == [] else f"You can’t change this: you may not limit {what}."

    # ------------------------------------------------------------------------------------------ the form
    def _limits_asked(self, f: dict, told: Told) -> dict:
        """What the form says: for each kind the people and groups it is to be limited to, or None for everyone; the limits it was filled in
        over (``seen``); the reason. Who may see a record whose own fields say it is not asked, so it stays as it is."""
        def listed(name: str) -> list[str]:
            v = f.get(name) or []
            return list(dict.fromkeys(str(x) for x in (v if isinstance(v, list) else [v])))
        who = {k: None if f.get(f"{k}_who") != "some" else
               (tuple(x[7:] for x in listed(k) if x.startswith("member:")), tuple(x[6:] for x in listed(k) if x.startswith("group:"))) for k in KINDS}
        seen = {k: str(f.get(f"{k}_seen") or "") for k in KINDS}
        if told.by_fields:
            who[SEE], seen[SEE] = self._limits_now(told)[SEE], told.see.at if told.see else ""
        return {"who": who, "picked": {k: set(listed(k)) for k in KINDS}, "seen": seen,
                "why": " ".join(str(f.get("why") or "").split()), "told": str(f.get("told") or "")}

    @staticmethod
    def _limits_now(told: Told) -> dict:
        return {k: (x.people, x.groups) if (x := getattr(told, k)) else None for k in KINDS}

    def _limits_changed(self, told: Told, who: dict) -> list[str]:
        """The kinds that what was chosen would set, change or lift."""
        alike = lambda a, b: (a is None) == (b is None) and (a is None or [set(x) for x in a] == [set(x) for x in b])  # noqa: E731
        now = self._limits_now(told)
        return [k for k in KINDS if not alike(who[k], now[k])]

    @staticmethod
    def _limit_mark(who: dict) -> str:
        """What stands for a choice in the form, so that it is known whether what it changes was told."""
        return hashlib.sha256(json.dumps([[k, w and [sorted(w[0]), sorted(w[1])]] for k, w in who.items()]).encode()).hexdigest()[:16]

    def _limit_told(self, rec: dict, me: dict, ref: str, told: Told, who: dict) -> tuple[dict[str, str], bool]:
        """What a choice comes to, as the parts of the panel that say so: beside each question why it is refused, and at the end what
        follows; and whether it can be saved as it is."""
        hub, parts, follows = self.hub, {k: "" for k in KINDS}, []
        changed = self._limits_changed(told, who)
        for k in changed:
            why = hub.limit_refusal(me, ref, k, *who[k]) if who[k] is not None else []
            if why:
                parts[k] = '<ul class="limit-no" role="alert">' + "".join(f"<li>{e(schema.sentence(w))}</li>" for w in why) + "</ul>"
        fine = not any(parts.values())
        for k in changed if fine else ():
            got = hub.newly_kept_out(me, ref, k, *(who[k] or ((), ())))
            rows = [f"<li><b>{words}:</b> {self._limit_names(got[key])}</li>" for key, words in (("loses", LOSES[k]), ("gains", GAINS[k])) if got[key]]
            if not got["loses"]:
                rows.insert(0, f"<li>{KEPT[k]}</li>")
            if got.get("nobody"):   # first: it is what stops, where the rest goes on with somebody else
                rows.insert(0, f'<li class="limit-warn"><b>Nobody left can do this work:</b> {self._limit_names(got["nobody"])}. It waits until somebody who takes it is on the limit.</li>')
            if k == SEE and who[k] is not None:
                rows += self._limit_portal(me, rec, who[k][1])
            for key, words in (("work", "Open work that goes back to its group"), ("records", "Open records that go to whoever has what they are kept in")):
                if got.get(key):
                    rows.append(f"<li><b>{words}:</b> {self._limit_names(got[key])}</li>")
            if still := self._limit_still_out(rec, told, who[k], k):
                rows.append(f"<li><b>Named, but still kept out:</b> {self._limit_names(still)}. The permission specification, or a limit further up, doesn’t let them in.</li>")
            follows.append(f'<h3>{"Who sees it" if k == SEE else "Who changes it"}, once saved</h3><ul class="plain">{"".join(rows)}</ul>')
        parts["follows"] = f'{"".join(follows)}<input type="hidden" name="told" value="{self._limit_mark(who)}">' if fine else ""
        return parts, fine

    def _limit_portal(self, me: dict, rec: dict, groups) -> list[str]:
        """What a limit on seeing takes from whoever signs in to the portal (``portal.shows``). What they see there goes, whoever is on it: by name
        those whom the reader may open, else that there is somebody. What they send goes on, and is kept in no record that is limited: but where
        it is their own that is, for it is sent as the portal's member, who is stopped then unless a group of theirs is on the limit."""
        got, rows = portal.shows(self.hub, rec, me), []
        if got.somebody:
            on = "" if got.sends else ". What they still send comes in as a record of its own, which is not limited."
            others = [schema.counted(got.others, "other person", "other people")] if got.others else []
            rows.append(f"<li><b>They will no longer see it in the portal:</b> {self._limit_names([*got.names, *others])}{on}</li>" if got.names else
                        f"<li><b>Somebody will no longer see it in the portal.</b>{on[1:]}</li>")
        if got.sends and not set(sends := self.hub.roles_of(portal.config(self.hub.pack)["member"])) & set(groups):
            rows.append(f"<li><b>Booking and sending in the portal stops</b> for whoever this is about, unless {'one of ' if sends[1:] else ''}the "
                        f"{e(self._limit_named(sends))} may see it too.</li>")
        return rows

    @staticmethod
    def _limit_names(names: list[str]) -> str:
        """Names in a sentence, those past ``SHOWN`` folded."""
        if len(names) <= SHOWN:
            return e(_and(list(names)))
        return (f'{e(", ".join(names[:SHOWN]))} <details class="limit-more"><summary>and {len(names) - SHOWN} more</summary>'
                f'{e(_and(list(names[SHOWN:])))}</details>')

    def _limit_still_out(self, rec: dict, told: Told, who: tuple | None, kind: str) -> list[str]:
        """Of the people named, those whom being named does not let in: the lists that hold here, or a limit further up, keep them out."""
        out = []
        for mid in who[0] if who else ():
            m, mine = self.hub.member(mid), set(self.hub.roles_of(mid))
            if not self.hub.listed(m, "view" if kind == SEE else "edit", rec) or any(mid not in x.people and not mine & set(x.groups) for x in told.above):
                out.append(m["name"])
        return sorted(out, key=str.casefold)

    def _limit_choice(self, name: str, everyone: str, some: bool, on: set[str]) -> str:
        """Everyone, or only the people and groups that are ticked (``on``: ``member:<id>`` and ``group:<id>``), as the fields ``<name>_who`` and ``<name>``."""
        hub = self.hub
        people = [m for m in hub.members("person") if m["status"] == "active"]
        here = {m["id"] for m in people}
        groups = sorted((g for g in hub.roles() if g["id"] != EVERYONE), key=lambda r: r["name"].casefold())
        off = sorted(x for x in on if x.startswith("member:") and x[7:] not in here)   # (switched off, and still on it)

        def row(value: str, words: str, about: str = "", by: str = "") -> str:
            return (f'<label class="radio multi" data-pick-row="{e(words)}" data-pick-about="{about}"{from_attr(by)}><input type="checkbox" name="{name}" '
                    f'value="{e(value)}"{" checked" if value in on else ""}>{e(words)}{f" <small>{about}</small>" if about else ""}</label>')

        def radio(value: str, words: str, yes: bool) -> str:
            return f'<label class="radio"><input type="radio" name="{name}_who" value="{value}"{" checked" if yes else ""}>{e(words)}</label>'
        rows = "".join([*(row(f"group:{g['id']}", g["name"], "group", hub.origin("group", g["id"])) for g in groups), *(row(f"member:{m['id']}", m["name"]) for m in people),
                        *(row(x, self.member_name(x[7:]), "switched off") for x in off)])
        return (f'{radio("everyone", everyone, not some)}{radio("some", "Only these people and groups", some)}'
                f'<div class="limit-who"><div class="pick-from" data-pick-list="People and groups" data-pick-hint="Search by name">{rows}</div></div>')

    # ------------------------------------------------------------------------------------------ a space that is made private
    def limit_at_start(self, me: dict, rt, asked: dict | None) -> str:
        """In the form of a new space: who may see it, everyone or only some, which is its limit from the moment it is made. ``asked``: what a
        refused form said (``limit_asked``). Nothing where the type's own fields say it, or for a type that is no space."""
        if not self.hub.limited_as_made(rt):
            return ""
        some, on = (asked["some"], asked["on"]) if asked else (False, {f"member:{me['id']}"})   # (whoever makes it has to be on it)
        return (f'<div class="limits"><fieldset class="choices limit-kind"><legend>{LEGEND[SEE]}</legend>'
                f'{self._limit_choice(AT_START, f"Everyone who may see {self._lower(rt.plural)}", some, on)}<small>{COVERS[SEE]}</small></fieldset></div>')

    @staticmethod
    def limit_asked(f: dict) -> dict:
        """What the form of a new space says of who may see it."""
        v = f.get(AT_START) or []
        return {"some": f.get(f"{AT_START}_who") == "some", "on": {str(x) for x in (v if isinstance(v, list) else [v])}}

    def _limit_form(self, me: dict, rt, rec: dict, ref: str, told: Told, asked: dict | None, error: Exception | None, look: bool, back: str) -> str:
        now = self._limits_now(told)
        who = asked["who"] if asked else now
        parts, fine = self._limit_told(rec, me, ref, told, who)

        def question(k: str) -> str:
            limit, some = getattr(told, k), who[k] is not None
            if k == SEE and told.by_fields:
                return (f'<fieldset class="limit-kind"><legend>{LEGEND[k]}</legend><p>{self.limit_who(limit, links=True) if limit else e(self._limit_everyone(rt, rec, k, told))}</p>'
                        f'<p class="muted">{e(OWN_FIELDS)}</p></fieldset>')
            on = asked["picked"][k] if asked else {f"member:{me['id']}"} if limit is None else \
                {*(f"member:{m}" for m in limit.people), *(f"group:{g}" for g in limit.groups)}   # (whoever limits it has to be on it)
            return (f'<fieldset class="choices limit-kind"><legend>{LEGEND[k]}</legend>{self._limit_choice(k, self._limit_everyone(rt, rec, k, told), some, on)}'
                    f'<input type="hidden" name="{k}_seen" value="{e(limit.at if limit else "")}">'
                    f'<div data-told-part="{k}">{parts[k]}</div><small>{COVERS[k]}</small>{self._limit_by(limit)}</fieldset>')
        err = f'<div class="flash error" role="alert">{self.refusal_html(error)}</div>' if error is not None else (
            '<div class="flash info" role="alert"><p>Not saved yet. Read what changes, below, then save.</p></div>' if look and fine else "")
        href, at = e(self.record_href(ref)), e(self.limits_href(ref))
        return (f'{err}<form method="post" action="{at}" class="card stack limit-form" data-told-by="{at}/told">'
                + (f'<input type="hidden" name="_back" value="{e(back)}">' if back else "")
                + f'{question(SEE)}{question(CHANGE)}'
                f'<label>Why <span class="muted">(optional)</span><input name="why" maxlength="300" value="{e(asked["why"] if asked else "")}">'
                f'<small>It is in the record’s History, for whoever reads it.</small></label>'
                f'<div class="limit-follows" data-told-part="follows" role="status">{parts["follows"]}</div>'
                f'<div class="filters"><button class="primary">Save</button><a class="btn secondary" href="{href}" data-modal-close>Cancel</a></div></form>'
                f'{self._limit_under(me, rec)}')

    def post_limits_told(self, req, rtype, rid):
        """What a choice would change, as the parts of the panel that say so (the script puts them in place). It changes nothing."""
        me, hub = req["me"], self.hub
        ref = hub.resolve_ref(f"{rtype}/{rid}") or f"{rtype}/{rid}"
        rec = hub.read_record(me, ref, stored=True)
        told = hub.limits_told(me, ref, reach=self.reach_of(me))
        if not told.may:
            raise Denied("you may not limit this record")
        parts, _ = self._limit_told(rec, me, ref, told, self._limits_asked(self.form(req), told)["who"])
        return "".join(f'<div data-told-part="{k}">{v}</div>' for k, v in parts.items())

    def post_limits(self, req, rtype, rid):
        """Set, change and lift what was chosen, both kinds or neither. Refused, changed by someone else meanwhile, or not told yet what it
        changes: the panel again, with what was typed."""
        from .server import Rendered
        me, hub, f = req["me"], self.hub, self.form(req)
        ref = hub.resolve_ref(f"{rtype}/{rid}") or f"{rtype}/{rid}"
        back = self.safe_back(f.get("_back"))
        req = {**req, "query": {**req["query"], "_back": back}}
        told = hub.limits_told(me, ref, reach=self.reach_of(me))
        asked = self._limits_asked(f, told)
        again = lambda code, **k: Rendered(code, self.page_limits(req, rtype, rid, asked=asked, **k))   # noqa: E731
        if any(asked["seen"][k] != (x.at if (x := getattr(told, k)) else "") for k in KINDS):
            raise again(409, error=Conflict(self._limits_since(told, asked["seen"])))
        changed = self._limits_changed(told, asked["who"])
        if changed and told.may and asked["told"] != self._limit_mark(asked["who"]):
            raise again(422, look=True)
        try:
            with hub.db:
                for k in changed:
                    who, seen = asked["who"][k], asked["seen"][k]
                    if who is None:
                        hub.lift_limit(me, ref, k, asked["why"], seen=seen)
                    else:
                        hub.set_limit(me, ref, k, *who, why=asked["why"], seen=seen)
        except Conflict:   # (between the reading above and the write)
            raise again(409, error=Conflict(self._limits_since(hub.limits_told(me, ref), asked["seen"]))) from None
        except NotFound:
            raise
        except (Denied, Invalid) as exc:
            raise again(403 if isinstance(exc, Denied) else 422, error=exc) from None
        raise self._redirect(back or self.record_href(ref))

    def _limits_since(self, told: Told, seen: dict) -> str:
        """Who changed the limits while the panel was open, and that what was typed is still there."""
        said = []
        for k in KINDS:
            x = getattr(told, k)
            if (x.at if x else "") != seen[k]:
                said.append(f"{self.member_name(x.by)} changed {LEGEND[k][0].lower()}{LEGEND[k][1:]} while you had this open" if x else
                            f"the limit on {'seeing' if k == SEE else 'changing'} it was lifted while you had this open")
        return f"{_and(said)}. What you chose is still here: look at it again, then save"

    # ------------------------------------------------------------------------------------------ nobody left on one: the owner's way in
    def page_stuck_limits(self, req, *, typed: dict | None = None, error: Exception | None = None):
        """The limits that nobody can open any more, for the organization's owner: what kind of record each is on and its key, never what
        it is called, and a form that puts one person on it, with a reason. ``typed``, ``error``: what was sent and refused, shown in its
        own form."""
        me, hub = req["me"], self.hub
        if not hub._may_open_limits(me):   # (a chat holds no owner's mark)
            raise Denied("Only the organization's owner puts somebody on a limit that nobody can open any more.")
        people = sorted((m for m in hub.members("person") if m["status"] == "active"), key=lambda m: (m["id"] != me["id"], m["name"].casefold()))
        cards = []
        for n, x in enumerate(hub.stuck_limits(me), 1):
            f = typed if typed and (typed.get("ref"), typed.get("kind")) == (x.limit.on, x.limit.kind) else {}
            what = f"{x.label} {x.key}".strip()
            can = "see" if x.limit.kind == SEE else "change"
            err = f'<div class="flash error" role="alert">{self.refusal_html(error)}</div>' if f and error is not None else ""
            chosen = self.person_picker("person", [{**m, "name": f'{m["name"]} (you)'} if m["id"] == me["id"] else m for m in people], f.get("person"),
                                        blank="Choose one person", required=True)
            cards.append(
                f'<section class="card stack limit-stuck" aria-labelledby="stuck-{n}"><h2 id="stuck-{n}">{e(schema.sentence(what))}</h2>'
                + (f'<p>Only {self.limit_who(x.limit, links=True)} may {can} it, and nobody there can sign in any more'
                   + (f": {e(_and(list(x.was)))}" if x.limit.groups and x.was else "") + ".</p>" if x.limit.people or x.limit.groups else
                   '<p>Nobody is on its limit' + (": it came in about records that no one person may open all of" if x.limit.by == NOVA["id"] else "") + ".</p>") +
                f'<p class="muted limit-by">Set by {e(self.member_name(x.limit.by))}, {self._at(x.limit.at)}</p>{err}'
                f'<form method="post" action="/settings/limits" class="stack"><input type="hidden" name="ref" value="{e(x.limit.on)}">'
                f'<input type="hidden" name="kind" value="{x.limit.kind}">'
                f'<label>Who is to {can} it{chosen}</label>'
                f'<label>Why<span class="req" aria-hidden="true"> *</span><input name="why" required maxlength="300" value="{e(str(f.get("why") or ""))}">'
                f'<small>It is in the record’s History, and the policy owners are told.</small></label>'
                f'<div class="filters"><button class="primary">Put them on the limit</button></div></form></section>')
        done = '<div class="flash success" role="status"><p>They are on the limit now. The policy owners have been told.</p></div>' if req["query"].get("done") else ""
        lost = (f'<div class="flash error" role="alert">{self.refusal_html(error)}</div>' if error is not None and not any('role="alert"' in c for c in cards) else "")
        body = (f'{done}{lost}<p>A record can be limited to some people and groups. When none of them can sign in any more, nobody can open it. '
                'You can put one person on such a limit, yourself too. You see what kind of record it is, not what it is called.</p>'
                '<p class="muted">Being on it is not enough by itself: whoever you choose also needs what the permission specification says, and '
                'to be on any limit further up.</p>'
                + ("".join(cards) or '<p class="muted">There is none: somebody on every limit can sign in.</p>'))
        return self.layout(req, STUCK, f'<div class="limits-stuck">{body}</div>', crumbs=[("/settings", "Settings"), (None, STUCK)])

    def post_stuck_limit(self, req):
        """The owner puts one person on a limit that nobody can open any more."""
        from .server import Rendered
        f = self.form(req)
        try:
            self.hub.open_limit(req["me"], str(f.get("ref") or ""), str(f.get("kind") or ""), str(f.get("person") or ""), str(f.get("why") or ""))
        except (Denied, Invalid) as exc:
            raise Rendered(403 if isinstance(exc, Denied) else 422, self.page_stuck_limits(req, typed=f, error=exc)) from None
        raise self._redirect("/settings/limits?done=1")
