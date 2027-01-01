"""A record added where a list shows its like: a title typed at the end of the list, of one of its sections or of a board's column,
and Enter. A view's widget offers it by its ``add`` (``nova/views.py``); a page that lists records of its own calls ``add_here``.

It is the create form with one question. The type's title is one line of text (``schema.typed_title``), where it is kept, its
section and its column are the list's own, and the rest starts as the create form would start it. The record is made by
``Hub.create_record`` with every check of it, for whoever may create one. When the type needs more than the title, only that is
asked: a small form of the fields left empty that are required (``_rest_form``), in a dialog over the list.

The script (``add_here_assets.py``) sends each title while the next is typed and draws the lists again; it is answered in JSON.
Without it the box is a form like any other and comes back to the list."""

from __future__ import annotations

import html
import urllib.parse

from .. import places, schema, specifications, template_starts, visibility
from ..hub import Conflict, Denied, Invalid, NotFound
from .picker import Choice, option

e = html.escape
OF_THE_BOX = ("_kind", "_in", "_back", "_rest")   # what the box sends beside the values of fields
GIVEN = ("choice", "member", "reference")         # a value a list's section, column or lane says of all it holds


def _empty(v) -> bool:
    return (v.strip() if isinstance(v, str) else v) in (None, "", [], {})


