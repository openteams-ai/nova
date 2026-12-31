"""Definitions as files, and what a module adds to another's.

A definition is a ``.json`` file (its text is read and written by ``nova/remarks.py``); a skill or a ready-made prompt may be a
``.md`` one (``nova/text_files.py``); a ``.toml`` one is read for one more release. Here is where a directory of them is listed (one file for each definition: a definition in two formats is
refused, never one picked), where a module's definition files are hashed for review by what they say rather than how
they are written, and where ``nova overlay convert`` changes a directory from TOML to JSON.

What a module adds to a type, view or workflow another part of the organization owns (``extends/<kind>/<id>.json``) is
put into that definition's data, each added table marked ``"added_by": "<module>"`` (a key dropped where a text is read, as
a remark is, so no check, page or agent sees it). The organization's own text is what has no mark; it never adds, alters or
removes what is marked, and a module's upgrade or removal finds its additions again by the mark. A definition stored
before this release marks them with two ``#`` lines in its TOML text instead (``# >>> added by the <id> module``, ``# <<<
<id>``); that text is still read (:func:`additions`, :func:`own_data`) and becomes a marked JSON text the next time a module
or the hub writes it.
"""
from __future__ import annotations

import copy
import hashlib
import json
import re
from pathlib import Path

from . import remarks, text_files

SUFFIXES = (".json", ".toml")
# the directories of a unit that hold definitions, and the unit's own file (pack, module, connector, base)
DEFINITION_DIRS = ("types", "screens", "settings", "workflows", "skills", "blocks", "actions", "views", "prompts", "gates", "extends/types", "extends/views",
                   "extends/workflows")
UNIT_STEMS = ("pack", "module", "connector", "base")


class BothFormats(ValueError):
    """A definition that is in the directory in two formats."""


def _both(d: Path, stem: str, a: Path, b: Path) -> BothFormats:
    return BothFormats(f"{d.name}/{stem}: both {a.name} and {b.name} are there; a definition is one file: "
                       + ("keep the one you change, and take the other out" if ".md" in (a.suffix, b.suffix) else
                          "keep the .json (nova overlay convert removes the .toml it was made from)"))


def _is_text_file(folder: str, name: str) -> bool:
    """Whether a file of a unit's folder is a definition written as Markdown. A README is about the folder."""
    return folder in text_files.FOLDERS and name.endswith(".md") and name != "README.md"


def unit_file(d: Path, stem: str) -> Path | None:
    """``d/<stem>.json`` or ``d/<stem>.toml``, whichever there is (``None`` when neither); both is refused."""
    found = [p for p in (d / f"{stem}{s}" for s in SUFFIXES) if p.is_file()]
    if len(found) > 1:
        raise _both(d, stem, *found)
    return found[0] if found else None


def has_unit_file(d: Path, stem: str) -> bool:
    return unit_file(d, stem) is not None


def files(d: Path) -> list[Path]:
    """The definition files directly in ``d``, in the order of their names; a definition in two formats is refused."""
    if not d.is_dir():
        return []
    by_stem: dict[str, list[Path]] = {}
    for p in sorted(d.iterdir()):
        if p.is_file() and (p.suffix in SUFFIXES or _is_text_file(d.name, p.name)):
            by_stem.setdefault(p.stem, []).append(p)
    out = []
    for stem, ps in sorted(by_stem.items()):
        if len(ps) > 1:
            raise _both(d, stem, *ps[:2])
        out.append(ps[0])
    return out


def stem_of(p: Path) -> str:
    return p.stem


def is_definition(rel: Path) -> bool:
    """Whether a file of a unit (its path from the unit's directory) is a definition: its own file or one in a
    definitions directory."""
    if rel.suffix not in SUFFIXES:
        return _is_text_file(rel.parent.as_posix(), rel.name)
    if len(rel.parts) == 1:
        return rel.stem in UNIT_STEMS
    if rel.parts[0] == "records" and len(rel.parts) == 3 or rel.parts[:2] == ("extends", "records") and len(rel.parts) == 4:
        return True   # a record it ships, in its type's folder (nova/shipped.py)
    return rel.parent.as_posix() in DEFINITION_DIRS


# ------------------------------------------------------------------------------------------------------- digests
LESSON = re.compile(r"lessons/(?:pages/)?[\w.-]+\.json")   # data the browser is given (nova/learn.py): any other file there counts
SIDECAR = ".nova-converted.json"   # what ``nova overlay convert`` leaves beside a unit: the TOML it was made from


