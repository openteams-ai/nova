"""What a module may add to the web server, to a record's page and to the install's checks, from its pack.py.

Seven tables, each read at load (``read_*``, checked in words) and merged into the organization with the module's other
code (``nova/pack.py`` ``CODE_TABLES``):

``ROUTES``  ``{"<module>.<name>": spec}``, an address the module answers. Three kinds:

* ``"own"``: a path prefix with an access of its own (a token in the address, say), so Nova asks no one to sign in:
  ``{"kind": "own", "prefix": "/x/", "handle": fn(app, method, raw_path, headers, body) -> (status, headers, body)}``.
* ``"pass"``: a prefix whose requests are handed to ``handle(handler)`` as they come off the socket, which may take
  over the connection (a websocket): ``{"kind": "pass", "prefix": "/y/" | ["/y/", "/z/"], "handle": fn(handler),
  "wants": fn(path) -> bool (default: the path starts with a prefix)}``. ``handler.app`` is the web server's application, for one
  that asks who is signed in (``App.authenticate``).
* ``"record"``: a segment under a record, ``/records/<type>/<id>/<segment>/<rest>``, with the person signed in as for
  any page: ``{"kind": "record", "segment": "s", "handle": fn(app, req, rtype, rid, rest), "methods": ["GET"]}``.

``"own"`` and ``"pass"`` may say ``"side": true``: they are also served on the extra addresses ``nova serve --route-host``
names (and nothing else is). A prefix is a first path segment that is none of the core's own (``pack.TOP_SEGMENTS``)
nor a subject's path of the organization's, a segment none of ``schema.RESERVED_SEGMENTS`` nor a part type's slug, and no
two parts claim the same one. A ``record`` route is asked only for a person who may read the record: the core checks
before the handler runs. These tables belong to a module or a connector (an organization is an overlay, which
has no pack.py, and its scripts/ are not read for them), and
no id starts with ``core.``, which is no module's. Routes are looked up for each request, because modules are installed and taken out
while Nova runs.

``VIEWERS``  ``{"<module>.<name>": spec}``, how a kind of file is shown in a record's page: ``"extensions"`` (each
claimed by one viewer), ``"embed"(app, rec, attachment) -> frame address or ""``, and optionally ``"ways"(app, rec, attachment) ->
{"edit" | "comment" | "read": address}`` (the page of its own it opens in, by what the reader may do there: the record's page
names the first of them they have, "Edit document", "Comment in the document" or "Read full screen", at its top, and the others
beside the file), ``"buttons"(app, rec, attachment) -> html`` (said beside the file's name), ``"refused"(app, rec, attachment) -> html``, ``"without"`` (words for a file the viewer cannot
show now), ``"revision"(app, base, field, attachment, version) -> (link, frame address) or None`` (a released
revision, read only), ``"extension"(name, content_type) -> extension`` (when the name does not say it), ``"shown"`` (the extensions
among ``extensions`` it frames in the page, default all of them: the others only get its ``buttons``),
``"commit"(hub, member, ref)`` (asked before a record moves: save what an open copy holds) and ``"edited_by"`` (the
words a version it makes opens its comment with, or a function giving them).

``EDITING``  ``{"<module>.<name>": spec}``, who edits office files here: what a part that is an editor declares. Each part
registers one entry at most, with all of these; without one, nothing in Nova edits a file, and each place below says so or is
not shown. Which endings it opens, and the piece of page that shows a file, are the same part's ``VIEWERS``. Two parts that
edit may open the same ending: the organization's ``file_editor`` setting says which of them does, and until it is set the
one installed first (:func:`editors`). Five functions may be left out: ``"open"(hub, ref, field, blob)`` (whether somebody has the file open: nothing an action does replaces it
then), ``"converter"(hub) -> str`` (where its server converts files, as this hub reaches it, "" for none: filling templates and
reading office files use it, ``nova/integrations/convert.py``), ``"save"(hub, ref)`` (before something else writes a
record's file, or every file with no ``ref``: what people have typed in an open copy is made a version), ``"let_go"(hub, member)`` (the editor is taken out,
or takes another's place: every open copy is saved and its session ended) and ``"found"(hub) -> (bool, words)`` (whether its
server answers, for its page).

* ``"host"(hub) -> object or None``: what the rest of the entry works on, kept as ``hub.editor`` in the processes that serve
  pages or run agents (:func:`open_editor`); None where it is not set up, and ``"without"`` (words; it may be left
  out) then says so to an agent asked for an edit.
* ``"events"``: ``{"<event>": "what somebody did"}``, how an activity feed says the events that it writes on the track, after the name of
  whoever did it ("wrote in the document"). It may be left out.
* An agent's edit (the ``edit_file`` tool, ``sources.MENTION_EDIT_TOOL``): ``"refusal"(hub, mention_id) -> "" or why`` it may not
  edit for this mention, asked quietly; ``"check_plan"(args) -> steps``, or ``Invalid`` in words; ``"edit"(hub, mention_id,
  steps) -> {"refused": why} or {"saved": bool, "applied": count, "report": words}``.
* ``"file_of"(hub, mention, record, type_id) -> (field name, attachment)``: the file the workflow action ``agent_edit`` is about, or a
  ``HubError`` in words. The action is offered only where there is an entry.
* A comment inside a file: ``"threads"(data, name, content_type) -> [{"key", "resolved", "comments"}]``, each comment ``{"key", "author",
  "date", "text", "passage"}``, the first of the thread first; ``"reply"(hub, agent, mention, words) -> {"where": "file" | "live" |
  "held" | "record", "id", "why"}``, ``record`` when it could not be written there and is said on the record instead. The write
  of an agent with internet access is let through (``Hub.web_file_reply``) only while ``hub.mentions_now.file_reply`` holds
  ``{"agent", "ref", "blob"}``, which ``reply`` sets around that write alone.
* Blank files: ``"blanks"``, ``{extension: (label, the same in a sentence)}``, the kinds the organization ticks (``Hub.blank_kinds``);
  ``"offered"(app, field) -> [(extension, label)]`` in a field now; ``"make_blank"(app, member, type_id, extension, name) ->
  attachment``; ``"page"(type_id, id, field, blob) -> address`` it opens at; ``"new_html"(app, type, record, fields) -> html``, the
  record page's own box for a new one.

``SELFCHECKS``  ``{"name": fn(ctx)}``, run by ``nova selfcheck`` as its own are. Only in Tapas mode, where the running
server says which modules it runs (``/api/selfcheck``): a plain ``nova selfcheck`` runs the core's checks alone.

``ENV``  ``{"NOVA_NAME": words}``, an environment variable the module reads, listed in ``nova --help``.

``AGENT_READS``  ``{"<module>.<name>": fn(hub, record, file, data) -> None or {sheet: {row number: {column number: words}}}}``,
the files agents are given only in part, whatever they search or read them with (``nova/agent_reads.py``, which gives the
arguments and the answer).

``FILE_FIELDS``  ``{"<module>.<name>": fn(data, extension) -> None or [{"key", "title", "state"}]}``, the fields to fill in of an
office file, for ``nova.fields`` (``nova/asks.py``): ``state`` is filled, empty, guidance or marked. None for a kind it does not read.

``FILE_ANSWERS``  ``{"<module>.<name>": fn(hub, ref, keys) -> {key: "person" or "agent"}}``, who answers each of those fields of the file of
the record ``ref``, where something says (``by`` of ``nova.fields``).

``FILE_FILL``  ``{"<module>.<name>": {"fields": fn(hub, member, ref), "fill": fn(hub, member, ref, values, write)}}``, a record's file fields
through a person's chat (``read_page`` what ``fields``, ``do_it`` ``record.fill_fields``). ``fields``: each field as ``member`` may see it
(``tag``, ``title``, ``kind``, ``state``, ``asks``, ``value``), None for a record it does not read. ``fill``: ``{tag: words}`` into them,
refused as the page is, ``{"changes": [{"tag", "title", "was", "now"}]}``; without ``write`` nothing is written. ``member`` is the person
as their chat holds them: ``fill`` writes as them.

The core has no entry of its own in any of them: where no part gives one, its addresses are not there, a file is a box to
download, nothing edits a file, and an agent reads all of a file it may read. An office editor is a connector's."""

