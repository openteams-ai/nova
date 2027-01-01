"""The page of a permission specification: who may do what with each type of record, a line for each thing somebody may do with the groups that
may as tags, and, on a draft, the dialog that adds and takes out types and groups (``nova/permission_lines.py``). It is a record like any other: its states, its approval and its
history are the record page's. Standard is one like any other, written and approved here. Mixed into the site."""
from __future__ import annotations

import html
import urllib.parse

from .. import actions, approved, closed_spaces, field_lines, field_schemes, flows, holds, permission_lines, schema, space_choice, specification_effects, specifications, state_moves, who_changes, work_access, workflow_says, written_for
from ..reach import Reach
from ..setup_flow import RULES, another
from ..setup_space import SETUP_REF
from ..access_edit import ACTION_LABELS, EVERYONE, HELP
from ..hub import Denied, Invalid, NotFound
from ..groups import GROUP_TYPE
from .access_pages import NOTE, _many
from .picker import Choice, from_attr, mark, picker
from .specification_lines import NOT_USED

e = html.escape
ACTS = permission_lines.ACTS
LABELS = {**ACTION_LABELS, "comment": "Comment"}
HELPS = {**HELP, "view": "Read the records. Whoever is on another of these lists can read them too.", "comment": "Write a comment on a record."}
HOME = "/settings/permissions"
MANY = 12   # the people a line names
WORDS = {"comment": (permission_lines.AS_VIEW, "comment_by_view", "Whoever may view"),   # a list that a line may say in a word: the word, its box, what it says
         "limit": (permission_lines.SPACES_LIMIT, "limit_by_edit", "Whoever may edit")}