def _files(d: Path):
    """The files of a unit that a digest covers: every one but the sidecar, caches and compiled code, and its lessons
    (``nova/learn.py``): their pages are drawn again whenever a page of Nova changes, and what they hold runs nowhere and changes nothing
    of what the unit does."""
    for p in sorted(d.rglob("*")):
        if p.is_file() and "__pycache__" not in p.parts and p.suffix != ".pyc" and p.name != SIDECAR \
                and not LESSON.fullmatch(p.relative_to(d).as_posix()):
            yield p


def _text(p: Path) -> str:
    """A definition file's text, one written as Markdown as the JSON it stands for (as it is, when it does not read)."""
    try:
        return remarks.read(p) if p.suffix == ".md" else p.read_text()
    except remarks.TextError:
        return p.read_text()


def meaning_digest(d: Path) -> str:
    """A hash over every file of a unit's directory in which what a definition says counts, not how it is written: a
    definition file (``types/Note.toml`` and ``types/Note.json`` are one, ``skills/brief.json`` and ``skills/brief.md`` too) by its data without remarks, any other file (code,
    scripts, data) by its bytes. A change of remarks, layout or format alone leaves it as it was."""
    h = hashlib.sha256()
    for p in _files(d):
        rel = p.relative_to(d)
        if is_definition(rel):
            data = remarks.meaning(_text(p))
            if data is not None:
                h.update(b"definition\0" + rel.with_suffix("").as_posix().encode() + b"\0"
                         + remarks.canonical(data).encode() + b"\0")
                continue
        h.update(b"file\0" + rel.as_posix().encode() + b"\0" + p.read_bytes() + b"\0")
    return h.hexdigest()


def byte_digest(d: Path) -> str:
    """The hash over every file's bytes that reviews were recorded against before this release (``Pack.byte_digest``)."""
    h = hashlib.sha256()
    for p in _files(d):
        h.update(p.relative_to(d).as_posix().encode() + b"\0" + p.read_bytes() + b"\0")
    return h.hexdigest()


def digest_before_convert(d: Path) -> str | None:
    """The byte digest the unit had before ``nova overlay convert`` made it JSON, worked out from what the sidecar kept (the
    TOML text of each file it converted) and the files that were never converted; None when there is no sidecar, or what it
    says is not what the files now say. A review or install that recorded that digest covered files that said exactly what
    these say: the hub takes it as one that still counts. Nothing is taken on trust: the old digest is rebuilt from the
    old bytes, so a sidecar cannot name a digest it does not hash to, and the old text must say what the JSON now says."""
    side = d / SIDECAR
    if not side.is_file():
        return None
    try:
        kept = json.loads(side.read_text())["files"]
    except (ValueError, KeyError, TypeError):
        return None
    entries: dict[str, bytes] = {}
    for p in _files(d):
        rel = p.relative_to(d)
        if is_definition(rel) and p.suffix != ".toml" and rel.with_suffix(".toml").as_posix() in kept:
            old = kept[rel.with_suffix(".toml").as_posix()]
            if not isinstance(old, str) or not remarks.same_meaning(old, _text(p)):
                return None
            entries[rel.with_suffix(".toml").as_posix()] = old.encode()
        else:
            entries[rel.as_posix()] = p.read_bytes()
    if any(k not in entries for k in kept):
        return None
    h = hashlib.sha256()
    for rel in sorted(entries, key=Path):
        h.update(rel.encode() + b"\0" + entries[rel] + b"\0")
    return h.hexdigest()


# ---------------------------------------------------------------------------------------------- module additions
_LEGACY_ADDED = re.compile(r"# >>> added by the ([a-z][a-z0-9-]*) module\n(.*?)\n# <<< \1(?:\n|$)", re.S)
_LEGACY_LINE = re.compile(r"^[ \t]*# (>>>|<<<)", re.M)


def _marked(x, mid: str | None = None) -> bool:
    return isinstance(x, dict) and isinstance(x.get(remarks.ADDED_BY), str) and (mid is None or x[remarks.ADDED_BY] == mid)


def _unmark(x: dict) -> dict:
    return {k: v for k, v in x.items() if k != remarks.ADDED_BY}


def marks(node, path: str = "") -> list[str]:
    """Where a data carries the hub's mark (``added_by``), as a path each: nothing an author writes may."""
    out = []
    if isinstance(node, dict):
        if remarks.ADDED_BY in node:
            out.append(path or "the top")
        for k, v in node.items():
            out += marks(v, f"{path}.{k}" if path else str(k))
    elif isinstance(node, list):
        for i, v in enumerate(node):
            out += marks(v, f"{path}[{i}]")
    return out