from __future__ import annotations

import logging
import re
from collections import Counter
from typing import Callable

from . import remarks, schema

log = logging.getLogger(__name__)

KINDS = ("own", "pass", "record")
_PREFIX = re.compile(r"/[a-z0-9][a-z0-9._-]*/\Z")
_SEGMENT = re.compile(r"[a-z][a-z0-9-]*\Z")
_EXT = re.compile(r"[a-z0-9]{1,10}\Z")
_ID = re.compile(r"[a-z0-9][a-z0-9-]*\.[a-z0-9][a-z0-9-]*\Z")
_ENV = re.compile(r"NOVA_[A-Z0-9_]+\Z")


# the converter's own settings are the core's: it reads office files whether or not a part edits them (nova/integrations/convert.py)
CORE_ENV = {
    "NOVA_COLLABORA_CONVERT_URL": "Collabora as the hub reaches it, to read office files for agents (no editing buttons)",
}
NO_EDITING: dict = {}


def routes(pack) -> dict:
    """The routes of the organization's modules, by id."""
    return dict(getattr(pack, "routes", None) or {})   # a copy: a module may come or go while a request looks


def viewers(pack) -> dict:
    return dict(getattr(pack, "viewers", None) or {})


def viewer_parts(pack) -> list[str]:
    """The ids of the parts that show files here: those a screen's ``<part>.viewer`` widget can name."""
    return sorted({part_of(key) for key in viewers(pack)})


def part_of(key: str) -> str:
    """The id of the part an entry of one of these tables is (``<part>.<name>``)."""
    return key.partition(".")[0]


def _rank(pack):
    """Sorts entries by their parts: the one the organization chose first, then as they were installed, else as merged."""
    prefs = getattr(pack, "editor_prefs", None)
    chosen, order = prefs() if prefs else ("", [])
    at = {p: i for i, p in enumerate(order)}
    return lambda key: (part_of(key) != chosen, at.get(part_of(key), len(at)))


