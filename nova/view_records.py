"""Views as records (#554). A view (``nova/views.py``: a page of widgets) is a record of one type Nova keeps in every organization,
under the core's ``SavedView``, so it has a history, comments and older versions that can be put back, as any record has.

* **Its id is the view's id:** ``/views/<id>``, bookmarks and the chat tools go on working. Its fields are what a view's file says
  (:func:`data_of`, :func:`text_of`), and whatever reads views reads the file's text made of them (``Hub._def_row("view", id)``).
* **It belongs to a space, or to none.** One of a space is seen by whoever may open the space, and changed by whoever may edit it. One
  of none is the whole organization's: in Setup's list of them, in the left panel of whoever pins it, and the tabs of every record of a type (``of``).
* **Who may see one is said in :meth:`ViewRecordsMixin.view_refusal`, who may change one in ``view_change_refusal``,** and nowhere else.
  A view gives nobody access: its widgets show each reader the records they may read.
* **For some groups only** is a limit on who may see it, as any record may have one (``nova/limits.py``), kept beside the record and set on its page.
  A view's file still says it (``roles``): :meth:`ViewRecordsMixin.view_limit` is the limit that makes of it, and :meth:`ViewRecordsMixin.limit_views` made
  one of the groups each view named before. To whoever isn't on it the view isn't there.
* **Nobody approves it.** It runs no code and changes no record; every save is checked (:meth:`ViewRecordsMixin.view_problems`).
* **Those a module ships** are records a module ships (``nova/shipped.py``).

Before this a view was a definition, a text of ``view_versions`` that a second policy owner approved. :meth:`ViewRecordsMixin.carry_views` makes a
record of each one in force, once; the old rows stay as they were, read only, and the record's history shows them below its own."""
from __future__ import annotations

import copy
import re
from types import SimpleNamespace

from . import acting, defaults, definitions, expr, pictures, places_told, remarks, schema, state_keys, type_changes, views_access, who_changes
from . import views as viewmod
from .authz import SCHEME_RELATIONS
from .db import utcnow
from .limits import SEE
from .permissions import about
from .schema import VIEW_BASE
from .shipped import NOVA, canonical
from .store import ASC, DESC
from .type_handover import renamed_data, renamed_text
from .workflows import DefinitionError

TYPES = ("View", "NovaView", "NovaSavedView")     # the ids Nova takes the first free one of
SCHEMES = ("views", "nova-views")
KEYS = ("VIEW", "VW", "NVIEW", "NOVAVIEW")
EVERYONE = "-"                                    # the ``view_in`` column of a view of the whole organization
SOME = "-limited"                                 # and of one with a limit on who may see it: a Nova that knows no limits looks for the other alone, so it shows this one to nobody
GROUPS = "groups"                                 # what a record said of whom its view is for, before that was its limit; a view's file says it as ``roles``
FIELDS = {"title": "name", "summary": "summary", "of": "of", "roles": "groups", "period": "period", "lead": "lead",
          "default_for": "default_for", "widget": "widgets", "remark": "remark"}   # a file's key -> the record's field


# what a chat is told when the view it saved is kept outside its space (``view_kept_outside``), after what was saved
OUTSIDE_ITS_SPACE = (". It is saved outside the space, so it isn't in the left panel: only people may put views there, and only you see it. "
                     "Open it and choose the space ({})")


def is_view_type(rt) -> bool:
    """Whether a record type is of the views Nova keeps."""
    return rt is not None and rt.is_a(VIEW_BASE)


def type_source(tid: str = TYPES[0], scheme: str = SCHEMES[0], key: str = KEYS[0]) -> str:
    """The text of the type views are of, in the one layout every definition is written in."""
    return remarks.dumps({
        "remark": ["The organization's views (``nova/view_records.py``). Its own fields are the core's (``SavedView``); what is written here is",
                   "the organization's. Give it a workflow for views that are reviewed before they are in force."],
        "id": tid, "label": "View", "plural": "Views", "extends": VIEW_BASE, "scheme": scheme, "title": "{name}", "key": key,
        "summary": "A page of lists, boards, numbers and charts, worked out for whoever opens it.", "order": 905})


def data_of(source: str) -> dict:
    """What a view's text says, as the record's fields (without its id): what is left out is left out."""
    doc = definitions.with_marked(source)
    out = {FIELDS[k]: v for k, v in doc.items() if k in FIELDS and v not in (None, "", [], False)}
    for k in ("groups", "default_for"):
        if isinstance(out.get(k), str):
            out[k] = [out[k]]
    if isinstance(out.get("remark"), list):
        out["remark"] = "\n".join(map(str, out["remark"]))
    if doc.get("nav", True) and not doc.get("of"):
        out["sidebar"] = True
    return copy.deepcopy(out)


def text_of(vid: str, data: dict) -> str:
    """The view's text (its file) from its record: ``data_of`` the other way."""
    doc: dict = {}
    if note := data.get("remark"):
        lines = str(note).split("\n")
        doc["remark"] = lines if len(lines) > 1 else lines[0]
    doc["id"] = vid
    for k in ("title", "summary", "of", "period", "lead"):
        if data.get(FIELDS[k]):
            doc[k] = data[FIELDS[k]]
    if not data.get("sidebar") and not data.get("of") and not data.get("space"):
        doc["nav"] = False
    for k in ("roles", "default_for", "widget"):
        if data.get(FIELDS[k]):
            doc[k] = data[FIELDS[k]]
    return remarks.dumps(doc)


def but_groups(rt, data: dict | None) -> dict | None:
    """What a view's file or record says, without the groups it is for: that is its limit. Any other record's as it is."""
    return {k: v for k, v in data.items() if k != GROUPS} if data and is_view_type(rt) else data


def groups_of(data: dict | None) -> list[str]:
    said = (data or {}).get(GROUPS) or []
    return sorted({said} if isinstance(said, str) else set(map(str, said)))


def rows_of(fragment: str, part: str) -> dict:
    """What a module's ``extends/views/<id>.json`` adds, as rows of the record's lists, each marked as the module's."""
    doc = remarks.raw(fragment)
    return {FIELDS[k]: [{**row, remarks.ADDED_BY: part} if isinstance(row, dict) else row for row in rows]
            for k, rows in doc.items() if k in FIELDS and isinstance(rows, list)}


OF_A_SPACE = "roles: whoever may open the space sees its views: they are for no groups of their own"
NOT_ON_IT = "you are not on it yourself, and would no longer open the view: add yourself, or a group you are in"


class _OthersOpenThem(Exception):
    """Who may open some views would not be the same people (``ViewRecordsMixin.limit_views``): what was done to them is undone."""


