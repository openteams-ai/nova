"""The graphical editor for views and dashboards: widgets placed on a grid, set up with pickers, previewed with the
data of the member who is editing (as ``views.compute`` shows it to them, no more).

The editor works on the document ``views.doc_of`` reads from a view's text and writes it back with
``views.to_text``; what it offers (kinds of widget, sources, filter operators) is ``views.editor_spec``, and the record
types, workflows and roles come from the hub. Saving puts the text in force at once, as the text editor does
(``view_pages``, ``Hub.save_view``). The canvas itself is shared (``canvas_pages.py``): here is what is about views,
:class:`ViewKind` and the script ``DASH_JS`` in ``assets.py``, which builds a document, never code; the server checks every draft.
"""

from __future__ import annotations

import urllib.parse
from html import escape as e

from .. import any_record, list_actions, person_paths
from .. import finished, pictures
from .. import remarks
from .. import schema
from .. import state_keys
from .. import views as viewmod
from .. import views_access
from ..people import names_all
from ..workflows import DefinitionError
from .canvas_pages import CanvasKind, canvas_draft, canvas_html


class DashboardPages:
    """Mixed into the web App."""

    def dashboard_routes(self, R):  # before definition_routes: these two pages are the editor for views
        R("GET", r"/define/views/new", self.page_dashboard_edit)
        R("GET", r"/define/views/(?P<did>[\w-]+)/edit", self.page_dashboard_edit)
        R("POST", r"/define/views/design", self.post_dashboard_save)
        R("POST", r"/define/views/design-from-text", self.post_dashboard_from_text)
        R("POST", r"/api/views/draft", self.api_view_draft)
        R("GET", r"/api/places", self.api_places)

    # ------------------------------------------------------------------------------------------ what it offers
    def _dashboard_catalog(self, me: dict | None = None, space: str | None = None) -> dict:
        hub = self.hub
        types, theirs = [], person_paths.known(hub.record_type)
        for tid, rt in sorted(hub.record_types().items(), key=lambda kv: kv[1].label.lower()):
            if rt.abstract and not names_all(rt):
                continue
            flows = state_keys.of(hub, me, rt) if me else None
            # where its records keep a state that no field of it says, with a field for it, when the reader is told of one
            own, rt = rt, state_keys.viewed(hub, tid) if me is None or flows or rt.lifecycle else rt
            said = {k: words for k, words, _, _ in flows.options()} if flows else {st: rt.state_label(st) for st in rt.states()}
            states = list(said)
            fields = []
            for f in rt.fields:
                d = {"name": f["name"], "path": f["path"], "label": f["label"], "type": f["type"],
                     "choices": list(f.get("choices") or [])}
                d["labels"] = {c: schema.choice_words(f, c) for c in d["choices"]}  # a choice in its own words
                if rt.lifecycle and f["path"] == rt.lifecycle["path"] and (states or rt is not own):
                    d["choices"] = states
                    d["labels"] = said
                # a filter reads the stored value at a plain path: not a list's entry, a list or an object
                d["filter"] = f["type"] not in ("list", "object", "markdown") and not f.get("list") and not any(
                    p.isdigit() or p == "*" for p in f["path"].split("."))
                fields.append(d)
            fields.append({"name": "meta.lastUpdated", "path": "meta.lastUpdated", "label": "Last changed",
                           "type": "datetime", "choices": [], "filter": True})
            for d, f in zip(fields, rt.fields):
                d.update({"target": list(f.get("target") or []), "list": bool(f.get("list")),
                          "scale": f.get("scale"), "unit": f.get("unit") or "",
                          "place": bool(rt.owner) and f["path"] == rt.owner["path"]})   # a condition on it picks a place
            for f in person_paths.every(rt):  # who has it, and who asked for it (``kept``: the core's, not a column of a board)
                fields.append({"name": f["name"], "path": f["name"], "label": f["label"], "type": "member", "choices": [], "filter": True, "kept": True})
            for f in (*person_paths.every(rt), *(f for f in rt.fields if person_paths.person_field(rt, f["name"]) is f)):
                fields += [{"name": f"{f['name']}.{g['name']}", "path": f"{f['name']}.{g['name']}", "label": f"{f['label']} › {g['label']}",
                            "type": g["type"], "choices": list(g.get("choices") or []), "filter": True, "far": True,
                            "labels": {c: schema.choice_words(g, c) for c in g.get("choices") or []}} for g in theirs]
            hops = []  # a field of the record one reference names: a computed widget may group by it
            for f in rt.fields:
                tgt = hub.record_type(f["target"][0]) if f["type"] == "reference" and len(
                    f.get("target") or []) == 1 and not f.get("list") and "*" not in f["path"] else None
                for g in (tgt.fields if tgt else []):
                    if g["type"] in ("list", "object", "json", "table", "markdown", "text", "attachment") or \
                            g.get("list") or "*" in g["path"]:
                        continue
                    hops.append({"name": f"{f['name']}.{g['name']}", "label": f"{f['label']} › {g['label']}",
                                 "type": g["type"], "choices": list(g.get("choices") or [])})
            labels = {f["name"]: f["label"] for f in rt.fields}
            cells = [{"name": c["path"], "label": f"{labels.get(c['table'], c['table'])} › {c['label']}",
                      "type": c["type"]} for c in rt.cells() if c["type"] in ("number", "decimal")]
            types.append({"id": tid, "label": rt.label, "from": hub.origin("type", tid), "plural": rt.plural, "fields": fields, "hops": hops,
                          "cells": cells, "tables": self._row_tables(rt),
                          "tree": bool(rt.parent), "lifecycle": (rt.lifecycle or {}).get("field"),
                          "work": finished.FIELD if finished.staged(hub, tid) else None})
        types.append(self._any_type(types, me))
        flows = [{"id": w["workflow"].id, "title": w["workflow"].title, "from": hub.origin("workflow", w["workflow"].id)} for w in hub.workflows()]
        roles = [{"id": r["id"], "name": r.get("name") or r["id"], "from": hub.origin("group", r["id"])} for r in hub.roles()]
        pages = [{"label": v.title, "href": f"/views/{v.id}"} for v in hub.views_open_to(me, [hub.view(i) for i in hub.view_ids()])]
        pages += [{"label": t["plural"] or t["label"], "href": f"/records/{t['id']}"} for t in types if not t.get("kinds")]
        pages += [{"label": "Inbox", "href": "/"}, {"label": "Board", "href": "/board"},
                  {"label": "Start work", "href": "/start"}, {"label": "Runs", "href": "/runs"}]
        if space:   # a view of a space lists what is kept in it: no type is offered that none of its records can be of
            at = {space.partition("/")[0]}
            at |= set(hub.outline_kinds(*at))
            types = [t for t in types if t.get("kinds") or t["id"] in at and t["id"] not in hub.space_types()
                     or any(hub.is_a(o, x) for o in at for x in (hub.record_type(t["id"]).owner or {}).get("target") or ())]
        return {"types": types, "workflows": flows, "roles": roles, "pages": pages, "pictures": self._pictures(me, space) if me else [],
                "gives": list_actions.offered(hub, None)}   # (a view is of no record)

    def _pictures(self, me: dict, space: str | None) -> list[dict]:
        """The pictures ``me`` may open, the last changed first, each with the version it is at: what a widget keeps. ``space``: those
        kept in it and those it lists, for a view of it."""
        hub = self.hub
        kinds = [t for t in hub.concrete([pictures.PICTURE]) if hub.may_read(me, t)]
        recs = hub.search_records(me, kinds, limit=self.PICTURES) if kinds else []
        if space:
            at = hub.places_under(me, [space]) or {space}   # (None, too many places: those right in it)
            too = hub.listed_refs(space)
            recs = [r for r in recs if pictures.home(hub.record_type(r["resourceType"]), r) in at or f"{r['resourceType']}/{r['id']}" in too]
        hub.note_list(me, recs, how="search", what="pictures")
        return [{"ref": ref, "label": " ".join(x for x in ((r.get("meta") or {}).get("key"), hub.title(r)) if x), "version": hub.record_version(ref)}
                for r in recs for ref in [f"{r['resourceType']}/{r['id']}"]]

    PLACES, PICTURES = 20, 200

    def api_places(self, req):
        """``GET /api/places?type=Task&q=...``: the places a record of ``type`` may be kept in, right there or further up (``Record``:
        a record of any type), for a condition's picker: the one ``q`` names by its key, then those whose key starts with it or that have
        its words, at most :data:`PLACES`; with no ``q``, those kept in nothing first. ``ref``: the one place at that address
        instead, to name what a condition holds. Each is ``{"target", "words", "about"}``: its address, where it is
        (``Places.label``) and its type. Only places the member may open."""
        me, hub, q = req["me"], self.hub, " ".join(str(req["query"].get("q") or "").split())[:100]
        name, asked = str(req["query"].get("type") or schema.ROOT), str(req["query"].get("ref") or "")
        rt = hub.record_type(name)
        kinds = [t for t in hub.place_types(rt) if hub.may_read(me, t)] if rt or name == schema.ROOT else []
        if asked:
            found = [hub.resolve_record(asked)[0]]
        elif q:
            found = [(hub.find_listed(me, q) or {}).get("ref"), *(g["ref"] for g in hub.names_starting(me, q, limit=self.PLACES)),
                     *(f"{r['resourceType']}/{r['id']}" for r in hub.search_records(me, kinds, text=q, limit=self.PLACES))]
        else:
            tops = [t for t in kinds if not hub.record_type(t).owner]
            found = [f"{r['resourceType']}/{r['id']}" for some in (tops, kinds) for r in hub.search_records(me, some, limit=self.PLACES)]
        found = [r for r in dict.fromkeys(found) if r and r.partition("/")[0] in kinds]
        idx, shut = hub.places(me), views_access.closed(hub, me, found) | hub.gone_among(found)
        found = [r for r in found if r not in shut][:self.PLACES]
        hub.note_list(me, [idx.get(r) for r in found], how="search", what="places", text=q)
        return {"records": [{"target": r, "words": idx.label(r), "about": hub.record_type(r.partition("/")[0]).label} for r in found]}

    def _any_type(self, types: list[dict], me: dict | None) -> dict:
        """Records of any type, last among the types a widget may be of (``nova/any_record.py``): what is read of each, the kinds of
        widget it is for (``kinds``), and the types and the states a condition picks from."""
        states: dict = {}
        every = self.hub.record_types()
        flows = state_keys.Flows(self.hub, me, every) if me else None
        for key, label in ([(k, words) for k, words, _, _ in flows.options()] if flows else
                           [(st, rt.state_label(st)) for rt in every.values() for st in rt.states()]):
            words = states.setdefault(key, [])
            words += [w for w in [label] if w not in words]
        picks = {"type": {t["id"]: t["label"] for t in types}, "state": {st: " / ".join(ws) for st, ws in states.items()}}
        fields = [{**f, "path": f["name"], "ops": list(f["ops"]), "filter": bool(f["ops"]), "choices": list(picks.get(f["name"], {})),
                   "labels": picks.get(f["name"], {}), "place": f["name"] == "place"} for f in any_record.FIELDS]
        return {"id": schema.ROOT, "label": "Any type of record", "plural": "Records", "kinds": list(any_record.KINDS), "fields": fields,
                "hops": [], "cells": [], "tables": [], "tree": False, "lifecycle": None, "work": finished.FIELD}

    def _row_tables(self, rt) -> list[dict]:
        """A type's tables, for a widget that counts each row (``rows``): each one's columns, and the fields a
        reference column reaches."""
        out = []
        for t in (f for f in rt.fields if f["type"] == "table"):
            cols, hops = [], []
            for c in (c for c in rt.cells() if c["table"] == t["name"]):
                cols.append({"name": c["path"], "label": f"{t['label']} › {c['label']}", "type": c["type"],
                             "choices": list(c.get("choices") or []), "unit": c.get("unit") or ""})
                tgt = self.hub.record_type(c["target"][0]) if c["type"] == "reference" and len(
                    c.get("target") or []) == 1 else None
                for g in (tgt.fields if tgt else []):
                    if g["type"] in ("list", "object", "json", "table", "markdown", "text", "attachment") or \
                            g.get("list") or "*" in g["path"]:
                        continue
                    hops.append({"name": f"{c['path']}.{g['name']}", "label": f"{t['label']} › {c['label']} › "
                                 f"{g['label']}", "type": g["type"], "choices": list(g.get("choices") or [])})
            # what a list of the rows names them by (``row.<column>``): a column of the list, its order, a condition. A
            # reference column is not compared with here (a condition on one names a record's address, in the text)
            fields = [{"name": f"row.{c['name']}", "path": f"row.{c['name']}", "label": f"{t['label']} › {c['label']}",
                       "type": c["type"], "choices": list(c.get("choices") or []), "filter": c["type"] != "reference",
                       "labels": {x: schema.choice_words(c, x) for x in c.get("choices") or []}} for c in t["columns"]]
            out.append({"name": t["name"], "label": t["label"], "columns": cols, "hops": hops, "fields": fields})
        return out

    # ------------------------------------------------------------------------------------------ the editor
    def page_dashboard_edit(self, req, did=None, *, source=None, note="", problems=None):
        if req["query"].get("as") == "toml":
            return self.page_definition_edit(req, "views", did, source=source, note=note, problems=problems)
        space = self.view_space_asked(req, did)
        if where := self.view_where(req, did, space):
            return where
        now = self._view_to_change(req["me"], did, space)
        in_force = now.source if now else None
        additions = schema.module_additions(in_force or "")
        if source is None:
            source = schema.own_text(in_force) if in_force else ""
        kind = ViewKind(self)
        try:
            doc = kind.read(source) if source.strip() else {"id": "", "title": "", "widget": []}
        except DefinitionError as exc:  # text the canvas cannot read: the text editor, with why
            return self.page_definition_edit(req, "views", did, source=source, note=note,
                                             problems=list(problems or []) + exc.problems)
        boot = {"doc": doc, "spec": viewmod.editor_spec(doc), "catalog": self._dashboard_catalog(req["me"], space),
                "locked_id": bool(did), "asks_groups": now is None or not now.ref or bool(now.roles), "problems": problems or []}
        probs = ('<div class="flash error" role="alert"><p>It was not saved. Fix these first:</p><ul>'
                 + "".join(f"<li>{e(p)}</li>" for p in problems) + "</ul></div>") if problems else ""
        asked = f"&amp;space={e(urllib.parse.quote(space, safe=''))}" if space and not did else ""
        text_link = f'/define/views/{e(did)}/edit?as=toml' if did else f"/define/views/new?as=toml{asked}"
        where = (f'<p class="view-space">A view of <a href="{e(self.record_href(space))}">{e(self.hub.short_title(self.hub.records.read(*space.split("/", 1))))}</a>: '
                 f'it lists what is kept there, at any depth, and is a tab of its page.</p>') if space else ""
        body = (
            f'<p class="muted">Place widgets on the grid and press one to set it up. The preview uses the '
            f'records and work you can see. Everyone who sees the view sees the change once it is saved.</p>{where}{self.view_for(req["me"], now)}{probs}'
            + canvas_html(kind, boot=boot, text_link=text_link, note=note, actions=self.view_and_me(problems),
                          attrs=f' data-space="{e(space)}"' if space else "",
                          hidden=self.view_version_field(did)
                          + (f'<input type="hidden" name="did" value="{e(did)}">' if did else
                             f'<input type="hidden" name="space" value="{e(space)}">' if space else "")))
        if additions:
            body += self._module_aside(additions)
        crumbs = [("/define/views", "Views")] + ([(f"/define/views/{did}", did)] if did else [])
        return self.layout(req, f"Design: {did}" if did else "New view", body, crumbs=crumbs, room="closed",
                           actions="" if did else self.view_file_form(space or ""))

    def post_dashboard_save(self, req):
        self.save_view_from(req, self.page_dashboard_edit)

    def post_dashboard_from_text(self, req):
        """From the text editor to the canvas, with the text as it was typed (not saved)."""
        f = self.form(req)
        did = str(f.get("did") or "") or None
        did = did if did and self.hub.view(did) else None
        return self.page_dashboard_edit(req, did, source=str(f.get("source", "")), note=str(f.get("note", "")))

    # ------------------------------------------------------------------------------------------ a draft
    def api_view_draft(self, req):
        """A draft from the editor (``canvas_pages.canvas_draft``), each widget as the member sees it now."""
        return canvas_draft(ViewKind(self), req, self.body_json(req))

    def _draft_widget(self, req, raw, i: int, space: str | None = None) -> dict:
        me, hub = req["me"], self.hub
        one, wrong = viewmod.widget(raw, i)
        if one and not wrong and space:   # what it lists there: only what is kept in the space
            one, wrong = viewmod.widget(hub.widget_here(raw), i)
        if one and not wrong and schema.viewer_part(one["kind"]):   # of the record the view is of: none is at hand here
            return {"total": 0, "note": None, "where": None,
                    "html": f'<p class="muted">The file in the field {e(one["of"])} of the record is shown here.</p>'}
        view = viewmod.View(id="draft", title="draft", widgets=[one], of=space.partition("/")[0] if space else None, space=space)
        if one and not wrong:
            wrong = hub.check_view(view)
        where = raw.get("where") if isinstance(raw, dict) and isinstance(raw.get("where"), str) else None
        if wrong:
            return {"problems": wrong, "where": where}
        try:
            w = viewmod.compute(hub, me, view)[0]
        except Exception as exc:  # noqa: BLE001 - a draft that cannot be shown says why
            return {"problems": [f"cannot be shown yet: {getattr(exc, 'problems', None) or exc}"]}
        if w.get("closed"):
            return {"total": 0, "note": None, "where": None, "html": f'<p class="muted">{pictures.NOT_OPEN.capitalize()}. It stays as it is.</p>'}
        if w.get("absent"):
            return {"problems": ["there is no such picture that you may open, or no such version of it"], "where": where}
        self.widget_locks(me, [w], space or "")
        return {"total": w["total"], "note": w["note"], "where": where,
                "html": self.view_widget(req, me, w, live=False)}


