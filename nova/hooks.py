"""What a module may add to the web server, to a record's page and to the install's checks, from its pack.py.

Five tables, each read at load (``read_*``, checked in words) and merged into the organization with the module's other
code (``nova/pack.py`` ``CODE_TABLES``):

``ROUTES``  ``{"<module>.<name>": spec}``, an address the module answers. Three kinds:

* ``"own"``: a path prefix with an access of its own (a token in the address, say), so Nova asks no one to sign in:
  ``{"kind": "own", "prefix": "/x/", "handle": fn(app, method, raw_path, headers, body) -> (status, headers, body)}``.
* ``"pass"``: a prefix whose requests are handed to ``handle(handler)`` as they come off the socket, which may take
  over the connection (a websocket): ``{"kind": "pass", "prefix": "/y/" | ["/y/", "/z/"], "handle": fn(handler),
  "wants": fn(path) -> bool (default: the path starts with a prefix)}``.
* ``"record"``: a segment under a record, ``/records/<type>/<id>/<segment>/<rest>``, with the person signed in as for
  any page: ``{"kind": "record", "segment": "s", "handle": fn(app, req, rtype, rid, rest), "methods": ["GET"]}``.

``"own"`` and ``"pass"`` may say ``"side": true``: they are also served on the extra addresses ``nova serve --route-host``
names (and nothing else is). A prefix is a first path segment that is none of the core's own (``pack.TOP_SEGMENTS``)
nor a subject's path of the organization's, a segment none of ``schema.RESERVED_SEGMENTS`` nor a part type's slug, and no
two parts claim the same one. A ``record`` route is asked only for a person who may read the record: the core checks
before the handler runs. These tables belong to a module or a connector (an organization is an overlay, which
has no pack.py, and its scripts/ are not read for them), and
no id starts with ``core.`` (the built-in entries'). Routes are looked up for each request, because modules are installed and taken out
while Nova runs.

``VIEWERS``  ``{"<module>.<name>": spec}``, how a kind of file is shown in a record's page: ``"extensions"`` (each
claimed by one viewer), ``"embed"(app, rec, attachment) -> frame address or ""``, and optionally ``"buttons"(app, rec,
attachment) -> html``, ``"refused"(app, rec, attachment) -> html``, ``"without"`` (words for a file the viewer cannot
show now), ``"revision"(app, base, field, attachment, version) -> (link, frame address) or None`` (a released
revision, read only), ``"extension"(name, content_type) -> extension`` (when the name does not say it), ``"shown"`` (the extensions
among ``extensions`` it frames in the page, default all of them: the others only get its ``buttons``),
``"commit"(hub, member, ref)`` (asked before a record moves: save what an open copy holds) and ``"edited_by"`` (the
words a version it makes opens its comment with, or a function giving them).

``EDITING``  ``{"<module>.<name>": spec}``, who edits office files here. One part of an organization registers one entry, with
all of these; without one, nothing in Nova edits a file, and each place below says so or is not shown:

* ``"host"(hub) -> object or None``: what the rest of the entry works on, kept as ``hub.editor`` in the processes that serve
  pages or run agents (:func:`open_editor`); None where it is not set up, and ``"without"`` (words, the one key that may be left
  out) then says so to an agent asked for an edit.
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

``BUILTIN_*`` are the same tables for what the core itself still serves, so one path runs both."""

from __future__ import annotations

import logging
import re
import urllib.parse
from typing import Callable

from . import remarks, schema
from .integrations import collabora as cool

log = logging.getLogger(__name__)

KINDS = ("own", "pass", "record")
_PREFIX = re.compile(r"/[a-z0-9][a-z0-9._-]*/\Z")
_SEGMENT = re.compile(r"[a-z][a-z0-9-]*\Z")
_EXT = re.compile(r"[a-z0-9]{1,10}\Z")
_ID = re.compile(r"[a-z0-9][a-z0-9-]*\.[a-z0-9][a-z0-9-]*\Z")
_ENV = re.compile(r"NOVA_[A-Z0-9_]+\Z")


# ------------------------------------------------------------------------------------------------ built-in entries
def _wopi(app, method, raw_path, headers, body):
    return app.handle_wopi(method, raw_path, headers, body)


def _cool_wants(path: str) -> bool:
    from .web import coolpass
    return coolpass.wants(path)


def _cool_handle(handler) -> None:
    from .web import coolpass
    coolpass.pass_through(handler)


def _office(app, req, rtype, rid, rest):
    return app.office_record(req, rtype, rid, rest)


BUILTIN_ROUTES = {
    "core.wopi": {"kind": "own", "prefix": "/wopi/", "handle": _wopi, "side": True},
    "core.cool": {"kind": "pass", "prefix": "/cool/", "wants": _cool_wants, "handle": _cool_handle, "side": False},
    "core.office": {"kind": "record", "segment": "office", "handle": _office, "methods": ["GET", "POST"]},
}


