"""Why can't someone open this? (#682): the page, and dialog, that answers it for one person and one record. Mixed into the web App.

``Hub.why`` gives what ``Hub.may`` answered for each of the seven things, with every step it asked (``nova/why.py``). This puts the first step
that stopped them into a sentence, or, where they may, what lets them, and says what would have to change and who can change it. It
decides nothing, and no sentence says yes or no but by the answer it was given.

It names nothing the reader may not open: a space or a limit on something closed to them is said to be there, not which, nor who is on it."""
from __future__ import annotations

import html
import urllib.parse
from dataclasses import dataclass

from .. import permission_lines, restrictions, schema, specifications
from ..access_edit import EVERYONE
from ..hub import _and
from ..limits import Told
from ..permissions import CHANGE_LIMIT, KEPT, KEY, LIMIT, LIST, MADE_BY_HAND, OWN_RULE, REACH, Answer, Step
from ..reach import plan_of
from ..why import BY_FIELD

e = html.escape
TITLE = "Why can’t someone open this?"
DOES = {"view": "open", "create": "make", "edit": "edit", "move": "move", "comment": "comment on", "delete": "delete", "limit": "limit"}
DONE = {"create": "made", "edit": "changed", "move": "moved", "delete": "deleted", "limit": "limited"}   # as Nova says of a record it keeps itself
NAMED = 5   # how many of the people who manage members are named, as on the Team page


@dataclass(frozen=True)
class _Asked:
    """One question, and how its sentences name what it is about (HTML)."""
    me: dict
    ref: str
    rec: dict
    who: dict
    name: str       # the person
    one: str        # "document"
    a_one: str      # "a document"
    many: str       # "documents"
    there: str      # " in Website": where the lists that hold for it hold
    closed: bool    # the space it is in is closed to the reader
    told: Told      # what the reader may be told of its limits


