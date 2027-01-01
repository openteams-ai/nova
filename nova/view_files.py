"""A view as a file, out and in (#554): the text a module or an overlay ships as ``views/<id>.json``, so one made in the browser can go
into either, and one from elsewhere can be read in as a new view, of a space or of the whole organization.

A file is of no one organization, so it can't point at a record or a person: those have other addresses and keys everywhere else, or
none. :func:`named` finds each place where a view's text does, and :meth:`ViewFilesMixin.view_file` and ``read_view`` refuse it with
that place said."""
from __future__ import annotations

import re

from . import defaults, definitions, expr, person_paths, pictures, query, remarks, schema
from .places_told import CONDITIONS
from .workflows import DefinitionError

MAX_BYTES = 256 * 1024
RECORD_PAGE = re.compile(r"/(records/[^/]+/[^/?#]+|team/[^/?#]+|[A-Za-z][A-Za-z0-9]{0,7}-[0-9]+)([/?#].*)?")   # a page of one record
ASKS = ("key", "place", "owned_by", "assignee", "reporter", "id")   # what every record may be asked by that only one organization's record answers


def named(hub, source: str) -> list[str]:
    """Each record or person a view's text names, in words with the place it does (``widget Due soon: where: it names 'WEB-1' ...``)."""
    doc, out = definitions.with_marked(source), []
    for i, w in enumerate(doc.get("widget") or [], 1):
        if isinstance(w, dict):
            _inside(hub, w, w.get("type"), f"widget {i if w.get('closed') else w.get('title') or i}", out)
    return list(dict.fromkeys(out))


def _inside(hub, part, rtype, at: str, out: list[str], key: str = "") -> None:
    if isinstance(part, list):
        for x in part:
            _inside(hub, x, rtype, at, out, key)
    elif isinstance(part, dict) and part.get("closed"):   # (``pictures.told``)
        out.append(f"{at}: it shows {pictures.NOT_OPEN}, which is one record here")
    elif isinstance(part, dict):
        for k, v in part.items():
            _inside(hub, v, part.get("type") or rtype, at, out, k)
    elif isinstance(part, str) and key == "href" and RECORD_PAGE.fullmatch(part):
        out.append(f"{at}: a link leads to {part!r}, the page of one record here")
    elif isinstance(part, str) and key == "picture":
        out.append(f"{at}: it shows the picture {part!r}, which is one record here")
    elif isinstance(part, str) and key == "query":
        try:
            q = query.parse(part)
        except query.QueryError:
            return   # said when the view is read
        kinds = [_kind_called(hub, t) for t, _ in q.types] or [None]
        out += [f"{at}: query: it names {x!r}, which is one record or person here" for rt in kinds for x in _said(hub, q.ast, rt, search=True)]
    elif isinstance(part, str) and key in CONDITIONS:
        try:
            node = expr.Parser(part).parse()
        except expr.ExprError:
            return   # said when the view is read
        out += [f"{at}: {key}: it names {x!r}, which is one record or person here" for x in _said(hub, node, hub.record_type(rtype) if isinstance(rtype, str) else None)]


def _kind_called(hub, text: str):
    low = text.lower()
    return next((rt for t, rt in hub.record_types().items() if low in (t.lower(), str(rt.label).lower(), str(rt.plural).lower())), None)


def _said(hub, node, rt, search: bool = False) -> list[str]:
    """The records and people a parsed condition over records of ``rt`` compares with. ``search``: it is a search's, which
    says a field by its name alone (``who``, not ``record.who``)."""
    if isinstance(node, list):
        return [x for n in node for x in _said(hub, n, rt, search)]
    if not isinstance(node, tuple) or not node:
        return []
    if node[0] == "folder":   # a search's "under" and "in folder"
        return [node[2]]
    if node[0] != "cmp":
        return [x for n in node[1:] for x in _said(hub, n, rt, search)]
    sym, a, b = node[1:]
    if a[0] == "lit":
        a, b = b, a
    words = [n[1].strip() for n in (b[1] if b[0] == "list" else [b]) if isinstance(n, tuple) and n[0] == "lit" and isinstance(n[1], str) and n[1].strip()]
    asks = sym == "under" or a[0] == "path" and _points(hub, rt, a[1] if search else a[1].partition(".")[2])
    return [x for x in words if asks or _is_one(hub, x)] + _said(hub, a, rt, search)


