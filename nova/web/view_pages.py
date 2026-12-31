"""What there is to say of a view beside the view itself: its text, its versions (those from before views were records too), a change
that waited for an approval when they became records, and what its module offers. Mixed into the web App.

Saving is ``Hub.save_view``: in force at once, by whoever may change the view (``Hub.view_change_refusal``)."""
from __future__ import annotations

import copy
import difflib
import html
import urllib.parse

from .. import doable
from .. import any_record, defaults, definitions, query, remarks, schema, visibility
from .. import views as viewmod
from ..hub import Conflict, Denied, Invalid, NotFound
from ..panel import view_line
from ..view_records import NOT_ON_IT, is_view_type, text_of
from .limit_pages import TITLE as LIMIT_TITLE
from .picker import Choice, option
from .records_pages import REQ, Download, multipart

e = html.escape


class ViewPages:
    """Mixed into the web App."""

    def view_routes(self, R):   # before the definitions' own
        R("POST", r"/define/views/(?P<vid>[\w-]+)/(?P<ver>\d{1,9})/(?P<verb>back|take|drop)", self.post_view_version)
        R("GET", r"/views/(?P<vid>[\w.-]+)/changed", self.get_view_changed)   # ``view_live.py``
        R("POST", r"/views/from-search", self.post_view_from_search)
        R("POST", r"/views/(?P<vid>[\w-]+)/(?P<verb>earlier|later|copy)", self.post_space_view)
        R("GET", r"/define/views/(?P<vid>[\w-]+)/file", self.page_view_file)
        R("POST", r"/define/views/from-file", self.post_view_file)

    def _view_here(self, me, vid: str):
        """The view as it is now, for whoever may see it. NotFound for none, and in the same words for one of a space they may not open."""
        return self._view_seen(me, vid, self.hub.view(vid))

    def _view_to_change(self, me, vid: str | None, space: str | None = None):
        """The view an editor opens, for who may change it: as its record stands (a draft too), or the generated one a change takes the
        place of. ``vid`` None: a new one, of ``space`` or of the whole organization, and None is returned."""
        v = self._view_seen(me, vid, self.hub.view_as_written(vid) or self.hub.view(vid)) if vid else None
        if why := self.hub.view_change_refusal(me, v.space if v else space, "edit" if v and not v.generated else "create"):
            raise Denied(why)
        if v is not None:
            v = copy.copy(v)   # (kept for everyone: only this one's text is as its reader is told it)
            v.source = self.hub.view_told(me, vid, v.source)
        return v

    def _view_seen(self, me, vid: str, v):
        if v is not None and self.hub.view_out_of_sight(me, v):
            v = None
        if v is None:
            raise NotFound(f"there is no view {vid}")
        if why := self.hub.view_refusal(me, v):
            raise Denied(why)
        return v

    def may_change_view(self, me, v) -> bool:
        return self.hub.view_change_refusal(me, v.space, "create" if v.generated else "edit") is None

    def view_buttons(self, me, v) -> str:
        """The buttons of a view's page: change it, and what is said of it."""
        change = f'<a class="btn" href="/define/views/{e(v.id)}/edit">Change this view</a>' if self.may_change_view(me, v) else ""
        return change + (f'<a class="btn subtle" href="/define/views/{e(v.id)}">History</a>' if not v.generated else "") + self.view_limit_button(me, v) \
            + ("" if viewmod.shows_nothing(self.hub, me, v) else self.pin_button(me, view_line(v.id)))

    # who may see it is its limit, read and set on its record's panel (``LimitPages``), as any record's is
    def view_limit_href(self, v, back: str = "") -> str:
        return f"{self.record_href(v.ref)}/limits" + (f"?_back={urllib.parse.quote(back, safe='/')}" if back else "")

    def view_limit_button(self, me, v, back: str = "") -> str:
        """Beside what else may be done with a view, for whoever may change it. (Anyone else who opens it finds it in its record's menu.)"""
        return (f'<a class="btn subtle" href="{e(self.view_limit_href(v, back or f"/views/{v.id}"))}" data-modal>{LIMIT_TITLE}…</a>'
                if v.ref and self.may_change_view(me, v) else "")

    def view_limited(self, me, v) -> str:
        """The word a record has beside its title when something limits who may see it, on the view's own page."""
        word = self.limit_word(me, self.hub.record_type(v.ref.partition("/")[0]), v.ref) if v.ref else ""
        return f'<p class="view-limited">{word}</p>' if word else ""

    def view_copied(self, me, v) -> str:
        """The view it is a copy of, on its own tab as in its record's Details, to a reader who may open that one."""
        rec = self.hub.records.read(*v.ref.split("/", 1)) if v.ref else None
        ref = self.hub.ref_told(me, schema.ref_of((rec or {}).get(schema.COPIED_FROM)), self.reach_of(me))
        return f'<p class="muted small view-copied">Copied from {self.record_link(ref)}</p>' if ref else ""

    def view_for_whom(self, me, v) -> str:
        """Who may see a view, in words: the people and groups on its limit, or everyone."""
        told = self.hub.limits_told(me, v.ref, reach=self.reach_of(me))
        words = self.limit_who(told.see) if told.see else self.limited_words(told, me) if told.limited else ""
        return words or ("everyone who may open the space" if v.space else "everyone")

    def view_for(self, me, v) -> str:
        """In an editor of a view there is: who may see it, and where that is changed. Nothing for a new one, whose editor asks it."""
        if v is None or not v.ref or v.roles:   # (``roles``: it still says itself which groups it is for)
            return ""
        return (f'<p class="view-for">Who may see it: {e(self.view_for_whom(me, v))}. <a href="{e(self.view_limit_href(v))}" target="_blank">'
                f'Change who may see it</a></p>')

    def view_note(self, me, rt, rec: dict) -> str:
        """On the page of a view's record: where the view itself is, and where its widgets are changed."""
        v = self.hub.view_as_written(rec.get("id")) if is_view_type(rt) else None
        if v is None:
            return ""
        open_it = f'<a class="btn" href="/views/{e(v.id)}">Open the view</a>' if self.hub._view_row(v.id) else "Nobody sees it yet."
        change = f' <a class="btn" href="/define/views/{e(v.id)}/edit">Change this view</a>' if self.may_change_view(me, v) else ""
        n = len(v.widgets)
        return (f'<div class="flash info view-note"><p>It has {n} widget{"" if n == 1 else "s"}, worked out for whoever opens it. '
                f'{open_it}{change} {self.view_file_link(v.id) if self.hub._view_row(v.id) else ""}</p></div>')

    @staticmethod
    def view_file_link(vid: str) -> str:
        return f'<a class="btn subtle" href="/define/views/{e(vid)}/file" download>Save as a file</a>'

    @staticmethod
    def view_file_form(space: str = "") -> str:
        """Reading a view's file in, as a new view of ``space`` or of the whole organization."""
        return ('<form method="post" action="/define/views/from-file" enctype="multipart/form-data" class="inline">'
                + (f'<input type="hidden" name="space" value="{e(space)}">' if space else "") +
                '<label class="btn secondary" style="cursor:pointer">From a file '
                '<input type="file" name="file" accept=".json,application/json" required '
                'onchange="this.form.submit()" style="width:0;height:0;opacity:0;position:absolute"></label>'
                '<noscript><button class="secondary">Read it in</button></noscript></form>')

    def page_view_file(self, req, vid):
        """The view as a file a module or an overlay may ship (``nova/view_files.py``)."""
        body = self.hub.view_file(req["me"], vid).encode("utf-8")
        return Download(({"Content-Type": "application/json; charset=utf-8", "Content-Disposition": f'attachment; filename="{vid}.json"',
                          "Content-Security-Policy": "default-src 'none'; sandbox"}, body))

    def post_view_file(self, req):
        form = multipart(req)
        f = form.get("file")
        if not isinstance(f, tuple) or not f[2]:
            raise Invalid("Choose a view's file, a .json.")
        try:
            text = f[2].decode("utf-8")
        except UnicodeDecodeError:
            raise Invalid("the file could not be read as a view", ["it is not a text file"]) from None
        out = self.hub.read_view(req["me"], text, space=str(form.get("space") or "") or None, name=str(f[0] or "")[:200])
        raise self._redirect(self.view_href(out["view_id"], out["ref"]))

    def view_href(self, vid: str, ref: str) -> str:
        """Where a view just saved is seen: its page, its space's tab, or its record's while nobody sees it yet."""
        row = self.hub._view_row(vid)
        return self.space_tab_href(row["space"], vid) if row and row.get("space") else f"/views/{vid}" if row else self.record_href(ref)

    # ------------------------------------------------------------------ a space's own views: tabs of its page
    def space_tab_href(self, space: str, vid: str) -> str:
        return f"{self.record_href(space)}?tab=view-{vid}#tabs"

    def space_view_tabs(self, me, ref: str) -> dict:
        """The views of a space, each the tab it is; nothing for a record that is no space."""
        return {f"view-{v.id}": v for v in self.hub.views_of_space(me, ref)} if ref.partition("/")[0] in self.hub.space_types() else {}

    def space_new_view(self, me, ref: str) -> str:
        """Beside a space's tabs: the way to one more, for whoever may edit the space."""
        if ref.partition("/")[0] not in self.hub.space_types() or self.hub.view_change_refusal(me, ref, "create"):
            return ""
        return f'<a class="tab-new" href="/define/views/new?space={e(urllib.parse.quote(ref, safe=""))}">New view</a>'

    def space_view_html(self, req, me, v) -> str:
        """A space's view as its tab: what it lists, and what may be done with it."""
        base, own = f"/views/{e(v.id)}", [x.id for x in self.hub.views_of_space(me, v.space) if not defaults.layout_of(x.id)]
        copy = self.copy_view_form(me, v)
        n = own if v.id in own else []   # (the three every space has stay the first)

        def button(verb: str, words: str) -> str:
            return f'<form method="post" action="{base}/{verb}" class="inline"><button class="secondary">{words}</button></form>'
        acts = [f'<a class="btn subtle" href="{e(self.record_href(v.ref))}">History and comments</a>' if v.ref else "",
                self.view_limit_button(me, v, self.space_tab_href(v.space, v.id)), self.view_file_link(v.id), self.pin_button(me, view_line(v.id, v.space))]
        if self.may_change_view(me, v):
            acts = [f'<a class="btn" href="/define/views/{e(v.id)}/edit">Change this view</a>',
                    button("earlier", "Move left") if n and n[0] != v.id else "", button("later", "Move right") if n and n[-1] != v.id else "", *acts,
                    f'<a class="btn subtle" href="{e(self.delete_href(v.ref, self.record_href(v.space)))}" data-modal>Delete</a>' if v.ref and not defaults.layout_of(v.id) else ""]
        said = (f"<p class='muted'>{e(v.summary)}</p>" if v.summary else "") + self.view_copied(me, v)
        if any(w["kind"] == "picture" for w in v.widgets):   # a picture is one record here, which most spaces do not hold: neither a file nor a copy takes it
            acts.remove(self.view_file_link(v.id))
            copy = ""
        # of every space's view, so that the line itself says nothing; a picture says it of itself
        some = "" if v.widgets and all(w["kind"] == "picture" for w in v.widgets) else '<p class="muted small">Some records may not be shown.</p>'
        return (f'{said}{self.view_of_html(req, me, v, v.space, keep={"tab": f"view-{v.id}"})}{some}'
                f'<div class="filters view-acts">{"".join(acts)}{copy}</div>')

    def views_in_spaces(self, me, limit: int = 500) -> str:
        """On the Views page: the views of the spaces the reader may open, by space. One that shows them nothing is no tab: it is named
        to those who may change the space's views, and leads to its record, where it is deleted."""
        hub, by = self.hub, {}
        for r in hub.search_records(me, hub.view_type(), limit=limit) if hub.view_type() else ():
            if (space := schema.ref_of(r.get("space"))) and hub._may_open_space(me, space):
                bare = all(w.get("kind") == "picture" for w in r.get("widgets") or [{}]) and (v := hub.view(r["id"])) is not None \
                    and viewmod.shows_nothing(hub, me, v)
                if not bare or not hub.view_change_refusal(me, space):
                    by.setdefault(space, []).append((r, self.record_href(f"{r['resourceType']}/{r['id']}") if bare else self.space_tab_href(space, r["id"])))
        if not by:
            return ""
        named = sorted((hub.short_title(hub.records.read(*s.split("/", 1))), s) for s in by)
        rows = "".join(f'<tr><td><a href="{e(href)}">{e(r["name"])}</a></td><td><a href="{e(self.record_href(s))}">{e(name)}</a></td></tr>'
                       for name, s in named for r, href in sorted(by[s], key=lambda x: (x[0]["name"].casefold(), x[0]["id"])))
        return ('<div class="section" id="in-spaces"><h2>In spaces</h2><p class="muted">Each is a tab of its space\'s page, and only those who may open '
                'the space see it.</p><div class="tablewrap"><table><thead><tr><th scope="col">View</th><th scope="col">Space</th></tr></thead>'
                f'<tbody>{rows}</tbody></table></div></div>')

    def copy_view_form(self, me, v) -> str:
        """Making a view again in another space, for whoever may edit one."""
        to = [r for r in self.hub.spaces_to_edit(me) if f"{r['resourceType']}/{r['id']}" != v.space]
        if not to:
            return ""
        return (f'<details class="view-copy"><summary>{doable.title("view.copy")}</summary><form method="post" action="/views/{e(v.id)}/copy" class="stack">'
                f'<label>Space {self._space_select(to)}</label><button class="secondary">Copy it there</button></form></details>')

    def _space_select(self, spaces: list[dict], first: str = "") -> str:
        kinds = {t: self.hub.record_type(t).label for t in {r["resourceType"] for r in spaces}}   # said where there are several
        return ('<select name="space" required>' + first + "".join(option(Choice(
            f'{r["resourceType"]}/{r["id"]}', self.hub.short_title(r), kinds[r["resourceType"]] if len(kinds) > 1 else "")) for r in spaces) + "</select>")

    def post_space_view(self, req, vid, verb):
        me, hub = req["me"], self.hub
        if verb == "copy":
            out = hub.copy_view(me, vid, str(self.form(req).get("space") or ""))
            raise self._redirect(self.view_href(out["view_id"], out["ref"]))
        hub.move_view(me, vid, -1 if verb == "earlier" else 1)
        raise self._redirect(self.space_tab_href(hub.view(vid).space, vid))

    def save_search_form(self, me, src: str, cols: list[str]) -> str:
        """On what an advanced search found: keeping it as a view, of a space the person may edit or of the whole organization."""
        whole = self.hub.view_change_refusal(me, None, "create") is None
        spaces = self.hub.spaces_to_edit(me)
        if not spaces and not whole:
            return ""
        first = '<option value="">The whole organization</option>' if whole else ""
        pick = self._space_select(spaces, first).replace(" required", "", 1)
        return (f'<details class="q-save"><summary>Save as a view</summary><form method="post" action="/views/from-search" class="stack">'
                f'<input type="hidden" name="q" value="{e(src)}"><input type="hidden" name="cols" value="{e(",".join(cols))}">'
                f'<label>Name{REQ}<input name="name" required maxlength="200"></label><label>For {pick}</label>'
                '<label>Shown as <select name="as"><option value="table">List</option><option value="board">Board</option>'
                '<option value="calendar">Calendar</option></select></label>'
                f'<p class="muted small">In a space it lists what is kept there, and is a tab of the space\'s page.</p>'
                f'<button class="primary">Save</button></form></details>')

    def post_view_from_search(self, req):
        f, hub = self.form(req), self.hub
        name, cols = str(f.get("name") or "").strip(), [c for c in str(f.get("cols") or "").split(",") if c.strip()]
        if not name:
            raise Invalid("Give the view a name.")
        src, one = self._types_by_id(req["me"], str(f.get("q") or "").strip())
        kind = f.get("as") if f.get("as") in ("board", "calendar") else "table"
        shown = {"kind": kind, "title": name, "type": schema.ROOT, "query": src, **({"date": self._day_of_search(req["me"], src)} if kind == "calendar" else {})}
        columns = ["title", *([] if one else ["type"]), "state", *(c for c in cols if c not in ("title", "type", "state", "key"))]
        out = hub.save_view(req["me"], remarks.dumps({"id": hub.free_view_id(name), "title": name, "widget": [{**shown, "columns": columns}]}),
                            "Saved from a search", space=str(f.get("space") or "") or None)
        raise self._redirect(self.view_href(out["view_id"], out["ref"]))

    def _day_of_search(self, me, src: str) -> str:
        """The date a calendar of a search is by: the day each is due by, when each type it names says one the person may read, else the
        first date each has that they may, else when each record last changed."""
        try:
            types = [self.hub.record_type(t) for t, _ in query.parse(src).types]
        except query.QueryError:
            return "updated"   # (saving says what is wrong with it)

        def read(path: str, rt) -> bool:
            return path.split(".")[0] not in visibility.hidden_keys(self.hub, me, rt.id)
        if types and all(rt is not None and rt.due and read(rt.due, rt) for rt in types):
            return "due"
        return next((d for d in any_record.own_days(types) if all(read(rt.field(d)["path"], rt) for rt in types)), "updated")

    def _types_by_id(self, me, src: str) -> tuple[str, bool]:
        """A search with the types it names said by their ids, which a type keeps when its label changes; and whether it names one alone."""
        try:
            types = query.parse(src).types
        except query.QueryError:
            return src, False   # (saving says what is wrong with it)
        at = {t[2]: len(t[3]) for t in query.tokens(src)}
        for text, start in sorted(types, key=lambda x: -x[1]):
            rt = query.find_type(self.hub, me, text)
            if rt is not None and start in at:
                src = src[:start] + rt.id + src[start + at[start]:]
        return src, len(types) == 1

    def older_versions(self, rt, ref: str) -> str:
        """Under a view's history: its versions from before views were records, each approved then. Nothing for any other record."""
        rows = self.hub.older_view_versions(ref.split("/", 1)[1]) if is_view_type(rt) else []
        if not rows:
            return ""
        said = "".join(f'<tr><td>v{r["version"]}</td><td>{self.who(r["author"])}</td><td>{self.who(r["approved_by"]) if r.get("approved_by") else ""}</td>'
                       f'<td>{e(r.get("note") or "")}</td><td class="muted">{self._at(r["created_at"])}</td></tr>'
                       f'<tr><td colspan="5"><details><summary>What version {r["version"]} said</summary><pre class="code">'
                       f'{e(self.hub.view_told(self.reader(), ref.split("/", 1)[1], r["source"]))}</pre></details></td></tr>' for r in rows)
        return ('<h3 id="older">Before views were records</h3><p class="muted">Each of these was approved by a policy owner. They are kept as they were.</p>'
                '<div class="tablewrap"><table><tr><th scope="col">Version</th><th scope="col">Author</th><th scope="col">Approved by</th>'
                f'<th scope="col">Note</th><th scope="col">When</th></tr>{said}</table></div>')

    def view_text_diff(self, me, before: dict, after: dict) -> str:
        """What differs between two contents of a view's record in what its page has no row for (its widgets above all), as the view's text
        has it and the reader is told it; "" when that says the same."""
        vid, hidden = str(after.get("id") or before.get("id") or ""), ("lead", "default_for", "remark", "widgets")
        order = lambda k: ({"kind": 0, "title": 1, "type": 2, "grid": 3}.get(k, 4), k)  # noqa: E731 (one order, whoever wrote it: only what says something else differs)
        texts = [self.hub.view_told(me, vid, text_of(vid, {k: [{n: w[n] for n in sorted(w, key=order)} for w in d[k]] if k == "widgets" else d[k]
                                                           for k in hidden if k in d})).splitlines() for d in (before, after)]
        diff = "\n".join([*difflib.unified_diff(*texts, lineterm="")][2:])   # (without the names of the two files)
        return f'<section class="diff"><h2>Widgets</h2><pre class="diff">{self._diff(diff)}</pre></section>' if diff else ""

    def page_view_versions(self, req, vid: str):
        """``/define/views/<id>``: the view's text and its versions, each of which may be put back."""
        me, hub = req["me"], self.hub
        now = hub.view(vid)
        if now is None and hub.view_id_out_of_sight(me, vid):   # deleted, or seen by nobody yet
            raise NotFound(f"there is no view {vid}")
        if now is not None and not now.generated:
            now = self._view_here(me, vid)
        told = lambda rows: [{**r, "source": hub.view_told(me, vid, r["source"])} for r in rows]  # noqa: E731
        versions = [] if now is not None and now.space else told(hub.definition_versions("view", vid))
        if now is not None and now.space:
            raise self._redirect(self.record_href(now.ref))
        if not versions:
            raise NotFound(f"there is no view {vid}")
        may = hub.view_change_refusal(me, None, "edit" if now else "create") is None
        ref, active = now.ref if now else "", next((v for v in versions if v["status"] == "active"), None)
        waiting = told(hub.waiting_view_changes(vid))
        out = [self.came_from(me, "view", vid), self.offered_note(ref) if ref and may else ""]
        out += [self._waiting_change(me, vid, w, active, may) for w in waiting]
        if active:
            out.append(f'<div class="section"><h2>In force: v{active["version"]}</h2><pre class="code">{e(active["source"])}</pre></div>')
        rows = []
        for v in versions:
            here = v is active
            back = f'<form method="post" action="/define/views/{e(vid)}/{v["version"]}/back" class="inline">' \
                   f'<button class="secondary" data-confirm="Put version {v["version"]} back?">Put it back</button></form>' \
                if may and not here and v["status"] == "retired" else ""
            words = "in force" if here else "waits" if v in waiting else "earlier" if v["status"] == "retired" else v["status"]
            rows.append(f'<tr id="v{v["version"]}"><td>v{v["version"]}</td><td>{e(words)}</td><td>{self.who(v["author"])}</td>'
                        f'<td>{e(v.get("note") or "")}</td><td>{back}</td></tr>')
        out.append('<div class="section"><h2>Versions</h2><div class="tablewrap"><table><thead><tr><th scope="col">Version</th>'
                   '<th scope="col">Status</th><th scope="col">Author</th><th scope="col">Note</th><th scope="col">'
                   f'<span class="visually-hidden">Actions</span></th></tr></thead><tbody>{"".join(rows)}</tbody></table></div></div>')
        if hub.leave_out_state("view", vid) or hub.leave_out_request("view", vid) or active and hub.module_of("view", vid):
            out.append(self.not_used_section(req, "view", vid))
        buttons = (f'<a class="btn" href="/views/{e(vid)}">Open the view</a>' if now else "") \
            + (f'<a class="btn" href="/define/views/{e(vid)}/edit">Change this view</a>' if may and now else "") \
            + (self.view_file_link(vid) if now else "") \
            + (f'<a class="btn subtle" href="{e(self.record_href(ref))}">Comments and history</a>' if ref else "")
        return self.layout(req, now.title if now else vid, "".join(out), crumbs=[("/define/views", "Views")], actions=buttons)

    def _waiting_change(self, me, vid: str, w: dict, active: dict | None, may: bool) -> str:
        """A change that waited for a policy owner when views became records: nobody approves a view now, so someone who may change
        it takes it, or drops it."""
        diff = "\n".join(difflib.unified_diff((active["source"] if active else "").splitlines(), w["source"].splitlines(),
                                              "in force", f"v{w['version']}", lineterm=""))
        act = f"/define/views/{e(vid)}/{w['version']}"
        buttons = (f'<form method="post" action="{act}/take" class="inline"><button class="primary">Take this change</button></form>'
                   f'<form method="post" action="{act}/drop" class="inline"><button class="secondary">Drop it</button></form>') if may else ""
        return (f'<div class="card" id="waits-{w["version"]}"><h2>A change that waited for approval</h2><p>{self.who(w["author"])} proposed it as version '
                f'{w["version"]}{": " + e(w["note"]) if w.get("note") else ""}. A view needs no approval any more, so it was not put in force by itself.</p>'
                f'<details open><summary>Changes to the text</summary><pre class="diff">{self._diff(diff)}</pre></details>'
                f'<div class="filters">{buttons}</div></div>')

    def post_view_version(self, req, vid, ver, verb):
        me, hub, ver = req["me"], self.hub, int(ver)
        if verb in ("take", "drop"):
            hub.take_view_change(me, vid, ver, verb == "take")
        else:
            row = next((v for v in hub.definition_versions("view", vid) if v["version"] == ver and v["status"] == "retired"), None)
            if row is None or hub.view_id_out_of_sight(me, vid) or hub.view_change_refusal(me, (hub._view_row(vid) or {}).get("space")):
                raise NotFound(f"there is no version {ver} of a view {vid} to put back")
            says = {k: x for k, x in definitions.own_data(row["source"]).items() if k != "roles"}   # who may see it stays as it is
            hub.save_view(me, remarks.dumps(says), f"Back to version {ver}")
        raise self._redirect(f"/define/views/{vid}")

    def save_view_from(self, req, again):
        """What an editor of views posts, saved. ``again``: the editor's page, for the text as it was sent and what is wrong with it."""
        from .server import Rendered
        f = self.form(req)
        source, note = str(f.get("source", "")), str(f.get("note", ""))
        did = str(f.get("did") or "") or None
        try:
            out = self.hub.save_view(req["me"], source, note, expected_version=f.get("_version") or None, space=str(f.get("space") or "") or None,
                                     and_me=f.get("and_me") == "1")
        except (Invalid, Denied) as exc:
            code = 409 if isinstance(exc, Conflict) else 403 if isinstance(exc, Denied) else 422
            raise Rendered(code, again(req, did if did and (self.hub.view_as_written(did) or self.hub.view(did)) else None, source=source, note=note,
                                       problems=getattr(exc, "problems", None) or [str(exc)])) from None
        raise self._redirect(self.view_href(out["view_id"], out["ref"]))

    @staticmethod
    def view_and_me(problems) -> str:
        """In the form of an editor of views, once somebody asked for groups they are in none of: the one press that puts them on it too."""
        return ('<button class="secondary" name="and_me" value="1">Save it for them and me</button>' if any(str(p).endswith(NOT_ON_IT) for p in problems or []) else "")

    def view_version_field(self, did: str | None) -> str:
        """The version an editor was opened on: when somebody saved the view since, nothing is saved over it. 0: the one nobody has changed."""
        v = (self.hub.view_as_written(did) or self.hub.view(did)) if did else None
        return f'<input type="hidden" name="_version" value="{v.version}">' if v else ""

    def view_space_asked(self, req, did: str | None) -> str | None:
        """The space an editor of views is for: that of the view it opens, else the one a new view was asked for in. NotFound, as for a
        record that is not there, for a space they may make no view of."""
        if did:
            v = self.hub.view_as_written(did) or self.hub.view(did)
            return v.space if v else None
        sent = self.form(req) if req["method"] == "POST" else {}   # (a save that was refused opens its editor again, for the same space)
        space = str(req["query"].get("space") or sent.get("space") or "")
        known = space.partition("/")[0] in self.hub.space_types() and not space.endswith("/") and "/" in space
        why = self.hub.view_change_refusal(req["me"], space, "create") if known else None
        if sent and why and self.hub._may_open_space(req["me"], space):   # a save by someone who may read the space: why it is refused
            raise Denied(why[:1].upper() + why[1:] + ".")
        if space and (why or not known):
            raise NotFound("That space is not there, or you may not edit it.")
        return space or None

    def view_where(self, req, did: str | None, space: str | None) -> str | None:
        """A new view asked for by someone who makes none for the whole organization: the spaces they may make it in, to choose one. None when
        there is nothing to choose."""
        why = None if did or space or req["method"] != "GET" else self.hub.view_change_refusal(req["me"], None, "create")
        spaces = self.hub.spaces_to_edit(req["me"]) if why else []
        if not spaces:
            return None
        return self.layout(req, "New view", f'<p class="muted">{e(why[0].upper() + why[1:])}. In a space it is a tab of the space\'s page.</p>'
                           '<form method="get" action="/define/views/new" class="card stack" id="view-where">'
                           f'<label>The space it is for{REQ}{self._space_select(spaces)}</label><div class="actions"><button class="primary">Go on</button></div></form>',
                           crumbs=[("/define/views", "Views")])

    def views_waiting_new(self) -> list[str]:
        """The views that are none yet: a first version that waited for approval when views became records."""
        return sorted({w["view_id"] for w in self.hub.waiting_view_changes()} - set(self.hub._def_ids("view")))