class WhyPages:
    def why_routes(self, R):
        R("GET", r"/records/(?P<rtype>[A-Za-z][\w]*)/(?P<rid>[\w.-]+)/why", self.page_why)

    @staticmethod
    def why_href(ref: str) -> str:
        """The question's address, under the one that every record has (``limits_href``)."""
        return f"/records/{ref}/why"

    def why_link(self, me: dict, rec: dict) -> str:
        """The way to the question from a record's menu and from its limits, for whoever may ask it, else nothing. ``rec``: as they read it."""
        if self.hub.why_refusal(me, rec, self.reach_of(me)):
            return ""
        return f'<a href="{e(self.why_href(f"{rec['resourceType']}/{rec['id']}"))}" data-modal>{TITLE}</a>'

    def page_why(self, req, rtype, rid):
        """Pick a person; with one picked (``person``), what they may do with the record and why, above the choice of another."""
        me, hub = req["me"], self.hub
        ref = hub.resolve_ref(f"{rtype}/{rid}") or f"{rtype}/{rid}"
        rec = hub.read_record(me, ref, stored=True)
        rt = hub.type_for(hub.record_type_for_reading(ref.partition("/")[0]), rec)
        href, title = self.record_href(ref), hub.short_title(rec)
        why, picked = hub.why_refusal(me, rec, self.reach_of(me)), str(req["query"].get("person") or "")
        if why:
            body = (f'<div data-modal-body><div class="flash error" role="alert"><p>{e(schema.sentence(why))}.</p></div>'
                    f'<div class="filters"><a class="btn secondary" href="{e(href)}" data-modal-close>Close</a></div></div>')
        else:
            people = [*hub.members("person")]
            choice = "".join(f'<option value="{e(m["id"])}"{" selected" if m["id"] == picked else ""}>{e(m["name"])}'
                             f'{"" if m["status"] == "active" else " (not switched on)"}</option>' for m in people)
            said = self._why_said(me, rt, rec, ref, picked) if picked else ""
            body = (f'<div data-modal-body><div class="why-said"><p class="muted">{self.key_tag_of(rec)}{e(title)}</p>{said}'
                    f'<form method="get" action="{e(self.why_href(ref))}" class="card stack"><label>{"Someone else" if picked else "Who"}'
                    f'<select name="person" required>{"" if picked else "<option value=\"\"></option>"}{choice}</select></label>'
                    f'<div class="filters"><button class="{"btn secondary" if picked else "primary"}">Say why</button>'
                    f'<a class="btn secondary" href="{e(href)}" data-modal-close>Close</a></div></form></div></div>')
        return self.layout(req, TITLE, body, crumbs=[*self.location_crumbs(me, rt, ref), (href, title), (None, TITLE)])

    # ------------------------------------------------------------------------------------------ the answer
    def _why_said(self, me: dict, rt, rec: dict, ref: str, person: str) -> str:
        """The answer in words: whether they may open it, then each of the seven things, and what would have to change."""
        hub, answers = self.hub, self.hub.why(me, ref, person)
        who = hub.member(person)
        one, space = self._lower(rt.label), specifications.space_of(hub, rec)
        at = f"{space['resourceType']}/{space['id']}" if space else ""
        closed = bool(at) and at != ref and self._record_closed(me, at)
        q = _Asked(me, ref, rec, who, e(who["name"]), e(one), e(schema.a_an(one)), e(self._lower(rt.plural)), self._why_where(rt, ref, at, space, closed),
                   closed, hub.limits_told(me, ref, reach=self.reach_of(me)))
        rows, ways = [], {}
        for act, answer in answers.items():
            why, change = self._why_not(q, act, answer, answers) if not answer else (self._why_may(q, act, answer), [])
            if change and act != "limit" and (act == "view" or answers["view"]) and self._why_more(q, answer):
                change = [*change, "That is the first thing that stops them, and there is more: ask again once it is changed."]
            for way in change:
                ways.setdefault(way, []).append(act)
            rows.append(f'<li class="{"yes" if answer else "no"}"><b>{act.capitalize()}: {"yes" if answer else "no"}</b><p>{why}</p></li>')
        head = f"{q.name} may open this {q.one}" if answers["view"] else f"{q.name} can’t open this {q.one}"
        change = "".join(f"<li><b>{', '.join(acts).capitalize()}:</b> {way}</li>" for way, acts in ways.items())
        change = f'<h3>What would have to change</h3><ul class="plain why-ways">{change}</ul>' if change else ""
        held = ("" if not any(t.is_a(restrictions.BASE) for t in hub.record_types_for_reading().values()) else
                " Nor does it say what someone asked to have withheld of their own file.")
        return (f'<h2 class="why-head" tabindex="-1" autofocus data-read-first>{head}</h2><ul class="plain why-acts">{"".join(rows)}</ul>{change}'
                f'<p class="muted">This says who may, not whether it can be done now: a record that is final, say, nobody edits.{held}</p>')

    def _why_where(self, rt, ref: str, at: str, space: dict | None, closed: bool) -> str:
        """Where the lists that hold for the record hold: " in Website". ``at``: the space it is in."""
        if not at:
            return " that are in no space" if rt.id in permission_lines.held(self.hub) and rt.id not in permission_lines.space_types(self.hub) else ""
        if at == ref:
            return ""
        return " in the space it is kept in, which you may not open" if closed else f" in {e(self.hub.short_title(space))}"

    # ------------------------------------------------------------------------------------------ yes
    def _why_may(self, q: _Asked, act: str, answer: Answer) -> str:
        """What lets them, in a sentence or two: a group of theirs on the list, and for opening it each limit they are on."""
        first = answer.steps[0]
        if act == "comment" and first.act == "view":
            return f"Whoever may open {q.a_one} may comment on it."
        if first.rule == BY_FIELD:
            return f"Each field of a person’s record says who changes it, and {q.name} may change some of this one."
        said = [self._why_view(q, act, True)[0] if first.rule == OWN_RULE else self.holds_the_key(q.me, q.who) + ", so no list keeps "
                f"{'you' if q.me['id'] == q.who['id'] else 'them'} from it." if first.rule == KEY else self._why_list(q, act, first)]
        if act == "view":
            said += [self._why_private(q, True)[0]] if self._why_scope(q)[1] else []
            said += [self._why_limit(q, s)[0] for s in answer.steps if s.rule == LIMIT]
        said += [self._why_limit(q, s)[0] for s in answer.steps if s.rule == CHANGE_LIMIT]
        return " ".join(said)

    # ------------------------------------------------------------------------------------------ no
    def _why_not(self, q: _Asked, act: str, answer: Answer, answers: dict[str, Answer]) -> tuple[str, list[str]]:
        """The first thing that stopped them, and what would have to change and by whom. What nobody does by hand is said before a list, which
        would change nothing."""
        hub, step = self.hub, next((s for s in answer.steps if not s.ok and s.rule in (KEPT, MADE_BY_HAND)), answer.stopped)
        if q.who["status"] != "active":   # (on no list, whatever their groups)
            return f"{q.name}’s account is not switched on.", [f"{self._why_admins(q)} can switch it on, on {self._why_page(q)}."]
        if act == "comment" and answer.steps[0].act == "view":
            return f"Whoever may open it may comment on it, and {q.name} can’t open it.", []
        if act != "view" and not answers["view"] and step.rule in (REACH, LIMIT):
            return f"{q.name} can’t open it.", []
        if step.rule == LIST:
            return self._why_list(q, act, step), self._why_list_ways(q, act, step)
        if step.rule == BY_FIELD:
            return f"Each field of a person’s record says who changes it: that person, or whoever manages members. {q.name} is neither.", []
        if step.rule == OWN_RULE:
            return self._why_view(q, "edit" if act == "limit" else act, False)
        if step.rule == REACH:
            return self._why_view(q, "view", False) if step.why in ("view", "unlisted") else self._why_private(q, False)
        if step.rule in (LIMIT, CHANGE_LIMIT):
            return self._why_limit(q, step)
        rt = hub.record_type_for_reading(q.ref.partition("/")[0])
        if step.rule == KEPT:
            kept = permission_lines.problems(hub, q.rec)[0] if permission_lines.is_standard(q.ref) and act != "limit" else hub.kept_record_refusal(rt, DONE[act])
            return e(schema.sentence(kept or "it is part of how the organization works, which nobody limits")) + ".", []
        if step.rule == MADE_BY_HAND:
            return e(schema.sentence(schema.made_only_by_workflow(rt) or "only its workflow makes one").rstrip(".")) + ".", []
        return f"{q.name} may not {DOES[act]} it.", []

    @staticmethod
    def _why_more(q: _Asked, answer: Answer) -> bool:
        """Whether something else stops them too. What their space's lists keep from them is one thing, though both the list and reach say it; and
        of who can't sign in, who is on no list, it isn't known."""
        no = [s for s in answer.steps if not s.ok]
        return len([s for s in no if not (s.rule == REACH and s.why == "unlisted" and no[0].rule == LIST)]) > 1 and q.who["status"] == "active"

    # ------------------------------------------------------------------------------------------ the lists
    def _why_groups(self, q: _Asked, act: str, step: Step) -> tuple[list[str], list[str]]:
        """The groups on the list that was asked, as the authorizer reads it, and those of them the person is in."""
        if step.of == permission_lines.OWNERS:   # (no list of groups: ``permission_lines.holds``)
            gone = self.hub.undefined_role_ids()
            groups = [g for g in self.hub._groups_on("organization:main", "policy_owner") if g not in gone]
            return groups, [g for g in groups if g in q.who["roles"]]
        groups = self.list_groups(step.act or act, step.of, q.ref.partition("/")[0])
        return groups, [g for g in groups if g == EVERYONE or g in q.who["roles"]]

    def _why_what(self, q: _Asked, act: str) -> str:
        """What a list is about: "documents in Website"; a space by itself goes by its own lists."""
        return f"{q.many}{q.there}" if act == "create" or q.ref.partition("/")[0] not in permission_lines.space_types(self.hub) else f"this {q.one}"

    def _why_list(self, q: _Asked, act: str, step: Step) -> str:
        """Who the list lets in, and whether they are one of them. ``step.act``: the list, where it is another act's (whoever limits a
        record may edit and open it too)."""
        listed = step.act or act
        groups, mine = self._why_groups(q, act, step)
        does = f"{DOES[listed]} {self._why_what(q, listed)}"
        if step.of == permission_lines.OWNERS:
            return (f"Policy owners and whoever manages members may {does}, and {q.name} is {'one of them' if step.ok else 'neither'}." if listed == "view" else
                    f"Only policy owners may {does}, themselves, and {q.name} is {'one' if step.ok else 'not one'} of them.")
        if step.ok:
            if EVERYONE in mine:
                return f"Everyone may {does}."
            return f"{q.name} is in the {self._why_named(mine, 'and')}, which may {does}." if mine else f"{q.name} is on the list of who may {does}, by name."
        too = f"To {DOES[act]} it, {q.name} has to be able to {DOES[listed]} it too. " if listed != act else ""
        if not groups:
            return f"{too}No group is on the list of who may {does}, so nobody may."
        return f"{too}Only the {self._why_named(groups, 'or')} may {does}, and {q.name} is in {'neither' if len(groups) == 2 else 'none'} of them." if groups[1:] else \
            f"{too}Only the {self._why_named(groups, 'or')} may {does}, and {q.name} is not in it."

    def _why_named(self, groups: list[str], last: str) -> str:
        named = self.hub.group_names()
        names = sorted((e(named.get(g, g)) for g in groups), key=str.casefold)
        said = _and(names) if last == "and" else " or ".join([", ".join(names[:-1]), names[-1]] if names[1:] else names)
        return f"{said} group{'s' if groups[1:] else ''}"

    def _why_list_ways(self, q: _Asked, act: str, step: Step) -> list[str]:
        hub, out = self.hub, []
        into = [g for g in self._why_groups(q, act, step)[0] if g != EVERYONE and not hub.role_agents_only(g)]
        if into:
            out.append(f"{self._why_admins(q)} can put {q.name} in {'one of ' if into[1:] else ''}the {self._why_named(into, 'or')}, on {self._why_page(q)}.")
        if step.of != permission_lines.OWNERS:
            out.append(f"Which groups may do what with {self._why_what(q, act)} is said by {e(self._why_by(q, act))}. "
                       f"{e(schema.sentence(hub.policy_owners_words()))} can propose another list, and a second one approves it.")
        return out

    def _why_by(self, q: _Asked, act: str) -> str:
        """The permission specification that holds, by name. Which one a space follows is told to who may open the space; a space that is not
        made yet goes by the usual one."""
        hub, t = self.hub, q.ref.partition("/")[0]
        spec = permission_lines.usual_for(hub, t) if act == "create" and t in permission_lines.space_types(hub) else self.reach_of(q.me).follows(q.ref)
        name = "" if q.closed else (specifications.says(hub, spec) or {}).get("name")
        return f"the permission specification {name}" if name else "a permission specification"

    def _why_admins(self, q: _Asked) -> str:
        """Who manages members, by name; not the person asked about, as nobody changes their own groups."""
        names = [f'<a href="{e(self.member_href(m["id"]))}">{e(m["name"])}</a>' for m in self.hub.member_admins() if m["id"] != q.who["id"]][:NAMED]
        return " or ".join([", ".join(names[:-1]), names[-1]] if names[1:] else names) or "Somebody who manages members"

    def _why_page(self, q: _Asked) -> str:
        return f'<a href="{e(self.member_href(q.who["id"]))}">the page of {q.name}</a>'

    # ------------------------------------------------------------------------------------------ private spaces, views and limits
    def _why_scope(self, q: _Asked) -> tuple[str, bool]:
        """What the record falls under that says who is in it (a space, a project), and whether it is closed to everybody else."""
        scope = self.reach_of(q.me).scope_of(self.hub.records.read(*q.ref.split("/", 1)))
        return scope or "", bool(scope and (self.hub.row_of(scope) or {}).get("scope_closed"))

    def _why_private(self, q: _Asked, ok: bool) -> tuple[str, list[str]]:
        scope, label = self._why_scope(q)[0], e(plan_of(self.hub).labels.get(q.ref.partition("/")[0]) or "space")
        lets = "is one of those it lets in" if ok else "is not one of its members"
        if scope == q.ref:
            return f"This {label} is private, and {q.name} {lets}.", [] if ok else [f"Whoever may edit this {label} can put {q.name} in it."]
        if self._record_closed(q.me, scope):
            return (f"It is kept in a private {label}, which you may not open, and {q.name} {lets}.",
                    [] if ok else [f"Whoever may edit that {label} can put {q.name} in it."])
        return (f"The {label} {self.record_link(scope)} is private, and {q.name} {lets}.",
                [] if ok else [f"Whoever may edit the {label} {self.record_link(scope)} can put {q.name} in it."])

    def _why_view(self, q: _Asked, act: str, ok: bool) -> tuple[str, list[str]]:
        """A saved view goes by the space it is of: who may open the space opens it, and who may edit the space changes it. One of the
        whole organization goes by its type's lists, and by the policy owners while a list names nobody."""
        hub, space = self.hub, schema.ref_of(q.rec.get("space")) or ""
        if not space:
            lists = hub.lists_for(q.ref.partition("/")[0])
            step = Step(LIST, ok, lists, act=act)
            if self._why_groups(q, act, step)[0]:
                return self._why_list(q, act, step), [] if ok else self._why_list_ways(q, act, step)
            return (f"While no group is on the list of who may {DOES[act]} {q.many} of the whole organization, the policy owners may, and {q.name} is "
                    f"{'one' if ok else 'not one of them'}.", [] if ok else self._why_list_ways(q, act, step))
        closed = self._record_closed(q.me, space)
        name = "that space" if closed else self.record_link(space)
        does = "open" if act == "view" else "edit"
        verb = "is opened" if act == "view" else f"is {DONE[act]}"
        said = f"{schema.sentence(q.a_one)} of a space {verb} by whoever may {does} the space, and {q.name} {'may' if ok else 'may not'} {does} {name}."
        if ok or closed or hub.why_refusal(q.me, space, self.reach_of(q.me)):
            return said, [] if ok else [f"Whoever may edit {name} can say who is in it."]
        ask = f'{e(self.why_href(space))}?{e(urllib.parse.urlencode({"person": q.who["id"]}))}'
        return said, [f'What stops them there: <a href="{ask}" data-modal>why {q.name} may not {does} the space</a>.']

    def _why_limit(self, q: _Asked, step: Step) -> tuple[str, list[str]]:
        """A limit, named by what it is on and who is on it where the reader may be told (``Hub.limits_told``)."""
        among = "is one of them" if step.ok else "is not one of them"
        if step.rule == CHANGE_LIMIT and q.told.change:
            return (f"Changes to this {q.one} are limited to {self.limit_who(q.told.change, links=True)}, and {q.name} {among}.",
                    [] if step.ok else [f"Whoever may limit this {q.one} can put {q.name} on the limit on who may change it."])
        x = next((x for x in (q.told.see, *q.told.above) if x and x.on == step.of), None) if step.rule == LIMIT else None
        if x is None:
            return (f"Something it is kept in, which you may not open, is limited to some people, and {q.name} {among}.",
                    [] if step.ok else [f"Whoever may limit that can put {q.name} on it. You may not open it, so this page doesn’t say what it is."])
        on = f"this {q.one}" if x.on == q.ref else self.limit_on(x)
        return (f"{on[:1].upper()}{on[1:]} is limited to {self.limit_who(x, links=True)}, and {q.name} {among}.",
                [] if step.ok else [f'Whoever may limit {on} can put {q.name} <a href="{e(self.limits_href(x.on))}" data-modal>on that limit</a>.'])