def editors(pack) -> list[tuple[str, dict]]:
    """``(id, entry)`` of every ``EDITING`` entry, the one in use first."""
    rank = _rank(pack)
    return sorted(dict(getattr(pack, "editing", None) or {}).items(), key=lambda kv: rank(kv[0]))


def editing(pack) -> dict:
    """The entry that edits office files here (:func:`editors`): ``NO_EDITING`` (empty) where there is none."""
    got = editors(pack)
    return got[0][1] if got else NO_EDITING


def editing_for(pack, name: str, content_type: str = "") -> dict:
    """The entry of the part that shows a file of this name (:func:`viewer_for`), else :func:`editing`."""
    found = _viewer_entry(pack, name, content_type)
    if found is not None:
        for key, spec in editors(pack):
            if part_of(key) == part_of(found[0]):
                return spec
    return editing(pack)


def open_editor(hub) -> None:
    """``hub.editor``, for a process that serves pages or runs agents: what edits office files here, None where nothing does or
    it is not set up. A ``host`` that fails costs the editor alone (logged); one that ends Nova (``SystemExit``: settings that
    cannot be right) does so at the start."""
    _prefer(hub)
    hub.editor_of, hub.editor, hub.other_editors = editing(hub.pack), None, {}
    hub.editor_settings = _settings_of(hub.pack, hub.editor_of)
    try:
        hub.editor = hub.editor_of["host"](hub) if hub.editor_of else None
    except Exception:  # noqa: BLE001 - a module's code
        log.exception("what edits office files here could not be opened")


def _prefer(hub) -> None:
    """The organization as it runs is told which editor it chose and in which order its parts were installed, read when asked."""
    if hub.pack is None:   # (none installed yet)
        return
    hub.pack.editor_prefs = lambda: (str(hub.organization.get("file_editor") or ""), hub.installed_modules())


def editor_follows(hub) -> None:
    """The modules of a hub that has opened its editor may have changed: another is opened when what edits office files came,
    went or was upgraded. Nothing it does ends a Nova that runs."""
    if hub.editor_of is None:
        return
    _prefer(hub)   # (an organization opened anew has not been told yet)
    if hub.editor_of is editing(hub.pack) and hub.editor_settings == _settings_of(hub.pack, hub.editor_of):
        return
    try:
        open_editor(hub)
    except SystemExit as exc:
        log.error("what edits office files here could not be opened: %s", exc)


def _settings_of(pack, entry: dict):
    """What the browser gave the part of ``entry`` (a connector's settings): an editor opened before they changed is not it."""
    for key, spec in editors(pack):
        if spec is entry:
            return dict((getattr(pack, "connector_settings", None) or {}).get(part_of(key)) or {})
    return None


def host_of(hub, key: str):
    """What the entry ``key`` of ``EDITING`` works on: ``hub.editor`` for the one in use, and for another (one that opens
    endings of its own, or a page of its own somebody has open) one opened when first asked for."""
    spec = (getattr(hub.pack, "editing", None) or {}).get(key)
    if spec is None:
        return None
    if hub.editor_of is None or hub.editor_of is spec:
        return hub.editor
    if key not in hub.other_editors:
        hub.other_editors[key] = ask(spec, "host", None, hub)
    return hub.other_editors[key]


def save_open(hub, ref: str | None = None) -> None:
    """Before something else writes a record's file (``ref``; None: before an editor is changed, every file): each editor saves what an open
    copy holds. Never fails."""
    for _, spec in editors(hub.pack):
        ask(spec, "save", None, hub, ref)


def converter_address(hub) -> str:
    """Where files are converted, as what edits here says: the one in use first, then another that can."""
    if not getattr(hub.pack, "editing", None):   # (nothing is read where nothing edits)
        return ""
    for _, spec in editors(hub.pack):
        if got := ask(spec, "converter", "", hub, kind=str):
            return got
    return ""


def held_open(hub, ref: str, field: str, blob: str) -> bool:
    """Whether somebody has this file open in an editor, for what would replace it (``nova/asks.py``). An editor that fails fails the write with it;
    one with no ``open`` is asked what it holds unsaved."""
    for _, spec in editors(hub.pack):
        if (fn := spec.get("open") or spec.get("working")) and fn(hub, ref, field, blob):
            return True
    return False


def working_copy(hub, ref: str, field: str, blob: str) -> bytes | None:
    """What an open copy of this file holds that is not a version yet, for a read that writes nothing: None where no editor holds any."""
    for _, spec in editors(hub.pack):
        if (got := ask(spec, "working", None, hub, ref, field, blob)) is not None:
            return got
    return None


def let_go(hub, member: dict, part: str) -> None:
    """The editor of ``part`` goes: what it has open is saved and its sessions ended. A failure stops the change that asked."""
    for key, spec in editors(hub.pack):
        if part_of(key) == part and spec.get("let_go"):
            spec["let_go"](hub, member)


def not_edited(pack) -> str:
    """Why no file is edited here, in words: nothing here edits one, or what does is not set up."""
    return editing(pack).get("without") or "documents are not edited here"