def _revision(app, base: str, field: str, a: dict, version: int):
    ext = cool.extension(str(a.get("name") or ""), str(a.get("contentType") or ""))
    if not (getattr(app, "wopi", None) and app.office_ready() and app.collabora.action(ext, "view")):
        return None
    link = f"{base}/office/{urllib.parse.quote(field)}/{a['blob']}?view=1&revision={version}"
    return link, link + "&embed=1"


def _edited_by() -> str:
    from .integrations.wopi import EDITED_BY
    return EDITED_BY


def _commit(hub, member, ref) -> None:
    if hub.office_commit is not None:  # set by the WOPI host (``Wopi``), and unset where there is none
        hub.office_commit(member, ref)


BUILTIN_VIEWERS = {"core.office": {
    "extensions": sorted(cool.OFFICE_EXTENSIONS),
    "shown": ["docx", "xlsx", "pptx", "odt", "ods", "odp", "dotx", "xltx", "potx", "ott", "ots", "otp"],
    "extension": cool.extension,
    "embed": lambda app, rec, a: app.office_embed_src(rec, a),
    "buttons": lambda app, rec, a: app.office_buttons(rec, a),
    "refused": lambda app, rec, a: app.refused_save_html(rec, a),
    "without": "The live view of an office document comes with Collabora. Until it is set up, download the file to read it.",
    "revision": _revision,
    "commit": _commit,
    "edited_by": _edited_by,
}}
BUILTIN_ENV = {
    "NOVA_COLLABORA_URL": "office documents (Collabora): the address of the editor, with NOVA_WOPI_BASE and "
                          "NOVA_COLLABORA_DISCOVERY_URL",
    "NOVA_WOPI_BASE": "the address Collabora calls Nova back on",
    "NOVA_COLLABORA_DISCOVERY_URL": "Collabora's discovery, as Nova reaches it",
    "NOVA_COLLABORA_CONVERT_URL": "Collabora as the hub reaches it, to read office files for agents (no editing buttons)",
}


def _host(hub):
    from .integrations.wopi import Wopi
    collabora = cool.Collabora.from_env()
    return Wopi(hub, collabora) if collabora else None


def _coedit():
    from .integrations import coedit
    return coedit


def _edit(hub, mention_id: str, steps: list) -> dict:
    ce = _coedit()
    try:
        got = ce.Coedit(hub.editor).edit(mention_id, {"steps": steps})
    except ce.EditRefused as exc:
        return {"refused": str(exc)}
    return {"saved": bool(got["saved"]), "applied": got["applied"], "report": ce.report_words(steps, got)}


def _threads(data: bytes, name: str, content_type: str) -> list[dict]:
    from . import filecomments
    ext = cool.extension(name, content_type)
    return filecomments.threads(filecomments.comments_in(data, ext)) if filecomments.reads(ext) else []


BUILTIN_EDITING = {"core.office": {
    "host": _host,
    "without": "documents are not edited here: Collabora is not set up",
    "refusal": lambda hub, mention_id: _coedit().Coedit(hub.editor).offer(mention_id),
    "check_plan": lambda args: _coedit().check_plan(args),
    "edit": _edit,
    "file_of": lambda hub, mention, rec, rtype: _coedit().file_of(hub, mention, rec, rtype),
    "threads": _threads,
    "reply": lambda hub, agent, mention, words: hub.editor.reply_in_file(agent, mention, words),
    "blanks": {k: (label, cool.blank_words(k)) for k, label in cool.BLANK_KINDS.items()},
    "offered": lambda app, f: app.blank_kinds_for(f),
    "make_blank": lambda app, member, rtype, kind, name: app.make_blank(member, rtype, kind, name),
    "page": lambda rtype, rid, field, blob: f"/records/{rtype}/{rid}/office/{field}/{blob}",
    "new_html": lambda app, rt, rec, files: app.office_new_html(rt, rec, files),
}}
NO_EDITING: dict = {}


def routes(pack) -> dict:
    """The built-in routes and those of the organization's modules, by id."""
    return {**BUILTIN_ROUTES, **(getattr(pack, "routes", None) or {})}


def viewers(pack) -> dict:
    return {**BUILTIN_VIEWERS, **(getattr(pack, "viewers", None) or {})}


def editing(pack) -> dict:
    """The one entry that edits office files here, the built-in one or a module's: ``NO_EDITING`` (empty) where there is none."""
    return next(iter({**BUILTIN_EDITING, **(getattr(pack, "editing", None) or {})}.values()), NO_EDITING)


