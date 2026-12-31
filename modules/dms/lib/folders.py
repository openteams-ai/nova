"""Document control, folders: making a new tree of documents from a template, or a template from a folder.

``copy_tree`` is the one engine under both. It reads a tree and makes the same tree again somewhere else:

- ``use``: a template's last released revision, exactly as it was released (read back through the versions its release
  signature pins, ``Hub.package_as_signed``, never as it stands now, which may be a revision being drafted), into a
  document package or a folder. A ``.dotx`` is made a ``.docx`` draft, a ``.xltx`` an ``.xlsx`` draft and a ``.potx`` a ``.pptx`` draft, still to be filled.
- ``from-folder``: a folder, as it stands now, whatever the status of the documents in it, into a new draft template. The
  folder is left as it was.

A template revises in place, so there is no mode that makes a new template of an old one.

What is made is new: each subfolder is made again in the same order; each document is a new draft with the same file
(the bytes are shared: a later edit of one makes a new file, never changes the other's), the same title and words, a
"Copied from" link to the one it was made from, which the core writes (``copied_from``: a reference, never a pin, so the source's later
revisions never stop a signature on what was made) and ``made_from_version``. Only the contents are made again: no limit on the source is on what is
made of it, whose own place says who may open it. None gets a document number: the key names it, and no number
collides with the source's. Whoever holds the new package keeps what is made in it (``keeper``, given by the caller).

What is made is made into a package or a template that is being drafted. Each document made in it follows its own workflow there, as one
made by hand does (``own_workflows``, #76): it is a draft to be reviewed and released by itself. In a kind of package that governs what is
below it from the start (``Package.governs``; one with no ``own_workflows``) it starts none.

A retry makes nothing twice: what is already there under ``into``, made from the same source record, is found, not made
again. (The package or template itself is found only by the run that made it: a package of the same title someone else's run
made is refused in words, never reused.) Nothing here raises for the tree it was given: a file that is not there or cannot be read, a limit reached (500
documents, 8 levels, 200 MB), a template with no released revision. Each comes back in words in the result's ``gaps`` and as a
comment on what it was made in."""


import json

from nova import agent_writes, flows, schema, visibility
from nova.hub import Denied, Invalid, NotFound
from nova.natural import natural_key
from nova.store import DESC

MAX_FILES = 500                   # documents made in one go
MAX_DEPTH = 8                     # levels of folders below ``into``
MAX_BYTES = 200 * 1024 * 1024     # of the files they hold

DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
PPTX = "application/vnd.openxmlformats-officedocument.presentationml.presentation"
# a template file's extension: the extension and content type it is made as, and the main part's content type it has and gets
FLIPS = {
    "dotx": ("docx", DOCX, "application/vnd.openxmlformats-officedocument.wordprocessingml.template.main+xml",
             "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"),
    "xltx": ("xlsx", XLSX, "application/vnd.openxmlformats-officedocument.spreadsheetml.template.main+xml",
             "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"),
    "potx": ("pptx", PPTX, "application/vnd.openxmlformats-officedocument.presentationml.template.main+xml",
             "application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"),
}
MODES = ("use", "from-folder")


def _ref(v) -> str:
    return str(v.get("reference") or "") if isinstance(v, dict) else str(v or "")


def _link(ref: str) -> dict:
    return {"reference": ref}


def _name(hub, ref: str) -> str:
    """What a record is called in words: its key (``TPL-3``), else its title."""
    rec = hub.records.read(*ref.split("/", 1)) if "/" in ref else None
    return hub.key_of(ref) or (hub.title(rec) if rec else "") or ref


def _title(data: dict) -> str:
    return str(data.get("title") or data.get("name") or "").strip() or "Untitled"


def _ext(name: str) -> str:
    return name.rsplit(".", 1)[-1].lower() if "." in (name or "") else ""


# ------------------------------------------------------------------------------------------------ a template's release
NOT_READ = "The template cannot be read by the one using it, so nothing is made from it."   # neither its key nor its title: they may not open it
A_COPY = "First version, made as a copy."   # the change summary of what is made: stored text, which everybody who opens it reads, so it names no original (its page links to that)


def called(hub, ref: str, at: str, plain: str) -> str:
    """What ``ref`` is called in words that are written on the record ``at``, which everybody who opens it reads: its key, else its title; ``plain``
    when fewer may see it than ``at``, by a limit (``Hub.kept_closer``; dms 112)."""
    return plain if at and hub.kept_closer([ref], at) else _name(hub, ref)


def released_revision(hub, actor, ref: str, at: str = "") -> tuple[dict | None, str]:
    """What the template ``ref`` was when it was last released: ``({"revision", "version", "signature", "key"}, "")``, or
    ``(None, why)`` in words. Its last released version is the last of its versions that was in its ``in_use`` state; the
    release signature is the latest valid one of the meaning its package is signed with given at or before that version
    and after the template last stopped being in use before it (an older release's signature is never used for this
    one), and pins what was below it. ``actor`` (when given) must be able to read the template itself. ``at``: the record its words are
    written on (:func:`called`)."""
    rtype, rid = ref.split("/", 1)
    rt = hub.record_type(rtype)
    rec = hub.records.read(rtype, rid)
    name = called(hub, ref, at, "The template")
    if rt is None or not rt.package or rec is None:
        return None, f"{ref} is not a template."
    if actor is not None and not may_read_record(hub, actor, ref, rec):
        return None, NOT_READ
    lc = rt.lifecycle or {}
    if hub.marked(rec, "finished") and not hub.marked(rec, "in_force"):   # over, and nothing people work from
        return None, f"{name} is withdrawn: nothing is made from it."
    if hub.out_of_use(rt, [rid]):   # pulled back: its last release was taken out of use, and is not in use again
        return None, f"{name} was withdrawn and is being written again: it is made from once it is released."
    live = lc.get("in_use")
    last, before = None, None   # the last version in use; the last in use before the release that ended at it
    for v in hub.db.record_versions.find({"type": rtype, "id": rid}, sort=[("version", DESC)]):
        in_use = schema.first(v["data"], lc["path"]) == live
        if last is None:
            if in_use:
                last = v
        elif not in_use and before is None:
            before = False   # the release that ended at ``last`` began after this version
        elif in_use and before is False:
            before = v["version"]
            break
    if last is None:
        return None, f"{name} has no released revision yet: it is made from once it is released."
    since = before or 0
    meaning = rt.package["signed"]
    for s in hub._signatures_of(ref, rec):   # newest first
        at = s.get("version") or 0
        if s["meaning"] == meaning and s["valid"] and s.get("manifest") is not None and since < at <= last["version"]:
            return {"revision": last["data"].get("revision"), "version": last["version"], "signature": s, "key": name}, ""
    return None, f"{name}'s release signature is not valid for what it held, so it cannot be read back as it was released."