def blank_kinds(pack) -> dict[str, tuple[str, str]]:
    """The kinds of blank file that can be made here: extension -> (label, the same in a sentence)."""
    return editing(pack).get("blanks") or {}


def env_help(parts) -> dict:
    """Every environment variable listed in ``nova --help``: the core's converter's and those ``parts`` (modules) name."""
    out = dict(CORE_ENV)
    for p in parts:
        out.update(getattr(p, "env", None) or {})
    return dict(sorted(out.items()))


# --------------------------------------------------------------------------------------------------------- lookups
def _prefixes(spec: dict) -> list[str]:
    p = spec.get("prefix") or spec.get("prefixes") or []
    return [p] if isinstance(p, str) else list(p)


def own_route(pack, path: str) -> dict | None:
    """The ``"own"`` route whose prefix the path is under."""
    for spec in routes(pack).values():
        if spec.get("kind") == "own" and any(path.startswith(p) for p in _prefixes(spec)):
            return spec
    return None


def pass_route(pack, path: str) -> dict | None:
    """The ``"pass"`` route that wants this path. ``wants`` only narrows what is under the route's prefixes (or is a
    prefix without its last slash): a route takes nothing it did not declare, so the clash checks hold."""
    for spec in routes(pack).values():
        if spec.get("kind") != "pass":
            continue
        want = spec.get("wants")
        prefixes = _prefixes(spec)
        if any(path.startswith(p) for p in prefixes) or (want and path + "/" in prefixes):
            if not want or want(path):
                return spec
    return None


def on_side(pack, path: str) -> bool:
    """Whether the extra listeners (``--route-host``) serve this path: only a route that says ``side``."""
    spec = own_route(pack, path) or pass_route(pack, path)
    return bool(spec and spec.get("side"))


def record_routes(pack, path: str):
    """``(method, spec, (rtype, rid, rest))`` for each record route the path is under: what the dispatcher tries after the
    core's own."""
    m = re.fullmatch(r"/records/([A-Za-z]\w*)/([\w.-]+)/([a-z][a-z0-9-]*)(?:/(.*?))?/?", path)
    if not m:
        return
    for spec in routes(pack).values():
        if spec.get("kind") == "record" and spec["segment"] == m.group(3):
            for method in spec.get("methods") or ["GET"]:
                yield method, spec, (m.group(1), m.group(2), m.group(4) or "")


def _viewer_entry(pack, name: str, content_type: str, part: str = "") -> tuple[str, dict, str] | None:
    found = []
    for key, spec in viewers(pack).items():
        if part and part_of(key) != part:
            continue
        ext = ask(spec, "extension", "", name, content_type, kind=str) if spec.get("extension") else _suffix(name)
        if ext and ext in spec["extensions"]:
            found.append((key, spec, ext))
    if len(found) > 1:
        rank = _rank(pack)
        found.sort(key=lambda f: rank(f[0]))
    return found[0] if found else None


def viewer_for(pack, name: str, content_type: str = "", part: str = "") -> tuple[dict, str] | None:
    """``(viewer, extension)`` for the viewer that shows a file of this name and content type, else None. ``part``: that part's
    viewer and no other's."""
    found = _viewer_entry(pack, name, content_type, part)
    return (found[1], found[2]) if found else None


def ask(viewer: dict, name: str, default, *args, kind=None):
    """What a viewer's function (or one of ``EDITING``'s) says, for a record's page: one the viewer has not, one that raises or one that answers
    something else than ``kind`` gives ``default`` (logged), so that a module's bug costs its frame or button and never
    the page. Not for ``commit``, whose refusal is meant to stop a move."""
    fn = viewer.get(name)
    if not fn:
        return default
    try:
        got = fn(*args)
    except Exception:  # noqa: BLE001 - a module's code
        log.exception("a module's %s failed", name)
        return default
    if kind is not None and not isinstance(got, kind):
        if got is not None:
            log.error("a module's %s answered %s", name, type(got).__name__)
        return default
    return got


def _suffix(name: str) -> str:
    return (name or "").rsplit(".", 1)[-1].lower() if "." in (name or "") else ""


def edited_by(pack) -> list[str]:
    """The opening words of the comment on a version a viewer makes of an open copy."""
    out = []
    for spec in viewers(pack).values():
        v = spec.get("edited_by")
        v = ask(spec, "edited_by", "", kind=str) if callable(v) else v
        if v:
            out.append(v)
    return out


def commits(pack) -> list[Callable]:
    return [spec["commit"] for spec in viewers(pack).values() if spec.get("commit")]


# ----------------------------------------------------------------------------------------------------- reading
def _id_of(key, module: str | None, table: str, where: str) -> str:
    if not isinstance(key, str) or not _ID.match(key):
        raise ValueError(f"{where}: {table}: {key!r} is not an id like \"<module>.<name>\" (lower-case letters, digits "
                         f"and dashes, one dot)")
    if key.startswith("core."):
        raise ValueError(f"{where}: {table}: {key!r}: ids that start with core. are no module's")
    if module and not key.startswith(module + "."):
        raise ValueError(f"{where}: {table}: {key!r} must start with the module's id and a dot ({module}.)")
    return key