def open_editor(hub) -> None:
    """``hub.editor``, for a process that serves pages or runs agents: what edits office files here, None where nothing does or
    it is not set up. A ``host`` that fails costs the editor alone (logged); one that ends Nova (``SystemExit``: settings that
    cannot be right) does so at the start."""
    hub.editor_of, hub.editor = editing(hub.pack), None
    try:
        hub.editor = hub.editor_of["host"](hub) if hub.editor_of else None
    except Exception:  # noqa: BLE001 - a module's code
        log.exception("what edits office files here could not be opened")


def editor_follows(hub) -> None:
    """The modules of a hub that has opened its editor may have changed: another is opened when what edits office files came,
    went or was upgraded. Nothing it does ends a Nova that runs."""
    if hub.editor_of is None or hub.editor_of is editing(hub.pack):
        return
    try:
        open_editor(hub)
    except SystemExit as exc:
        log.error("what edits office files here could not be opened: %s", exc)


def not_edited(pack) -> str:
    """Why no file is edited here, in words: nothing here edits one, or what does is not set up."""
    return editing(pack).get("without") or "documents are not edited here"


def blank_kinds(pack) -> dict[str, tuple[str, str]]:
    """The kinds of blank file that can be made here: extension -> (label, the same in a sentence)."""
    return editing(pack).get("blanks") or {}


def env_help(parts) -> dict:
    """Every environment variable the core's built-in entries and ``parts`` (modules) name, with its words."""
    out = dict(BUILTIN_ENV)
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


def viewer_for(pack, name: str, content_type: str = "") -> tuple[dict, str] | None:
    """``(viewer, extension)`` for the viewer that shows a file of this name and content type, else None."""
    for spec in viewers(pack).values():
        ext = ask(spec, "extension", "", name, content_type, kind=str) if spec.get("extension") else _suffix(name)
        if ext and ext in spec["extensions"]:
            return spec, ext
    return None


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
        raise ValueError(f"{where}: {table}: {key!r}: ids that start with core. are the built-in entries'")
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
        for name, what in (("buttons", "fn(app, record, attachment) giving html"),
                           ("refused", "fn(app, record, attachment) giving html"),
                           ("revision", "fn(app, base, field, attachment, version) giving (link, frame) or None"),
                           ("extension", "fn(name, content_type) giving an extension"),
                           ("commit", "fn(hub, member, ref)")):
            _need_fn(spec, name, what, where, key, "VIEWERS", required=False)
        for name in ("without", "edited_by"):
            v = spec.get(name)
            if v is not None and not (isinstance(v, str) or (name == "edited_by" and callable(v))):
                raise ValueError(f"{where}: VIEWERS {key}: {name} is words")
        out[key] = {k: v for k, v in spec.items() if k in {"extensions", "embed", "buttons", "refused", "revision",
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
        out[key] = {k: v for k, v in spec.items() if k in {*_EDITING_FNS, "blanks", "without"}}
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
    """What one part (a module or connector) claims is not already claimed by the core or another part: a prefix or a
    record segment, a file extension, editing office files. The same id twice is the code-table check's."""
    mine = getattr(part, "routes", None) or {}
    subjects = {sd["path"] for sd in getattr(pack, "subjects", None) or []}
    for key, spec in mine.items():
        for p in _prefixes(spec) if spec["kind"] != "record" else []:
            if p.split("/")[1] in subjects:
                raise ValueError(f"{who}: ROUTES {key}: {p} is where this organization's subjects are")
    _check_part_slugs(pack, part, who)
    held = [(k, s) for k, s in {**BUILTIN_ROUTES, **(getattr(pack, "routes", None) or {})}.items() if k not in mine]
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
    taken = {x: k for k, s in {**BUILTIN_VIEWERS, **(getattr(pack, "viewers", None) or {})}.items() if k not in own
             for x in s["extensions"]}
    for key, spec in own.items():
        for x in spec["extensions"]:
            if x in taken:
                raise ValueError(f"{who}: VIEWERS {key}: .{x} is already shown by {taken[x]}")
    edits = getattr(part, "editing", None) or {}
    for other_key in {**BUILTIN_EDITING, **(getattr(pack, "editing", None) or {})}:
        if edits and other_key not in edits:
            raise ValueError(f"{who}: EDITING {next(iter(edits))}: office files are already edited by {other_key}, and one "
                             f"part of an organization edits them")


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


def _check_part_slugs(pack, part, who: str) -> None:
    others = [p for p in pack.all_parts() if p is not part] if hasattr(pack, "all_parts") else []
    mine = _segments(getattr(part, "routes", None) or {})
    both = mine & set().union(_part_slugs(part), *map(_part_slugs, others))
    both |= _part_slugs(part) & _segments(getattr(pack, "routes", None) or {})
    if both:
        raise ValueError(f"{who}: /records/<type>/<id>/{sorted(both)[0]} is claimed by a record route and by a part type")
