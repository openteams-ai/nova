"""The page of a permission specification: who may do what with each type of record, a line for each thing somebody may do with the groups that
may as tags, and, on a draft, the dialog that adds and takes out types and groups (``nova/permission_lines.py``). It is a record like any other: its states, its approval and its
history are the record page's. Standard's lines are the access lists themselves: its page and a type's Access tab (``AccessPages``) are two ways
to the same lists, and a change is proposed on either in the same words. Mixed into the site."""
from __future__ import annotations

import html
import urllib.parse

from .. import approved, field_lines, permission_lines, schema, space_choice, specifications
from ..reach import Reach
from ..setup_flow import RULES, another
from ..access_edit import ACTION_LABELS, ACTIONS, EVERYONE, HELP
from ..hub import Denied, Invalid, NotFound
from ..groups import GROUP_TYPE
from .access_pages import NOTE, _many
from .picker import Choice, picker

e = html.escape
ACTS = permission_lines.ACTS
LABELS = {**ACTION_LABELS, "comment": "Comment"}
HELPS = {**HELP, "view": "Read the records. Whoever is on another of these lists can read them too.", "comment": "Write a comment on a record."}
HOME = "/settings/permissions"
MANY = 12   # the people a line names
WORDS = {"comment": (permission_lines.AS_VIEW, "comment_by_view", "Whoever may view"),   # a list that a line may say in a word: the word, its box, what it says
         "limit": (permission_lines.SPACES_LIMIT, "limit_by_edit", "Whoever may edit")}
BY_VIEW = ("Whoever may view a record that follows Standard may comment on it: that isn't changed here. To say which groups comment, write a permission "
           "specification of your own and give it to the spaces it is for.")