def may_read_record(hub, actor: dict, ref: str, rec: dict) -> bool:
    """Whether ``actor`` may read the record ``rec`` itself: its type, and not stubbed out of their reach."""
    return hub.may_read(actor, ref.split("/", 1)[0]) and hub.reachable([hub.redact(actor, rec)]) != []


# ------------------------------------------------------------------------------------------------ the tree to make again
def _read_use(hub, actor, tpl: str, gaps: list[str], released: dict | None = None, at: str = ""):
    """The template as it was released: ``(nodes, versions, info)``: each content's data as the release pinned it, the
    version pinned, and ``released_revision``'s answer (``released``: the answer the caller has just got for the same
    reader, which is not worked out again); ``None`` for nodes when it cannot be read (the reason is in gaps)."""
    info, why = (released, "") if released is not None else released_revision(hub, actor, tpl, at)
    if info is None:
        gaps.append(why)
        return None, {}, None
    sig = info["signature"]
    nodes = hub.package_as_signed(actor, tpl, sig)
    versions = {c: m["version"] for c, m in sig["manifest"].items()}
    away = [c for c in sig["manifest"] if c not in nodes]
    if set(away) - visibility.unsaid(hub, actor, away, tpl):   # not how many: the one using it may not be told what they may not read
        gaps.append(f"Some of what {called(hub, tpl, at, 'the template')} held when it was released could not be read by the one using it, so it was left out.")
    return nodes, versions, info


def _read_folder(hub, actor, folder: str, gaps: list[str], at: str = ""):
    """A folder as it stands now: ``(nodes, versions)`` of every record below it the actor may read."""
    nodes, versions = {}, {}
    below = hub.owned_below(folder)
    got = hub.records.read_many(below) if below else {}
    unread = []
    for ref in below:
        rec = got.get(ref)
        seen = hub.redact(actor, rec) if rec is not None and hub.may_read(actor, ref.split("/", 1)[0]) else None
        if seen is None or hub.reachable([seen]) == []:
            unread.append(ref)
            continue
        nodes[ref] = seen
        versions[ref] = hub.record_version(ref)
    if set(unread) - visibility.unsaid(hub, actor, unread, folder):
        gaps.append(f"Some of what is in {called(hub, folder, at, 'the folder')} could not be read by the one making the template, so it was left out.")
    return nodes, versions


def _children(hub, nodes: dict, root: str) -> dict[str, list[str]]:
    """The nodes by the record that owns them, folders first and each by title, as the outline lists them. A record put
    aside (``Hub.is_gone``: a document discarded) or out of use (``Hub.obsolete_state``: a document superseded, as it is now,
    whatever it was when the template was released) is left out."""
    out: dict[str, list[str]] = {}
    for ref, data in nodes.items():
        if hub.is_gone(data) or _superseded(hub, ref, data):   # put aside, or out of use: never made again, in either mode
            continue
        out.setdefault(hub.direct_owner(data) or "", []).append(ref)
    for owner, kids in out.items():
        kids.sort(key=lambda r: (not hub.is_a(r.split("/", 1)[0], "Folder"), natural_key(_title(nodes[r])), r))
    return out


def _superseded(hub, ref: str, data: dict) -> bool:
    """Whether the record is out of use now (a document superseded after the template held it, or before a folder was made one)."""
    rtype, _, rid = ref.partition("/")
    rt = hub.record_type_for_reading(rtype)
    now = hub.records.read(rtype, rid) or data
    return rt is not None and hub.obsolete_state(rt, now)


def _existing(hub, container: str) -> dict[str, str]:
    """What is made in ``container`` already, by the record each was made from: ``{source ref: ref}`` (a retry finds these)."""
    out = {}
    owned = hub.owned_directly(container)
    got = hub.records.read_many(owned) if owned else {}
    for ref, rec in got.items():
        src = _ref(rec.get("made_from"))
        if src:
            out.setdefault(src, ref)
    return out


def _in(container: str) -> dict:
    """Where a record made in ``container`` is kept: a space owns it at its top; any other container is both its
    owner and its parent."""
    link = _link(container)
    return {"owned_by": link} if container.startswith("Space/") else {"owned_by": link, "parent": link}


def _made_as(hub, kind: str, base: str) -> str:
    """The type a copy of a ``kind`` of folder or document is made as: the kind itself, unless it is one only its own workflow
    makes (``made_by``: a proposal), which is then made as the nearest type it is a kind of that anyone may make (a plain
    Document), keeping its file and the fields that type has. A folder that is not a kind of ``base`` is made as ``base``."""
    rt = hub.record_type(kind)
    if rt is None or not hub.is_a(kind, base):
        return base
    for t in (kind, *rt.ancestors):
        up = hub.record_type(t)
        if up is not None and not up.abstract and not up.made_by and hub.is_a(t, base):
            return t
    return base


def copy_tree(hub, actor, source: str, into: str, *, keeper: str | None = None, mode: str = "use",
              run_id: str | None = None, comment: bool = True, reader: dict | None = None,
              released: dict | None = None) -> dict:
    """Make the tree of ``source`` again in ``into``. ``mode``: ``use`` (``source`` is a template: its last released
    revision, as released) or ``from-folder`` (``source`` is a folder: as it stands). ``keeper``: whoever holds what is
    made, who keeps each document. ``run_id``: the run that makes it (the fields it writes belong to a workflow). Returns
    ``{"made": [refs], "found": n already there, "folders": n, "documents": n, "to_fill": [refs], "gaps": [words],
    "revision": the template's revision used, "from": the template's key}``; ``gaps`` is also written on ``into`` as a
    comment (``comment``) when anyone who writes comments made it. ``released``: what ``released_revision`` has just said of
    the template for the same ``reader`` (checking a release reads the whole template, so the caller that has done it says so)."""
    if mode not in MODES:
        raise ValueError(f"copy_tree: mode is one of {', '.join(MODES)}, not {mode!r}")
    reader = reader or actor
    gaps: list[str] = []
    result = {"made": [], "found": 0, "folders": 0, "documents": 0, "to_fill": [], "gaps": gaps, "revision": None,
              "from": called(hub, source, into, "a template" if mode == "use" else "a folder")}
    if mode == "use":
        nodes, versions, info = _read_use(hub, reader, source, gaps, released, into)
        if info and not hub.kept_closer([source], into):
            result["revision"] = info["revision"]
    else:
        nodes, versions = _read_folder(hub, reader, source, gaps, into)
        info = None
    if nodes:
        _make(hub, actor, nodes, versions, source, into, keeper, mode, run_id, result, info, reader)
    if gaps and comment and reader.get("kind") in ("person", "agent"):
        try:
            from nova.live import live_of
            live_of(hub).comment(reader, into, "Left out when it was made: " + " ".join(gaps))
        except (Invalid, Denied, NotFound):   # a comment is a note, never what stops it
            pass
    return result