def _need_fn(spec: dict, name: str, what: str, where: str, key: str, table: str, required: bool = True) -> None:
    if spec.get(name) is None and not required:
        return
    if not callable(spec.get(name)):
        raise ValueError(f"{where}: {table} {key}: {name} is a function {what}")


def read_routes(table, module: str | None, where: str, top: frozenset | set) -> dict:
    """``ROUTES`` of a pack.py, checked in words (the kinds are in this file's words)."""
    if not isinstance(table, dict):
        raise ValueError(f"{where}: ROUTES is a table of \"<module>.<name>\" = {{\"kind\": \"own\" | \"pass\" | "
                         f"\"record\", ...}}")
    out = {}
    for key, spec in table.items():
        _id_of(key, module, "ROUTES", where)
        spec = spec if isinstance(spec, dict) else {}
        kind = spec.get("kind")
        if kind not in KINDS:
            raise ValueError(f"{where}: ROUTES {key}: kind is one of {', '.join(KINDS)}")
        side = spec.get("side", False)
        if not isinstance(side, bool) or (side and kind == "record"):
            raise ValueError(f"{where}: ROUTES {key}: side is true or false, and a record route is never on a side address")
        if kind == "record":
            if not isinstance(spec.get("segment"), str) or not _SEGMENT.match(spec["segment"]):
                raise ValueError(f"{where}: ROUTES {key}: segment is one word, lower-case letters, digits and dashes "
                                 f"(/records/<type>/<id>/<segment>)")
            if spec["segment"] in schema.RESERVED_SEGMENTS:
                raise ValueError(f"{where}: ROUTES {key}: /records/<type>/<id>/{spec['segment']} is an address of the "
                                 f"hub's own; give it another segment")
            _need_fn(spec, "handle", "fn(app, req, rtype, rid, rest)", where, key, "ROUTES")
            methods = spec.get("methods") or ["GET"]
            if not isinstance(methods, (list, tuple)) or not set(methods) <= {"GET", "POST"}:
                raise ValueError(f"{where}: ROUTES {key}: methods is GET and/or POST")
            out[key] = {"kind": kind, "segment": spec["segment"], "handle": spec["handle"], "methods": list(methods)}
            continue
        prefixes = _prefixes(spec)
        if not prefixes or not all(isinstance(p, str) and _PREFIX.match(p) for p in prefixes):
            raise ValueError(f"{where}: ROUTES {key}: prefix is an address like /name/ (lower-case, between two slashes)")
        for p in prefixes:
            if p.split("/")[1] in top:
                raise ValueError(f"{where}: ROUTES {key}: /{p.split('/')[1]} is an address of the hub's own; give it "
                                 f"another prefix")
        _need_fn(spec, "handle", "fn(app, method, raw_path, headers, body)" if kind == "own" else "fn(handler)", where,
                 key, "ROUTES")
        _need_fn(spec, "wants", "fn(path)", where, key, "ROUTES", required=False)
        out[key] = {"kind": kind, "prefix": prefixes, "handle": spec["handle"], "side": side,
                    **({"wants": spec["wants"]} if spec.get("wants") else {})}
    return out


def read_viewers(table, module: str | None, where: str) -> dict:
    """``VIEWERS`` of a pack.py, checked in words."""
    if not isinstance(table, dict):
        raise ValueError(f"{where}: VIEWERS is a table of \"<module>.<name>\" = {{\"extensions\": [...], \"embed\": fn}}")
    out = {}
    for key, spec in table.items():
        _id_of(key, module, "VIEWERS", where)
        spec = spec if isinstance(spec, dict) else {}
        exts = spec.get("extensions")
        if not isinstance(exts, (list, tuple)) or not exts or not all(isinstance(x, str) and _EXT.match(x) for x in exts):
            raise ValueError(f"{where}: VIEWERS {key}: extensions is a list of file extensions, lower case, no dot")
        _need_fn(spec, "embed", "fn(app, record, attachment) giving the address of its frame, or \"\"", where, key, "VIEWERS")
        for name, what in (("ways", 'fn(app, record, attachment) giving {"edit", "comment" or "read": address}'),
                           ("buttons", "fn(app, record, attachment) giving html"),
                           ("refused", "fn(app, record, attachment) giving html"),
                           ("revision", "fn(app, base, field, attachment, version) giving (link, frame) or None"),
                           ("extension", "fn(name, content_type) giving an extension"),
                           ("commit", "fn(hub, member, ref)")):
            _need_fn(spec, name, what, where, key, "VIEWERS", required=False)
        for name in ("without", "edited_by"):
            v = spec.get(name)
            if v is not None and not (isinstance(v, str) or (name == "edited_by" and callable(v))):
                raise ValueError(f"{where}: VIEWERS {key}: {name} is words")
        out[key] = {k: v for k, v in spec.items() if k in {"extensions", "embed", "ways", "buttons", "refused", "revision",
                                                           "extension", "commit", "without", "edited_by", "shown"}}
        out[key]["extensions"] = list(exts)
        if "shown" in out[key] and not set(out[key]["shown"]) <= set(exts):
            raise ValueError(f"{where}: VIEWERS {key}: shown lists some of its extensions")
    return out