class PermissionPages:
    def permission_routes(self, R):
        R("POST", HOME, self.post_permissions_new)
        R("GET", rf"{HOME}/(?P<rid>[\w-]+)/line", self.page_permission_line)
        R("POST", rf"{HOME}/(?P<rid>[\w-]+)/line", self.post_permission_line)
        R("GET", rf"{HOME}/(?P<rid>[\w-]+)/field", self.page_permission_field)
        R("POST", rf"{HOME}/(?P<rid>[\w-]+)/field", self.post_permission_field)
        R("POST", rf"{HOME}/(?P<rid>[\w-]+)/earlier", self.post_permission_earlier)
        R("POST", rf"{HOME}/(?P<rid>[\w-]+)/copy", self.post_permission_copy)
        R("GET", rf"{HOME}/of/(?P<ref>{space_choice.ORGANIZATION}|[A-Za-z]\w*/[\w-]+)", self.page_space_permissions)
        R("POST", rf"{HOME}/of/(?P<ref>{space_choice.ORGANIZATION}|[A-Za-z]\w*/[\w-]+)", self.post_space_permissions)
        R("GET", rf"{HOME}/closed/(?P<key>[\w-]+)", self.page_closed_space)
        R("POST", rf"{HOME}/closed/(?P<key>[\w-]+)", self.post_closed_space)

    # ------------------------------------------------------------------------------------------ work some groups are not given
    def _unopened_work(self, lines: list[dict], ref: str) -> str:
        """For whoever approves a permission specification: each step that reads records it would not let a group that takes the step view."""
        said = work_access.unopened(self.hub, ref, lines, [w["workflow"] for w in self.hub.workflows()])
        return ('<div class="flash warning unopened-work" role="status">' + "".join(f"<p>{e(x)}.</p>" for x in said) + "</div>") if said else ""

    def unopened_work_section(self, me: dict) -> str:
        """On Setup, for the policy owners: the same, of the specifications in use."""
        if not self._owner(me) or not (found := work_access.in_use(self.hub, [w["workflow"] for w in self.hub.workflows()])):
            return ""
        return ('<section class="children contents" id="unopened-work" aria-labelledby="unopened-work-h"><h2 id="unopened-work-h">'
                f'Steps that read records some of their groups may not open</h2><ul class="plain">{"".join(f"<li>{e(x)}.</li>" for x in found)}</ul></section>')

    def waiting_holds_section(self, me: dict) -> str:
        """On Setup, for the policy owners: the agents' held work that nobody can decide."""
        if not self._owner(me) or not (found := holds.waiting(self.hub)):
            return ""
        return ('<section class="children contents" id="waiting-holds" aria-labelledby="waiting-holds-h"><h2 id="waiting-holds-h">'
                f'Approvals nobody can decide</h2><ul class="plain">{"".join(f"<li>{e(x)}.</li>" for x in found)}</ul></section>')

    # ------------------------------------------------------------------------------------------ a space nobody can open (#791)
    def closed_spaces_section(self, me: dict) -> str:
        """On Setup, for the policy owners: each space nobody can open, by its key and why, and the way to choose for it."""
        if not self._owner(me) or not (found := closed_spaces.listed(self.hub)):
            return ""
        rows = "".join(f'<li><b>{e(key)}</b>: {e(why)}. <a href="{HOME}/closed/{e(key)}">Choose a space specification for {e(key)}</a></li>'
                       for key, _, why in found)
        count = "1 space" if len(found) == 1 else f"{len(found)} spaces"
        return (f'<section class="children contents" id="closed-spaces" aria-labelledby="closed-spaces-h"><h2 id="closed-spaces-h">{count} '
                f'can\'t be opened by anybody</h2><ul class="plain">{rows}</ul></section>')

    def _closed_space(self, me: dict, key: str) -> tuple[str, str]:
        """The reference and the reason of the space with this key that nobody can open, for a policy owner."""
        from ..hub import NotFound
        if not self._owner(me):
            raise Denied(f"who may do what in a space is changed by {self.hub.policy_owners_words()}")
        if found := next(((ref, why) for k, ref, why in closed_spaces.listed(self.hub) if k == key), None):
            return found
        raise NotFound(f"there is no space {key} that nobody can open")

    def page_closed_space(self, req, key, error: str = "", kept: str = ""):
        """The form that proposes a space specification for a space nobody can open. Nothing of the space is said."""
        hub, me = self.hub, req["me"]
        _, why = self._closed_space(me, key)
        rows = ""
        for r in sorted(r for r in specifications.in_force_of(hub, specifications.SPACE) if not hub.kept_from(me, r)):
            said = specifications.says(hub, r)
            lines = (specifications.says(hub, schema.ref_of(said.get("permission_specification"))) or {}).get("lines") or []
            then = "".join(f"<li>{x}</li>" for x in self._compared([], lines))
            rows += (f'<div class="choice-then space-pick-one"><label class="radio multi"><input type="radio" class="opt-input" name="to" value="{e(r)}" required'
                     f'{" checked" if r == kept else ""}> {e(str(said.get("name")))}</label><details class="then"><summary>Who may do what then</summary>'
                     + (f'<ul class="plain">{then}</ul>' if then else "<p>Nobody may do anything.</p>") + "</details></div>")
        body = (f'{self._flash(error)}<form method="post" action="{HOME}/closed/{e(key)}" class="card stack access-form">'
                f'<p>Nobody can open <b>{e(key)}</b>: {e(why)}.</p><fieldset class="choices options"><legend>From then on</legend>{rows}</fieldset>{NOTE}'
                f'<div class="filters"><button class="primary">Propose this change</button><a class="btn secondary" href="/records/{SETUP_REF}">Cancel</a></div>'
                '<p class="muted">The records there stay as they are. Another policy owner approves it.</p></form>')
        return self.layout(req, f"Choose a space specification for {key}", body, crumbs=[(f"/records/{SETUP_REF}", "Setup"), (None, key)])

    def post_closed_space(self, req, key):
        hub, me, f = self.hub, req["me"], self.form(req)
        ref, _ = self._closed_space(me, key)
        to = str(f.get("to") or "")
        try:
            hub.propose_space_permissions(me, ref, to, str(f.get("note", "")))
        except Invalid as exc:
            self._render(req, self.page_closed_space, key=key, error=self._why(exc), kept=to)
        from .server import Redirect
        raise Redirect(self.record_href(to))

    # ------------------------------------------------------------------------------------------ what it says
    def permission_section(self, me: dict, ref: str, rec: dict) -> str:
        """What a permission specification says, on its own page; on a draft, with the way to change each line, and who would gain and lose."""
        hub, lines, standard = self.hub, rec.get("lines") or [], ref == permission_lines.STANDARD
        writes = rec.get(approved.STATUS) == approved.DRAFT and bool(hub.may(me, "edit", ref)) and (not standard or permission_lines.written(hub))
        at, unlike = f"{HOME}/{urllib.parse.quote(rec['id'])}/line", self._unlike(me, permission_lines.TYPE, rec) or ()
        records, said_of = permission_lines.linked(rec), self._written_for(me, rec)
        flows = [specifications.says(hub, r) for r in written_for.written_against(hub, specifications.WORKFLOWS, records)] if records else []
        left = permission_lines.unlisted(hub, said_of) if said_of and not standard else lambda t: False
        ordered = permission_lines.types_of(hub, said_of) if said_of and not standard and said_of.get("offers") == specifications.LISTED else []
        seen: set[int] = set()

        def entry(n: int | None, shown: list[str], mark: str = "") -> str:
            """One line, under the types ``shown``; ``n`` None: no line is about them."""
            head = f'<h3>{self._types_marked(shown)}</h3>'
            if n is None:
                add = (f'<a class="btn subtle" href="{e(at)}?types={e(urllib.parse.quote(",".join(shown)))}" data-modal '
                       f'aria-label="Add a line for {e(self._types_words(shown))}">Add a line</a>') if writes else ""
                return (f'<li class="spec-may spec-no-line"><div class="spec-may-of">{head}{add}</div>'
                        '<p class="spec-no">No line yet: nobody may open these.</p></li>')
            line, last, first = lines[n], "", n not in seen
            seen.add(n)
            of = {rt.id for rt in permission_lines.scope(hub, ref) if {rt.id, *rt.ancestors} & set(line["types"])}
            if writes and line.get("lists") != permission_lines.SCHEME:
                last = (f'<a class="btn subtle" href="{e(at)}?n={n}" data-modal '
                        f'aria-label="Change {e(self._types_words(line["types"]))}">Change</a>')
            also = sorted(set(line["types"]) - set(shown))
            shared = f'<p class="muted">Its line is the one for {e(self._types_words(line["types"]))}.</p>' if also else ""
            fields = self._line_fields(me, rec, lines, n, at if writes and line.get("lists") != permission_lines.SCHEME else "") if first else ""
            anchor = f' id="line-{n}"' if first else ""
            return (f'<li class="spec-may"{anchor}><div class="spec-may-of">{head}{last}</div>{mark}{shared}<dl>'
                    + "".join(f'<div><dt>{e(LABELS[a])}</dt><dd>{self._line_cell(line, a, me)}{self._unlike_mark(any((t, a) in unlike for t in of), may=False)}</dd></div>' for a in ACTS)
                    + "</dl>" + self._by_state(me, [t for t in shown if t in of], flows) + fields + "</li>")   # (the line's own lists, then by state, then its fields)

        def not_used(types: list[str]) -> str:
            gone = [t for t in types if left(t)]
            return (f'<p class="spec-not-used">{e(NOT_USED)}{"" if gone == types else f" ({e(self._types_words(gone))})"}.</p>'
                    if gone else "")
        rows, closed = "", permission_lines.unnamed(hub, lines, ref)
        if ordered:   # each type the record specification lists, in its order; those that follow each other and share a line stand together
            of_type, holds_ = permission_lines.by_type_of(lines), []
            for t in ordered:
                line = of_type(hub.record_type(t))
                n = None if line is None else next(i for i, x in enumerate(lines) if x is line)
                if holds_ and holds_[-1][0] == n:
                    holds_[-1][1].append(t)
                else:
                    holds_.append((n, [t]))
            rows = "".join(entry(n, shown) for n, shown in holds_)
            rest = ""
            for n, line in enumerate(lines):
                gone = [t for t in line["types"] if left(t)]
                if gone:
                    rest += entry(n, gone, not_used(gone))
                elif n not in seen:
                    rest += entry(n, line["types"])
            rows += rest
        else:
            rows = "".join(entry(n, line["types"], not_used(line["types"])) for n, line in enumerate(lines))
        closed = [rt.id for rt in closed if rt.id not in ordered and not left(rt.id)]   # (with those the order has: a part of a record, say)
        if closed:
            rows += entry(None, closed)
        table = f'<ul class="spec-lines permission-lines">{rows}</ul>' if rows else "<p>It names no type yet.</p>"
        said = f'<p class="muted">It holds {self._where_standard_holds()}.</p>' if standard else ""
        if standard and hub.may(me, "edit", ref):   # (for whoever can say it there: the fields still in lists of their own, and why)
            said += "".join(f'<p class="muted spec-field-kept">{e(x)}</p>' for x in field_schemes.in_words(hub, field_schemes.plan(hub)[2]))
        written = ""
        if records:
            written = f'<p>Written for the record specification {self.record_link(records)}.</p>'
        elif permission_lines.linkable(hub):
            written = "<p>Names no record specification yet.</p>"
        made = ('<p class="muted">Who may make a record in a space is what Create says there, and no other list is asked. Whoever is on Limit may limit one '
                'record to some people and groups, if they may edit it too.</p>') if rows else ""
        add = f'<p><a class="btn secondary" href="{e(at)}" data-modal>Add types</a></p>' if writes else ""
        ways = (self._copy_lines(me, ref, records) + self._earlier(ref, lines)) if writes else ""
        return (f'<section class="children who-may" aria-labelledby="who-may-h"><h2 id="who-may-h">Who may do what</h2>{said}{written}{table}{made}'
                f'{add}{ways}</section>' + self._what_it_changes(ref, rec)
                + self._permissions_waiting(me, lambda r: r["payload"]["to"] == ref))

    def _link_said(self, me: dict, ref: str, rec: dict, changed_only: bool = False) -> str:
        """For whoever approves one, or reads what it would change: the record specification it is written for, and the one in force before.
        ``changed_only``: on its own page, which names it already."""
        now, was = permission_lines.linked(rec), specifications.says(self.hub, ref)
        then = permission_lines.linked(was) if was else None
        if changed_only and (was is None or then == now):
            return ""
        if not now:
            return "<p>Names no record specification yet.</p>" if permission_lines.linkable(self.hub) else ""
        said = f"It is written for the record specification {self.record_link(now)}."
        if was is not None and then != now:
            said += f" Until now it {f'was written for {self.record_link(then)}' if then else 'named none'}."
        return f"<p>{said}</p>"

    # ------------------------------------------------------------------------------------------ the lines of another
    def _copy_choices(self, me: dict, but: str = "") -> dict[str, dict]:
        """The permission specifications in force whose lines this reader may copy: those they may open."""
        return {r: specifications.says(self.hub, r) for r in specifications.in_force_of(self.hub, permission_lines.TYPE)
                if r != but and not self._record_closed(me, r)}

    def _copy_lines(self, me: dict, ref: str, records: str | None) -> str:
        said = self._copy_choices(me, ref)
        if ref == permission_lines.STANDARD or not said or (self._record_closed(me, records) if records else permission_lines.linkable(self.hub)):
            return ""
        which = picker("like", [Choice(r, str(x.get("name")), str(x.get("about") or "")) for r, x in said.items()],
                       permission_lines.STANDARD if permission_lines.STANDARD in said else next(iter(said)), blank=None)
        return (f'<details class="earlier"><summary>Copy the lines of another</summary><form method="post" action="{HOME}/{e(urllib.parse.quote(ref.partition("/")[2]))}/copy" '
                f'class="stack"><label>Copy the lines of{which}</label><p class="muted">For the types both have. They are put into this draft, in place of its own for them.</p>'
                f'<div class="filters"><button class="secondary">Copy the lines</button></div></form></details>')

    def post_permission_copy(self, req, rid):
        hub, me, f = self.hub, req["me"], self.form(req)
        ref, rec = self._draft_of(me, rid)
        like = str(f.get("like") or "")
        records = permission_lines.linked(rec)
        if ref == permission_lines.STANDARD or like not in self._copy_choices(me, ref):
            raise Invalid("choose one that is in force to copy from")
        if records and self._record_closed(me, records):   # (what is filled in would say what it lists)
            raise Denied("you may not open the record specification it is written for")
        lines = rec.get("lines") or []
        for line in permission_lines.copy_of(hub, like, records):
            lines = permission_lines.with_line(lines, None, line)
        if lines != rec.get("lines"):
            hub.update_record(me, ref, {**rec, "lines": lines}, expected_version=(rec.get("meta") or {}).get("versionId"))
        from .server import Redirect
        raise Redirect(f"{self.record_href(ref)}#who-may-h")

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
        choices = [Choice(f"{rt.id}.{f['name']}", f["label"], schema.mid_sentence(rt.plural), origin=self.hub.field_origin(rt.id, f["name"])) for rt in types for f in rt.fields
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
        """The way to put back what an earlier version said, into a draft, which is approved again."""
        opts = "".join(f'<option value="{n}">Version {n}, {e(self._at(x["at"]))}</option>' for n, x in permission_lines.earlier(self.hub, ref, lines).items())
        if not opts:
            return ""
        return (f'<details class="earlier"><summary>Put an earlier version back</summary><form method="post" action="{HOME}/{e(urllib.parse.quote(ref.partition("/")[2]))}/earlier" '
                f'class="stack"><label>Which one<select name="version">{opts}</select></label><p class="muted">It is put into this draft.</p>'
                f'<div class="filters"><button class="secondary">Put it back</button></div></form></details>')

    def post_permission_earlier(self, req, rid):
        hub, me, f = self.hub, req["me"], self.form(req)
        ref, rec = self._draft_of(me, rid)
        n = str(f.get("version") or "")
        back = permission_lines.earlier(hub, ref, rec.get("lines") or []).get(int(n) if n.isdigit() else 0)
        if back is None:
            raise Invalid("there is no such earlier version")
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

    def _types_marked(self, types: list[str]) -> str:
        """``_types_words`` for a heading (HTML), each type with where it came from."""
        names = self.hub._review_labels()
        said = sorted(((names.get(t) or specifications.label(self.hub, t), t) for t in types), key=lambda x: x[0].casefold())
        return ", ".join(e(words) + mark(self.hub.origin("type", t)) for words, t in said)

    def _group_tags(self, me: dict | None, groups: list[str]) -> str:
        """The groups of a list, each a tag that leads to its page; one the reader may not open is counted and not named. ``me``: None, in words."""
        if me is None or not groups:
            return self._groups_words(groups)
        shut = [g for g in groups if self._shut_group(me, g)]
        tags = "".join(f'<li>{self._group_link(g).replace("<a ", "<a class=chip ", 1) if g != EVERYONE else f"<span class=chip>{self._group_link(g)}</span>"}{mark(self.hub.origin("group", g))}</li>'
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

    def _closed_types(self, lines: list[dict], ref: str, rec: dict | None = None) -> str:
        closed = permission_lines.unnamed(self.hub, lines, ref)
        if rec is not None and (said := self._written_for(self.reader(), rec)) and ref != permission_lines.STANDARD:
            left = permission_lines.unlisted(self.hub, said)
            closed = [rt for rt in closed if not left(rt.id)]
        if not closed:
            return ""
        return (f'<div class="flash warning closed-types" role="status"><p>Closed to everybody, because no line is about them: '
                f'{e(self._types_words([rt.id for rt in closed]))}.</p></div>')

    def _where_standard_holds(self) -> str:
        none = "no space" if permission_lines.usual(self.hub) == permission_lines.STANDARD else "no space, of a type that no space holds"
        return f"in the spaces that follow Standard, and for records in {none}"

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
        if rec.get(approved.STATUS) in (approved.IN_FORCE, approved.RETIRED) or not rec.get("lines"):
            return ""
        return f'<section class="children gains" aria-labelledby="gains-h">{self.gains_and_losses(ref, rec, "gains-h")}</section>'

    def gains_and_losses(self, ref: str, rec: dict, hid: str = "", level: int = 2) -> str:
        """Who may do more, and who less, by what ``rec`` says than by the version in force; for one that is not in force yet, than by Standard,
        which is what a space follows until it is given another."""
        hub = self.hub
        now = specifications.says(hub, ref)
        base = now or specifications.says(hub, permission_lines.STANDARD) or {}
        rows = "".join(f"<li>{line}</li>" for line in self._compared(base.get("lines") or [], rec.get("lines") or [], ref))
        against = "" if now is not None else ", compared with Standard"
        opened = "".join(f'<p class="flash warning spec-field-open">{e(x)}</p>' for x in field_lines.left_open(hub, ref, rec.get("lines") or []))
        goes = opened + self._work_that_goes(Reach(hub, None).going_by(ref), permission_lines.in_force(hub, ref), rec.get("lines") or [])
        return (self._link_said(self.reader(), ref, rec, bool(hid)) + f'<h{level}{f" id={hid}" if hid else ""}>Who gains and who loses{against}</h{level}>'
                + (f'<ul class="plain">{rows}</ul>' if rows else "<p>Nobody may do more, or less.</p>") + goes
                + self._copies_stopped(ref, rec.get("lines") or []))

    def _copies_stopped(self, ref: str, lines: list[dict]) -> str:
        """The actions in force, with the workflows that run them, whose copies would be refused at the write once ``ref`` says ``lines``,
        of those the reader may open."""
        hub, me, rows = self.hub, self.reader(), ""
        stopped = flows.stopped_by(hub, ref, lines)
        running = [w["workflow"] for w in hub.workflows()] if stopped else []
        for aid, title, source, target in stopped:
            if (at := hub.definition_ref("action", aid)) is None or not hub.may(me, "view", at):
                continue
            by = [wf.title for wf in running if any(s.action and hub.action_is_written(s.action) and actions.id_of(s.action) == aid for s in wf.steps)]
            runs = f" Run by the workflow {', '.join(by)}." if by else ""
            rows += (f"<li><b>{e(title)}</b> would be refused when it writes what {e(schema.mid_sentence(source.plural))} say into "
                     f"{e(schema.mid_sentence(target.plural))}: not everybody who may open {e(schema.a_an(schema.mid_sentence(target.label)))} "
                     f"could open the {e(schema.mid_sentence(source.label))}.{e(runs)}</li>")
        return f'<ul class="plain copies-stopped">{rows}</ul>' if rows else ""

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
        """The same of a change to the lists of a scheme, which are Standard's while Nova keeps it in step, or of a workflow, whose exits have lists of
        their own."""
        now = permission_lines.in_force(self.hub, permission_lines.STANDARD)
        then = [{**x, **change["lists"]} if x.get("lists") == change["id"] else x for x in now] if change["target"] == "scheme" else now
        exits = {f"{change['id']}/{at}": groups for at, groups in (change.get("exits") or {}).items()}
        return self._work_that_goes(Reach(self.hub, None).going_by(permission_lines.STANDARD), now, then, exits)

    def _compared(self, was: list[dict], now: list[dict], ref: str | None = None) -> list[str]:
        """Each difference as a sentence: "Edit invoices: Sarah Martin may from now on. Ben Clark no longer may."."""
        out = []
        for act, gains, loses, types in permission_lines.compare(self.hub, was, now, ref):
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
        return f' <a href="{HOME}/of/{e(ref)}" data-modal>Change what this space uses</a>' if self._owner(me) else ""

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
        elif why := closed_spaces.why(self.hub, ref):   # nothing of it is said, and nothing counted
            to = row["payload"]["to"]
            lines = (specifications.says(self.hub, self.hub.lines_of_choice(ref, to)) or {}).get("lines") or []
            then = "".join(f"<li>{x}</li>" for x in self._compared([], lines))
            return (f"<p>It is the space {e(self.hub.key_of(ref) or '')}, which nobody can open: {e(why)}.</p>"
                    + (f'<ul class="plain">{then}</ul>' if then else "<p>Nobody may do anything there.</p>"))
        else:
            told = self.hub.record_type(ref.partition("/")[0]) is not None and not self._record_closed(me, ref)
            which = f'<p>{f"The space is {self.record_link(ref)}." if told else "It is a space you may not open."}</p>'
        was, to = row["payload"]["was"], row["payload"]["to"]
        said = lambda r: (specifications.says(self.hub, self.hub.lines_of_choice(ref, r)) or {}).get("lines") or []   # noqa: E731
        rows = "".join(f"<li>{x}</li>" for x in self._compared(said(was), said(to)))
        return which + (f'<ul class="plain">{rows}</ul>' if rows else "<p>Nobody may do more, or less.</p>") \
            + self._work_that_goes(self.hub.kept_there(ref), said(was), said(to)) \
            + self._copies_stopped(self.hub.lines_of_choice(ref, to), said(to)) + self.space_setup_changes(me, row)

    def page_space_permissions(self, req, ref, error: str = "", kept: dict | None = None):
        """The form that proposes another set-up for a space, or another permission specification for records in no space: those in force,
        beside each who would gain and who would lose, and for a space the workflow and screen specification that come with it."""
        hub, me = self.hub, req["me"]
        if not self._owner(me):
            raise Denied(f"who may do what in a space is changed by {hub.policy_owners_words()}")
        whole = ref == space_choice.ORGANIZATION
        space = None if whole else hub.read_record(me, ref)
        name = "Records in no space" if whole else hub.short_title(space)
        rt = None if whole else hub.record_type(ref.partition("/")[0])
        one = hub.names_one(ref)
        was, chosen = hub.followed_choice(ref), (kept or {}).get("to")
        now_also = {} if whole or one else {k: specifications.named(rt, space, k) for k in specifications.REPLACED}
        said = lambda r: (specifications.says(hub, hub.lines_of_choice(ref, r)) or {}).get("lines") or []   # noqa: E731
        sort = specifications.SPACE if one else permission_lines.TYPE
        offered = sorted((r for r in specifications.in_force_of(hub, sort) if not (one and hub.kept_from(me, r))), key=lambda r: r != was)
        rows = ""
        for r in offered:
            beside = "" if whole else self._types_with(me, schema.ref_of(specifications.says(hub, r).get("record_specification"))) if one \
                else self._then(me, rt, r, {**now_also, **((kept or {}).get("also") or {})})
            if r == was and "<select" not in beside:   # nothing else to choose with the one followed now
                continue
            then = "".join(f"<li>{x}</li>" for x in self._compared(said(was), said(r)))
            mark = " (as now)" if r == was else ""
            rows += (f'<div class="choice-then space-pick-one"><label class="radio multi"><input type="radio" class="opt-input" name="to" value="{e(r)}" required'
                     f'{" checked" if r == (chosen or (was if not whole else None)) else ""}> {e(str(specifications.says(hub, r).get("name")))}{mark}</label>{beside}'
                     + ("" if r == was else '<details class="then"><summary>Who gains and who loses</summary>'
                        + (f'<ul class="plain">{then}</ul>' if then else "<p>Nobody may do more, or less.</p>")
                        + self._work_that_goes(hub.kept_there(ref), said(was), said(r)) + "</details>") + "</div>")
        now = (specifications.says(hub, was) or {}).get("name") or "one that is not in force: nobody may do anything in it"
        body = (f'<div data-modal-body>{self._flash(error)}<form method="post" action="{HOME}/of/{e(ref)}" class="card stack access-form">'
                f'<p><b>{e(name)}</b> {"follow" if whole else "follows"} {e(str(now))}.'
                + (" So does whoever makes a space." if whole else "") + "</p>"
                + (f'<fieldset class="choices options"><legend>From then on</legend>{rows}</fieldset>{NOTE}'
                   f'<div class="filters"><button class="primary">Propose this change</button>' if rows else
                   f'<p>There is no other one in force. <a href="/records/{sort}/new">Write one</a>.</p><div class="filters">')
                + f'<a class="btn secondary" href="{e(self.record_href(was if whole else ref))}" data-modal-close>Cancel</a></div>'
                '<p class="muted">Another policy owner approves it.</p></form></div>')
        return self.layout(req, f"{'Who may do what with records in no space' if whole else 'What this space uses'}", body,
                           crumbs=[(self.record_href(was if whole else ref), "Permission specification" if whole else name), (None, "Change")])

    def post_space_permissions(self, req, ref):
        """Proposes the change. Where records would follow another workflow, asked first what becomes of them."""
        hub, me, f = self.hub, req["me"], self.form(req)
        to, note = str(f.get("to") or ""), str(f.get("note", ""))
        whole = ref == space_choice.ORGANIZATION
        also = {k: str(f[f"then:{to}:{k}"]) for k in specifications.REPLACED if f.get(f"then:{to}:{k}")}
        move = self._chosen(f) if f.get("records") else None
        picked = {tuple(k[3:].split("|", 1)): v for k, v in f.items() if k.startswith("to:") and "|" in k and v}
        try:
            if not whole and move is None:
                hub.read_record(me, ref)
                hub._may_follow(ref, to)
                groups = state_moves.of_space(hub, ref, *hub.space_setup(ref, to, also))
                if groups:
                    return self._ask_records(req, ref, to, also, note, groups)
            hub.propose_space_permissions(me, ref, to, note, also, move, picked)
        except Invalid as exc:
            self._render(req, self.page_space_permissions, ref=ref, error=self._why(exc), kept={"to": to, "also": also})
        from .server import Redirect
        raise Redirect(self.record_href(to if ref == space_choice.ORGANIZATION else ref))

    def _ask_records(self, req, ref: str, to: str, also: dict, note: str, groups: list):
        """The second step of the form: what becomes of the records that would follow another workflow."""
        me, post = req["me"], f"{HOME}/of/{ref}"
        if not self._owner(me):
            raise Denied(f"who may do what in a space is changed by {self.hub.policy_owners_words()}")
        hidden = "".join(f'<input type="hidden" name="{e(k)}" value="{e(v)}">' for k, v in
                         [("to", to), ("note", note), *((f"then:{to}:{k}", v) for k, v in also.items())])
        asked = self._records_there(me, groups, None, {}, lambda g: (g.type, g.key), lambda g: f"{g.type}|{g.key}", e(post))
        back = self.record_href(ref)
        asked = asked.replace(f'action="{e(post)}">', f'action="{e(post)}">{hidden}').replace(
            '<button class="secondary">Save what happens to the records</button>',
            f'<div class="filters"><button class="primary">Propose this change</button><a class="btn secondary" href="{e(back)}" data-modal-close>Cancel</a></div>')
        name = self.hub.short_title(self.hub.read_record(me, ref))
        return self.layout(req, "What becomes of the records", f"<div data-modal-body>{asked}</div>", crumbs=[(back, name), (None, "Change")])

    # ------------------------------------------------------------------------------------------ a new one
    def _by_state(self, me: dict, types: list[str], flows: list[dict]) -> str:
        """What the workflows each of ``types`` follows by the workflow specifications ``flows`` (else the type's own) say of who edits or
        comments while a record is in a state: less than the lists above give, never more. Where a type follows several, each is named, to
        who may open it."""
        hub, out = self.hub, []
        for t in types:
            rt = hub.record_type(t)
            usual = specification_effects.usual_workflow(rt)
            named_ = [{r["type"]: r.get("workflow") for r in specification_effects.rows(said, "workflows")}.get(t) or usual for said in flows]
            followed = list(dict.fromkeys(named_ or [usual]))
            for wid in followed:
                wf = hub._active_workflow(wid) if wid else None
                own = hub.type_following(rt, wf) if wf is not None else rt
                lc = own.lifecycle or {}
                by_edit, by_comment = lc.get("edit_by") or {}, lc.get("comment_by") or {}
                ref = hub.definition_ref("workflow", wid) if wf is not None and len(followed) > 1 else None
                where = f", by {wf.title}" if ref and hub.may(me, "view", ref) else ""
                for state in dict.fromkeys([*by_edit, *by_comment]):
                    line = who_changes.while_in(own.state_label(state), state in lc.get("locked", []),
                                                [hub.rule_words(own, r) for r in by_edit.get(state, [])],
                                                [hub.rule_words(own, r) for r in by_comment.get(state, [])])
                    out.append(f"<li>{e(rt.label + where)}: {e(line[0].lower() + line[1:])}</li>")
                if wf is not None:
                    out += [f"<li>{e(rt.label + where)}: {e(line)}</li>" for line in workflow_says.who_signs_lines(hub, own, wid)]
        return f'<ul class="spec-by-state muted">{"".join(out)}</ul>' if out else ""

    def page_permissions_new(self, req, error: str = "", kept: dict | None = None):
        """The form for a new one: its name, the record specification it is written for, and whose lines it starts with. Then its own page,
        a draft."""
        hub, kept = self.hub, kept or {}
        said = self._copy_choices(req["me"])
        like = kept.get("like") or req["query"].get("like") or permission_lines.STANDARD
        which = picker("like", [Choice(r, str(x.get("name")), str(x.get("about") or "")) for r, x in said.items()], like, blank=None)
        records = ""
        if permission_lines.linkable(hub):
            offered = self._record_choices(req["me"])
            choices = [Choice(r, self._spec_name(r), str(written_for.said(hub, r).get("about") or "")) for r in offered]
            chosen = kept.get(permission_lines.LINK) or req["query"].get(permission_lines.LINK) or permission_lines.STANDARD_RECORDS
            records = (f'<label>Record specification{picker(permission_lines.LINK, choices, chosen, blank=None)}</label>'
                       f'<p class="muted">The types it has a line for.{self._drafts_said(offered)}</p>')
        mark_ = self.draft_mark(req["me"], permission_lines.TYPE, req["query"], kept)
        name = kept.get("name", "") or (self.draft_name(req["me"], permission_lines.TYPE) if mark_ else "")
        body = (f'<div data-modal-body>{self._flash(error)}<form method="post" action="{HOME}" class="card stack" id="new">{mark_}'
                f'<label>Name<input name="name" required maxlength="100" value="{e(str(name))}"></label>'
                f'{records}<label>What it is for<textarea name="about" maxlength="1000" rows="3">{e(str(kept.get("about", "")))}</textarea></label>'
                f'<label>Copy the lines of{which}</label><p class="muted">For the types both have.</p>'
                f'<p class="muted">It is a draft. It counts once {another(self.hub.ask_rule(RULES)[0])} has approved it'
                f'{f", or you alone, {e(hub.alone_as(req["me"]))}, with a reason" if hub.may_approve_alone(req["me"], "you wrote it") else ""}, and for the spaces that follow it.</p>'
                f'<div class="filters"><button class="primary">Create</button>'
                f'<a class="btn secondary" href="/records/{permission_lines.TYPE}" data-modal-close>Cancel</a></div></form></div>')
        rt = hub.record_type(permission_lines.TYPE)
        return self.layout(req, f"New {self._lower(rt.label)}", body, crumbs=[("/settings", "Settings"), (f"/records/{rt.id}", rt.plural), (None, "New")])

    def _record_choices(self, me: dict) -> list[str]:
        """The record specifications this person may name: those in force, then the drafts that were never in force, which a draft may name,
        to be approved with it. Only those they may open."""
        refs = specifications.in_force_of(self.hub, specifications.RECORDS)
        refs += [r for x in self.hub.records.search(specifications.RECORDS, limit=None, aside=True)
                 if (r := f"{specifications.RECORDS}/{x['id']}") not in refs and written_for.unborn(self.hub, r)]
        return [r for r in refs if not self._record_closed(me, r)]

    def post_permissions_new(self, req):
        f, hub = self.form(req), self.hub
        if not hub.may_create(req["me"], permission_lines.TYPE):
            raise Denied(permission_lines.WHO_WRITES)
        kept = {k: str(f.get(k, "")).strip() for k in ("name", "about", "like")}
        kept[permission_lines.LINK] = str(f.get(permission_lines.LINK, permission_lines.STANDARD_RECORDS)).strip()
        try:
            if kept["like"] not in self._copy_choices(req["me"]):
                raise Invalid("choose one that is in force to start with")
            records = kept[permission_lines.LINK] if permission_lines.linkable(hub) else ""
            if records and records not in self._record_choices(req["me"]):
                raise Invalid("choose a record specification that is in force")
            made = hub.create_record(req["me"], permission_lines.TYPE, {
                "name": kept["name"], **({"about": kept["about"]} if kept["about"] else {}),
                **({permission_lines.LINK: {"reference": records}} if records else {}),
                "lines": permission_lines.copy_of(hub, kept["like"], records or None)})
        except Invalid as exc:
            kept["_for_space"] = str(f.get("_for_space") or "")
            self._render(req, self.page_permissions_new, error=self._why(exc), kept=kept)
        from .server import Redirect
        if f.get("_for_space"):
            self.draft_made(req["me"], f"{permission_lines.TYPE}/{made['id']}")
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
        if lines[int(n)].get("lists") == permission_lines.SCHEME:
            raise NotFound("who may read and write permission specifications is not changed")
        return int(n), lines[int(n)]

    def page_permission_line(self, req, rid, error: str = "", kept: dict | None = None):
        hub = self.hub
        ref, rec = self._draft_of(req["me"], rid)
        n, line = self._line_asked(rec, (kept or {}).get("n", req["query"].get("n")))
        line = {**line, **((kept or {}).get("line") or {})}
        lines, may = rec.get("lines") or [], permission_lines.nameable(hub, ref)
        if n is None and not kept and (asked := str(req["query"].get("types") or "")):   # "Add a line" beside a type that has none
            line = {**line, "types": [t for t in asked.split(",") if t in may]}
        said = None if ref == permission_lines.STANDARD else self._written_for(req["me"], rec)
        left = permission_lines.unlisted(hub, said) if said else lambda t: False
        order = permission_lines.types_of(hub, said) if said and said.get("offers") == specifications.LISTED else []
        offered = sorted((t for t in may if t in line["types"] or not left(t)),
                         key=lambda t: (order.index(t) if t in order else len(order), self._types_words([t]).casefold()))
        other = {t: self._types_words(x["types"]) for i, x in enumerate(lines) if i != n for t in x["types"]}
        many = lambda t: any(t in rt.ancestors for rt in may.values())   # noqa: E731
        about = lambda t: f"{'and every kind of it' if many(t) else ''}{', ' if many(t) and t in other else ''}{'in another line now' if t in other else ''}"   # noqa: E731
        boxes = "".join(
            f'<label class="radio multi" data-pick-row="{e(self._types_words([t]))}" data-pick-about="{e(about(t))}"{from_attr(self.hub.origin("type", t))}>'
            f'<input type="checkbox" class="opt-input" name="types" value="{e(t)}"{" checked" if t in line["types"] else ""}> '
            f'{e(self._types_words([t]))}{mark(self.hub.origin("type", t))}{" <span class=muted>and every kind of it</span>" if many(t) else ""}'
            f'{f" <span class=muted>(in another line now)</span>" if t in other else ""}'
            f'{" <span class=muted>(not used: the record specification doesn&#x27;t list this type)</span>" if left(t) else ""}</label>'
            for t in offered)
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
        boxes = "".join(f'<label class="radio multi" data-pick-row="{e(label)}"{from_attr(by)}><input type="checkbox" class="opt-input" name="{e(act)}" value="{e(g)}"'
                        f'{" checked" if g in had else ""}> {e(label)}{mark(by)}</label>' for g, label in names.items() for by in [self.hub.origin("group", g)])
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

    def post_permission_line(self, req, rid):
        f, hub, me = self.form(req), self.hub, req["me"]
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