def _make(hub, actor, nodes, versions, source, into, keeper, mode, run_id, result, info, reader) -> None:
    gaps = result["gaps"]
    kids = _children(hub, nodes, source)
    mapped = {source: into}   # a source record's container, and where what is in it goes
    state = {"documents": 0, "bytes": 0, "left": 0, "deep": 0, "big": 0}
    existing: dict[str, dict[str, str]] = {}

    def found(container: str) -> dict[str, str]:
        if container not in existing:
            existing[container] = _existing(hub, container)
        return existing[container]

    def wrote(ref: str) -> list[str] | None:
        """Whoever wrote the source, for what is made from a folder as it stands: a two-person rule over the template
        counts them as the writers of what it holds, as the workflow that copies it is no one's writing."""
        return hub.record_writers(ref) if mode == "from-folder" else None

    def not_made(ref: str, data: dict, what: str) -> str:   # by its title, unless fewer may see it than what is being made
        return f"{f'A {what}' if hub.kept_closer([ref], into) else f'The {what} {_title(data)}'} was not made"

    def walk(src_container: str, depth: int) -> None:
        for ref in kids.get(src_container, []):
            data, here = nodes[ref], mapped[src_container]
            if hub.is_a(ref.split("/", 1)[0], "Folder"):
                if depth >= MAX_DEPTH:
                    state["deep"] += 1
                    continue
                new = found(here).get(ref)
                if new:
                    result["found"] += 1
                else:
                    kind = _made_as(hub, ref.split("/", 1)[0], "DocumentFolder")   # a kind of folder is made again as that kind
                    try:
                        made = _copy(hub, actor, reader, ref, kind, {"title": _title(data), **_in(here)},
                                     run_id=run_id, authors=wrote(ref))
                    except (Invalid, Denied, NotFound) as exc:
                        gaps.append(f"{not_made(ref, data, 'folder')}: {exc}")
                        continue
                    new = f"{made['resourceType']}/{made['id']}"
                    result["made"].append(new)
                    result["folders"] += 1
                mapped[ref] = new
                walk(ref, depth + 1)
            elif hub.is_a(ref.split("/", 1)[0], "Document"):
                document(ref, data, here)

    def document(ref: str, data: dict, here: str) -> None:
        if found(here).get(ref):
            result["found"] += 1
            return
        if state["documents"] >= MAX_FILES:
            state["left"] += 1
            return
        kind = _made_as(hub, ref.split("/", 1)[0], "Document")   # a kind of document is made again as that kind
        att = data.get("file") if isinstance(data.get("file"), dict) else None
        flip = False
        if att and att.get("blob"):
            if state["bytes"] + int(att.get("size") or 0) > MAX_BYTES:
                state["big"] += 1
                return
            if hub.db.file_meta(att["blob"]) is None:
                gaps.append(f"{_title(data)}: its file is not there, so it was made without one.")
                att = None
            elif mode == "use" and _ext(att.get("name") or "") in FLIPS:
                ext = _ext(att["name"])
                try:
                    bytes_, _meta = hub.db.get_file(att["blob"])
                    flat = lib.office_flip   # noqa: F821 - the module's lib/office_flip.py: bounded, as every reader of a part
                    made_bytes, new_ext = flat.template_to_document(bytes_, ext)
                    if made_bytes is bytes_:
                        raise ValueError("it is not a Word, Excel or PowerPoint file that can be read as a template")
                    ctype = FLIPS[ext][1]
                    att = hub.add_file(actor, kind, made_bytes, att["name"].rsplit(".", 1)[0] + "." + new_ext, ctype)
                    flip = True
                except (ValueError, Invalid, Denied) as exc:
                    gaps.append(f"{_title(data)}: its file could not be made a .{FLIPS[ext][0]} ({exc}), so it was made as it is.")
        body = {"title": _title(data), **_in(here), "made_from_version": versions.get(ref), "change_summary": A_COPY}
        if data.get("needed_when"):   # what the template says of when it is needed goes with it; a mark that it was left blank does not
            body["needed_when"] = data["needed_when"]
        if att:
            body["file"] = att
        if keeper:
            body["keeper"] = keeper
        try:
            with hub.db:   # (a template made from a document nobody has read says so too, so a person releases it)
                made = _copy(hub, actor, reader, ref, kind, body, run_id=run_id, authors=wrote(ref))
                if mode == "from-folder" and hub.is_a(into.split("/", 1)[0], "Template"):
                    agent_writes.copied(hub, reader, ref, into)
        except (Invalid, Denied, NotFound) as exc:
            gaps.append(f"{not_made(ref, data, 'document')}: {exc}")
            return
        new = f"{kind}/{made['id']}"
        state["documents"] += 1
        state["bytes"] += int((att or {}).get("size") or 0)
        result["made"].append(new)
        result["documents"] += 1
        if lib.package_fields.has_unfilled(hub, made):   # noqa: F821 - read from the file it was made with
            result["to_fill"].append(new)
    walk(source, 0)
    if state["deep"]:
        gaps.append(f"Folders nested deeper than {MAX_DEPTH} levels were left out ({state['deep']}), with what they hold.")
    if state["left"]:
        gaps.append(f"Only {MAX_FILES} documents are made at a time: {state['left']} more were left out.")
    if state["big"]:
        gaps.append(f"The files are over {MAX_BYTES // (1024 * 1024)} MB together: {state['big']} more were left out.")


# ------------------------------------------------------------------------------------------------ the actions
def _where(hub, v) -> str:
    return _ref(v)


def _member(v) -> str:
    return str(_ref(v) or "").removeprefix("member:")


def _gap_text(gaps: list[str]) -> str:
    return "\n".join(gaps)


def _words(result: dict, what: str) -> str:
    n, f = result["documents"], result["folders"]
    found = f"; {result['found']} already there" if result["found"] else ""
    gap = f"; {len(result['gaps'])} thing{'s' if len(result['gaps']) != 1 else ''} left out" if result["gaps"] else ""
    return f"{what}: {n} document{'' if n == 1 else 's'} in {f} folder{'' if f == 1 else 's'}{found}{gap}."