_EDITING_FNS = {"host": "fn(hub) giving what edits files here, or None", "refusal": "fn(hub, mention_id) giving \"\" or why",
                "check_plan": "fn(args) giving the steps", "edit": "fn(hub, mention_id, steps)",
                "file_of": "fn(hub, mention, record, type_id) giving (field, attachment)",
                "threads": "fn(data, name, content_type)", "reply": "fn(hub, agent, mention, words)",
                "offered": "fn(app, field) giving [(extension, label)]",
                "make_blank": "fn(app, member, type_id, extension, name) giving an attachment",
                "page": "fn(type_id, id, field, blob) giving an address",
                "new_html": "fn(app, type, record, fields) giving html"}


_EDITING_MAY = {"working": "fn(hub, ref, field, blob) giving bytes or None", "open": "fn(hub, ref, field, blob) giving whether somebody has it open", "save": "fn(hub, ref)", "let_go": "fn(hub, member)", "found": "fn(hub) giving (found, words)", "pages": "fn(data, name) giving how many pages, or None", "converter": "fn(hub) -> where its server converts files, or ''"}


def read_editing(table, module: str | None, where: str) -> dict:
    """``EDITING`` of a pack.py, checked in words: one entry at most, with every function."""
    if not isinstance(table, dict) or len(table) > 1:
        raise ValueError(f"{where}: EDITING is a table of one entry, \"<module>.<name>\" = {{\"host\": fn, ...}}")
    out = {}
    for key, spec in table.items():
        _id_of(key, module, "EDITING", where)
        spec = spec if isinstance(spec, dict) else {}
        for name, what in _EDITING_FNS.items():
            _need_fn(spec, name, what, where, key, "EDITING")
        blanks = spec.get("blanks")
        if not isinstance(blanks, dict) or not all(
                isinstance(x, str) and _EXT.match(x) and isinstance(v, (list, tuple)) and len(v) == 2
                and all(isinstance(w, str) and w.strip() for w in v) for x, v in blanks.items()):
            raise ValueError(f"{where}: EDITING {key}: blanks is a table of a file extension (lower case, no dot) = (its "
                             f"label, the same in a sentence)")
        if not isinstance(spec.get("without", ""), str):
            raise ValueError(f"{where}: EDITING {key}: without is words")
        for name, what in _EDITING_MAY.items():
            _need_fn(spec, name, what, where, key, "EDITING", required=False)
        events = spec.get("events", {})
        if not isinstance(events, dict) or not all(isinstance(x, str) and isinstance(w, str) and w.strip() for x, w in events.items()):
            raise ValueError(f"{where}: EDITING {key}: events is a table of an event = what somebody did, in words")
        out[key] = {k: v for k, v in spec.items() if k in {*_EDITING_FNS, *_EDITING_MAY, "blanks", "without", "events"}}
    return out


def read_agent_reads(table, module: str | None, where: str) -> dict:
    """``AGENT_READS`` of a pack.py, checked in words."""
    if not isinstance(table, dict):
        raise ValueError(f"{where}: AGENT_READS is a table of \"<module>.<name>\" = fn(hub, record, file, data)")
    for key, fn in table.items():
        _id_of(key, module, "AGENT_READS", where)
        if not callable(fn):
            raise ValueError(f"{where}: AGENT_READS {key}: a function fn(hub, record, file, data) giving None, or the sheets of the "
                             f"file agents are given in part")
    return dict(table)


def pages_of(hub, data: bytes, name: str) -> int | None:
    """How many pages the file comes to, as what edits office files here lays it out; None where nothing does, or it can't say."""
    count = editing(hub.pack).get("pages")
    try:
        return count(data, name) if count else None
    except Exception as exc:  # noqa: BLE001 - a part that fails costs the count alone
        log.warning("the pages of a file were not counted: %s", type(exc).__name__)
        return None


_FILE_FILL_FNS = {"fields": "fn(hub, member, ref) giving each field of the record's file, or None",
                  "fill": "fn(hub, member, ref, values, write) giving what changes"}


def read_file_fill(table, module: str | None, where: str) -> dict:
    """``FILE_FILL`` of a pack.py, checked in words."""
    if not isinstance(table, dict):
        raise ValueError(f"{where}: FILE_FILL is a table of \"<module>.<name>\" = {{\"fields\": fn, \"fill\": fn}}")
    for key, spec in table.items():
        _id_of(key, module, "FILE_FILL", where)
        for name, what in _FILE_FILL_FNS.items():
            _need_fn(spec if isinstance(spec, dict) else {}, name, what, where, key, "FILE_FILL")
    return dict(table)


def file_fields_told(hub, member: dict, ref: str) -> list[dict] | None:
    """The fields of the record's file as ``member`` is told them, by whichever part reads such a record's; None where none does."""
    for spec in (getattr(hub.pack, "file_fill", None) or {}).values():
        if (got := spec["fields"](hub, member, ref)) is not None:
            return got
    return None