class PermissionPages:
    def permission_routes(self, R):
        R("POST", HOME, self.post_permissions_new)
        R("GET", rf"{HOME}/(?P<rid>[\w-]+)/line", self.page_permission_line)
        R("POST", rf"{HOME}/(?P<rid>[\w-]+)/line", self.post_permission_line)
        R("GET", rf"{HOME}/(?P<rid>[\w-]+)/field", self.page_permission_field)
        R("POST", rf"{HOME}/(?P<rid>[\w-]+)/field", self.post_permission_field)
        R("POST", rf"{HOME}/(?P<rid>[\w-]+)/earlier", self.post_permission_earlier)
        R("GET", rf"{HOME}/of/(?P<ref>{space_choice.ORGANIZATION}|[A-Za-z]\w*/[\w-]+)", self.page_space_permissions)
        R("POST", rf"{HOME}/of/(?P<ref>{space_choice.ORGANIZATION}|[A-Za-z]\w*/[\w-]+)", self.post_space_permissions)

    # ------------------------------------------------------------------------------------------ what it says
    def permission_section(self, me: dict, ref: str, rec: dict) -> str:
        """What a permission specification says, on its own page; on a draft, with the way to change each line, and who would gain and lose."""
        hub, lines, own = self.hub, rec.get("lines") or [], ref == permission_lines.STANDARD
        writes = self._owner(me) if own else rec.get(approved.STATUS) == approved.DRAFT and bool(hub.may(me, "edit", ref))
        at, unlike = f"{HOME}/{urllib.parse.quote(rec['id'])}/line", self._unlike(me, permission_lines.TYPE, rec) or ()
        rows = ""
        for n, line in enumerate(lines):
            sid, last, of = line.get("lists"), "", {rt.id for rt in permission_lines.in_spaces(hub) if {rt.id, *rt.ancestors} & set(line["types"])}
            if writes and not (own and sid == permission_lines.SCHEME):
                last = (f'<a class="btn subtle" href="{e(at)}?{f"lists={e(urllib.parse.quote(sid))}" if own else f"n={n}"}" data-modal '
                        f'aria-label="Change {e(self._types_words(line["types"]))}">Change</a>')
            rows += (f'<li class="spec-may"><div class="spec-may-of"><h3>{e(self._types_words(line["types"]))}</h3>{last}</div><dl>'
                     + "".join(f'<div><dt>{e(LABELS[a])}</dt><dd>{self._line_cell(line, a, me)}{self._unlike_mark(any((t, a) in unlike for t in of), may=False)}</dd></div>' for a in ACTS)
                     + "</dl>" + self._line_fields(me, rec, lines, n, at if writes and not own else "") + "</li>")   # (the line's own lists, then its fields)
        table = f'<ul class="spec-lines permission-lines">{rows}</ul>' if rows else "<p>It names no type yet.</p>"
        said = ('<p class="muted">These are the lists on the Access tab of each record type: a change made here is made there too. They hold '
                + f'{self._where_standard_holds()}.</p><p class="muted">{e(BY_VIEW)}</p>'
                + "".join(self._waiting({"me": me}, "access", f'scheme:{x["lists"]}') for x in lines) if own else "")
        made = ('<p class="muted">Who may make a record in a space is what Create says there, and no other list is asked. Whoever is on Limit may limit one '
                'record to some people and groups, if they may edit it too.</p>') if rows else ""
        add = f'<p><a class="btn secondary" href="{e(at)}" data-modal>Add types</a></p>' if writes and not own else ""
        return (f'<section class="children who-may" aria-labelledby="who-may-h"><h2 id="who-may-h">Who may do what</h2>{said}{table}{made}'
                f'{self._closed_types(lines)}{add}{self._earlier(ref, lines) if writes else ""}</section>' + self._what_it_changes(ref, rec)
                + self._permissions_waiting(me, lambda r: r["payload"]["to"] == ref))

    # ------------------------------------------------------------------------------------------ fields fewer people read or change
    def _fields_of_line(self, line: dict) -> list:
        """The types whose fields a line may limit: those it names, and every kind of them that follows it."""
        may = permission_lines.nameable(self.hub)
        return sorted((rt for rt in may.values() if {rt.id, *rt.ancestors} & set(line["types"])), key=lambda rt: rt.label.casefold())

    def _line_fields(self, me: dict, rec: dict, lines: list[dict], n: int, at: str) -> str:
        """Under a type's line: the fields it limits, and those another specification limits and this one doesn't. ``at``: the address
        of the line's dialog, on a draft that is changed there."""
        hub, line, rows = self.hub, lines[n], ""
        mine = self._fields_of_line(line)
        here = f"{at.rpartition('/')[0]}/field?n={n}"
        for t, name, entry in field_lines.said_fields(line):
            rt = hub.record_type(t)
            f = rt.field(name) if rt is not None else None
            if f is None:
                continue
            label = f["label"] + (f" ({schema.mid_sentence(rt.plural)})" if len(mine) > 1 else "")
            change = (f'<a class="btn subtle" href="{e(here)}&amp;field={e(urllib.parse.quote(f"{t}.{name}"))}" data-modal '
                      f'aria-label="Change who reads {e(label)}">Change</a>') if at else ""
            cells = "".join(f'<div><dt>{word}</dt><dd>{self._group_tags(me, entry[act]) if act in entry else chr(60) + "span class=muted>" + other + "</span>"}</dd></div>'
                            for act, word, other in (("view", "Read", "as the record"), ("change", "Change", "whoever may edit it and read this field")))
            rows += f'<li><div class="spec-may-of"><h5>{e(label)}</h5>{change}</div><dl>{cells}</dl></li>'
        unlike = self._limited_elsewhere(rec, lines, line, mine)
        add = f'<p><a class="btn subtle" href="{e(here)}" data-modal>Limit a field</a></p>' if at else ""
        if not rows and not unlike and not add:
            return ""
        head = f'<h4>Fields fewer people read or change</h4><ul class="spec-field-list">{rows}</ul>' if rows else ""
        return f'<div class="spec-fields">{head}{unlike}{add}</div>'

    def _limited_elsewhere(self, rec: dict, lines: list[dict], line: dict, mine: list) -> str:
        """What another specification limits of the fields of a line's types, and this one doesn't."""
        hub, out = self.hub, ""
        here = permission_lines.by_type_of(lines)
        for ref in specifications.in_force_of(hub, permission_lines.TYPE):
            if ref == f"{permission_lines.TYPE}/{rec.get('id')}":
                continue
            said = specifications.says(hub, ref) or {}
            there = permission_lines.by_type_of(said.get("lines") or [])
            names = []
            for rt in mine:
                theirs, ours = there(rt), here(rt)
                for t, name, _ in field_lines.said_fields(theirs or {}):
                    f = rt.field(name)
                    if f is not None and t in (rt.id, *rt.ancestors) and name not in ((ours or {}).get("fields") or {}).get(t, {}):
                        names.append(f"{f['label']} of {schema.mid_sentence(rt.plural)}")
            if names:
                out += f'<p class="muted spec-unlike-field">{e(str(said.get("name")))} limits {e(", ".join(dict.fromkeys(names)))}; this one doesn\'t.</p>'
        return out

    def page_permission_field(self, req, rid, error: str = "", kept: dict | None = None):
        hub, me = self.hub, req["me"]
        ref, rec = self._draft_of(me, rid)
        kept = kept or {}
        n, line = self._line_asked(rec, kept.get("n", req["query"].get("n")))
        if n is None:
            raise NotFound("there is no such line: somebody may have changed it since. Open the page again")
        asked = str(kept.get("field") or req["query"].get("field") or "")
        t, _, name = asked.partition(".")
        entry = kept.get("entry") if "entry" in kept else ((line.get("fields") or {}).get(t) or {}).get(name)
        entry = entry or {}
        said = {(a, b) for a, b, _ in field_lines.said_fields(line)}
        types = self._fields_of_line(line)
        choices = [Choice(f"{rt.id}.{f['name']}", f["label"], schema.mid_sentence(rt.plural)) for rt in types for f in rt.fields
                   if field_lines.may_limit(rt, f) and ((rt.id, f["name"]) not in said or f"{rt.id}.{f['name']}" == asked)]
        word = lambda act, says: (f'<label class="radio multi by-word"><input type="checkbox" class="opt-input" name="{act}_as" value="1"'   # noqa: E731
                                  f'{"" if act in entry else " checked"}> {says}</label>')
        lists = (self._tag_block(me, "view", "Of those who may read the record.", entry.get("view") or [], word("view", "As the record"), "Who reads it")
                 + self._tag_block(me, "edit", "Of those who may read it and edit the record.", entry.get("change") or [],
                                   word("change", "Whoever may edit the record"), "Who changes it"))
        drop = '<button name="remove" value="1" class="danger" formnovalidate>Remove this limit</button>' if (t, name) in said else ""
        ver = str(kept.get("_version") or (rec.get("meta") or {}).get("versionId", ""))
        body = (f'<div data-modal-body>{self._flash(error)}<form method="post" action="{HOME}/{e(urllib.parse.quote(rid))}/field" class="card stack access-form">'
                f'<input type="hidden" name="_version" value="{e(ver)}"><input type="hidden" name="n" value="{n}">'
                f'<input type="hidden" name="was" value="{e(asked)}">'
                f'<label>Field{picker("field", choices, asked, blank=None)}</label>{lists}'
                f'<p class="muted">Whoever may not read the record doesn\'t read its field.</p>'
                f'<div class="filters"><button class="primary">Save</button>'
                f'<a class="btn secondary" href="{e(self.record_href(ref))}" data-modal-close>Cancel</a>{drop}</div></form></div>')
        return self.layout(req, "Fields fewer people read or change", body,
                           crumbs=[(self.record_href(ref), hub.short_title(rec)), (None, "Who may do what")])

    def post_permission_field(self, req, rid):
        f, hub, me = self.form(req), self.hub, req["me"]
        ref, rec = self._draft_of(me, rid)
        asked, was = str(f.get("field") or ""), str(f.get("was") or "")
        entry = None
        try:
            n, line = self._line_asked(rec, f.get("n"))
            if n is None:
                raise NotFound("there is no such line: somebody may have changed it since. Open the page again")
            if f.get("remove"):
                t, _, name = was.partition(".")
                line = field_lines.with_field(line, t, name, None)
            else:
                t, _, name = asked.partition(".")
                had = ((line.get("fields") or {}).get(t) or {}).get(name) or {}
                entry = {}
                for act, sent in (("view", "view"), ("change", "edit")):
                    if not f.get(f"{act}_as"):   # (a group its reader was not told of stays)
                        given = _many(f.get(sent))
                        entry[act] = [*(g for g in had.get(act) or [] if self._shut_group(me, g)), *given]
                if not name or not entry:
                    raise Invalid("choose the field, and who reads it or who changes it")
                if was and was != asked:
                    line = field_lines.with_field(line, *was.partition(".")[::2], None)
                line = field_lines.with_field(line, t, name, entry)
            now = [line if i == n else x for i, x in enumerate(rec.get("lines") or [])]
            if now != rec.get("lines"):
                hub.update_record(me, ref, {**rec, "lines": now}, expected_version=f.get("_version") or None)
        except Invalid as exc:
            self._render(req, self.page_permission_field, rid=rid, error=self._why(exc),
                         kept={"n": f.get("n"), "field": asked, "entry": entry, "_version": f.get("_version")})
        from .server import Redirect
        raise Redirect(f"{self.record_href(ref)}#who-may-h")

    def _earlier(self, ref: str, lines: list[dict]) -> str:
        """The way to put back what an earlier version said: into a draft, which is approved again; of Standard, by a proposal for each list."""
        opts = "".join(f'<option value="{n}">Version {n}, {e(self._at(x["at"]))}</option>' for n, x in permission_lines.earlier(self.hub, ref, lines).items())
        if not opts:
            return ""
        how = f"Each list that differs is proposed, and {another(self.hub.ask_rule(RULES)[0])} approves it." if ref == permission_lines.STANDARD else "It is put into this draft."
        return (f'<details class="earlier"><summary>Put an earlier version back</summary><form method="post" action="{HOME}/{e(urllib.parse.quote(ref.partition("/")[2]))}/earlier" '
                f'class="stack"><label>Which one<select name="version">{opts}</select></label><p class="muted">{how}</p>'
                f'<div class="filters"><button class="secondary">Put it back</button></div></form></details>')

    def post_permission_earlier(self, req, rid):
        hub, me, f = self.hub, req["me"], self.form(req)
        ref, own = f"{permission_lines.TYPE}/{rid}", f"{permission_lines.TYPE}/{rid}" == permission_lines.STANDARD
        if own and not self._owner(me):
            raise Denied(f"who may do what is changed by {hub.policy_owners_words()}")
        rec = hub.read_record(me, ref, stored=True) if own else self._draft_of(me, rid)[1]
        n = str(f.get("version") or "")
        back = permission_lines.earlier(hub, ref, rec.get("lines") or []).get(int(n) if n.isdigit() else 0)
        if back is None:
            raise Invalid("there is no such earlier version")
        if own:
            hub.propose_lists_back(me, back["lines"], int(n))
        else:
            hub.update_record(me, ref, {**rec, "lines": back["lines"]}, expected_version=(rec.get("meta") or {}).get("versionId"))
        from .server import Redirect
        raise Redirect(f"{self.record_href(ref)}#who-may-h")

    def in_no_space(self, me: dict, ref: str) -> str:
        """On the page of the one that records in no space go by, the way to choose another for them."""
        if ref != permission_lines.usual(self.hub) or not self._owner(me) or not self.hub.space_types():
            return ""
        return (f'<p><a class="btn secondary" href="{HOME}/of/{space_choice.ORGANIZATION}" data-modal>Choose another for records in no space</a></p>')

    def _types_words(self, types: list[str]) -> str:
        names = self.hub._review_labels()   # (two of one label are told apart)
        return ", ".join(sorted((names.get(t) or specifications.label(self.hub, t) for t in types), key=str.casefold))

    def _group_tags(self, me: dict | None, groups: list[str]) -> str:
        """The groups of a list, each a tag that leads to its page; one the reader may not open is counted and not named. ``me``: None, in words."""
        if me is None or not groups:
            return self._groups_words(groups)
        shut = [g for g in groups if self._shut_group(me, g)]
        tags = "".join(f'<li>{self._group_link(g).replace("<a ", "<a class=chip ", 1) if g != EVERYONE else f"<span class=chip>{self._group_link(g)}</span>"}</li>'
                       for g in groups if g not in shut)
        return ((f'<ul class="spec-tags">{tags}</ul>' if tags else "")
                + (f' <span class="muted">{e(schema.counted(len(shut), "group"))} you may not open</span>' if shut else ""))

    def _shut_group(self, me: dict, gid: str) -> bool:
        """Whether a group has a page and this reader may not open it, so that nothing here names it."""
        return self.hub.records.read(GROUP_TYPE, gid) is not None and self._record_closed(me, f"{GROUP_TYPE}/{gid}")

    def _line_cell(self, line: dict, act: str, me: dict | None = None) -> str:
        """Who a line lets do ``act``. ``me``: the reader of the page, where the groups are tags."""
        if act == "limit":
            return self._limit_cell(line, me)
        if line.get("lists") == permission_lines.SCHEME:   # who writes these is no list of groups
            return "Policy owners" + (' <span class="muted">and whoever manages members</span>' if act in ("view", "comment") else "")
        if act == "comment" and line.get(act, permission_lines.AS_VIEW) == permission_lines.AS_VIEW:
            return '<span class="muted">whoever may view</span>'
        said = line.get(act) or []
        more = act == "view" and permission_lines.reads(line) - set(said)
        if not said and more:
            return '<span class="muted">whoever is on another list</span>'
        return self._group_tags(me, said) + (' <span class="muted">and whoever is on another list</span>' if more else "")

    def _limit_cell(self, line: dict, me: dict | None = None) -> str:
        """Who may limit a record of the line's types. Where it says nothing, whoever may edit a space limits it, and nobody anything else."""
        said = line.get("limit")
        if said == permission_lines.SPACES_LIMIT or said is None and any(permission_lines.limited_by_editors(self.hub, t) for t in line["types"]):
            return f'<span class="muted">whoever may edit it{"" if said or self._by_editors(line["types"]) else ", of a space"}</span>'
        return self._group_tags(me, said or [])

    def _closed_types(self, lines: list[dict]) -> str:
        closed = permission_lines.unnamed(self.hub, lines)
        if not closed:
            return ""
        return (f'<div class="flash warning closed-types" role="status"><p>Closed to everybody, because no line is about them: '
                f'{e(self._types_words([rt.id for rt in closed]))}.</p></div>')

    def _where_standard_holds(self) -> str:
        none = "no space" if permission_lines.usual(self.hub) == permission_lines.STANDARD else "no space, of a type that no space holds"
        return f"in the spaces that follow Standard, and for records in {none}"

    def _by_the_others(self, me: dict, rt) -> str:
        """On a type's Access tab: what each other specification in force says of it, for the spaces that follow that one."""
        hub, rows = self.hub, ""
        for ref in specifications.in_force_of(hub, permission_lines.TYPE):
            if ref == permission_lines.STANDARD:
                continue
            line = permission_lines.by_type_of((specifications.says(hub, ref) or {}).get("lines") or [])(rt)
            said = "".join(f"<li>{e(LABELS[a])}: {self._line_cell(line, a)}</li>" for a in ACTS) if line is not None else ""
            rows += (f'<li>{self.record_link(ref)} <span class="muted">{e(schema.counted(len(specifications.spaces_using(hub, ref)), "space"))}'
                     f'{", and records in no space" if ref == permission_lines.usual(hub) else ""}</span>'
                     + (f'<ul class="plain">{said}</ul>' if said else ": closed to everybody, because no line of it is about them") + "</li>")
        return (f'<section class="card stack by-the-others" aria-labelledby="others-h"><h2 id="others-h">In spaces that follow another permission specification</h2>'
                f'<ul class="plain">{rows}</ul></section>') if rows and rt in permission_lines.in_spaces(hub) else ""

    def _shown_to_nobody(self, me: dict, ref: str) -> str:
        """On a space's page, to a policy owner: how many of its records nobody is shown, because what it follows says nothing of their type."""
        if not self._owner(me):
            return ""
        hub, follows = self.hub, self.hub.permissions_followed(ref)
        closed = [rt for rt in permission_lines.in_spaces(hub) if not permission_lines.opens(hub, follows, rt)]
        held = {r["_id"]: r["n"] for r in hub.records.grouped([rt.id for rt in closed], [{"$group": {"_id": "$type", "n": {"$sum": 1}}}],
                                                              reach={"scope": {"$in": hub.reach(me).under(ref)}})} if closed else {}
        name = (specifications.says(hub, follows) or {}).get("name")
        why = f"{name} lets nobody view" if name else "what the space follows is not in force, so nobody may view"
        return "".join(f'<div class="flash warning" role="status"><p>{e(schema.counted(held[rt.id], schema.mid_sentence(rt.label), schema.mid_sentence(rt.plural)))} here '
                       f'{"is" if held[rt.id] == 1 else "are"} shown to nobody, because {e(why)} {e(schema.mid_sentence(rt.plural))}.</p></div>'
                       for rt in closed if held.get(rt.id))

    # ------------------------------------------------------------------------------------------ who gains, and who loses
    def _what_it_changes(self, ref: str, rec: dict) -> str:
        """What a version that is not in force yet would change, on its page."""
        if ref == permission_lines.STANDARD or rec.get(approved.STATUS) in (approved.IN_FORCE, approved.RETIRED) or not rec.get("lines"):
            return ""
        return f'<section class="children gains" aria-labelledby="gains-h">{self.gains_and_losses(ref, rec, "gains-h")}</section>'

    def gains_and_losses(self, ref: str, rec: dict, hid: str = "", level: int = 2) -> str:
        """Who may do more, and who less, by what ``rec`` says than by the version in force; for one that is not in force yet, than by Standard,
        which is what a space follows until it is given another."""
        hub = self.hub
        now = specifications.says(hub, ref)
        base = now or specifications.says(hub, permission_lines.STANDARD) or {}
        rows = "".join(f"<li>{line}</li>" for line in self._compared(base.get("lines") or [], rec.get("lines") or []))
        against = "" if now is not None else ", compared with Standard"
        goes = self._work_that_goes(Reach(hub, None).going_by(ref), permission_lines.in_force(hub, ref), rec.get("lines") or [])
        return (f'<h{level}{f" id={hid}" if hid else ""}>Who gains and who loses{against}</h{level}>'
                + (f'<ul class="plain">{rows}</ul>' if rows else "<p>Nobody may do more, or less.</p>") + goes)

    def _work_that_goes(self, covers: dict, was: list[dict], now: list[dict], exits: dict[str, list[str]] | None = None) -> str:
        """How much open work changes hands with a change, in a line: in numbers alone, for whoever approves it may not open what it is about.
        Nothing, where none does. ``exits``: as ``Hub.work_that_would_go`` has it."""
        n = self.hub.work_that_would_go(covers, was, now, exits) if was or exits else {"work": 0, "records": 0, "nobody": 0}
        what = [schema.counted(n["work"], "piece") + " of open work"] * bool(n["work"]) + [schema.counted(n["records"], "other record" if n["work"] else "record")] * bool(n["records"])
        one = n["work"] + n["records"] == 1
        said = [f"{' and '.join(what)} {'goes' if one else 'go'} to others: whoever has {'it' if one else 'them'} could not finish {'it' if one else 'them'}, or not open "
                f"{'it' if one else 'them'}, any more."] if what else []
        if n["nobody"]:
            said.append(f"Nobody could do {schema.counted(n['nobody'], 'piece')} of open work any more.")
        return f'<p class="work-goes">{e(" ".join(said))}</p>' if said else ""

    def _work_of_the_list(self, change: dict) -> str:
        """The same of a change to the lists on a type's Access tab, which are Standard's, or on a workflow's, whose exits have lists of their own."""
        now = permission_lines.in_force(self.hub, permission_lines.STANDARD)
        then = [{**x, **change["lists"]} if x.get("lists") == change["id"] else x for x in now] if change["target"] == "scheme" else now
        exits = {f"{change['id']}/{at}": groups for at, groups in (change.get("exits") or {}).items()}
        return self._work_that_goes(Reach(self.hub, None).going_by(permission_lines.STANDARD), now, then, exits)

    def _compared(self, was: list[dict], now: list[dict]) -> list[str]:
        """Each difference as a sentence: "Edit invoices: Sarah Martin may from now on. Ben Clark no longer may."."""
        out = []
        for act, gains, loses, types in permission_lines.compare(self.hub, was, now):
            said = [f"{self._people(who)} {words}." for who, words in ((gains, "may from then on"), (loses, "no longer may")) if who]
            out.append(f"<b>{e(schema.sentence(permission_lines.VERBS[act]))} {e(', '.join(schema.mid_sentence(rt.plural) for rt in types))}:</b> {' '.join(said)}")
        for act, name, gains, loses, rt in field_lines.compare(self.hub, was, now):
            said = [f"{self._people(who)} {words}." for who, words in ((gains, "may from then on"), (loses, "no longer may")) if who]
            what = f"{'Read' if act == 'view' else 'Change'} the field {rt.field(name)['label']} of {schema.mid_sentence(rt.plural)}"
            out.append(f"<b>{e(what)}:</b> {' '.join(said)}")
        for what, who in field_lines.copies(self.hub, was, now):
            out.append(f"<b>{e(what)} is copied where other people read it:</b> by {e(', '.join(who))}. Change them: approving this does not.")
        return out

    def _people(self, ids: tuple) -> str:
        names = sorted((self.member_name(m) for m in ids), key=str.casefold)
        more = f" and {len(names) - MANY} more" if len(names) > MANY else ""
        return e(", ".join(names[:MANY]) + more)

    # ------------------------------------------------------------------------------------------ another one for a space
    def _other_permissions(self, me: dict, ref: str) -> str:
        """On a space's page, the way to give it another one, for who may propose that."""
        return f' <a href="{HOME}/of/{e(ref)}" data-modal>Change it</a>' if self._owner(me) else ""

    def _permissions_waiting(self, me: dict, about) -> str:
        """The changes of a space's specification that wait for approval and ``about`` holds for, for who reads who may do what."""
        if not self._may_review_access(me):
            return ""
        return "".join(self._waiting({"me": me}, space_choice.KIND, r["key"]) for r in self.hub.policy_waiting(space_choice.KIND) if about(r))

    def _space_changed(self, me: dict, row: dict) -> str:
        """Which space a change is of, for who may open it, and who may do more or less in it then."""
        ref = row["key"]
        if ref == space_choice.ORGANIZATION:
            which = ""
        else:
            told = self.hub.record_type(ref.partition("/")[0]) is not None and not self._record_closed(me, ref)
            which = f'<p>{f"The space is {self.record_link(ref)}." if told else "It is a space you may not open."}</p>'
        was, to = row["payload"]["was"], row["payload"]["to"]
        said = lambda r: (specifications.says(self.hub, r) or {}).get("lines") or []   # noqa: E731
        rows = "".join(f"<li>{x}</li>" for x in self._compared(said(was), said(to)))
        return which + (f'<ul class="plain">{rows}</ul>' if rows else "<p>Nobody may do more, or less.</p>") \
            + self._work_that_goes(self.hub.kept_there(ref), said(was), said(to))

    def page_space_permissions(self, req, ref, error: str = "", kept: dict | None = None):
        """The form that proposes another one for a space, or for records in no space: those in force, and beside each who would gain and
        who would lose."""
        hub, me = self.hub, req["me"]
        if not self._owner(me):
            raise Denied(f"who may do what in a space is changed by {hub.policy_owners_words()}")
        whole = ref == space_choice.ORGANIZATION
        name = "Records in no space" if whole else hub.short_title(hub.read_record(me, ref))
        was, chosen = hub.permissions_followed(ref), (kept or {}).get("to")
        said = lambda r: (specifications.says(hub, r) or {}).get("lines") or []   # noqa: E731
        rows = ""
        for r in specifications.in_force_of(hub, permission_lines.TYPE):
            if r == was:
                continue
            then = "".join(f"<li>{x}</li>" for x in self._compared(said(was), said(r)))
            rows += (f'<div class="choice-then"><label class="radio multi"><input type="radio" class="opt-input" name="to" value="{e(r)}" required{" checked" if r == chosen else ""}> '
                     f'{e(str(specifications.says(hub, r).get("name")))}</label><details class="then"><summary>Who gains and who loses</summary>'
                     + (f'<ul class="plain">{then}</ul>' if then else "<p>Nobody may do more, or less.</p>")
                     + self._work_that_goes(hub.kept_there(ref), said(was), said(r)) + "</details></div>")
        now = (specifications.says(hub, was) or {}).get("name") or "one that is not in force: nobody may do anything in it"
        body = (f'<div data-modal-body>{self._flash(error)}<form method="post" action="{HOME}/of/{e(ref)}" class="card stack access-form">'
                f'<p><b>{e(name)}</b> {"follow" if whole else "follows"} {e(str(now))}.'
                + (" So does whoever makes a space." if whole else "") + "</p>"
                + (f'<fieldset class="choices options"><legend>From then on</legend>{rows}</fieldset>{NOTE}'
                   f'<div class="filters"><button class="primary">Propose this change</button>' if rows else
                   f'<p>There is no other one in force. <a href="/records/{permission_lines.TYPE}/new">Write one</a>.</p><div class="filters">')
                + f'<a class="btn secondary" href="{e(self.record_href(was if whole else ref))}" data-modal-close>Cancel</a></div>'
                '<p class="muted">Another policy owner approves it.</p></form></div>')
        return self.layout(req, f"Who may do what {'with records in no space' if whole else 'in this space'}", body,
                           crumbs=[(self.record_href(was if whole else ref), "Permission specification" if whole else name), (None, "Who may do what")])

    def post_space_permissions(self, req, ref):
        f = self.form(req)
        to = str(f.get("to") or "")
        try:
            self.hub.propose_space_permissions(req["me"], ref, to, str(f.get("note", "")))
        except Invalid as exc:
            self._render(req, self.page_space_permissions, ref=ref, error=self._why(exc), kept={"to": to})
        from .server import Redirect
        raise Redirect(self.record_href(to if ref == space_choice.ORGANIZATION else ref))

    # ------------------------------------------------------------------------------------------ a new one
    def page_permissions_new(self, req, error: str = "", kept: dict | None = None):
        """The form for a new one: its name, and which one it starts as a copy of. Then its own page, a draft."""
        hub, kept = self.hub, kept or {}
        like = kept.get("like") or req["query"].get("like") or permission_lines.STANDARD
        said = {r: specifications.says(hub, r) for r in specifications.in_force_of(hub, permission_lines.TYPE)}
        which = picker("like", [Choice(r, str(x.get("name")), str(x.get("about") or "")) for r, x in said.items()], like, blank=None)
        body = (f'<div data-modal-body>{self._flash(error)}<form method="post" action="{HOME}" class="card stack" id="new">'
                f'<label>Name<input name="name" required maxlength="100" value="{e(str(kept.get("name", "")))}"></label>'
                f'<label>What it is for<textarea name="about" maxlength="1000" rows="3">{e(str(kept.get("about", "")))}</textarea></label>'
                f'<label>Start with a copy of{which}</label>'
                f'<p class="muted">It is a draft. It counts once {another(self.hub.ask_rule(RULES)[0])} has approved it'
                f'{f", or you alone, {e(hub.alone_as(req["me"]))}, with a reason" if hub.may_approve_alone(req["me"], "you wrote it") else ""}, and for the spaces that follow it.</p>'
                f'<div class="filters"><button class="primary">Create</button>'
                f'<a class="btn secondary" href="/records/{permission_lines.TYPE}" data-modal-close>Cancel</a></div></form></div>')
        rt = hub.record_type(permission_lines.TYPE)
        return self.layout(req, f"New {self._lower(rt.label)}", body, crumbs=[("/settings", "Settings"), (f"/records/{rt.id}", rt.plural), (None, "New")])

    def post_permissions_new(self, req):
        f, hub = self.form(req), self.hub
        kept = {k: str(f.get(k, "")).strip() for k in ("name", "about", "like")}
        try:
            if kept["like"] not in specifications.in_force_of(hub, permission_lines.TYPE):
                raise Invalid("choose one that is in force to start with")
            made = hub.create_record(req["me"], permission_lines.TYPE, {
                "name": kept["name"], **({"about": kept["about"]} if kept["about"] else {}), "lines": permission_lines.copy_of(hub, kept["like"])})
        except Invalid as exc:
            self._render(req, self.page_permissions_new, error=self._why(exc), kept=kept)
        from .server import Redirect
        raise Redirect(f"/records/{permission_lines.TYPE}/{made['id']}")

    @staticmethod
    def _why(exc) -> str:
        return "; ".join(getattr(exc, "problems", None) or [str(exc)])

    # ------------------------------------------------------------------------------------------ a line
    def _draft_of(self, me: dict, rid: str) -> tuple[str, dict]:
        """The draft whose line is changed, for who may change it; refused as opening or changing the record is."""
        ref = f"{permission_lines.TYPE}/{rid}"
        rec = self.hub.read_record(me, ref, stored=True)
        self.hub.require_writer(me, ref, "change who may do what")
        if rec.get(approved.STATUS) != approved.DRAFT:
            raise Invalid("only a draft is changed: move it back to a draft first")
        return ref, rec

    def _line_asked(self, rec: dict, n) -> tuple[int | None, dict]:
        lines = rec.get("lines") or []
        if n in (None, ""):
            return None, {"types": [], "comment": permission_lines.AS_VIEW}
        if not str(n).isdigit() or int(n) >= len(lines):
            raise NotFound("there is no such line: somebody may have changed it since. Open the page again")
        return int(n), lines[int(n)]

    def page_permission_line(self, req, rid, error: str = "", kept: dict | None = None):
        hub = self.hub
        if f"{permission_lines.TYPE}/{rid}" == permission_lines.STANDARD:
            return self._page_standard_line(req, error, kept)
        ref, rec = self._draft_of(req["me"], rid)
        n, line = self._line_asked(rec, (kept or {}).get("n", req["query"].get("n")))
        line = {**line, **((kept or {}).get("line") or {})}
        lines, may = rec.get("lines") or [], permission_lines.nameable(hub)
        other = {t: self._types_words(x["types"]) for i, x in enumerate(lines) if i != n for t in x["types"]}
        many = lambda t: any(t in rt.ancestors for rt in may.values())   # noqa: E731
        about = lambda t: f"{'and every kind of it' if many(t) else ''}{', ' if many(t) and t in other else ''}{'in another line now' if t in other else ''}"   # noqa: E731
        boxes = "".join(
            f'<label class="radio multi" data-pick-row="{e(self._types_words([t]))}" data-pick-about="{e(about(t))}">'
            f'<input type="checkbox" class="opt-input" name="types" value="{e(t)}"{" checked" if t in line["types"] else ""}> '
            f'{e(self._types_words([t]))}{" <span class=muted>and every kind of it</span>" if many(t) else ""}'
            f'{f" <span class=muted>(in another line now)</span>" if t in other else ""}</label>'
            for t in sorted(may, key=lambda t: self._types_words([t]).casefold()))
        lists = "".join(self._line_list(req["me"], line, a) for a in ACTS)
        drop = '<button name="remove" value="1" class="danger" formnovalidate>Remove this line</button>' if n is not None else ""
        ver = str(((kept or {}).get("_version")) or (rec.get("meta") or {}).get("versionId", ""))
        body = (f'<div data-modal-body>{self._flash(error)}<form method="post" action="{HOME}/{e(urllib.parse.quote(rid))}/line" class="card stack access-form">'
                f'<input type="hidden" name="_version" value="{e(ver)}"><input type="hidden" name="n" value="{"" if n is None else n}">'
                f'<fieldset class="choices options spec-who"><legend>Types of record</legend><div class="pick-from" data-pick-list="Types of record" data-pick-hint="Add a type">'
                f'{boxes}</div></fieldset>{lists}'
                f'<div class="filters"><button class="primary">Save</button>'
                f'<a class="btn secondary" href="{e(self.record_href(ref))}" data-modal-close>Cancel</a>{drop}</div></form></div>')
        return self.layout(req, "Add types" if n is None else "Change who may do what", body,
                           crumbs=[(self.record_href(ref), hub.short_title(rec)), (None, "Who may do what")])

    def _tag_block(self, me: dict, act: str, help_: str, had: list[str], word: str = "", label_: str = "") -> str:
        """One list of a line's dialog: the groups on it as tags, with a search that adds one; without the script a box to tick for each.
        ``word``: what it may say instead, a box of its own."""
        shut = [g for g in had if self._shut_group(me, g)]
        names = {EVERYONE: "Everyone (every person)", **{r["id"]: r["name"] for r in sorted(self.hub.roles(), key=lambda r: r["name"].casefold())
                                                        if r["id"] != EVERYONE and not self._shut_group(me, r["id"])}}
        boxes = "".join(f'<label class="radio multi" data-pick-row="{e(label)}"><input type="checkbox" class="opt-input" name="{e(act)}" value="{e(g)}"'
                        f'{" checked" if g in had else ""}> {e(label)}</label>' for g, label in names.items())
        more = f'<p class="muted">{e(schema.counted(len(shut), "group"))} you may not open: kept as said.</p>' if shut else ""
        said = label_ or LABELS[act]
        return (f'<fieldset class="choices options spec-who"><legend>{e(said)}</legend><p class="muted">{e(help_)}</p>{word}'
                f'<div class="pick-from" data-pick-list="{e(said)}: groups" data-pick-hint="Add a group">{boxes}</div>{more}</fieldset>')

    def _line_list(self, me: dict, line: dict, act: str) -> str:
        said = line.get(act) if isinstance(line.get(act), list) else []
        if act not in WORDS:
            return self._tag_block(me, act, HELPS[act], said)
        word, box, says = WORDS[act]
        return self._tag_block(me, act, HELPS[act], said, f'<label class="radio multi by-word"><input type="checkbox" class="opt-input" name="{box}" value="1"'
                               f'{" checked" if line.get(act, self._unsaid(line, act)) == word else ""}> {says}</label>')

    def _unsaid(self, line: dict, act: str):
        """What holds where a line says nothing of ``act``, as its dialog shows it."""
        return WORDS[act][0] if act == "comment" or act == "limit" and self._by_editors(line["types"]) else []

    def _line_given(self, me: dict, line: dict, f: dict) -> dict:
        """What the dialog of ``line`` says, written as the line is: what was there keeps its order, what is not said and still is not stays so,
        and a group its reader was not told of stays."""
        def listed(had, given):
            had = had if isinstance(had, list) else []
            return [*(x for x in had if x in given or self._shut_group(me, x)), *(x for x in given if x not in had)]
        types = _many(f.get("types"))
        out = {"types": [*(t for t in line["types"] if t in types), *(t for t in types if t not in line["types"])]}
        for a in ACTS:
            said = WORDS[a][0] if a in WORDS and f.get(WORDS[a][1]) else listed(line.get(a), _many(f.get(a)))
            if a in line or said != (self._unsaid(line, a) if a in WORDS else []) or a not in WORDS and not line["types"]:
                out[a] = said
        return out

    def _by_editors(self, types: list[str]) -> bool:
        return bool(types) and all(permission_lines.limited_by_editors(self.hub, t) for t in types)

    # ------------------------------------------------------------------------------------------ a line of Standard: the access lists
    def _standard_line(self, me: dict, sid: str) -> dict:
        """The line of Standard whose lists are ``sid``'s, for who may propose a change to it."""
        if not self._owner(me):
            raise Denied(f"who may do what is changed by {self.hub.policy_owners_words()}")
        line = next((x for x in (specifications.says(self.hub, permission_lines.STANDARD) or {}).get("lines") or []
                     if x["lists"] == sid != permission_lines.SCHEME), None)
        if line is None:
            raise NotFound("there is no such line: somebody may have changed it since. Open the page again")
        return line

    def _page_standard_line(self, req, error: str, kept: dict | None):
        sid = str((kept or {}).get("lists") or req["query"].get("lists") or "")
        line = self._standard_line(req["me"], sid)
        said = {**line, **((kept or {}).get("line") or {})}
        types = self._types_words(line["types"])
        me, limits = req["me"], permission_lines.limit_said(self.hub, line["types"])
        blocks = "".join(self._tag_block(me, a, HELP[a], said[a]) for a in ACTIONS) + (
            self._limit_block(line["types"], [], True) if limits else self._tag_block(me, "limit", HELP["limit"], said.get("limit") or []))
        body = (f'<div data-modal-body>{self._flash(error)}<form method="post" action="{HOME}/{specifications.STANDARD}/line" class="card stack access-form">'
                f'<input type="hidden" name="lists" value="{e(sid)}"><p>Who may do what with <b>{e(types)}</b>, in the spaces that follow Standard and in no '
                f'space. These are the lists on the Access tab too.</p>{blocks}{NOTE}'
                f'<div class="filters"><button class="primary">Propose this change</button>'
                f'<a class="btn secondary" href="{e(self.record_href(permission_lines.STANDARD))}" data-modal-close>Cancel</a></div>'
                f'<p class="muted">{e(BY_VIEW)}</p><p class="muted">Another policy owner approves it.</p></form></div>')
        return self.layout(req, "Change who may do what", body, crumbs=[(self.record_href(permission_lines.STANDARD), "Standard"), (None, "Who may do what")])

    def _post_standard_line(self, req, f):
        sid = str(f.get("lists") or "")
        line = self._standard_line(req["me"], sid)
        lists = {a: [*(g for g in line.get(a) or [] if self._shut_group(req["me"], g)), *given] for a, given in self._lists_given(f, line["types"]).items()}
        try:
            self.hub.propose_access(req["me"], ("scheme", sid), lists, str(f.get("note", "")))
        except Invalid as exc:
            self._render(req, self.page_permission_line, rid=specifications.STANDARD, error=self._why(exc), kept={"lists": sid, "line": lists})
        from .server import Redirect
        raise Redirect(f"{self.record_href(permission_lines.STANDARD)}#who-may-h")

    def post_permission_line(self, req, rid):
        f, hub, me = self.form(req), self.hub, req["me"]
        if f"{permission_lines.TYPE}/{rid}" == permission_lines.STANDARD:
            return self._post_standard_line(req, f)
        ref, rec = self._draft_of(me, rid)
        given = {"types": _many(f.get("types")), **{a: _many(f.get(a)) for a in ACTS}, **{a: word for a, (word, box, _) in WORDS.items() if f.get(box)}}
        try:
            n, line = self._line_asked(rec, f.get("n"))
            given = None if f.get("remove") else self._line_given(me, line, f)
            if given is not None and not given["types"]:
                raise Invalid("choose the types this line is about")
            now = permission_lines.with_line(rec.get("lines") or [], n, given)
            if now != rec.get("lines"):
                hub.update_record(me, ref, {**rec, "lines": now}, expected_version=f.get("_version") or None)
        except Invalid as exc:
            self._render(req, self.page_permission_line, rid=rid, error=self._why(exc), kept={"n": f.get("n"), "line": given, "_version": f.get("_version")})
        from .server import Redirect
        raise Redirect(f"{self.record_href(ref)}#who-may-h")