def _made_by(hub, ref: str, run_id: str | None) -> bool:
    """Whether the run ``run_id`` made the record ``ref``: its first version was written by that run."""
    if not run_id:
        return False
    rtype, rid = ref.split("/", 1)
    first = hub.db.record_versions.find_one({"type": rtype, "id": rid, "version": 1}, fields=["run_id"])
    return bool(first) and first.get("run_id") == run_id


def _same_name(hub, rtype: str, where: str, title: str, source: str, member: dict | None = None) -> list[str]:
    """The records of ``rtype`` in ``where`` titled ``title`` and made from ``source``, but none put aside: made by any run. ``member``: who makes
    another; one that a limit keeps from them is not there for them, and does not stop it."""
    owned = hub.owned_directly(where)
    found = [ref for ref, rec in (hub.records.read_many(owned) if owned else {}).items()
             if ref.startswith(rtype + "/") and _ref(rec.get("made_from")) == source and rec.get("title") == title and not hub.is_gone(rec)]
    unsaid = visibility.unsaid(hub, member, found, where) if member else set()
    return [ref for ref in found if ref not in unsaid]


def _taken_words(hub, rtype: str, where: str, title: str, source: str, what: str, member: dict | None) -> str:
    """Words when ``where`` already holds a ``what`` called ``title`` made from ``source``, else ``""``. Taken by someone's
    earlier run: a new run never reuses it (it is theirs, and may be released or frozen by now)."""
    return (f"A {what} called {title} is already there, made from {_name(hub, source)}: give this one another title or "
            f"another place.") if _same_name(hub, rtype, where, title, source, member) else ""


def _place_words(hub, where: str, source: str, what: str, rtype: str, member: dict | None) -> str:
    """Words for ``member`` when a new ``what`` (a record of the type ``rtype``) may not be kept in ``where`` (a space or a folder), else ``""``.
    It is the hub's one question (``Hub.places().problem``) that the Location picker asks of each place it offers, so a place
    refused here is one the picker never offered, and one offered is one the server takes: a start is refused in its dialog and
    never fails later."""
    if "/" not in where or hub.records.read(*where.split("/", 1)) is None:
        return ""   # the action's own words say so
    places = hub.places(member)
    why = places.problem(hub.record_type(rtype), where, source=source)
    return f"The new {what} cannot be kept {'in ' + _name(hub, where) if places.reaches(where) else 'there'}. {why} Pick another location." if why else ""


def _copy(hub, actor, reader: dict, source: str, rtype: str, data: dict, **how) -> dict:
    """A record made as a copy of ``source``, with the marks of words an agent wrote that nobody has read (``agent_writes.copied``:
    nothing is made where the copy would be in force with them)."""
    with hub.db:
        made = hub.create_record(actor, rtype, data, copied_from=source, **how)
        agent_writes.copied(hub, reader, source, f"{made.get('resourceType') or rtype}/{made['id']}")
    return made


def _make_or_find(hub, actor, rtype: str, where: str, title: str, source: str, data: dict, run_id, what: str, member: dict | None) -> tuple[str, bool]:
    """What this run made already in ``where`` as ``title`` from ``source`` (a retry of the run finds it), else a new one:
    ``(ref, made now)``. A record of that name that another run made is refused in words to ``member``, for whom it is made, never reused."""
    for ref in _same_name(hub, rtype, where, title, source):
        if _made_by(hub, ref, run_id):
            return ref, False
    if taken := _taken_words(hub, rtype, where, title, source, what, member):
        raise ValueError(taken)
    made = _copy(hub, actor, member or actor, source, rtype, {"title": title, **_in(where), **data}, run_id=run_id)
    return f"{rtype}/{made['id']}", True


def _starter(hub, run: dict, actor: dict) -> dict:
    """The person who started the run: what a tree is read as, and who comments on it (a workflow's own automation reads nothing)."""
    try:
        return hub.member(run["started_by"]) if run.get("started_by") else actor
    except (Invalid, Denied, NotFound, KeyError):
        return actor


def _package_kind(hub, kind, templates: bool = False) -> str:
    """The type a new package is made as: ``kind`` when it is a kind of DocumentPackage (an organization's own, with moves
    only its workflow makes, for instance), else the document package itself. Raises ValueError, in words."""
    kind = str(kind or "").strip() or "DocumentPackage"
    if kind != "DocumentPackage" and (hub.record_type(kind) is None or not (hub.is_a(kind, "DocumentPackage") or templates and hub.is_a(kind, "Template"))):
        raise ValueError(f"{kind} is not a kind of document package, so no package is made as one.")
    return kind


SET_BY_MAKING = ("title", "keeper", "made_from", "made_from_revision", "every_field_required", "limits", "no_task", "gaps", "owned_by",
                "parent", "status", "id", "resourceType")   # what making a package itself sets: ``fields`` may not name them


def _own_fields(hub, kind: str, raw) -> dict:
    """The values ``fields`` gives a new package of ``kind`` for its own fields (an object, or its JSON text), a value that is
    blank left out. Raises ValueError, in words, for text that is not an object, for a field the kind has not, and for one that
    making the package sets itself. What the kind's type says of a value is checked when the package is made."""
    if isinstance(raw, str):
        try:
            raw = json.loads(raw) if raw.strip() else {}
        except ValueError:
            raise ValueError("fields is a JSON object keyed by the package's own field names.") from None
    if raw in (None, ""):
        return {}
    if not isinstance(raw, dict):
        raise ValueError("fields is an object keyed by the package's own field names.")
    rt = hub.record_type(kind)
    have = {f["name"] for f in (rt.fields if rt is not None else [])}
    out = {}
    for name, value in raw.items():
        name = str(name)
        if name in SET_BY_MAKING:
            raise ValueError(f"fields may not give {name}: making the package sets it.")
        if name not in have:
            raise ValueError(f"{kind} has no field called {name}, so fields cannot give it a value.")
        if value not in (None, "", []):
            out[name] = value
    return out


# ------------------------------------------------------------------------- dms.use-template into the package of the run
NOT_MADE = "No documents were made"
OF_THE_NEW = ("where", "title", "kind", "fields", "every_field_required", "no_task", "limits")   # what only a new package takes