class ViewRecordsMixin:
    VIEWS_CARRIED = "views_are_records"   # setting: {"at", "views", "waiting": {"<id>@<version>": ""}}, once the older definitions became records

    # ------------------------------------------------------------------ the type
    def view_type(self) -> str | None:
        """The id of the one type the organization's views are of; None before Nova made it."""
        defs, key = self._defs, ("view type",)
        if key not in defs:
            defs[key] = next((t for t, rt in self.record_types().items() if is_view_type(rt)), None)
        return defs[key]

    def view_ref(self, vid: str) -> str:
        return f"{self.view_type()}/{vid}"

    def view_type_problems(self, rt) -> list[str]:
        """What is wrong with another type under ``SavedView``: Nova keeps one."""
        mine = self.view_type() if is_view_type(rt) else None
        return [f"extends: Nova keeps the organization's views itself, as {mine}: no other type is under {VIEW_BASE}"] if mine and rt.id != mine else []

    def _view_type_ready(self, actor: dict | None = None) -> bool:
        """The type views are of, its access scheme and who may read and write it: made once, and its text kept in step with Nova's
        own until the organization changes it. An organization with a type of its own called View has these under another id."""
        if not self.pack:
            return False
        actor = actor if actor and actor.get("kind") == "automation" else NOVA
        if tid := self.view_type():
            row, rt = self._active_row("type", tid), self.record_type(tid)
            src = type_source(tid, rt.data_class, rt.key)
            if row.get("author") == actor["id"] and not row.get("module") and row["source"] != src:
                self._put_version(actor, "type", tid, src, "Kept in step with Nova", "", None, "type.upgraded")
            return True
        table, col = self.KINDS["type"]
        shipped = {t for p in self.pack.all_parts() for t in p.type_sources}
        tid = next((t for t in TYPES if t not in shipped and not self.db[table].exists({col: t})), TYPES[-1])
        scheme = self._views_scheme()
        key = next((k for k in KEYS if not self._key_problems(schema.parse(type_source(tid, scheme, k)))), KEYS[-1])
        with self._definitions_change():
            self.db.data_classes.insert({"_id": scheme, "id": scheme, "name": "Views", "module": "", "made_by": None,
                                         "description": "The organization's views. A view of a space is seen and changed as the space is."})
            self.authz.write(sorted(self._views_open(scheme, self._groups_on("organization:main", "policy_owner"))))
            self._install_put(actor, "", None, "type", tid, type_source(tid, scheme, key), tid)
            self._defs_reset()
        return True

    def _views_scheme(self) -> str:
        """The access scheme the type gets when it is made: the first of its names that is free here."""
        return next((s for s in SCHEMES if self.db.data_classes.get(s) is None), SCHEMES[-1])

    @staticmethod
    def _views_open(scheme: str, owners: list[str]) -> set[tuple]:
        """Everyone reads views; the groups whose people are policy owners (``owners``) make, change, move and delete them."""
        return {(f"scheme:{scheme}", "viewer", "group:everyone#member"),
                *((f"scheme:{scheme}", rel, f"group:{g}#member") for g in owners for rel in ("creator", "editor", "deleter", "mover"))}

    def views_open(self, owners: list[str]) -> set[tuple]:
        """The entries Nova itself gives the access scheme of views, where the policy owners are the groups ``owners``: no overlay gives
        them, and none's upgrade takes them away while those groups are the policy owners'."""
        rt = self.record_type(self.view_type()) if self.view_type() else None
        return self._views_open(rt.data_class, owners) if rt else set()

    # ------------------------------------------------------------------ reading them
    def _view_row_of(self, rec: dict) -> dict:
        """A view's record as the row of a definition: what reads views reads this."""
        meta, ref = rec.get("meta") or {}, f"{rec['resourceType']}/{rec['id']}"
        return {"_id": f"{rec['id']}@{meta.get('versionId')}", "view_id": rec["id"], "version": int(meta.get("versionId") or 1), "status": "active",
                "source": text_of(rec["id"], rec), "record": ref, "space": schema.ref_of(rec.get("space")), "tab": rec.get("tab")}

    def _own_view_rows(self) -> dict[str, dict]:
        """``{id: row}`` of the whole organization's own views, in one query that no space's views make longer."""
        def read():
            if self.db.get_setting(self.VIEWS_CARRIED) is None:   # (carrying them over failed: they are read as they were)
                return {r["view_id"]: {**r, "space": None} for r in self.db.view_versions.find({"status": "active"}, sort=[("view_id", ASC)])}
            return {rec["id"]: self._view_row_of(rec) for r in self.db.records.find(
                {"view_in": {"$in": [EVERYONE, SOME]}, "data.meta.deleted": None}, fields=["data"], sort=[("_id", ASC)]) if (rec := self._view_in_force(r["data"]))}
        return self._row_once(("views",), read)

    def _view_in_force(self, rec: dict) -> dict | None:
        """What whoever opens a view is shown: its record as it is. Where the organization gave views a workflow, the record once it is in the
        state that workflow calls in use, its last version there while it is revised, and None for one that never got there. One
        from before the workflow has no state, and stays in force."""
        rt = self.record_type_for_reading(rec["resourceType"])
        if rt is None or self.is_gone(rec, rt):
            return None
        rt = self.as_held(rt, rec)
        lc = rt.lifecycle if rt.lifecycle and rt.lifecycle.get("in_use") else None
        state = schema.first(rec, lc["path"]) if lc else None
        if state is None or state == lc["in_use"]:
            return rec
        if state not in lc.get("revising", []):
            return None
        older = self.db.record_versions.find({"type": rt.id, "id": rec["id"]}, fields=["data"], sort=[("version", DESC)])
        return next((v["data"] for v in older if schema.first(v["data"], lc["path"]) in (None, lc["in_use"])), None)

    def _view_row(self, vid: str, version: int | None = None) -> dict | None:
        """The row of one view, of the organization's own or of a space; ``version``: as it said then, a version from before views were
        records among them."""
        if version is not None:
            old = self.db.record_versions.get(f"{self.view_ref(vid)}@{version}") if self.view_type() else None
            return self._view_row_of(old["data"]) if old else self.db.view_versions.find_one({"view_id": vid, "version": version})
        own = self._own_view_rows()
        if vid in own:
            return own[vid]

        def read():
            rec = self.records.read(self.view_type(), vid) if self.view_type() else None
            now = self._view_in_force(rec) if rec is not None and schema.ref_of(rec.get("space")) else None
            return self._view_row_of(now) if now else None
        return self._row_once(("views", vid), read)

    def view_as_written(self, vid: str) -> viewmod.View | None:
        """A view as its record stands, for whoever changes it: a draft too, where the organization gave views a workflow."""
        rec = self.records.read(self.view_type(), vid) if self.view_type() else None
        return None if rec is None or self.is_gone(rec) else self._def_of_row("view", self._view_row_of(rec))

    def _view_brought_by(self, vid: str) -> str | None:
        """The module a view came with, '' for one of the organization's own, None for none there ever was."""
        ref = self.view_ref(vid)
        if row := self.shipped_from(ref):
            return row["module"]
        if self._view_row(vid) is not None or self.view_type() and self.records.read(self.view_type(), vid) is not None:
            return ""
        old = self.db.view_versions.find_one({"view_id": vid}, sort=[("version", ASC)])
        return None if old is None else old.get("module") or ""

    def older_view_versions(self, vid: str) -> list[dict]:
        """The versions of a view from before views were records, newest first: read only, and never changed."""
        return self.db.view_versions.find({"view_id": vid}, sort=[("version", DESC)])

    def as_in_space(self, source: str, space: str | None) -> str:
        """The text of a space's view as it is worked out: a view of that one record, each of whose widgets lists only what is kept anywhere
        under it, and one of records of any type what the space lists of others too (``Hub.listed_refs``). The view itself names no space,
        so that it says "here" of whichever it is in, and is copied to another as it is."""
        if not space:
            return source
        doc = definitions.with_marked(source)
        return remarks.dumps({**doc, "of": space.partition("/")[0], "widget": [self.widget_here(w) for w in doc.get("widget") or []]})

    def check_view_text(self, source: str, space: str | None, member: dict | None = None) -> viewmod.View:
        """The view a text makes, checked as it will be worked out: in its ``space`` when it has one, where a widget may ask what only a view
        of one record can (``add`` of whatever kinds it keeps), and as a view of the whole organization when it has none. DefinitionError with
        every problem."""
        view = None if space else self.check_definition("view", source)
        vid = viewmod.parse(source).id   # as it is written first, so that what is wrong is said of that; then as its record would be refused
        if bad := self.view_problems({**data_of(source), "id": vid, **({"space": {"reference": space}} if space else {})}):
            raise DefinitionError(bad)
        view = view or self.check_definition("view", self.as_in_space(source, space))
        if member is not None and (bad := self.state_word_problems(member, data_of(source).get("widgets"))):
            raise DefinitionError(bad)
        return view

    def _space_it_is_in(self, member: dict, source: str) -> str | None:
        """The space of the view a text is a change of, one of the tabs a space has from the start included; None for a new view, for one of
        the whole organization, and for one of a space the member may not open."""
        try:
            vid = str(definitions.own_data(source).get("id") or "")
        except (DefinitionError, ValueError, TypeError, AttributeError):   # (the check of the text says so)
            return None
        v = self.view_as_written(vid) or self.view(vid) if vid else None
        return v.space if v is not None and v.space and self._may_open_space(member, v.space) else None

    def widget_here(self, w):
        """A widget of a space's view, as :meth:`as_in_space` has it."""
        if not isinstance(w, dict) or w.get("source", "records") != "records" or w.get("kind") in viewmod.UNSOURCED \
                or schema.viewer_part(str(w.get("kind"))):
            return w
        rt = self.record_type(w["type"]) if isinstance(w.get("type"), str) and w["type"] != schema.ROOT else None
        kept = f"record.{rt.owner['field'] if rt is not None and rt.owner else 'place'} under of"
        if w.get("type") == schema.ROOT:
            kept = f"({kept} or record.listed == of)"
        return {**w, "where": f"{kept} and ({w['where']})" if w.get("where") else kept}

    def spaces_to_edit(self, member: dict, limit: int = 200) -> list[dict]:
        """The spaces a member may edit, and so make views of, by name: the first ``limit`` of each type."""
        found = [r for t in self.space_types() if self.may_read(member, t) and self.may_write(member, t)
                 for r in self.search_records(member, t, limit=limit)]
        return sorted((r for r in found if not self.view_change_refusal(member, f"{r['resourceType']}/{r['id']}", "create")),
                      key=lambda r: (self.short_title(r).casefold(), r["id"])) if member.get("kind") == "person" else []

    def views_of_space(self, member: dict, space: str) -> list[viewmod.View]:
        """The views of one space that the member sees, in the order of its tabs: the three every space has (``defaults.space_views``, or
        what the space has in their place), then its own, but for one of pictures alone none of which they may open, and one with a limit they
        aren't on. None where they may not open the space."""
        return self.views_of_spaces(member, [space]).get(space, [])

    def views_of_spaces(self, member: dict, spaces, some: dict[str, set[str]] | None = None) -> dict[str, list[viewmod.View]]:
        """:meth:`views_of_space` of several spaces at once, by the space, their views read in one query: what the left panel asks. A space the member may
        not open is not among them. ``some``: further spaces, of each of which only the views with these ids are asked for."""
        spaces = list(dict.fromkeys(spaces))
        some = {s: ids for s, ids in (some or {}).items() if s not in spaces}
        self.db.records.prefetch([*spaces, *some])
        spaces, whole = [s for s in (*spaces, *some) if self._may_open_space(member, s)] if self.view_type() else [], frozenset(spaces)
        found: dict[str, list[viewmod.View]] = {s: [] for s in spaces}
        asked = {"$or": [{"view_in": {"$in": [s for s in spaces if s in whole]}},
                         *({"_id": {"$in": sorted(map(self.view_ref, some[s]))}, "view_in": s} for s in spaces if s in some)]}
        for r in self.db.records.find({**asked, "data.meta.deleted": None}, fields=["data", "view_in"]) if spaces else ():
            if (rec := self._view_in_force(r["data"])) and not viewmod.shows_nothing(self, member, v := self._def_of_row("view", self._view_row_of(rec))):
                found[r["view_in"]].append(v)
        open_to = {v.id for v in self.views_open_to(member, [v for vs in found.values() for v in vs])}
        for space, vs in found.items():
            vs.sort(key=lambda v: (v.tab is None, v.tab or 0, v.title.casefold(), v.id))
            own = {v.id: v for v in vs}
            kept = {*own} - open_to   # (one in the place of the first three is kept too: nothing stands in for it)
            first = [own.pop(v.id, v) for v in defaults.space_views(self, space) if space not in some or v.id in some[space]]
            found[space] = [v for v in (*first, *own.values()) if v.id not in kept and not viewmod.shows_nothing(self, member, v)]
        return found

    def views_of_everyone(self, member: dict, vids) -> dict[str, viewmod.View]:
        """Those of the whole organization's views with these ids that the member may open and that show them something, by id: its own, read in one
        query however many are asked for, and the ones Nova makes of the types."""
        own, made = self._own_view_rows(), defaults.generate(self)
        there = [self._def_of_row("view", own[vid]) if vid in own else made.get(vid) for vid in dict.fromkeys(vids)]
        return {v.id: v for v in self.views_open_to(member, there) if not viewmod.shows_nothing(self, member, v)}

    def fields_gone(self, before: dict) -> dict[str, list[dict]]:
        """The fields each type had in ``before`` (record types as they were, by id) and has not now, by type; no type that lost none."""
        now = {t: {f["name"] for f in rt.fields} for t, old in before.items() if old is not None and (rt := self.record_type(t)) is not None}
        return {t: gone for t, names in now.items() if (gone := [f for f in before[t].fields if f["name"] not in names])}

    def fields_removed_by(self, tid: str, source: str) -> dict[str, list[dict]]:
        """The fields this text of a record type would remove, once in force: the type's own, and those of the types under it, by type."""
        old = self.record_type(tid)
        try:
            if old is None or not type_changes.compare(old, self.draft_type(source), self.screen_for).removed:
                return {}
        except DefinitionError:
            return {}
        before = {t: self.record_type(t) for t in self.family(tid)}
        with self._as_if_in_force([("type", tid, source)]):
            return self.fields_gone(before)

    def view_told(self, member: dict | None, vid: str, source: str) -> str:
        """A view's text, of any version, as the member is told it: a picture they may not open is there as one that is not open to them, with
        neither its address nor its version (``pictures.told``), and so is a place that a condition or a query names (``places_told.told``)."""
        try:
            doc = remarks.raw(source)
        except remarks.TextError:
            return source if not any(x in source.lower() for x in ("picture", "under", "folder")) else ""
        shown = places_told.told(self, member, vid, pictures.told(self, member, vid, doc.get("widget")))
        return source if shown == doc.get("widget") else remarks.dumps({**doc, "widget": shown})

    def views_that_read(self, member: dict, gone: dict[str, list[dict]]) -> list[tuple[viewmod.View, list[str]]]:
        """The views the member may open that read one of these fields (``fields_gone``), by title, each with the labels of those it reads.
        Of any other view nothing is said, not even that there are some."""
        if not gone or not self.view_type():
            return []
        found = [self._def_of_row("view", self._view_row_of(rec)) for r in self.db.records.find(
            {"type": self.view_type(), "data.meta.deleted": None}, fields=["data"]) if (rec := self._view_in_force(r["data"]))]
        labels = {f["name"]: f["label"] for fields in gone.values() for f in fields}
        each = {n: {t: [f for f in fields if f["name"] == n] for t, fields in gone.items()} for n in labels}
        out = [(v, [labels[n] for n, one in each.items() if views_access.reads_lost(self, v, one)])
               for v in self.views_open_to(member, found) if views_access.reads_lost(self, v, gone)]
        return sorted(out, key=lambda x: (x[0].title.casefold(), x[0].id))

    # ------------------------------------------------------------------ who sees one, and who changes one
    def _may_open_space(self, member: dict, space: str, edit: bool = False) -> bool:
        if not self.may(member, "edit" if edit else "view", space) or self.kept_from(member, space):
            return False
        rec = self.records.read(*space.split("/", 1))
        return rec is not None and not (edit and self.is_gone(rec))

    def _spaces_unread(self, member: dict | None) -> list[str]:
        """The types of space whose records the member may not read at all, whoever is in them: usually none."""
        if member is None or member.get("kind") == "automation" or not self.view_type():
            return []
        return self._row_once(("spaces unread", member.get("id")), lambda: [t for t in self.space_types() if not self.may_read(member, t)])

    def view_kept_from(self, member: dict | None, ref_or_rec) -> bool:
        """Whether a record is a view of a space the member may not read (``Reach.keeps_from`` asks: every way a record is read)."""
        t = ref_or_rec.partition("/")[0] if isinstance(ref_or_rec, str) else ref_or_rec.get("resourceType")
        if not t or t != self.view_type() or not (shut := self._spaces_unread(member)):
            return False
        rec = self.records.read(*ref_or_rec.split("/", 1)) if isinstance(ref_or_rec, str) else ref_or_rec
        return (schema.ref_of((rec or {}).get("space")) or "").partition("/")[0] in shut

    def _views_filter(self, member: dict | None, types) -> dict | None:
        """``view_kept_from`` as a condition on a query over ``records`` of these types (None: any), or None: no limit."""
        if types is not None and self.view_type() not in types or not (shut := self._spaces_unread(member)):
            return None
        return {"$nor": [{"view_in": {"$gte": f"{t}/", "$lt": f"{t}0"}} for t in shut]}

    def view_out_of_sight(self, member: dict | None, v: viewmod.View, reach=None) -> bool:
        """Whether a view is one the member is told nothing of: of a space they may not open, or with a limit on who may see it that they are not on
        (its own, or one on its space). Its address answers as one that isn't there. ``reach``: the member's, when the caller has it for the lot."""
        return bool(v.space) and not self._may_open_space(member, v.space) or bool(v.ref) and (reach or self._reach_now(member)).limit_kept_from(v.ref)

    def view_id_out_of_sight(self, member: dict | None, vid: str, reach=None) -> bool:
        """:meth:`view_out_of_sight` of an id, whatever became of the view: also of one that was deleted, or that nobody sees yet."""
        v, reach = self.view(vid), reach or self._reach_now(member)
        return self.view_out_of_sight(member, v, reach) if v is not None else bool(self.view_type()) and reach.keeps_from(self.view_ref(vid))

    def view_ids_in_sight(self, member: dict | None, vids) -> list[str]:
        """Those of these ids that are not :meth:`view_id_out_of_sight`, the limits on all of them read in one query: what a list of the views there are asks."""
        vids, reach = list(vids), self._reach_now(member)
        if tid := self.view_type():
            reach.ahead([{"resourceType": tid, "id": vid} for vid in vids])
        return [vid for vid in vids if not self.view_id_out_of_sight(member, vid, reach)]

    def views_open_to(self, member: dict | None, views) -> list[viewmod.View]:
        """Those of these views the member may open (:meth:`view_refusal`), the limits on all of them read in one query: what a menu, a list of
        tabs and a chat's tools ask."""
        views, reach = [v for v in views if v is not None], self._reach_now(member)
        reach.ahead([dict(zip(("resourceType", "id"), v.ref.split("/", 1))) for v in views if v.ref])
        return [v for v in views if self.view_refusal(member, v, reach) is None]

    def view_refusal(self, member: dict | None, v: viewmod.View, reach=None) -> str | None:
        """Why a member may not open a view, in words; None when they may. The one place that says who sees a view. One of a space: whoever
        may open the space. One of the whole organization's: everyone. Either: whoever is on its limit, where it has one
        (``view_out_of_sight``: the words say nothing of it). What the view shows still needs read access, whoever opens it.

        One that still says itself which groups it is for (:meth:`limit_views` left it as it was, or it was never carried over): those in one of
        them, and the policy owners."""
        if self.view_out_of_sight(member, v, reach):
            return "there is no such view"
        if v.space or not v.roles or member and (set(member.get("roles") or []) & set(v.roles) or self.is_policy_owner(member)):
            return None
        names = []
        for rid in v.roles:
            try:
                names.append(self.role(rid).get("name") or rid)
            except Exception:  # noqa: BLE001 - a role since removed is named by its id
                names.append(rid)
        return f"“{v.title}” is a view for {' or '.join(names)}; you hold none of those groups"

    def view_limit(self, groups) -> dict[str, list[str]]:
        """The limit on seeing that makes a view one for these groups: who is on it, ``{"people", "groups"}``. The policy owners open every view of the whole
        organization that is for some groups, and being one opens nothing that is limited: so the groups whose people they are are on it too, and by
        name whoever is one and in none of them."""
        on = list(dict.fromkeys([*groups, *(g for g in self._groups_on("organization:main", "policy_owner") if self._role_known(g))]))
        alone = [m["id"] for m in self.policy_owners() if not set(on) & set(self.roles_of(m["id"]))]
        return {"people": alone, "groups": on}

    def _view_limit_by(self, member: dict, groups: list[str], and_me: bool) -> dict[str, list[str]]:
        """:meth:`view_limit`, as a person sets it, who has to stay on it: the same rule as for a limit on any record (``_limit_problems``), said in the words of a
        view's text."""
        from .hub import Invalid
        want = self.view_limit(groups)
        if member["id"] in want["people"] or set(want["groups"]) & set(self.roles_of(member["id"])):
            return want
        if not and_me:
            raise Invalid("the view has problems", [f"roles: {NOT_ON_IT}"])
        return {**want, "people": [*want["people"], member["id"]]}

    def view_roles_refusal(self, member: dict, rec: dict | None, space: str | None, roles: list[str]) -> str | None:
        """Why ``member`` may not save a view (``rec``: its record, None for a new one) with these groups in its text, in words; None when they may, or
        when the text says nothing that isn't so already. Only a person says who may see a record. (Whether this person may is
        ``Hub.set_limit``'s to say, as the view is saved.)"""
        if not roles or space:   # (of a space: refused with what else is wrong with it, ``view_problems``)
            return None
        said = groups_of(rec)
        if rec is not None and (said == roles if said else self._limited_to(self.view_ref(rec["id"])) == _who_is_on(self.view_limit(roles))):
            return None
        if member.get("kind") == "person" and not acting.is_model(member):
            return None
        return "roles: only a person says who may see a view, so nothing was saved. " + (
            "Ask them to say it on the view's page, under “Who may see this…”, and leave roles out" if rec else
            "Without roles it would be for everyone: ask them to make it in the editor (Setup, Views) and to choose the groups there")

    def _limited_to(self, ref: str) -> tuple | None:
        """Who is on the limit on seeing that a record itself has, to compare; None: it has none."""
        limit = ((self.db.records.get(ref) or {}).get("limits") or {}).get(SEE)
        return _who_is_on(limit) if limit else None

    def _view_column(self, ref: str) -> None:
        """A view's row says beside it whether a limit on who may see it was set or taken off (:func:`view_in`)."""
        if ref.partition("/")[0] == self.view_type() and (row := self.db.records.get(ref)):
            self.db.records.set(ref, view_in(self, row["data"]))

    def view_change_refusal(self, member: dict, space: str | None, action: str = "edit") -> str | None:
        """Why a member may not make, change or delete (``action``) a view of ``space`` (None: of the whole organization), in words; None
        when they may. The one place that says who changes a view. Of a space: whoever may edit the space, whatever the lists of the
        type say. Of the organization: whoever the type's list for it names, a policy owner no more than anyone else; and while that list
        names nobody, a policy owner. Never an agent."""
        if member.get("kind") == "automation":
            return None
        if member.get("kind") == "agent":
            return "an agent makes and changes no views"
        if space:
            return None if self._may_open_space(member, space, edit=True) else "a view of a space is made and changed by those who may edit the space"
        if self._may_whole(member, action):
            return None
        rt = self.record_type(self.view_type()) if self.view_type() else None
        groups = self.scheme_lists(self.lists_or_none(rt.id))[action] if rt else []
        does = self.VIEW_ACTS[action]
        there = ". You may make one in a space you may edit" if action == "create" and self._may_edit_spaces(member) else ""
        if not groups:
            return f"a policy owner {does} views for the whole organization, until the {action.capitalize()} list of the type View names who does{there}"
        return f"the {self.group_words(groups)} group{'' if len(groups) == 1 else 's'} {does[:-1] if len(groups) > 1 else does} views for the whole organization: " \
               f"the {action.capitalize()} list of the type View says who{there}"

    def view_kept_outside(self, member: dict, space: str | None, data: dict) -> bool:
        """Whether a view a chat saves in ``space`` is saved outside it, for the person to put in themselves: the chat may not make a
        view there and the person may (only people may put views there), the chat may make one of the whole organization, and the
        view holds in either place."""
        if not (space and acting.is_model(member) and self.view_change_refusal(member, space, "create")):
            return False
        with acting.asking_for_themselves(self, member) as who:
            if self.view_change_refusal(who, space, "create"):
                return False
        return self.view_change_refusal(member, None, "create") is None \
            and not self.view_problems({**data, "sidebar": None, "space": {"reference": space}}, member) \
            and not self.view_problems({**data, "sidebar": None, "space": None}, member)

    def keep_to_one(self, member: dict, ref: str) -> None:
        """A view saved outside its space (:meth:`view_kept_outside`) is seen by its person alone, until they put it there: Nova limits it
        so itself, since a view of the whole organization is otherwise everyone's."""
        self.write_limit(member, ref, SEE, [member["id"]], [], "Saved from a chat for a space, outside it: theirs until they put it there")

    VIEW_ACTS = {"create": "makes", "edit": "changes", "delete": "deletes", "move": "moves"}

    def _may_whole(self, member: dict, action: str) -> bool:
        """Whether a member may ``action`` views of the whole organization. The list alone decides once it names anybody. It names groups, so
        an organization whose policy owners are named by person begins with it empty: until it names somebody, a policy owner may."""
        tid = self.view_type()
        if tid and self.authz.read(obj=(lists := self.lists_for(tid)), relation=SCHEME_RELATIONS[action]):   # (those for what is in no space)
            return all(s.ok for s in self.on_lists(member, action, tid, [lists]))
        return self.is_policy_owner(member)

    def may_change_view(self, member: dict, action: str, where=None) -> bool:
        """What ``Hub.may`` asks of a view in place of its type's lists: :meth:`view_change_refusal`, for a view (or its ``Type/id``), or
        for a new one in a space. ``where`` None: whether there is any they may ``action``, one of the organization's or of a space."""
        if where is None:
            return self.view_change_refusal(member, None, action) is None or self._may_edit_spaces(member)
        t, rec = about(where)
        if t == self.view_type():
            space = schema.ref_of(((self.records.read(*rec.split("/", 1)) if isinstance(rec, str) else rec) or {}).get("space"))
        else:
            space = rec if isinstance(rec, str) else f"{t}/{rec['id']}"
        return self.view_change_refusal(member, space, action) is None

    def _may_edit_spaces(self, member: dict) -> bool:
        """Whether there is a type of space a member may edit: one of its records may still not be theirs."""
        return member.get("kind") != "agent" and any(self.may_read(member, t) and self.may_write(member, t) for t in self.space_types())

    def _check_view_write(self, member: dict, rt, before: dict | None, after: dict | None, moved: bool = False) -> None:
        """Asked of every write of a view's record, whichever way it comes: a page, the API, a tool, in place of the lists of its type
        (``require_writer``). Both spaces of one that changes space. ``moved``: from one state to another, by hand."""
        from .hub import Denied
        if not is_view_type(rt):
            return
        change = "move" if moved else "edit"
        for rec, action in ((before, "delete" if after is None else change), (after, "create" if before is None else change)):
            if rec is not None and (why := self.view_change_refusal(member, schema.ref_of(rec.get("space")), action)):
                self.db.surviving(lambda: self.track.append(member, "access.denied", f"scheme:{rt.data_class}", data={  # noqa: B023
                    "relation": SCHEME_RELATIONS[action], "what": f"{action} a view", "why": why}))   # noqa: B023 (written at once)
                raise Denied(why)

    # ------------------------------------------------------------------ writing them
    def free_view_id(self, words: str) -> str:
        """An id for a new view, made of its title or of the id it had, that no view has or had."""
        base = re.sub(r"[^a-z0-9]+", "-", words.lower()).strip("-")[:48].strip("-") or "view"
        base = base if base[0].isalpha() and base not in viewmod.RESERVED else f"view-{base}"
        n, vid = 1, base
        while self.view(vid) is not None or self.records.read(self.view_type(), vid) is not None or self.db.view_versions.exists({"view_id": vid}):
            n, vid = n + 1, f"{base}-{n + 1}"
        return vid

    def _view_named(self, rt, data: dict) -> dict:
        """A new record as it is made: a view made without an id (a tool, the API, the New page) has one of its title, since its id is its
        address and stands in texts. (An ordinary record's own begins with a digit, which no view's does.)"""
        return data if not is_view_type(rt) or data.get("id") else {**data, "id": self.free_view_id(str(data.get("name") or ""))}

    def state_word_problems(self, member: dict, widgets) -> list[str]:
        """The conditions of a view's widgets that no record can be read by, for the state they compare with
        (``state_keys.word_problems``), in words. A timeline's ``done`` is read over records as they are kept, and is left."""
        out = []
        for i, w in enumerate(widgets if isinstance(widgets, list) else [], 1):
            if not isinstance(w, dict) or w.get("source", "records") != "records" or w.get("closed"):
                continue
            quick = [q.get("where") for q in w.get("quick") or [] if isinstance(q, dict)]
            progress = w["progress"] if isinstance(w.get("progress"), dict) else {}
            for tid, conditions in ((w.get("type"), [w.get("where"), *quick]), (progress.get("type"), [progress.get("where")])):
                for condition in conditions:
                    if not (isinstance(tid, str) and isinstance(condition, str) and self.record_type(tid)):
                        continue
                    spelled = state_keys.spelled(self, {"type": tid, "where": condition})["where"]
                    try:
                        found = state_keys.word_problems(self, member, tid, spelled)
                    except expr.ExprError:   # (said with what else is wrong with the view)
                        continue
                    out += [f"widget {w.get('title') or i}: where: {said}" for said in found]
        return list(dict.fromkeys(out))

    def view_problems(self, rec: dict, member: dict | None = None) -> list[str]:
        """What is wrong with a view's record, in words: what the text of it would be refused for, and a space that is none. ``member``: who
        writes it, and is told of no place they may not open, where what is wrong stands beside one."""
        out, space = [], schema.ref_of(rec.get("space"))
        if space and space.partition("/")[0] not in self.space_types():
            out.append("space: a view belongs to a space, and that record is none")
        if (at := defaults.layout_of(str(rec.get("id") or ""))) and (space or "").partition("/")[2] != at[1]:
            out.append(f"id: {rec['id']} is kept for a tab of one space")   # said of the text alone, whether there is such a space or not
        if space and rec.get("of"):
            out.append("of: a view of one space is a tab on the space's own page, not on every record of a type")
        if space and rec.get(GROUPS):
            out.append(OF_A_SPACE)
        for i, w in enumerate((rec.get("widgets") or []) if space and isinstance(rec.get("widgets"), list) else [], 1):
            if isinstance(w, dict) and w.get("kind") not in viewmod.UNSOURCED and w.get("source", "records") != "records":
                out.append(f"widget {w.get('title') or i}: a view of a space lists the records kept in it: work, runs and signatures are for a view of the "
                           "whole organization")
            elif isinstance(w, dict) and (rt := self.record_type(w["type"]) if isinstance(w.get("type"), str) else None) and not rt.owner and rt.id != schema.ROOT:
                out.append(f"widget {w.get('title') or i}: {schema.a_an(schema.mid_sentence(rt.label))} is kept in no space, so a view of one has none to list")
        if not space:   # (whoever changes a space's views changes its pictures: a tab there may follow one)
            out += [f"widget {w.get('title') or i}: say which version of the picture it shows: on a view of the whole organization a later one is not shown by itself"
                    for i, w in enumerate(rec["widgets"] if isinstance(rec.get("widgets"), list) else [], 1)
                    if isinstance(w, dict) and w.get("kind") == "picture" and w.get("version") is None and not w.get("closed")]
            out += [f"widget {w.get('title') or i}: {viewmod.ANY_KEPT}" for i, w in enumerate(rec["widgets"] if isinstance(rec.get("widgets"), list) else [], 1)
                    if isinstance(w, dict) and w.get("add") == schema.ROOT and not rec.get("of")]
        if isinstance(rec.get("widgets"), list) and any(isinstance(w, dict) and w.get("closed") for w in rec["widgets"]):
            now = self.records.read(self.view_type(), str(rec.get("id"))) or {}
            out += [f"widget {i}: {pictures.NOT_OPEN} stays on its view as it is: put it elsewhere on the page or take it off, and change nothing else of it"
                    for i, w in enumerate(pictures.put_back(self, str(rec.get("id")), now.get("widgets"), rec["widgets"]), 1)
                    if isinstance(w, dict) and w.get("closed")]
        if isinstance(rec.get("widgets"), list) and places_told.left(rec["widgets"]):
            now = self.records.read(self.view_type(), str(rec.get("id"))) or {}
            out += [f"widget {i}: {k}: this view names no such place that is not open to you: name one that you may open"
                    for i, w in enumerate(places_told.put_back(self, str(rec.get("id")), now.get("widgets"), rec["widgets"]), 1)
                    for k in dict.fromkeys(places_told.left(w))]
        if member is not None:
            rec = {**rec, "widgets": places_told.told(self, member, str(rec.get("id")), rec.get("widgets"))}
        text = text_of(str(rec.get("id") or "a-new-view"), rec)
        try:
            if space and not out:   # as it is written first, so that what is wrong is said of that
                viewmod.parse(text)
            viewmod.parse(self.as_in_space(text, space if not out else None), self)
        except DefinitionError as exc:
            out += exc.problems
        except (TypeError, ValueError, AttributeError, KeyError, IndexError) as exc:   # a shape the parser missed
            out.append(f"it is not shaped as expected ({type(exc).__name__}: {exc})")
        if member is not None and not out and not getattr(self, "_upgrading", False):
            out += self.state_word_problems(member, rec.get("widgets"))
        return out

    def save_view(self, member: dict, source: str, note: str = "", *, space: str | None = None,
                  expected_version: str | int | None = None, cause: int | None = None, and_me: bool = False, copied_from: str | None = None) -> dict:
        """Save a view as its text says: a new one (of ``space``, or of the whole organization), or a new version of the one with its id,
        which stays where it is. In force at once. ``expected_version``: the one it was written from; when somebody changed it since,
        nothing is saved. Groups in the text (``roles``) are who may see it from then on, set as its limit by ``member``, who has to be on it as whoever
        limits any record (``and_me`` puts them on it by name); a text that names none changes nothing of who may. ``copied_from``: the view a
        new one is a copy of. Returns ``{"view_id", "version", "ref", "made"}``."""
        from .hub import Denied, Invalid
        source = self.with_module_additions("view", source)
        try:
            v = self.check_view_text(source, space or self._space_it_is_in(member, source), member)
        except DefinitionError as exc:
            raise Invalid("the view has problems", exc.problems) from None
        except (TypeError, ValueError, AttributeError, KeyError, IndexError) as exc:   # a shape the parser missed
            raise Invalid("the view has problems", [f"it is not shaped as expected ({type(exc).__name__}: {exc})"]) from None
        self.carry_views()
        if not self.view_type():
            raise Invalid("this organization keeps no views")
        data, ref = data_of(source), self.view_ref(v.id)
        rec = self.records.read(*ref.split("/", 1))
        if rec is not None and self._reach_now(member).limit_kept_from(ref):   # (nor is there more to say of it)
            raise Invalid(f"the id {v.id} is taken: give the view another one")
        self._pictures_kept_there(member, v, rec, space or schema.ref_of((rec or {}).get("space")))
        first = defaults.view(self, v.id) if defaults.layout_of(v.id) else None   # in place of one of the tabs its space has from the start
        if rec is None and not space and first is not None and self._may_open_space(member, first.space):   # (else it is told as of a space there is not)
            space = first.space
        if space or rec is not None and rec.get("space"):
            data.pop("sidebar", None)   # it is found on its space's page
        if rec is not None and (of := schema.ref_of(rec.get("space"))) and not self._may_open_space(member, of):   # nor is there more to say of it
            raise Invalid(f"the id {v.id} is taken: give the view another one")
        groups, said = groups_of(data), groups_of(rec)   # (``said``: it was left as it was, and goes on saying it itself)
        if groups and not said and (space or rec and rec.get("space")):
            raise Invalid("the view has problems", [OF_A_SPACE])
        if why := self.view_roles_refusal(member, rec, None, groups):
            raise Denied(why)
        if said and not groups:
            data[GROUPS] = groups = said
        limited = bool(groups) and groups != said
        if limited:   # (one that said it itself says it no longer)
            data.pop(GROUPS)
        made = lambda data: self.create_record(member, self.view_type(), {**data, "id": v.id, **({"space": {"reference": space}} if space else {})}, cause=cause,
                                                copied_from=copied_from)
        if rec is None and first is not None and first.space == space:   # its first version is the one every space has, to compare with and put back
            with self.db:
                made(data_of(first.source))
                out = self.save_view(member, source, note, cause=cause)
            return {**out, "made": True}
        if rec is not None and self.is_gone(rec):
            raise Invalid(f"a view with the id {v.id} was deleted: restore it, or give this one another id")
        with self.db:
            if rec is None:
                out = made(data)
            else:
                gone = {k: None for k in (*FIELDS.values(), "sidebar") if k not in data and (k != GROUPS or said)}
                out = self.update_record(member, ref, {**gone, **data}, comment=note or None, cause=cause,
                                         expected_version=None if expected_version is None else str(expected_version))
            if limited and self._limited_to(ref) != _who_is_on(want := self._view_limit_by(member, groups, and_me)):
                self.set_limit(member, ref, SEE, **want)
        return {"view_id": v.id, "version": int(out["meta"]["versionId"]), "ref": ref, "made": rec is None}

    def _pictures_kept_there(self, member: dict, v: viewmod.View, before: dict | None, space: str | None) -> None:
        """A view of a space shows the pictures it holds and those it lists (#510): one put on it now is there for who puts it. One that was on it already
        is left alone, moved or closed to them since."""
        from .hub import Invalid
        had = {w.get("picture") for w in (before or {}).get("widgets") or []}
        if space and (bad := [f"widget {i}: this space neither holds nor lists such a picture, or it is not one that you may open"
                              for i, w in enumerate(v.widgets, 1) if w["kind"] == "picture" and not w["closed"] and w["picture"] not in had
                              and not pictures.is_there(self, member, w["picture"], w["version"], space)]):
            raise Invalid("the view has problems", bad)

    def copy_view(self, member: dict, vid: str, space: str) -> dict:
        """A view made again in a space: a new view there, that lists what is kept there, and says which it is a copy of. The one it came from
        stays as it is, and who may see it is no part of the copy."""
        from .hub import Denied, NotFound
        v = self.view(vid)
        if v is None or self.view_out_of_sight(member, v):
            raise NotFound(f"there is no view {vid}")
        if why := self.view_refusal(member, v):
            raise Denied(why)
        doc = definitions.own_data(v.source)
        for k in ("roles", "nav", "of", "lead", "default_for"):   # of the whole organization's own
            doc.pop(k, None)
        return self.save_view(member, remarks.dumps({**doc, "id": self.free_view_id(v.title)}), space=space, copied_from=v.ref or None)

    def move_view(self, member: dict, vid: str, by: int) -> None:
        """A space's view goes one place back (-1) or on (1) among the tabs of its space."""
        from .hub import NotFound
        v = self.view(vid)
        if v is None or not v.space or self.view_out_of_sight(member, v):
            raise NotFound(f"there is no view {vid} of a space")
        order = [x.id for x in self.views_of_space(member, v.space) if not defaults.layout_of(x.id)]   # (those stay the first)
        if vid not in order:
            return
        at = order.index(vid)
        to = min(max(at + by, 0), len(order) - 1)
        order.insert(to, order.pop(at))
        with self.db:
            for n, x in enumerate(order, 1):
                if (self.records.read(self.view_type(), x) or {}).get("tab") != n:
                    self.update_record(member, self.view_ref(x), {"tab": n}, comment="Its place among the tabs")

    # ------------------------------------------------------------------ what modules ship
    def _view_files(self, part) -> dict[str, dict]:
        """``{ref: fields}`` of the views a part's files hold, but for those the organization leaves out (``leave_out``)."""
        tid = self.view_type()
        out = set(self.left_out_effective(self.pack.left_out).get("views", ())) if self.pack else set()
        return {f"{tid}/{vid}": data_of(src) for vid, src in part.view_sources.items() if vid not in out} if tid else {}

    def _view_for_words(self, rt, was: dict, now: dict) -> str:
        """That a shipped view will be for other groups than it is, in words; "" for any other record, and for one that somebody limited here, whose limit
        stays. ``was``: its row of ``shipped_records``; ``now``: what its file says."""
        if not is_view_type(rt) or self._limited_here(was["_id"], was):
            return ""
        old, new = SimpleNamespace(roles=self._shipped_for(was)), SimpleNamespace(roles=groups_of(now))
        return "".join(f". {said}" for said in who_changes.of_view(old, new, self.group_words)).rstrip(".")

    _but_groups = staticmethod(but_groups)

    @staticmethod
    def _shipped_for(row: dict) -> list[str]:
        """The groups a view that a part ships is for by what Nova made of its file last."""
        return (row.get("limited") or {}).get("for") or groups_of(row["content"])

    def _limited_here(self, ref: str, row: dict) -> bool:
        """Whether somebody here said who may see a view that a part ships, other than its file does (``limited``: the limit Nova made of that,
        ``{"for", "people", "groups"}``)."""
        if said := groups_of(self.records.read(*ref.split("/", 1))):   # (one that still says it itself)
            return said != groups_of(row["content"])
        return self._limited_to(ref) != (_who_is_on(row["limited"]) if row.get("limited") else None)

    def _ship_limit(self, rt, ref: str, now: dict, cause: int | None) -> bool:
        """The limit of a view that a part ships follows the groups its file names, beside its text: where they are others than those it was made
        from and nobody here said otherwise since. ``now``: its row, which is told. True when something was written."""
        from .hub import Invalid
        groups = groups_of(now["text"])
        if not is_view_type(rt) or groups == self._shipped_for(now) or groups_of(self.records.read(*ref.split("/", 1))) or self._limited_here(ref, now):
            return False
        if gone := [g for g in groups if g not in self.role_ids()]:
            raise Invalid("the view has problems", [f"roles: there is no group {g!r}" for g in gone])
        self._limit_as_shipped(ref, now, {"for": groups, **self.view_limit(groups)} if groups else None, f"From {self._ships_words(now['module'])}, version {now['version']}", cause)
        return True

    def _limit_as_shipped(self, ref: str, row: dict, limited: dict | None, why: str, cause: int | None) -> None:
        """Nova makes a shipped view's limit this one (None: takes it off), and its row (``row``) says so."""
        if limited:
            self.write_limit(NOVA, ref, SEE, limited["people"], limited["groups"], why, cause=cause)
        else:
            self.take_limit_off(NOVA, ref, SEE, why, cause=cause)
        row["limited"] = limited

    def _offered_for(self, rt, ref: str, row: dict) -> list[str]:
        """The groups a view will be for once somebody takes the text a part offers for it; none: who may see it stays as it is."""
        groups = groups_of(row["text"])
        return [] if not is_view_type(rt) or groups == self._shipped_for(row) or groups_of(self.records.read(*ref.split("/", 1))) else groups

    def _take_shipped_limit(self, member: dict, rt, ref: str, now: dict) -> None:
        """Someone takes the text a part offers for a view: it is for the groups its file names, where those are others than it was made for. The limit is
        theirs to set, so they have to be on it. A file that names none takes no limit off."""
        if not (groups := self._offered_for(rt, ref, now)):
            return
        want = self.view_limit(groups)
        self.set_limit(member, ref, SEE, **want, why=f"From {self._ships_words(now['module'])}, version {now['version']}")
        now["limited"] = {"for": groups, **want}

    def _view_additions(self, part, pid: str) -> dict[str, dict]:
        tid = self.view_type()
        return {f"{tid}/{did}": rows_of(src, pid) for (kind, did), src in part.extensions.items() if kind == "view"} if tid else {}

    def _view_texts(self) -> list[tuple[str, str]]:
        """``[(id, text)]`` of every view there is, of the organization and of every space."""
        rows = self.db.records.find({"type": self.view_type(), "data.meta.deleted": None}, fields=["data"], sort=[("_id", ASC)]) if self.view_type() else []
        return [(r["data"]["id"], text_of(r["data"]["id"], r["data"])) for r in rows]

    def _rename_views(self, h, word, root: int) -> None:
        """Definitions of the organization go over to a module under new names (``nova/handover.py``; ``word`` says the new ones in a text): a
        view that names one says the new, and one that has a new name itself is made again under it, the old one put aside."""
        tid = self.view_type()

        def said(vid: str, data: dict | None) -> dict | None:
            return data and {**{k: v for k, v in data.items() if k not in FIELDS.values() and k != "sidebar"}, **data_of(word(text_of(vid, data)))}
        for ref in sorted({r["_id"] for r in self.db.records.find({"type": tid}, fields=["_id"])}
                          | {r["_id"] for r in self.db.shipped_records.find({"_id": {"$regex": f"^{tid}/"}}, fields=["_id"])}) if tid else ():
            vid, rt = ref.split("/", 1)[1], self.record_type(tid)
            new, rec, row = h.renamed.get(("view", vid)), self.records.read(tid, vid), self.db.shipped_records.get(ref)
            there = rec is not None and not self.is_gone(rec, rt)
            says = self._said_by_record(rt, rec) if there else {}
            after, as_shipped = said(vid, says), row is not None and row["content"] is not None and canonical(says) == canonical(but_groups(rt, row["content"]))
            if new and there:
                self.create_record(NOVA, tid, {**after, "id": new}, cause=root)
                why, limit = f"It is the view {new} now", ((self.db.records.get(ref) or {}).get("limits") or {}).get(SEE)
                if limit := limit or groups_of(rec) and self.view_limit(groups_of(rec)):   # (or it still says itself which groups it is for)
                    self.write_limit(NOVA, self.view_ref(new), SEE, limit["people"], limit["groups"], f"It was the view {vid}", cause=root)
                self.records.set_deleted(tid, vid, {"at": utcnow(), "by": NOVA["id"], "why": why})
                self._out_of_indexes(ref)
                self.track.append(NOVA, "record.deleted", ref, cause=root, data={"why": why, "version": rec["meta"]["versionId"]})
            elif new:
                h.retired.append(f"view {new}")
            elif there and canonical(after) != canonical(says):
                self.update_record(NOVA, ref, {**{k: None for k in says}, **after}, cause=root, comment="It says the new names of what it shows")
            if row is not None:
                now = {**row, "_id": self.view_ref(new or vid), "text": said(vid, row["text"]), "took": said(vid, row["took"]),
                       "content": self._said_by_record(rt, self.records.read(tid, new or vid)) if as_shipped and there else said(vid, row["content"])}
                self._note_shipped(row, now)
                if new and rec is not None:   # (one that never was a record keeps its row: it is what says it was retired)
                    self.db.shipped_records.delete({"_id": ref})

    def _views_say_types(self, pairs: dict[str, str]) -> None:
        """Record types a module renamed (``{old: new}``), said by the views where they stand now, by the rule every definition goes by
        (``type_handover.renamed_data``): wherever one stands as a whole word (a type, a condition, a search, what is added, a link, a
        picture's address), but not in words for people. (One that a search calls by its label is found by it: ``Hub.types_called``.)"""
        if not (tid := self.view_type()):
            return
        files = {field: k for k, field in FIELDS.items()}   # (a view's file says in ``title`` what its record says in ``name``)

        def said(data: dict | None) -> dict | None:
            return data and {k: renamed_data({files[k]: v}, pairs, {})[files[k]] if k in files else v for k, v in data.items()}
        for row in self.db.records.find({"type": tid}):
            data = said(row["data"])
            if data != row["data"]:
                self.db.records.replace({**row, "data": data, **self.records._indexed(data)})
                self.db.record_versions.set(f"{row['_id']}@{row['version']}", {"data": data})
        for row in self.db.shipped_records.find({"_id": {"$regex": f"^{tid}/"}}):
            self._note_shipped(row, {**row, **{k: said(row[k]) for k in ("text", "took", "content")},
                                     "added": {part: said(rows) for part, rows in (row["added"] or {}).items()}})
        self._defs_reset()

    # ------------------------------------------------------------------ those there were before
    def carry_views(self, cause: int | None = None) -> list[str]:
        """Once, at the first start after views became records (and when an older export is loaded): each view in force becomes a record with
        its id, its version's number and what it says. All of them or none. Nothing of the old rows is changed. A change that waited for approval is not
        applied: the view's page offers it (``waiting_view_changes``). Returns the ids carried over."""
        if self.db.get_setting(self.VIEWS_CARRIED) is not None or not self.pack or self._pack_in_force() is None or not self._view_type_ready():
            return []
        from .hub import HubError
        rows = self.db.view_versions.find({}, sort=[("view_id", ASC), ("version", ASC)])
        by_id: dict[str, list[dict]] = {}
        for r in rows:
            by_id.setdefault(r["view_id"], []).append(r)
        rt, files, out = self.record_type(self.view_type()), self._shipped_text(), []
        with self.db:
            for vid, held in by_id.items():
                row, ref = next((r for r in held if r["status"] == "active"), None), self.view_ref(vid)
                if row is not None:
                    try:
                        self._require_sealed("view", row)
                        data_of(row["source"])
                    except (HubError, ValueError) as exc:   # not as it was approved: it was shown to nobody before either (one a module ships is then made as its file says)
                        self.track.append(NOVA, "view.not_carried_over", ref, cause=cause, data={"version": row["version"], "why": str(exc)[:500]})
                        continue
                    rec = self.records.create(rt.id, {**data_of(row["source"]), "id": vid}, version=row["version"])
                    self._write_version(rt, rec, NOVA, None, comment="Carried over from the version in force", version=row["version"])
                    self.track.append(NOVA, "view.carried_over", ref, cause=cause, data={
                        "version": row["version"], "source_sha256": self._sha(row["source"]), "author": row.get("author"), "approved_by": row.get("approved_by")})
                    out.append(vid)
                if ref in files:
                    self._note_shipped(None, self._shipped_as_carried(ref, files[ref], held, row))
            waiting = {r["_id"]: "" for r in rows if r["status"] == "proposed"}
            for r in rows:
                if r["status"] == "proposed":
                    self._settle_approval(f"view:{r['view_id']}@{r['version']}")
            self.db.set_setting(self.VIEWS_CARRIED, {"at": utcnow(), "views": len(out), "waiting": waiting})
        return out

    VIEWS_AS_THEY_WERE = "organization.views_not_limited"

    def limit_views(self, cause: int | None = None) -> list[str]:
        """What a view's record says of the groups it is for becomes its limit, and the record says it no longer: at the first start with limits, and
        whenever an older export is loaded. No new version: the view says and shows what it did.

        Whoever could open each of these views before may after, and nobody else: that is looked at, for every member, before anything is kept. When one answer
        differs nothing is changed, the track says which, and the views go on saying it themselves (:meth:`view_refusal`). One that is being revised, and names
        other groups than the version people see, is left until it is in force; one that is signed as it stands, until its next version. Returns the ids of the views that got one."""
        tid = self.view_type()
        if not tid or not self.pack or self.db.get_setting(self.VIEWS_CARRIED) is None:
            return []
        from .hub import HubError
        try:
            with self.db:
                return self._views_limited(tid, cause)
        except _OthersOpenThem as exc:
            views, said, why = exc.args[0], exc.args[1], "Who may open these views would not be the same people"
        except HubError as exc:
            views, said, why = [], [], str(exc)
        last = self.db.events.find_one({"action": self.VIEWS_AS_THEY_WERE}, sort=[("seq", DESC)])
        if not last or (last["data"].get("differs"), last["data"].get("why")) != (said[:100], why):   # (not again at every start)
            self.track.append(NOVA, self.VIEWS_AS_THEY_WERE, f"organization:{(self.pack.organization or {}).get('id', self.pack.id)}", cause=cause,
                              data={"views": views, "differs": said[:100], "why": why})
        return []

    def _views_limited(self, tid: str, cause: int | None) -> list[str]:
        """The work of :meth:`limit_views`, in its transaction."""
        found = []
        for row in self.db.records.find({"type": tid, f"data.{GROUPS}": {"$exists": True}}, sort=[("_id", ASC)]):
            rec, seen = row["data"], self._view_in_force(row["data"]) or row["data"]
            if groups_of(rec) and groups_of(rec) == groups_of(seen) and not schema.ref_of(rec.get("space")) and not any(
                    s["current"] for s in self._signatures_of(row["_id"], rec)):   # (whom it is for is part of what they signed)
                found.append((SimpleNamespace(id=rec["id"], ref=row["_id"], space=None, roles=groups_of(rec), title=rec.get("name") or rec["id"]), seen["meta"].get("versionId")))
        if found:
            before = self._each_opens([v for v, _ in found])
            for v, version in found:
                self._view_goes_by_limit(v, version, cause)
            after = self._each_opens([SimpleNamespace(**{**vars(v), "roles": []}) for v, _ in found])
            if said := [f"{who}: {vid}" for who in sorted(before) for vid in sorted(before[who] ^ after[who])]:
                raise _OthersOpenThem([v.id for v, _ in found], said)
        for row in self.db.shipped_records.find({"_id": {"$regex": f"^{tid}/"}, f"content.{GROUPS}": {"$exists": True}}):
            rec, groups = self.records.read(*row["_id"].split("/", 1)), groups_of(row["content"])
            if groups_of(rec):
                continue   # (left as it was)
            want = self.view_limit(groups) if groups else None
            made = want if want and self._limited_to(row["_id"]) == _who_is_on(want) else {"people": [], "groups": []}   # (else somebody here said another)
            self._note_shipped(row, {**row, "content": but_groups(self.record_type(tid), row["content"]), "limited": {"for": groups, **made} if groups else None})
        return [v.id for v, _ in found]

    def _each_opens(self, views: list) -> dict[str, set[str]]:
        """The ids of those of these views that each member who can sign in may open."""
        out = {}
        for m in self.members():
            if m["status"] == "active":
                reach = self.reach(m)
                out[m["id"]] = {v.id for v in views if self.view_refusal(m, v, reach) is None}
        return out

    def _view_goes_by_limit(self, v, version: str | None, cause: int | None) -> None:
        """One view of :meth:`limit_views`: its limit, unless it has one already, and its groups out of its record, the version it stands at and the one in force."""
        if self._limited_to(v.ref) is None:
            self.write_limit(NOVA, v.ref, SEE, **self.view_limit(v.roles), why=f"The groups this view was for: {self.group_words(v.roles)}", cause=cause)
        rt, row = self.record_type(v.ref.partition("/")[0]), self.db.records.get(v.ref)
        data = but_groups(rt, row["data"])
        self.db.records.replace({**row, "data": data, **self.records._indexed(data)})
        for n in {str(row["version"]), str(version or row["version"])}:
            if old := self.db.record_versions.get(f"{v.ref}@{n}"):
                self.db.record_versions.set(old["_id"], {"data": but_groups(rt, old["data"])})

    def _shipped_as_carried(self, ref: str, w: dict, held: list[dict], row: dict | None) -> dict:
        """What ``shipped_records`` says of a view a module ships, from its older versions: it takes the module's next text if it was
        the module's own, and is offered it if it was changed here, or if the module's change still waited for approval."""
        mine = [r for r in held if (r.get("module") or "") == w["module"] and w["module"]]
        took = next((r for r in reversed(mine) if r["status"] in ("active", "retired")), None)
        refused = any(r["status"] not in ("active", "retired", "proposed") and canonical(data_of(r["source"])) == canonical(w["text"]) for r in mine)
        took_text = w["text"] if took is None or refused else data_of(remarks.dumps(definitions.own_data(took["source"])))
        now = {**self.SHIPPED_EMPTY, "_id": ref, "module": w["module"], "version": w["version"], "text": w["text"], "took": took_text}
        if row is None:
            return {**now, "took": w["text"], "content": {}}   # retired here: it stays so
        added = {p: rows for p, rows in w["added"].items() if rows and any(r.get(remarks.ADDED_BY) == p for r in data_of(row["source"]).get("widgets", []))}
        same = took is not None and took["_id"] == row["_id"] and not any(r["status"] == "proposed" for r in mine)
        return {**now, "added": added, "content": data_of(row["source"]) if same else None}

    def waiting_view_changes(self, vid: str | None = None) -> list[dict]:
        """The changes to views that waited for an approval when views became records, and that nobody has taken or dropped since:
        the old rows, oldest first."""
        left = (self.db.get_setting(self.VIEWS_CARRIED) or {}).get("waiting") or {}
        rows = [self.db.view_versions.get(k) for k, done in sorted(left.items()) if not done and (vid is None or k.rpartition("@")[0] == vid)]
        return [r for r in rows if r]

    def take_view_change(self, member: dict, vid: str, version: int, take: bool = True) -> dict | None:
        """Someone who may change the view puts a change that waited in force, or drops it (``take`` False)."""
        from .hub import Denied, NotFound
        row = next((r for r in self.waiting_view_changes(vid) if r["version"] == version), None)
        if row is None:
            raise NotFound(f"no change to the view {vid} waits as version {version}")
        now = self._view_row(vid)
        with self.db:
            if why := self.view_change_refusal(member, (now or {}).get("space"), "edit" if now else "create"):
                raise Denied(why)
            out = self.save_view(member, remarks.dumps(definitions.own_data(renamed_text(row["source"], self.type_renames(), {}))), f"The change that waited as version {version}") if take else None
            state = self.db.get_setting(self.VIEWS_CARRIED)
            self.db.set_setting(self.VIEWS_CARRIED, {**state, "waiting": {**state["waiting"], row["_id"]: "taken" if take else "dropped"}})
            if not take:
                self.track.append(member, "view.change_dropped", self.view_ref(vid), data={"version": version})
        return out


def view_in(hub, rec: dict) -> dict:
    """The column a view's row has beside it (``view_in``): its space, or for one of the whole organization :data:`EVERYONE`, or :data:`SOME` where it has a
    limit on who may see it. Nothing for any other record."""
    if rec.get("resourceType") != hub.view_type():
        return {}
    if space := schema.ref_of(rec.get("space")):
        return {"view_in": space}
    limited = hub.db.records.find_one({"_id": f"{rec['resourceType']}/{rec.get('id')}", "limits.see.at": {"$exists": True}}, fields=["_id"])
    return {"view_in": SOME if limited else EVERYONE}


def _who_is_on(limit: dict) -> tuple:
    return tuple(sorted(limit["people"])), tuple(sorted(limit["groups"]))