class AddHere:
    def add_here_routes(self, R):
        R("POST", r"/records/(?P<rtype>[A-Za-z][\w]*)/add", self.post_add_here)

    # ------------------------------------------------------------------------------------------ the box
    def add_here(self, req, me, types, given: dict | None = None, *, place: str | None = None, where: str = "") -> str:
        """The box that adds a record of one of ``types`` (ids; a list of them is picked from), or "" when this member may add none
        by its title alone. ``given``: what the list says of every record it holds, a value for a field, by name. ``place``: the
        record it is kept in (``Type/id``), by whichever field of the type says so. ``where``: what the box is the end of, for
        whoever cannot see it ("In review"). The page it is on wraps what it lists, box included, in ``data-ip-area``: that is
        drawn again once a record is made."""
        hub, given = self.hub, given or {}
        held = self._place_open(me, place) if place else None
        if place and held is None:
            return ""
        kinds, back, templated = [], self.here(req), []
        for t in types:
            rt = hub.record_type(t)
            f = schema.typed_title(rt) if rt is not None and not rt.abstract else None
            if (f is None or t in hub.member_types() or not self._may_create(me, t, held)
                    or not visibility.may_field(hub, me, rt, f, write=True) or any(rt.field(n) is None for n in given)):
                continue
            if held is not None and (places.home_field(rt, hub.record_type(held["resourceType"])) is None or not self.offered_in(rt, held)):
                continue
            new = {"resourceType": rt.id}
            if held is not None:
                new = schema.put(new, places.home_field(rt, hub.record_type(held["resourceType"]))["path"], {"reference": place})
            if template_starts.for_new(hub, me, rt, new)[0] is None:
                kinds.append((rt, f))
            else:
                templated.append(rt)
        linked = "".join(self._add_link(rt, given, held, place) for rt in templated)
        if not kinds:
            return linked
        rt, f = kinds[0]
        said = f"Add {schema.a_an(self._lower(rt.label))}" if len(kinds) == 1 else "Add a record"
        hidden = {**{rt.field(n)["path"]: v for n, v in given.items()}, **({"_in": place} if place else {}), "_back": back}
        pick = ('<select name="_kind" aria-label="Type" data-plain>'
                + "".join(option(Choice(k.id, k.label, origin=hub.origin("type", k.id))) for k, _ in kinds) + "</select>") if len(kinds) > 1 else ""
        name = f["path"] if len({x["path"] for _, x in kinds}) == 1 else "_title"   # (types that keep their titles apart: read by the type picked)
        return (f'<form method="post" action="/records/{e(rt.id)}/add" class="aip" data-aip="{e(self._box_key(rt, given, place, where))}">'
                + "".join(f'<input type="hidden" name="{e(k)}" value="{e(str(v))}">' for k, v in hidden.items()) + pick
                + f'<input type="text" name="{e(name)}" placeholder="+ {e(said)}" aria-label="{e(said + (f" to {where}" if where else ""))}"'
                  f' autocomplete="off" enterkeyhint="done" required><button class="secondary">Add</button></form>' + linked)

    def _add_link(self, rt, given: dict, held: dict | None, place: str | None) -> str:
        """In place of the box for a type made from a template: a title alone would make an empty one, so the create form is opened."""
        to = dict(given)
        if held is not None:
            to[places.home_field(rt, self.hub.record_type(held["resourceType"]))["name"]] = place
        query = f"?{urllib.parse.urlencode(to)}" if to else ""
        return f'<p class="aip"><a href="/records/{e(rt.id)}/new{e(query)}" data-modal>+ Add {e(schema.a_an(self._lower(rt.label)))}</a></p>'

    @staticmethod
    def _box_key(rt, given: dict, place: str | None, where: str) -> str:
        """What tells one box of a page from another, the same each time the page is drawn: what was typed in it stays in it."""
        return urllib.parse.urlencode({"type": rt.id, **{f"with.{k}": v for k, v in sorted(given.items())}, "in": place or "", "at": where})

    def _place_open(self, me, place: str) -> dict | None:
        """The record a list is of, when it takes a new record now and this member reaches it; else None."""
        hub = self.hub
        rec = hub.records.read(*place.split("/", 1)) if "/" in place else None
        rt = hub.type_for(hub.record_type(rec["resourceType"]), rec) if rec else None
        if rt is None or not hub.may_read(me, rt.id) or hub.kept_from(me, f"{rt.id}/{rec['id']}") or not self.open_to_add(rt, rec):
            return None
        return rec

    # ------------------------------------------------------------------------------------------ the box of a view's widget
    def _kinds_kept(self, me, place: str | None) -> list[str]:
        """The kinds of record that the record ``place`` keeps, for a box that adds any of them (``"add": "Record"``): those its space's
        record specification lists, in its order, then those its type puts first (``adds``), then the rest by label."""
        hub, held = self.hub, self._place_open(me, place) if place else None
        if held is None:
            return []
        rt, at = hub.record_type(held["resourceType"]), hub.places(me)
        first = list(rt.doc.get("adds") or [])
        kinds = sorted((t for t, kept in hub.kept_types().items() if rt.id in kept["in"]),
                       key=lambda t: (first.index(t) if t in first else len(first), hub.record_type(t).label))
        return specifications.in_order(hub, at.get(at.space(place)), kinds)

    def _widget_box(self, req, me, w, live: bool, more: dict | None = None, where: str = "", starts=None) -> str:
        """The box at the end of a widget, of one of its sections or of a column (``more``: what that says of its records), by its
        ``add``. The view's own record is the new one's by the widget's ``via`` field, else the place it is kept in. ``starts``: only the
        kinds whose new record is that far (a column of a board of records of any type)."""
        if live and w.get("add") == schema.ROOT:
            kinds = [t for t in self._kinds_kept(me, w.get("add_of")) if starts is None or self._begins(t) in starts]
            return self.add_here(req, me, kinds, more, place=w.get("add_of"), where=where or w["title"]) if kinds else ""
        rt = self.hub.record_type(w["add"]) if live and w.get("add") else None
        if rt is None or (w.get("via") and not w.get("add_of")):
            return ""
        given = {**({w["via"]: w["add_of"]} if w.get("via") else {}), **(more or {})}
        return self.add_here(req, me, [w["add"]], given, place=w.get("add_of") if not w.get("via") else None, where=where or w["title"])

    def _begins(self, rtype: str) -> str | None:
        """How far a new record of the type is, as a board of records of any type has it; None: it is on none, as no work is done on it."""
        rt = self.hub.record_type(rtype)
        return rt.progress(rt.lifecycle.get("initial")) if rt.stages else None

    def _column_says(self, w, key: str, value) -> dict | None:
        """What a column or a lane of a board says of a new record in it (``key``: ``group_by`` or ``lanes``): a value for its field,
        {} when it says none, None when no record is made there: the state is not the one a new record starts in, or the field
        is not one that is simply given."""
        rt = self.hub.record_type(w["add"])
        if w.get("mixed"):   # records of several types: how far each is
            return {} if rt.progress((rt.lifecycle or {}).get("initial")) == value else None
        f = rt.field(w[key]) or next((x for x in rt.fields if x["path"] == w[key]), None)
        if rt.lifecycle and w[key] in (rt.lifecycle["path"], rt.lifecycle.get("field")):
            return {} if value == rt.lifecycle.get("initial") else None
        if value == "none":   # (no field of it: who has a record, or asked for it, is always someone)
            return {} if f is not None else None
        ok = f is not None and f["type"] in GIVEN and not f.get("list") and f in schema.form_fields(rt)
        return {f["name"]: value} if ok and (f["type"] != "reference" or "/" in value) else None

    def _column_box(self, req, me, w, live: bool, c: dict, label: str) -> str:
        """The box at the end of a board's column (``c``, of ``views.board_columns``), and of the lane it is in; "" where a new record
        would not be in it."""
        if live and w.get("add") == schema.ROOT and not c["other"]:
            return self._widget_box(req, me, w, live, None, label, starts=c["states"])
        if not (live and w.get("add")) or c["other"] or self.hub.record_type(w["add"]) is None:
            return ""
        lane = self._column_says(w, "lanes", w["lane"]) if w.get("lane") is not None else {}
        says = next((x for x in (self._column_says(w, "group_by", st) for st in c["states"]) if x is not None), None)
        return "" if lane is None or says is None else self._widget_box(req, me, w, live, {**lane, **says}, label)

    # ------------------------------------------------------------------------------------------ made
    def post_add_here(self, req, rtype):
        """A title typed in a box, or the rest its type needed (``_rest``). The script is answered in JSON: the record made, or
        why it was not (``error``), or the form of what is still needed (``asks``)."""
        from .server import Rendered, _json
        me, hub, f = req["me"], self.hub, self.form(req)
        asked_by_script = (req.get("headers") or {}).get("x-modal") == "1"
        rt = hub.record_type(str(f.get("_kind") or rtype))
        title = schema.typed_title(rt) if rt is not None and not rt.abstract and rt.id not in hub.member_types() else None
        if title is None:
            raise NotFound("There is no such list to add to.") if rt is None else Invalid(
                f"{schema.a_an(schema.mid_sentence(rt.label)).capitalize()} is not added by its title alone: use its create form")
        if "_title" in f:
            f = {**{k: v for k, v in f.items() if k != "_title"}, title["path"]: f["_title"]}
        back = self.safe_back(f.get("_back")) or f"/records/{rt.id}"
        need, problem, data = [], None, {}
        try:
            if not self._may_create(me, rt.id):
                raise Denied(f"{me['name']} may not add {schema.mid_sentence(rt.plural)}")
            data = self._new_from_box(me, rt, title, f)
            need = [x for x in rt.fields if schema.is_required(x, data) and _empty(schema.first(data, x["path"]))]
            if need:
                raise Invalid(f"{schema.a_an(schema.mid_sentence(rt.label)).capitalize()} needs {self._and([x['label'] for x in need])}")
            rec = hub.create_record(me, rt.id, data)
        except (Denied, Invalid, NotFound) as exc:
            problem = exc
        if problem is None:
            ref = f"{rec['resourceType']}/{rec['id']}"
            if asked_by_script:
                raise Rendered(200, _json({"ok": True, "ref": ref, "href": self.record_href(ref), "title": hub.title(rec)}).decode(),
                               headers={"Content-Type": "application/json"})
            raise self._redirect(back)
        code = 409 if isinstance(problem, Conflict) else problem.status
        askable = {x["path"] for x in self._editable(rt)}
        ask = need if all(x["path"] in askable for x in need) else []   # (a file, say, is given on the whole form)
        words = f"Add {schema.a_an(self._lower(rt.label))}"
        if not asked_by_script or ((ask or f.get("_rest")) and not isinstance(problem, Denied)):
            form = self._rest_form(me, rt, title, f, data, ask, back, None if ask and not f.get("_rest") else problem)
            if not asked_by_script:
                raise Rendered(code, self.layout(req, words, form))
            answer = {"asks": form, "title": words}
        else:
            said = [p for p in problem.problems if p != str(problem)] if isinstance(problem, Invalid) else []
            answer = {"error": " ".join(schema.sentence(p) for p in said or [str(problem)])}
            if need:
                named = {x["name"]: f[x["path"]] for x in rt.fields if x["type"] == "reference" and isinstance(f.get(x["path"]), str)}
                answer["form"] = f"/records/{rt.id}/new?{urllib.parse.urlencode(named)}"
        raise Rendered(code, _json({"ok": False, **answer}).decode(), headers={"Content-Type": "application/json"})

    def _new_from_box(self, me, rt, title: dict, f: dict) -> dict:
        """The new record's values: the title and what else the box sent, where it is kept, and what the create form would have
        started with (only of the fields it asks, and none of those sent)."""
        hub = self.hub
        data = self._from_form(rt, {k: v for k, v in f.items() if k not in OF_THE_BOX}, partial=False)
        words = " ".join(str(schema.first(data, title["path"]) or "").split())
        if not words:
            raise Invalid(f"Type the {schema.mid_sentence(title['label'])} first")
        data = schema.put({**data, "resourceType": rt.id}, title["path"], words)
        for x in rt.fields:   # an owner is on no form of a part: the box says it, as the create form's hidden field does
            if rt.part_of and x["name"] == rt.part_of["field"] and f.get(x["path"]):
                data = schema.put(data, x["path"], self._coerce(x, f[x["path"]]))
        if f.get("_in"):
            place = hub.resolve_ref(str(f["_in"])) or str(f["_in"])
            host = hub.record_type(place.split("/", 1)[0])
            home = places.home_field(rt, host) if host is not None else None
            if home is None or self._place_open(me, place) is None:
                raise Invalid(f"{schema.a_an(schema.mid_sentence(rt.label)).capitalize()} is not added there now. Reload the page.")
            data = schema.put(data, home["path"], place)
        data = hub.owner_follows_parent(rt, None, data)
        screen = hub.screen_for(rt, "create", data)
        asked = {x["path"] for x in schema.form_fields(rt) if screen is None or x["name"] in screen.fields}
        start = self._seed_defaults(me, rt, self._seed_from_links(me, rt, data, None), None, {})
        for x in rt.fields:
            if x["path"] in asked and x["path"] not in f and _empty(schema.first(data, x["path"])):
                v = schema.first(start, x["path"].removesuffix(".*"))
                data = data if _empty(v) else schema.put(data, x["path"].removesuffix(".*"), v)
        return {k: v for k, v in data.items() if k != "resourceType" and v is not None}

    def _rest_form(self, me, rt, title: dict, f: dict, data: dict, ask: list[dict], back: str, problem) -> str:
        """The small form of what a new record still needs: its title as typed, and the fields to fill in; the rest goes with it."""
        kept = {"resourceType": rt.id, **(data or self._typed(rt, {k: v for k, v in f.items() if k not in OF_THE_BOX}))}
        shown = [title, *(x for x in rt.fields if x is not title and (x in ask or x["path"] in str(f.get("_rest") or "").split(",")))]
        names = {x["path"].removesuffix(".*") for x in shown}
        hidden = {**{k: v for k, v in f.items() if k not in names and k not in OF_THE_BOX and isinstance(v, str)},
                  **({"_in": f["_in"]} if f.get("_in") else {}), "_back": back, "_rest": ",".join(sorted(names - {title["path"]}))}
        inputs = "".join(self._form_input(rt, {**x, "required": True}, kept, me) for x in shown)
        said = f'<div class="flash error" role="alert">{self.refusal_html(problem, doing="add")}</div>' if problem else ""
        return (f'<div data-modal-body>{said}<form method="post" action="/records/{e(rt.id)}/add" class="card stack" data-aip-rest>'
                + "".join(f'<input type="hidden" name="{e(k)}" value="{e(v)}">' for k, v in hidden.items())
                + f'{self._mark_refused(rt, inputs, problem)}<div class="filters"><button class="primary">Add</button>'
                  f'<a class="btn secondary" href="{e(back)}" data-modal-close>Cancel</a></div></form></div>')

    @staticmethod
    def _and(names: list[str]) -> str:
        return ", ".join(names[:-1]) + " and " + names[-1] if len(names) > 1 else "".join(names)