def fill_file_fields(hub, member: dict, ref: str, values, write: bool) -> dict:
    """``values`` into the fields of the record's file, by the part that reads them (``file_fields_told``, asked first)."""
    for spec in (getattr(hub.pack, "file_fill", None) or {}).values():
        if spec["fields"](hub, member, ref) is not None:
            return spec["fill"](hub, member, ref, values, write)
    from .hub import NotFound
    raise NotFound("it has no file with fields to fill in")


def read_file_fields(table, module: str | None, where: str) -> dict:
    """``FILE_FIELDS`` of a pack.py, checked in words."""
    if not isinstance(table, dict):
        raise ValueError(f"{where}: FILE_FIELDS is a table of \"<module>.<name>\" = fn(data, extension)")
    for key, fn in table.items():
        _id_of(key, module, "FILE_FIELDS", where)
        if not callable(fn):
            raise ValueError(f"{where}: FILE_FIELDS {key}: a function fn(data, extension) giving [{{\"key\", \"title\", \"state\"}}], or None")
    return dict(table)


def fields_of(hub, data: bytes, ext: str) -> list[dict] | None:
    """The fields to fill in of a file, from the first part that reads that kind of file; None where none does."""
    for key, fn in sorted((getattr(hub.pack, "file_fields", None) or {}).items()):
        try:
            got = fn(data, ext)
        except Exception as exc:  # noqa: BLE001 - a part that fails costs its reading alone
            log.warning("%s did not read the fields of a file: %s", key, type(exc).__name__)
            continue
        if got is not None:
            return [{"key": str(f["key"]), "title": str(f["title"]), "state": str(f["state"])} for f in got]
    return None


def read_file_changes(table, module: str | None, where: str) -> dict:
    """``FILE_CHANGES`` of a pack.py, checked in words."""
    if not isinstance(table, dict):
        raise ValueError(f"{where}: FILE_CHANGES is a table of \"<module>.<name>\" = fn(hub, blob, extension)")
    for key, fn in table.items():
        _id_of(key, module, "FILE_CHANGES", where)
        if not callable(fn):
            raise ValueError(f"{where}: FILE_CHANGES {key}: a function fn(hub, blob, extension) giving the author of each change still open, or None")
    return dict(table)


def changes_of(hub, blob: str, ext: str) -> list[str]:
    """The author of each tracked change still open in a stored file, from the first part that reads that kind of file; [] where none does,
    or it cannot be read."""
    for key, fn in sorted((getattr(hub.pack, "file_changes", None) or {}).items()):
        try:
            got = fn(hub, blob, ext)
        except Exception as exc:  # noqa: BLE001 - a part that fails costs its reading alone
            log.warning("%s did not read the changes of a file: %s", key, type(exc).__name__)
            continue
        if got is not None:
            return [str(who) for who in got]
    return []


def open_changes(hub, member: dict, ref: str) -> list[dict]:
    """The tracked changes still open in the files of the record ``ref`` and of what it holds (a package's documents), counted by record
    and author: ``[{"ref", "own", "by", "agent", "count"}]``, ``own`` for ``ref`` itself, ``agent`` for an author who goes by the name of an
    agent here. Of the records ``member`` may open, each at the revision they are shown, and of the fields they may read: nothing of the
    rest, not even that there is more. What ``nova.changes`` answers, and what ``record.has_changes`` of a widget's ``when`` asks."""
    from . import schema, visibility
    from .hub import Denied, NotFound
    from .integrations.convert import extension
    reach, out = hub.reach(member), []
    agents = {" ".join(m["name"].split()) for m in hub.db.members.find({"kind": "agent"}, fields=["name"])}
    held = [r for r in hub.package_contents(ref) if not hub.kept_from(member, r, reach=reach) and hub.may(member, "view", r, reach=reach)]
    for at in (ref, *held):
        try:
            face = hub.read_record(member, at)
        except (NotFound, Denied):
            continue
        rt = hub.record_type_for_reading(at.partition("/")[0])
        if rt is None or (visibility.withheld(face) or {}).get("whole"):
            continue
        hidden = {h["path"] for h in visibility.hidden_fields(hub, member, rt, where=face)}
        found = Counter()
        for f in rt.fields:
            if f["type"] != "attachment" or f["path"] in hidden:
                continue
            for a in (x for got in schema.get(face, f["path"]) for x in (got if isinstance(got, list) else [got])):
                if isinstance(a, dict) and a.get("blob"):
                    ext = extension(a.get("name") or "", a.get("contentType") or "").lower()
                    found.update(" ".join(who.split()) for who in changes_of(hub, a["blob"], ext))
        out += [{"ref": at, "own": at == ref, "by": who, "agent": who in agents, "count": n}
                for who, n in sorted(found.items(), key=lambda x: (x[0] not in agents, -x[1], x[0]))]
    return out


def read_file_answers(table, module: str | None, where: str) -> dict:
    """``FILE_ANSWERS`` of a pack.py, checked in words."""
    if not isinstance(table, dict):
        raise ValueError(f"{where}: FILE_ANSWERS is a table of \"<module>.<name>\" = fn(hub, ref, keys)")
    for key, fn in table.items():
        _id_of(key, module, "FILE_ANSWERS", where)
        if not callable(fn):
            raise ValueError(f"{where}: FILE_ANSWERS {key}: a function fn(hub, ref, keys) giving {{key: \"person\" or \"agent\"}}")
    return dict(table)