def _fill_reader(hub, run: dict, pkg: dict) -> tuple[dict | None, bool]:
    """Whom the template is read as, and whether that is a person the run runs for. A run nobody started (the clock's) reads as the
    package's owner: what may go into the package is what everybody who may open it may read (:func:`_open_to_all`) either way."""
    for who, theirs in ((run.get("started_by"), True), (pkg.get("keeper"), False)):
        m = hub.db.members.get(str(who or "")) if who else None
        if m and m.get("status") == "active":
            return hub.member(m["id"]), theirs
    return None, False


def _mover(hub, run: dict, step) -> dict | None:
    """The person the run runs for: whose move the step follows, else who started it. None where no active person did."""
    names = [(run.get("steps") or {}).get(s, {}).get("by") for s in reversed(getattr(step, "needs", None) or [])]
    for who in [*names, run.get("started_by")]:
        m = hub.db.members.get(who) if isinstance(who, str) else None
        if m and m.get("kind") == "person" and m.get("status") == "active":
            return hub.member(m["id"])
    return None


def _no_wider(hub, new: str, source: str, reader: dict) -> None:
    """Refuse a template made as a copy that more may open than may open what it was copied from."""
    nodes, _, _ = _read_use(hub, reader, source, [], None, new)
    if not _open_to_all(hub, new, [source, *(nodes or ())]):
        raise ValueError("No template was made: more people may open where it would be kept than may open the template it is copied from, or "
                         "what that holds. Choose another place, or limit who may see this one.")


def _open_to_all(hub, package: str, sources) -> bool:
    """Whether everybody who may read ``package`` may read each of ``sources`` too (``nova/flows.py``)."""
    into = flows.of_record(hub, package)
    for ref in sources:
        rt, rec = hub.record_type(ref.partition("/")[0]), hub.records.read(*ref.split("/", 1))
        if rt is None or rec is None or hub.restrictions.restricted(rec):
            return False
        if not flows.within(into, flows.of_record(hub, ref, [f["name"] for f in rt.fields], certain=True)):
            return False
    return True


def _use_into(hub, run, params, actor) -> dict:
    """``dms.use-template`` with ``into``: the released template's folders and documents are made in the package the run is about."""
    package, tpl = _ref(params.get("into")), _ref(params.get("template"))
    if package != str(run.get("record") or "") or not _is(hub, package, "DocumentPackage"):
        raise ValueError(f"{NOT_MADE}: into is the document package the run is about, and no other record.")
    if (given := [n for n in OF_THE_NEW if params.get(n) not in (None, "", False, {})]):
        raise ValueError(f"{NOT_MADE}: {', '.join(given)} say what a new package is made with, and this one is there already.")
    pkg = hub.records.read(*package.split("/", 1))
    empty = {"made": [], "to_fill": [], "gaps": [], "folders": 0, "documents": 0, "found": 0, "revision": None, "filled": 0, "facts": 0}
    if pkg.get("made_from") or any(_is(hub, r, "Document") or _is(hub, r, "DocumentFolder") for r in hub.owned_below(package)):
        return {**empty, "reference": package, "package": package, "summary": "It has its documents already."}
    rt = hub.record_type(package.split("/", 1)[0])
    prt = hub.package_type_of(rt, pkg)
    if hub.package_hold(prt, prt.state_of(pkg)) != "editable":
        raise ValueError(f"{NOT_MADE}: the package is not in a state in which its documents may be changed.")
    if not _is(hub, tpl, "Template") or not hub.records.read(*tpl.split("/", 1)):
        raise ValueError(f"{NOT_MADE}: it is made from a template, and no template that is there was named.")
    reader, theirs = _fill_reader(hub, run, pkg)
    if reader is None or (theirs and not may_read_record(hub, reader, tpl, hub.records.read(*tpl.split("/", 1)))):
        raise ValueError(f"{NOT_MADE}: the template cannot be read by the one it runs for.")
    info, why = released_revision(hub, reader, tpl, package)
    if info is None:
        raise ValueError(f"{NOT_MADE}. {why}")
    nodes, _, _ = _read_use(hub, reader, tpl, [], info, package)
    if not _open_to_all(hub, package, [tpl, *(nodes or ())]):
        raise ValueError(f"{NOT_MADE}: not everybody who may open this may open the template and what it holds. Limit who may see this, "
                         "or let them see the template.")
    keeper = _member(params.get("keeper")) or str(pkg.get("keeper") or "") or reader["id"]
    with hub.db:   # a package made halfway is undone
        result = copy_tree(hub, actor, tpl, package, keeper=keeper, mode="use", run_id=run.get("id"), reader=reader, released=info)
        data = {**({"made_from_revision": info["revision"]} if info.get("revision") is not None else {}),
                **({"gaps": _gap_text(result["gaps"])} if result["gaps"] else {})}
        hub.update_record(actor, package, data, run_id=run.get("id"), copied_from=tpl)
        agent_writes.copied(hub, reader, tpl, package)
        filled = _known_values(hub, actor, package, True, params, run.get("id"))
        if (tag := str(params.get("key_field") or "").strip()) and (key := hub.key_of(package)):
            own = " ".join(str(params.get("key_said") or "").split())[:60] or "the package's own key"
            filled += lib.package_fields.fill_package(hub, actor, package, {tag: key}, run_id=run.get("id"),   # noqa: F821
                                                      said=f"Filled from {own} ({key})", source=own)["filled"]
        facts = lib.facts.fill_package(hub, actor, package, reader, run.get("id"))   # noqa: F821 - last: it takes no filled field's place
    headings = []
    for _, doc in lib.package_fields.shared_documents(hub, package):   # noqa: F821 - those of its Word files, in document order
        att = doc.get("file") if isinstance(doc.get("file"), dict) else None
        if att and att.get("blob") and _ext(att.get("name") or "") == "docx" and (got := hub.db.get_file(att["blob"])):
            headings += [h for h, _ in lib.package_fields.section_words(got[0]).values()]   # noqa: F821
    said = f"Made the documents of {hub.key_of(package) or 'the package'} from {result['from']}" + (
        f" revision {result['revision']}" if result["revision"] is not None else "")
    return {"reference": package, "package": package, "made": result["made"], "to_fill": result["to_fill"], "gaps": result["gaps"],
            "folders": result["folders"], "documents": result["documents"], "found": result["found"], "revision": result["revision"],
            "filled": filled, "facts": facts["filled"], "headings": headings,
            "summary": said + "." + (f" Filled {facts['filled']} field(s) from {facts['from']}." if facts["filled"] else "")
            + (f" {facts['problem']}" if facts["problem"] else ""), "problem": facts["problem"]}


