"""What there is to say of a view beside the view itself: its text, its versions (those from before views were records too), a change
that waited for an approval when they became records, and what its module offers. Mixed into the web App.

Saving is ``Hub.save_view``: in force at once, by whoever may change the view (``Hub.view_change_refusal``)."""
from __future__ import annotations

import difflib
import html

from .. import definitions, remarks
from ..hub import Conflict, Denied, Invalid, NotFound
from ..view_records import is_view_type
from .records_pages import Download, multipart

e = html.escape


class ViewPages:
    """Mixed into the web App."""

    def view_routes(self, R):   # before the definitions' own
        R("POST", r"/define/views/(?P<vid>[\w-]+)/(?P<ver>\d{1,9})/(?P<verb>back|take|drop)", self.post_view_version)
        R("GET", r"/define/views/(?P<vid>[\w-]+)/file", self.page_view_file)
        R("POST", r"/define/views/from-file", self.post_view_file)

    def _view_here(self, me, vid: str):
        """The view as it is now, for whoever may see it. NotFound for none, and in the same words for one of a space they may not open."""
        return self._view_seen(me, vid, self.hub.view(vid))

    def _view_to_change(self, me, vid: str | None):
        """The view an editor opens, for who may change it: as its record stands (a draft too), or the generated one a change takes the
        place of. ``vid`` None: a new one, and None is returned."""
        v = self._view_seen(me, vid, self.hub.view_as_written(vid) or self.hub.view(vid)) if vid else None
        if why := self.hub.view_change_refusal(me, v.space if v else None, "edit" if v and not v.generated else "create"):
            raise Denied(why)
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
        return change + (f'<a class="btn subtle" href="/define/views/{e(v.id)}">History</a>' if not v.generated else "")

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
        """Where a view just saved is seen: its page, or its record's while nobody sees it yet."""
        return f"/views/{vid}" if self.hub._view_row(vid) else self.record_href(ref)

    def older_versions(self, rt, ref: str) -> str:
        """Under a view's history: its versions from before views were records, each approved then. Nothing for any other record."""
        rows = self.hub.older_view_versions(ref.split("/", 1)[1]) if is_view_type(rt) else []
        if not rows:
            return ""
        said = "".join(f'<tr><td>v{r["version"]}</td><td>{self.who(r["author"])}</td><td>{self.who(r["approved_by"]) if r.get("approved_by") else ""}</td>'
                       f'<td>{e(r.get("note") or "")}</td><td class="muted">{self._at(r["created_at"])}</td></tr>'
                       f'<tr><td colspan="5"><details><summary>What version {r["version"]} said</summary><pre class="code">{e(r["source"])}</pre></details></td></tr>'
                       for r in rows)
        return ('<h3 id="older">Before views were records</h3><p class="muted">Each of these was approved by a policy owner. They are kept as they were.</p>'
                '<div class="tablewrap"><table><tr><th scope="col">Version</th><th scope="col">Author</th><th scope="col">Approved by</th>'
                f'<th scope="col">Note</th><th scope="col">When</th></tr>{said}</table></div>')

    def page_view_versions(self, req, vid: str):
        """``/define/views/<id>``: the view's text and its versions, each of which may be put back."""
        me, hub = req["me"], self.hub
        now = hub.view(vid)
        if now is not None and not now.generated:
            now = self._view_here(me, vid)
        versions = [] if now is not None and now.space else hub.definition_versions("view", vid)
        if now is not None and now.space:
            raise self._redirect(self.record_href(now.ref))
        if not versions:
            raise NotFound(f"there is no view {vid}")
        may = hub.view_change_refusal(me, None, "edit" if now else "create") is None
        ref, active = now.ref if now else "", next((v for v in versions if v["status"] == "active"), None)
        waiting = hub.waiting_view_changes(vid)
        out = [self.offered_note(ref) if ref and may else ""]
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
            if row is None or hub.view_change_refusal(me, (hub._view_row(vid) or {}).get("space")):
                raise NotFound(f"there is no version {ver} of a view {vid} to put back")
            hub.save_view(me, remarks.dumps(definitions.own_data(row["source"])), f"Back to version {ver}")
        raise self._redirect(f"/define/views/{vid}")

    def save_view_from(self, req, again):
        """What an editor of views posts, saved. ``again``: the editor's page, for the text as it was sent and what is wrong with it."""
        from .server import Rendered
        f = self.form(req)
        source, note = str(f.get("source", "")), str(f.get("note", ""))
        did = str(f.get("did") or "") or None
        try:
            out = self.hub.save_view(req["me"], source, note, expected_version=f.get("_version") or None)
        except (Invalid, Denied) as exc:
            code = 409 if isinstance(exc, Conflict) else 403 if isinstance(exc, Denied) else 422
            raise Rendered(code, again(req, did if did and (self.hub.view_as_written(did) or self.hub.view(did)) else None, source=source, note=note,
                                       problems=getattr(exc, "problems", None) or [str(exc)])) from None
        raise self._redirect(self.view_href(out["view_id"], out["ref"]))

    def view_version_field(self, did: str | None) -> str:
        """The version an editor was opened on: when somebody saved the view since, nothing is saved over it."""
        v = self.hub.view_as_written(did) if did else None
        return f'<input type="hidden" name="_version" value="{v.version}">' if v else ""

    def views_waiting_new(self) -> list[str]:
        """The views that are none yet: a first version that waited for approval when views became records."""
        return sorted({w["view_id"] for w in self.hub.waiting_view_changes()} - set(self.hub._def_ids("view")))