def _merge(host: dict, fragment: dict, mid: str, top: bool = True) -> None:
    for k, v in fragment.items():
        if top and k in (remarks.REMARK, remarks.SCHEMA):
            continue   # the fragment's own remark is not the definition's
        if top and k == "also" and isinstance(v, dict):
            # a type's [also] (keys it leaves unset) is filed under the module's id, so two modules never meet
            host.setdefault("also", {})[mid] = {**copy.deepcopy(v), remarks.ADDED_BY: mid}
        elif isinstance(v, list):
            host[k] = [*(host.get(k) or []), *({**x, remarks.ADDED_BY: mid} if isinstance(x, dict) else x
                                               for x in copy.deepcopy(v))]
        elif isinstance(v, dict):
            if not isinstance(host.get(k), dict):
                host[k] = {}
            _merge(host[k], v, mid, False)
        else:
            host[k] = copy.deepcopy(v)


def _strip(node, mid: str | None):
    """``(node without the tables marked as ``mid``'s (any module's for None), whether it held any)``: a list or table
    the removal emptied goes too."""
    if isinstance(node, list):
        out, hit = [], False
        for x in node:
            if _marked(x, mid):
                hit = True
                continue
            y, h = _strip(x, mid)
            hit, out = hit or h, [*out, y]
        return out, hit
    if isinstance(node, dict):
        out, hit = {}, False
        for k, v in node.items():
            if _marked(v, mid):
                hit = True
                continue
            y, h = _strip(v, mid)
            hit = hit or h
            if h and isinstance(y, (dict, list)) and not y:
                continue
            out[k] = y
        return out, hit
    return node, False


def fold_links(fragment: dict) -> dict:
    """A module's ``links`` table written as ``link`` tables, which add to a type's own ones."""
    if not isinstance(fragment.get("links"), dict):
        return fragment
    from . import schema
    folded = schema.fold_links_table({"links": fragment["links"]}, [])["link"]
    out = {k: v for k, v in fragment.items() if k != "links"}
    out["link"] = [*(out.get("link") or []), *folded]
    return out


def with_marked(source: str) -> dict:
    """A definition's text as data with the marks on what modules added (``raw``: remarks too). A text stored before
    JSON, with the hub's two ``#`` lines around each module's additions, is read the same way."""
    if remarks.is_json(source) or not _LEGACY_ADDED.search(source or ""):
        return remarks.raw(source)
    data = remarks.raw(_LEGACY_ADDED.sub("", source))
    for mid, block in _LEGACY_ADDED.findall(source):
        fragment = fold_links(remarks.raw(block))
        _merge(data, fragment, mid)
    return data


def extend(source: str, mid: str, fragment: dict | None) -> str:
    """The definition's text (JSON) with module ``mid``'s additions replaced by ``fragment`` (its ``extends/`` data), or taken
    out for ``None``."""
    data = _strip(with_marked(source), mid)[0]
    if fragment is not None:
        _merge(data, fold_links(fragment), mid)
    return remarks.dumps(data)


def added_by(source_or_data) -> list[str]:
    """The ids of the modules that added to a definition, in the order they first appear."""
    data = with_marked(source_or_data) if isinstance(source_or_data, str) else source_or_data
    seen: list[str] = []

    def walk(n):
        if isinstance(n, dict):
            m = n.get(remarks.ADDED_BY)
            if isinstance(m, str) and m not in seen:
                seen.append(m)
            for v in n.values():
                walk(v)
        elif isinstance(n, list):
            for v in n:
                walk(v)
    walk(data)
    return seen


def fragment_of(data: dict, mid: str) -> dict:
    """What module ``mid`` added to the data, as it wrote it (its ``extends/`` data, marks off)."""
    def walk(node: dict) -> dict:
        out = {}
        for k, v in node.items():
            if isinstance(v, list):
                items = [_unmark(x) for x in v if _marked(x, mid)]
                if items:
                    out[k] = items
            elif isinstance(v, dict) and not _marked(v):
                sub = walk(v)
                if sub:
                    out[k] = sub
        return out
    out = walk({k: v for k, v in data.items() if k != "also"})
    also = data.get("also")
    if isinstance(also, dict) and _marked(also.get(mid), mid):
        out["also"] = _unmark(also[mid])
    return out


def additions(source: str) -> list[tuple[str, dict]]:
    """``[(module id, what it added, as data)]``, in the order they stand."""
    data = with_marked(source or "{}")
    return [(mid, fragment_of(data, mid)) for mid in added_by(data)]


def own_data(source: str) -> dict:
    """A definition as data (remarks kept) without what modules added to it: what the organization owns and edits."""
    return _strip(with_marked(source or "{}"), None)[0]