def act_use_template(engine, run, step, params, actor, released: dict | None = None):
    """``dms.use-template``: makes documents from a released template, in a new package or in the one its run is about (``into``).
    Without ``into`` it makes a document package in ``where`` (a space or a folder), titled ``title`` and held
    by ``keeper``, from the released template (the run's record, or ``template``): its folders and documents as it was
    last released, made again as new drafts, each saying what it is a copy of. A template with no released revision, or
    one that cannot be read, makes the package empty and says why in its ``gaps``. Filling Word and Excel fields is a
    later step: the files made from a ``.dotx``, ``.xltx`` or ``.potx`` are marked to be filled; ``values`` (an object keyed by a field's
    tag or ``fill_`` name) fills those a new package's documents already know, ``fields`` (an object keyed by the package's
    own field names) gives the new package those values as it is made (the kind's type checks them), and ``every_field_required`` holds the
    package back until each of its fields is filled (dms 26). ``released``: ``released_revision``'s answer
    for the template and the one who starts the run, when the caller has just got it (``_make_package``)."""
    hub = engine.hub
    if params.get("into"):
        return _use_into(hub, run, params, actor)
    tpl = _ref(params.get("template") or run.get("record"))
    where, title = _where(hub, params.get("where")), str(params.get("title") or "").strip()
    keeper = _member(params.get("keeper")) or str(run.get("started_by") or "") or actor["id"]   # left empty: whoever started it
    if "/" not in tpl or not hub.is_a(tpl.split("/", 1)[0], "Template"):
        raise ValueError("dms.use-template: it is made from a template")
    if not title:
        raise ValueError("Give the new package a title.")
    if "/" not in where or not hub.records.read(*where.split("/", 1)):
        raise ValueError("Say where the new package is kept: a space or a folder.")
    kind = _package_kind(hub, params.get("kind"), templates=True)
    drafted = hub.is_a(kind, "Template")   # a new draft template, a copy of the released one: nothing is filled in it
    reader = _mover(hub, run, step) if drafted else _starter(hub, run, actor)
    if reader is None:
        raise ValueError("No template was made: a template is copied for a person, and nobody's move or start set this going.")
    if (why := _place_words(hub, where, tpl, "package", kind, reader)):
        raise ValueError(why)
    if not may_read_record(hub, reader, tpl, hub.records.read(*tpl.split("/", 1)) or {}):
        raise ValueError(NOT_READ)
    info = released or released_revision(hub, reader, tpl)[0]
    if drafted and info is None:
        raise ValueError(released_revision(hub, reader, tpl)[1])
    with hub.db:   # a copy of a template that is refused leaves nothing behind
        package, made_now = _make_or_find(hub, actor, kind, where, title, tpl, {
            "keeper": keeper, **({"made_from_revision": info["revision"]} if info and info["revision"] is not None and not drafted else {}),
            **({"every_field_required": True} if params.get("every_field_required") is True else {}),
            **({"no_task": True} if params.get("no_task") is True else {}),
            **({"limits": limits} if (limits := lib.package_fields.check_limits(params.get("limits"))) else {}),   # noqa: F821
            **_own_fields(hub, kind, params.get("fields"))},
            run["id"], "package", reader)
        result = copy_tree(hub, actor, tpl, package, keeper=keeper, mode="use", run_id=run["id"], reader=reader,
                           released=info)
        if drafted:
            _no_wider(hub, package, tpl, reader)
    if result["gaps"]:
        rec = hub.records.read(*package.split("/", 1))
        hub.update_record(actor, package, {**rec, "gaps": _gap_text(result["gaps"])}, run_id=run["id"])
    filled = _known_values(hub, actor, package, made_now and not drafted, params, run["id"])
    facts = lib.facts.fill_package(hub, actor, package, reader, run["id"]) if made_now and not drafted else {"filled": 0, "from": "", "problem": ""}   # noqa: F821
    at = str(run.get("record") or "")   # whose history says it
    said = f"{called(hub, package, at, 'A package')} made from {called(hub, tpl, at, 'a template')}" + (
        f" revision {result['revision']}" if result["revision"] is not None else "")
    return {"reference": package, "package": package, "made": result["made"], "to_fill": result["to_fill"],
            "gaps": result["gaps"], "folders": result["folders"], "documents": result["documents"], "found": result["found"],
            "revision": result["revision"], "filled": filled, "facts": facts["filled"],
            "summary": _words(result, said) + (f" Filled {filled} field(s) from what was already known." if filled else "")
            + (f" Filled {facts['filled']} field(s) from {facts['from']}." if facts["filled"] else "")
            + (f" {facts['problem']}" if facts["problem"] else "")}


def _known_values(hub, actor, package: str, made_now: bool, params: dict, run_id) -> int:
    """On a package just made: each field of its documents that ``values`` gives (by tag, or ``fill_`` name) filled, the
    history of each document saying which. How many were filled. A package found again is left as it is."""
    if not made_now:
        return 0
    values = lib.package_fields._values(params.get("values"))   # noqa: F821 - lib/package_fields.py
    values = {k: v for k, v in values.items() if v not in (None, "", []) and not isinstance(v, (dict, bool))}
    if not values:
        return 0
    source = " ".join(str(params.get("values_from") or "").split())[:80]   # where the words came from: "DOC-12"
    if (named := (hub.find_key(None, source) or {}).get("ref") if source else "") and hub.kept_closer([named], package):
        source = ""
    return lib.package_fields.fill_package(hub, actor, package, values, run_id=run_id,   # noqa: F821
                                           said=f"Filled from {source}" if source else "Filled from what was known when it was made",
                                           source=source)["filled"]


def act_template_from_folder(engine, run, step, params, actor):
    """``dms.template-from-folder``: a new draft template in ``where``, titled ``title``, made from the folder (the run's
    record, or ``folder``): its subfolders, and every document in it whatever its status, each a new draft. The folder
    is left as it was. It is held by ``keeper``, who keeps each document; it is released as any template is,
    after review, and revised in place."""
    hub = engine.hub
    folder = _ref(params.get("folder") or run.get("record"))
    where, title = _where(hub, params.get("where")), str(params.get("title") or "").strip()
    keeper = _member(params.get("keeper")) or actor["id"]
    if "/" not in folder or not hub.is_a(folder.split("/", 1)[0], "DocumentFolder"):
        raise ValueError("dms.template-from-folder: a template is made from a folder")
    if not title:
        raise ValueError("Give the new template a title.")
    if "/" not in where or not hub.records.read(*where.split("/", 1)):
        raise ValueError("Say where the new template is kept: a space or a folder.")
    if (gone := _removed_words(hub, folder)):
        raise ValueError(gone)
    if where == folder or folder in hub.owner_chain(hub.records.read(*where.split("/", 1))):
        raise ValueError("The template cannot be kept in the folder it is made from: pick a space or a folder outside it.")
    if (why := _place_words(hub, where, folder, "template", "Template", _starter(hub, run, actor))):
        raise ValueError(why)
    template, _ = _make_or_find(hub, actor, "Template", where, title, folder, {"keeper": keeper}, run["id"], "template", _starter(hub, run, actor))
    result = copy_tree(hub, actor, folder, template, keeper=keeper, mode="from-folder", run_id=run["id"],
                       reader=_starter(hub, run, actor))
    return {"reference": template, "template": template, "made": result["made"], "gaps": result["gaps"],
            "folders": result["folders"], "documents": result["documents"], "found": result["found"],
            "summary": _words(result, f"{called(hub, template, folder, 'A template')} made from {_name(hub, folder)}")}