class ViewKind(CanvasKind):
    """A view on the canvas: widgets placed on a grid."""

    root, blocks, drawn, save_path = "dash-editor", "widget", "widgets", "/define/views/design"
    not_a_document = "send the view as {doc: {...}} or {source: '...'}"
    words = {"palette": "Add a widget", "palette_help": "Click one to add it, or drag it onto the grid.",
             "canvas": "Widgets on the grid",
             "empty": "An empty grid. Add a widget from the palette: a number, a table of records, a board, a chart or links.",
             "code": "The view as JSON: what is saved. Change it here and go back to the canvas to see it.",
             "noscript": "Edit the view as text."}

    def __init__(self, app):
        self.app, self.hub = app, app.hub

    def read(self, source):
        doc = viewmod.doc_of(source)
        for w, g in zip(doc["widget"], viewmod.placed(doc["widget"])):
            w["grid"] = g
        return doc

    def write(self, doc):
        return viewmod.to_text(doc)

    def space(self, req, body):
        space = body.get("space") if isinstance(body.get("space"), str) else None
        return None if space and self.hub.view_change_refusal(req["me"], space, "create") else space

    def check(self, req, source, space):
        try:
            self.hub.check_view_text(self.hub.with_module_additions("view", source), space, req["me"])
        except Exception as exc:  # noqa: BLE001 - every problem, in plain words
            return list(getattr(exc, "problems", None) or [str(exc)])
        if not space:
            return []
        from ..view_records import data_of
        return self.hub.view_problems({**data_of(source), "sidebar": None, "id": remarks.loads(source).get("id"), "space": {"reference": space}})

    def draw(self, req, source, space):
        return [self.app._draft_widget(req, raw, i, space) for i, raw in enumerate(_widgets_of(source))]


def _widgets_of(source: str) -> list:
    try:
        ws = remarks.loads(source).get("widget", [])
    except remarks.TextError:
        return []
    return ws if isinstance(ws, list) else []