def answered_by(hub, ref: str, keys: list[str]) -> dict:
    """Who answers each field of the file of the record ``ref``, by key, where a part says."""
    out: dict[str, str] = {}
    for name, fn in sorted((getattr(hub.pack, "file_answers", None) or {}).items()):
        try:
            got = fn(hub, ref, list(keys)) or {}
        except Exception as exc:  # noqa: BLE001 - a part that fails costs what it says alone
            log.warning("%s did not say who answers the fields of a file: %s", name, type(exc).__name__)
            continue
        out.update({str(k): str(v) for k, v in got.items() if v in ("person", "agent")})
    return out


def read_selfchecks(table, where: str) -> dict:
    if not isinstance(table, dict):
        raise ValueError(f"{where}: SELFCHECKS is a table of \"name\" = fn(ctx)")
    for name, fn in table.items():
        if not isinstance(name, str) or not re.fullmatch(r"[a-z][a-z0-9 .-]*", name) or not callable(fn):
            raise ValueError(f"{where}: SELFCHECKS {name!r}: a lower-case name, and a function fn(ctx) that returns a "
                             f"note or None, or raises CheckFailed")
    return dict(table)


def read_env(table, where: str) -> dict:
    if not isinstance(table, dict):
        raise ValueError(f"{where}: ENV is a table of \"NOVA_NAME\" = words")
    for name, words in table.items():
        if not isinstance(name, str) or not _ENV.match(name):
            raise ValueError(f"{where}: ENV {name!r}: names start with NOVA_ (capital letters, digits and underscores)")
        if not isinstance(words, str) or not words.strip():
            raise ValueError(f"{where}: ENV {name}: say in words what it is")
    return dict(table)


# --------------------------------------------------------------------------------------------------- clashes
def check_clash(pack, part, who: str) -> None:
    """What one part (a module or connector) claims is not already claimed by another part: a prefix or a
    record segment, or a file extension two of which are not both editors. The same id twice is the code-table check's."""
    mine = getattr(part, "routes", None) or {}
    subjects = {sd["path"] for sd in getattr(pack, "subjects", None) or []}
    for key, spec in mine.items():
        for p in _prefixes(spec) if spec["kind"] != "record" else []:
            if p.split("/")[1] in subjects:
                raise ValueError(f"{who}: ROUTES {key}: {p} is where this organization's subjects are")
    _check_part_slugs(pack, part, who)
    held = [(k, s) for k, s in routes(pack).items() if k not in mine]
    for key, spec in mine.items():
        for other_key, other in held:
            if spec["kind"] == "record" and other["kind"] == "record" and spec["segment"] == other["segment"]:
                raise ValueError(f"{who}: ROUTES {key}: /records/<type>/<id>/{spec['segment']} is already served "
                                 f"({other_key})")
            if spec["kind"] != "record" and other["kind"] != "record":
                for a in _prefixes(spec):
                    for b in _prefixes(other):
                        if a.startswith(b) or b.startswith(a):
                            raise ValueError(f"{who}: ROUTES {key}: {a} clashes with {b}, which {other_key} serves")
    own = getattr(part, "viewers", None) or {}
    taken = {x: k for k, s in viewers(pack).items() if k not in own for x in s["extensions"]}
    edit_here = {part_of(k) for k in getattr(pack, "editing", None) or {}}
    edits = getattr(part, "editing", None)
    for key, spec in own.items():
        for x in spec["extensions"]:
            if x in taken and not (edits and part_of(taken[x]) in edit_here):
                raise ValueError(f"{who}: VIEWERS {key}: .{x} is already shown by {taken[x]}")


def _part_slugs(part) -> set[str]:
    """The slugs of a unit's part types (those with an owner that hides them): the words that follow their owner's
    address, where a record route's segment would follow it too."""
    out = set()
    for tid, src in (getattr(part, "type_sources", None) or {}).items():
        doc = remarks.loads(src)
        if doc.get("part_of") or (doc.get("owner") and doc.get("hidden")):
            out.add(str(doc.get("slug") or re.sub(r"[^a-z0-9]+", "-", str(doc.get("plural") or tid).lower()).strip("-")))
    return out


def _segments(routes: dict) -> set[str]:
    return {s["segment"] for s in routes.values() if s["kind"] == "record"}


def segments(pack) -> set[str]:
    """What follows a record's address for the pages a module answers there: no part type made on the web takes one as its slug
    (``Hub.check_type``); a type a part brings is held to it when the part is loaded (:func:`check_clash`)."""
    return _segments(routes(pack))


def _check_part_slugs(pack, part, who: str) -> None:
    others = [p for p in pack.all_parts() if p is not part] if hasattr(pack, "all_parts") else []
    mine = _segments(getattr(part, "routes", None) or {})
    both = mine & set().union(_part_slugs(part), *map(_part_slugs, others))
    both |= _part_slugs(part) & _segments(getattr(pack, "routes", None) or {})
    if both:
        raise ValueError(f"{who}: /records/<type>/<id>/{sorted(both)[0]} is claimed by a record route and by a part type")