def own_without_others(source: str, mid: str) -> str:
    """A definition's text without what modules other than ``mid`` added to it."""
    data = with_marked(source)
    for other in added_by(data):
        if other != mid:
            data = _strip(data, other)[0]
    return remarks.dumps(data)


def keep_others(own: str, row_source: str | None, mid: str) -> str:
    """A module's own text for a definition, with what the other modules added to the one in force put back on: an
    upgrade of the owner never drops another module's fields, columns or steps."""
    if not row_source:
        return own
    held = with_marked(row_source)
    others = [m for m in added_by(held) if m != mid]
    if not others:
        return own
    data = remarks.raw(own)
    for other in others:
        _merge(data, fragment_of(held, other), other)
    return remarks.dumps(data)


def keep_module_additions(source: str, in_force: str | None) -> tuple[str, list[str]]:
    """An organization's proposed text, with what modules added to the version in force put back on it.

    The organization owns only its own text: a proposal may leave the modules' marks out (their additions are re-applied) or
    carry the additions exactly as they are in force; one that adds, changes or removes them, or that defines in its own text
    a field (signature, column, widget) a module added, is refused. Returns (the text to propose, problems)."""
    from . import schema
    try:
        sent = with_marked(source)
    except remarks.TextError:
        return source, []   # not a definition: the check that reads it says so
    have = with_marked(in_force) if in_force else {}
    held = {m: fragment_of(have, m) for m in added_by(have)}
    problems = []
    for mid in added_by(sent):
        if mid not in held:
            problems.append(f"the {mid} module: the text carries additions marked as the {mid} module's, which the "
                            f"version in force does not have; only the module adds them (install or upgrade it)")
        elif fragment_of(sent, mid) != held[mid]:
            problems.append(f"the {mid} module: what it added cannot be changed here; it changes with the module "
                            f"(upgrade it), and the organization's own fields go outside its marked tables")
    if added_by(sent):
        for mid in held:
            if mid not in added_by(sent):
                problems.append(f"the {mid} module: the text leaves out what the {mid} module added; a module's "
                                f"additions go only when the module is removed")
    own = _strip(sent, None)[0]
    mine = schema.added_names(own)
    for mid, frag in held.items():
        for what, names in schema.added_names(frag).items():
            for nm in sorted(names & mine.get(what, set())):
                problems.append(f"{what} {nm}: added by the {mid} module, so the organization's text does not define it "
                                f"again (to change it, change the module)")
    if not held:
        return (remarks.dumps(own) if added_by(sent) else source), problems
    data = own
    for mid, frag in held.items():
        _merge(data, frag, mid)
    return remarks.dumps(data), problems


# ------------------------------------------------------------------------------------------------------- remarks
_IDENTITY = ("id", "name", "rel", "path", "meaning", "field", "state", "edge", "type", "key", "label")


def _identity(x) -> str | None:
    if isinstance(x, dict):
        for k in _IDENTITY:
            if isinstance(x.get(k), str):
                return f"{k}={x[k]}"
    return None


def carry_remarks(new, old):
    """``new`` (data) with the remarks of ``old`` put back where the same table stands in both: a table of a list is the
    same when its ``id`` (or its ``name``, ``rel``, ``path``... whichever it has) is. A remark ``new`` has stays; one of a
    table that is no longer there goes with it. For what rebuilds a definition from something that has no remarks (a
    diagram, a form, an agent's text). Returns new data; neither argument is changed."""
    if isinstance(new, dict) and isinstance(old, dict):
        out = {}
        if remarks.REMARK not in new and isinstance(old.get(remarks.REMARK), str):
            out[remarks.REMARK] = old[remarks.REMARK]
        for k, v in new.items():
            out[k] = carry_remarks(v, old.get(k)) if k in old else v
        return out
    if isinstance(new, list) and isinstance(old, list):
        olds: dict[str, object] = {}
        for x in old:
            ident = _identity(x)
            if ident is not None:
                olds[ident] = x if ident not in olds else None   # two of one identity: ambiguous, so none
        return [carry_remarks(x, olds.get(_identity(x))) if _identity(x) and olds.get(_identity(x)) is not None else x
                for x in new]
    return new


def same_text(a: str, b: str) -> bool:
    """The two texts say the same, remarks too (and what modules added to either): only layout and format differ."""
    try:
        return with_marked(a) == with_marked(b)
    except remarks.TextError:
        return (a or "").strip() == (b or "").strip()


def remarks_only(a: str, b: str) -> bool:
    """The two texts differ, and only in remarks, layout or format: what means the same as it did needs no approval."""
    return a != b and remarks.same_meaning(a, b)