def _points(hub, rt, path: str) -> bool:
    """Whether what a condition reads holds a record or a person."""
    head, _, rest = path.partition(".")
    if rest and (head in person_paths.BY_NAME if rt is None else person_paths.person_field(rt, head)):   # what the record Nova keeps of that person says
        members = person_paths.members_type(hub.record_type)
        return rest in ("name", "email", "phone") or members is not None and _points(hub, members, rest)
    f = next((f for f in rt.fields if path in (f["name"], f["path"])), None) if rt is not None else None
    return f["type"] in ("reference", "member") if f is not None else path in ASKS


def _is_one(hub, text: str) -> bool:
    """Whether a text is the address or the key of a record, whatever it is compared with."""
    from .hub import KEY_TEXT
    if schema.REF_TEXT.fullmatch(text):
        return hub.record_type_for_reading(text.partition("/")[0]) is not None
    m = KEY_TEXT.fullmatch(text)
    return m is not None and m.group(1).upper() in {rt.key for rt in hub.record_types().values() if rt.key}


class ViewFilesMixin:
    def view_file(self, member: dict, vid: str) -> str:
        """The text of a view as a file a module or an overlay may ship: its own, without what a module's file adds to it."""
        from .hub import Denied, Invalid, NotFound
        v = self.view(vid)
        if v is None or self.view_out_of_sight(member, v):
            raise NotFound(f"there is no view {vid}")
        if why := self.view_refusal(member, v):
            raise Denied(why)
        doc = definitions.own_data(self.view_told(member, vid, v.source))
        if v.ref and not v.space and (on := self._limited_to(v.ref)):   # its limit, as a file says it: by the groups, but for the policy owners', who are on it anyway
            people, groups = on
            own = self.view_limit([])
            if set(people) - set(own["people"]):
                raise Invalid("this view can't be saved as a file: some people are on its limit by name, and a file names groups only", [
                    "Limit it to groups first, on the view's page under “Who may see this…”"])
            doc = {**{k: x for k, x in doc.items() if k != "widget"}, "roles": sorted(set(groups) - set(own["groups"])) or sorted(groups), "widget": doc.get("widget")}
        if at := defaults.layout_of(vid):   # one of the tabs a space has from the start: its id is of that space alone
            doc["id"] = at[0]
        text = remarks.dumps(doc)
        if bad := named(self, text):
            raise Invalid("this view can't be saved as a file: it names what only this organization has. Change these first", bad)
        return text

    def view_from_file(self, text: str, did: str | None = None) -> str:
        """The text of a view's file as this organization would keep it, kept nowhere: refused where it names what only another
        organization has. ``did``: the view it becomes a new version of; else it is a new view, with another id where its own is taken."""
        from .hub import Invalid
        if len(text.encode("utf-8", "replace")) > MAX_BYTES:
            raise Invalid(f"the file is too large for a view (over {MAX_BYTES // 1024} KB)")
        try:
            doc = definitions.own_data(text)
        except (DefinitionError, ValueError, TypeError, AttributeError) as exc:
            raise Invalid("the file could not be read as a view", getattr(exc, "problems", None) or [str(exc)]) from None
        if not isinstance(doc, dict):
            raise Invalid("the file could not be read as a view", ["a view's file is one JSON object"])
        if bad := named(self, text):
            raise Invalid("the file names records or people of the organization it was made in. Change these first", bad)
        said = str(doc.get("id") or doc.get("title") or "view")
        if did is None:
            said = str(doc.get("title") or "view") if defaults.layout_of(said) else said
            return remarks.dumps({**doc, "id": self.free_view_id(said)})
        if said != did and said != (defaults.layout_of(did) or (None,))[0]:
            raise Invalid(f"this is the view {did}, and the file is the view {said}: a view keeps its id")
        return remarks.dumps({**doc, "id": did})

    def read_view(self, member: dict, text: str, *, space: str | None = None, name: str = "") -> dict:
        """A view's file read in as a new view, of ``space`` or of the whole organization, with the checks every view has. One whose id is
        taken gets another."""
        return self.save_view(member, self.view_from_file(text), f"Read from the file {name}" if name else "Read from a file", space=space)