# ------------------------------------------------------------------------------------------ dms.make-package, from any workflow
NO_PACKAGE = "No document package was made"


def _plain(text) -> str:
    return " ".join(str(text or "").split())


def _is(hub, ref: str, rtype: str) -> bool:
    """Whether ``ref`` names a record of type ``rtype`` (or one that extends it)."""
    head = ref.split("/", 1)[0]
    return "/" in ref and hub.record_type(head) is not None and hub.is_a(head, rtype)


def find_template(hub, named) -> tuple[str | None, str]:
    """``(ref, "")`` of the Template ``named`` (``Template/<id>``, its key, or its title), else ``(None, why)`` in words. A title
    finds a released template before any other (the first by id among equals); a withdrawn one is never found."""
    if hub.record_type("Template") is None:
        return None, "this organization has no templates"
    text = _plain(_ref(named))
    if not text:
        return None, "no template is named"
    if _is(hub, text, "Template"):
        return (text, "") if hub.records.read(*text.split("/", 1)) else (None, f"the template {text} is not there")
    found = hub.find_key(None, text)
    if found and _is(hub, str(found.get("ref", "")), "Template"):
        return found["ref"], ""
    rows = [t for t in hub.records.search("Template", limit=None)
            if _plain(t.get("title")).casefold() == text.casefold() and not (hub.marked(t, "finished") and not hub.marked(t, "in_force"))]
    if not rows:
        return None, f"there is no template called “{text}”"
    rows.sort(key=lambda t: (not hub.marked(t, "in_force"), str(t["id"])))
    return f"Template/{rows[0]['id']}", ""


def _space_named(hub, text: str) -> str | None:
    found = hub.find_key(None, text)
    if found and str(found.get("ref", "")).startswith("Space/"):
        return found["ref"]
    for sp in sorted(hub.records.search("Space", limit=None), key=lambda r: str(r.get("id"))):
        if _plain(sp.get("name")).casefold() == text.casefold():
            return f"Space/{sp['id']}"
    return None


def _folder_in(hub, container: str, name: str) -> str | None:
    """The folder called ``name`` kept directly in ``container`` (the first by id among equals)."""
    owned = hub.owned_directly(container)
    kids = [ref for ref, rec in (hub.records.read_many(owned) if owned else {}).items()
            if ref.startswith("DocumentFolder/") and not hub.is_gone(rec) and _plain(rec.get("title")).casefold() == name.casefold()]
    return min(kids, key=lambda r: r.split("/", 1)[1]) if kids else None


def find_container(hub, where, maker: dict, run_id, make_folders: bool) -> tuple[str | None, str]:
    """``(ref, "")`` of the space or folder ``where`` names, else ``(None, why)`` in words. ``where``: a reference
    (``DocumentFolder/<id>``), a key, a space's name or key, a folder's name when only one folder has it, or a path
    ``Space/Folder/Folder`` (the space by name or key, then folders by title). A folder of a path that is not there is made
    under the one before it, by ``maker`` and in the run's savepoint, when ``make_folders``; a space is never made."""
    text = _plain(_ref(where))
    if not text:
        return None, "no place is named for the package"
    if _is(hub, text, "Space") or _is(hub, text, "DocumentFolder"):
        return (text, "") if hub.records.read(*text.split("/", 1)) else (None, f"{text} is not there")
    found = hub.find_key(None, text)
    if found and str(found.get("ref", "")).startswith(("Space/", "DocumentFolder/")):
        return found["ref"], ""
    parts = [p for p in (_plain(x) for x in text.split("/")) if p]
    here = _space_named(hub, parts[0])
    if here is None and len(parts) == 1:
        named = [f"DocumentFolder/{r['id']}" for r in hub.records.search("DocumentFolder", limit=None)
                 if not hub.is_gone(r) and _plain(r.get("title")).casefold() == parts[0].casefold()]
        if len(named) == 1:
            return named[0], ""
        if named:
            return None, f"more than one folder is called “{parts[0]}”: name its space too (Space/{parts[0]})"
    if here is None:
        return None, f"there is no space called “{parts[0]}”"
    for name in parts[1:]:
        nxt = _folder_in(hub, here, name)
        if nxt is None:
            if not make_folders:
                return None, f"there is no folder called “{name}” in {_name(hub, here)} (make_folders makes it)"
            made = hub.create_record(maker, "DocumentFolder", {"title": name[:200], **_in(here)}, run_id=run_id)
            nxt = f"DocumentFolder/{made['id']}"
        here = nxt
    return here, ""


def _keeper_of(hub, named, run: dict, actor: dict) -> str:
    """Who holds the package: the first of ``named`` (one member, or a list tried in order) who is an active member, else
    the one who started the run, else the one acting."""
    for v in (named if isinstance(named, list) else [named]):
        mid = _member(v).strip()
        row = hub.db.members.get(mid) if mid else None
        if row and row.get("status") == "active":
            return mid
    for mid in (str(run.get("started_by") or ""), str(actor.get("id") or "")):
        row = hub.db.members.get(mid) if mid else None
        if row and row.get("status") == "active":
            return mid
    return str(run.get("started_by") or actor["id"])


def _find_package(hub, where: str, tpl: str, title: str, by: str, link: str, kind: str = "DocumentPackage") -> str | None:
    """A package (of the kind ``kind``) called ``title`` made from ``tpl`` already in ``where`` (by any run), else None. Refused in
    words when another record has it in its ``link`` field."""
    for ref in _same_name(hub, kind, where, title, tpl):
        for row in (hub.db.links.find({"to_ref": ref, "rel": link}) if link else []):
            if row["from_ref"] != by:
                raise ValueError(f"a package called {title} made from that template is already there, for another record")
        return ref
    return None


def _make_package(engine, run, step, params, actor, ref: str, rec: dict) -> tuple[str, list[str]]:
    """The package for the run's record (found or made) and what the making left out. Raises ValueError, in words."""
    hub = engine.hub
    tpl, why = find_template(hub, params.get("template"))
    if tpl is None:
        raise ValueError(why)
    where, why = find_container(hub, params.get("into"), actor, run["id"], params.get("make_folders") is True)
    if where is None:
        raise ValueError(why)
    title = _plain(params.get("title") or (hub.title(rec) if rec else ""))
    if not title:
        raise ValueError("the package has no title")
    keeper = _keeper_of(hub, params.get("keeper"), run, actor)
    # the template is read as the one who will hold the package (a workflow's own automation reads nothing)
    as_keeper = {**run, "started_by": keeper}
    info, why = released_revision(hub, _starter(hub, as_keeper, actor), tpl)
    if info is None:
        raise ValueError(why)
    kind = _package_kind(hub, params.get("kind"))
    found = _find_package(hub, where, tpl, title, ref, str(params.get("link") or ""), kind)
    if found:
        return found, []
    made = act_use_template(engine, as_keeper, step, {"template": tpl, "where": where, "title": title, "keeper": keeper,
                                                      **{k: params[k] for k in ("values", "values_from", "every_field_required", "no_task", "fields", "limits") if k in params},
                                                      "kind": kind},
                            actor, released=info)   # the release was just checked for this reader: it is not read back again
    return str(made["package"]), list(made.get("gaps") or [])


def act_make_package(engine, run, step, params, actor):
    """``dms.make-package``: makes a document package from a released template. Any workflow's edge may use it: the template, the
    place, the holder and the title are params (``ACTION_PARAMS`` in pack.py), not decided in code.

    It never fails the record's workflow: a template that is missing or not released, a place that is not there, or anything
    else the module refuses is said in words (``note``: "No document package was made: ...") and the workflow goes on. It
    makes one package once: a record that already names its package in ``link`` is left as it is, and a package of the same
    title made from the same template in the same place is found and linked, never made twice. All of it is in a savepoint:
    a package made halfway is undone."""
    hub = engine.hub
    ref = str(run.get("record") or "")
    rec = hub.records.read(*ref.split("/", 1)) if "/" in ref else None
    link, note = str(params.get("link") or "").strip(), str(params.get("note") or "").strip()
    have = _ref((rec or {}).get(link)) if link and rec else ""
    if have and hub.records.read(*have.split("/", 1)) is not None:
        return {"package": have, "made": False, "summary": "Its document package is already there: nothing was made."}
    say: dict = {}
    try:
        with hub.db:
            package, gaps = _make_package(engine, run, step, params, actor, ref, rec or {})
        if link:
            say[link] = {"reference": package}
        if note:
            say[note] = f"The document package was made, but: {' '.join(gaps)}" if gaps else ""
        out = {"package": package, "made": True, "gaps": gaps, "reference": package,
               "summary": f"Made its document package ({called(hub, package, ref, 'not named here')})." if "/" in ref else "Made its document package."}
    except Exception as exc:  # noqa: BLE001 - the workflow goes on without it, and says why
        problems = getattr(exc, "problems", None)
        why = _plain(" ".join(problems) if problems else exc)
        said = f"{NO_PACKAGE}: {why[:300].rstrip('.')}."
        if note:
            say[note] = said
        out = {"package": None, "made": False, "summary": said}
    if say and rec is not None:
        try:
            hub.update_record(actor, ref, say, run_id=run.get("id"))
        except Exception as exc:  # noqa: BLE001 - the answer still says it; the record is not held up
            out["summary"] += f" (It could not be written on the record: {_plain(exc)[:120]}.)"
    return out


def start_guard_use(values, ctx, hub=None) -> list[str]:
    """``trigger.start_guard`` of dms-use-template: said in words before anything is made."""
    out = []
    if not str(values.get("title") or "").strip():
        out.append("Give the new package a title.")
    if hub is not None:
        ref = str((ctx.get("run") or {}).get("record") or "")
        if "/" in ref:
            by = _starter(hub, ctx.get("run") or {}, None)
            info, why = released_revision(hub, by, ref)
            if info is None:
                out.append(why)
            where = _ref(values.get("where"))
            title = str(values.get("title") or "").strip()
            place = _place_words(hub, where, ref, "package", "DocumentPackage", by) if where else ""
            if place:
                out.append(place)
            taken = _taken_words(hub, "DocumentPackage", where, title, ref, "package", by) if where and title and not place else ""
            if taken:
                out.append(taken)
    return out


def _removed_words(hub, folder: str) -> str:
    """Words when the folder was removed, so nothing is made from it, else ``""``."""
    rec = hub.records.read(*folder.split("/", 1)) if "/" in folder else None
    return f"{_title(rec)} was removed, so no template is made from it." if rec and hub.is_gone(rec) else ""


def start_guard_from_folder(values, ctx, hub=None) -> list[str]:
    """``trigger.start_guard`` of dms-folder-to-template."""
    out = []
    if not str(values.get("title") or "").strip():
        out.append("Give the new template a title.")
    where = _ref(values.get("where"))
    folder = str((ctx.get("run") or {}).get("record") or "")
    place = ""
    if hub is not None and (gone := _removed_words(hub, folder)):
        out.append(gone)
    if hub is not None and where and folder:
        rec = hub.records.read(*where.split("/", 1)) if "/" in where else None
        if rec is not None and (where == folder or folder in hub.owner_chain(rec)):
            place = "The template cannot be kept in the folder it is made from: pick a space or a folder outside it."
        else:
            place = _place_words(hub, where, folder, "template", "Template", _starter(hub, ctx.get("run") or {}, None))
        if place:
            out.append(place)
    title = str(values.get("title") or "").strip()
    taken = _taken_words(hub, "Template", where, title, folder, "template", _starter(hub, ctx.get("run") or {}, None)) if hub is not None and where and folder and title \
        and not place else ""
    if taken:
        out.append(taken)
    return out


def _released_template(hub, member, ref: str) -> bool:
    """Whether a workflow's editor offers ``ref`` as a template to make a package from: the test making one makes."""
    return released_revision(hub, member, ref)[0] is not None


OFFERS = {"dms.released": {"offered": _released_template}}

ACTIONS = {"dms.use-template": act_use_template, "dms.template-from-folder": act_template_from_folder,
           "dms.make-package": act_make_package}
GUARDS = {"dms.use-template-start": start_guard_use, "dms.folder-template-start": start_guard_from_folder}
