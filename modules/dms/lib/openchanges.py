"""The tracked changes still open in an office file, and whose they are (issue #491).

An agent edits a document live as tracked changes (``coedit.py``), and a person accepts or rejects each. What is approved is not
a text with an agent's changes undecided in it: the gate ``dms-agent-changes-settled`` (:func:`settled`) keeps a record from a way
out while one is open, and :func:`panel` shows on the record's page how many are, and whose. A person's own are counted and shown,
and hold nothing back.

**Whose a change is.** A file keeps the name its author went by, not who they are here. Collabora writes the name Nova gives it
(``Wopi.check_file_info``), and an agent's name does not change once it is added, so a change is an agent's when its author has the name
of an agent here, switched off or not. A person of the same name counts as the agent: that asks for one look too many, never
one too few. An author who is nobody here (a reviewer's own Word) is a person.

**What is read.** A Word file marks a change where it is (``w:ins``, ``w:del``, a move, a cell, a change of format), one by one for
each run of text: those of one kind, author and moment with nothing unchanged between them are one change. An OpenDocument text
lists its changes, one entry each. Collabora also writes an insertion with nothing in it where a comment is put while changes are
tracked: a comment is no change of the words, and it is not counted. A workbook and a presentation have none an agent made: a cell an
agent sets carries a comment (``coedit.py``, Workbooks).

A file is untrusted, and is read with the limits of ``filecomments``. One that cannot be read (damaged, locked with a password, too
large) holds a record back only if an agent has written in it here: nothing else says that a change of an agent may be in it."""

# ruff: noqa: F821 - ``lib`` is this module's own code, put here when it is loaded
import io
import re
import zipfile
from collections import Counter

from nova.integrations.convert import extension
from nova import filecomments, schema, visibility

WORD = ("docx", "docm", "dotx", "dotm")
ODF = ("odt", "ott")
# where a Word file's words are (its comments are not among them), and an OpenDocument text's
_WORD_PARTS = re.compile(r"word/(?:document|header|footer|footnotes|endnotes)\d*\.xml")
_ODF_PARTS = re.compile(r"(?:content|styles)\.xml")
_AROUND = {"ins", "del", "moveFrom", "moveTo"}   # what is changed is inside it
_NO_WORDS = {"rPr", "commentReference", "annotationRef"}   # in a run that puts nothing in the text
_MARKS = {"span", "a", "annotation", "annotation-end", "bookmark", "bookmark-start", "bookmark-end", "change", "change-start", "change-end"}
_CHANGE = re.compile(r"ins|del|moveFrom|moveTo|cellIns|cellDel|cellMerge|\w+PrChange")
MOST_KEPT = 1000   # files whose answer is kept: a file's name is the digest of its bytes, so it never says anything else

_kept: dict[tuple, tuple | None] = {}


def _name(tag) -> tuple[str, str]:
    """An element's or attribute's ``(namespace, name)``."""
    space, _, name = str(tag).rpartition("}")
    return space.lstrip("{"), name


def _said(el, what: str) -> str:
    """The attribute of that name, whichever of Word's two namespaces the file is written in."""
    return next((v for k, v in el.attrib.items() if _name(k)[1] == what), "")


def _holds_nothing(el) -> bool:
    """Whether what a Word file marks as changed around ``el``'s runs is only the place of a comment."""
    return len(el) > 0 and not any(_name(x.tag)[1] not in _NO_WORDS for r in el.iter() if _name(r.tag)[1] == "r" for x in r)


def _word(root) -> list[str]:
    out, here, fmt, inside, aside = [], set(), None, 0, 0
    for kind, el in filecomments._walk(root):
        if kind == "text":
            continue
        space, name = _name(el.tag)
        step = 1 if kind == "start" else -1
        if name == "Fallback":   # the same words again, for a program that cannot show the first
            aside += step
        if aside or "wordprocessingml" not in space:
            continue
        if _CHANGE.fullmatch(name):
            inside += step if name in _AROUND else 0
            if step == 1 and not (name in _AROUND and _holds_nothing(el)):
                this = (name, _said(el, "author"), _said(el, "date"))
                if this not in here:
                    out.append(this[1])
                here.add(this)
                fmt = this if name == "rPrChange" else fmt
        elif step == 1 and name == "r":
            fmt = None
        elif step == 1 and name == "t" and el.text and not inside:   # words nobody has changed: the changes before them are over
            here = {fmt} if fmt else set()
    return out


def _odf_nothing(root) -> set[str]:
    """The ids of the insertions between whose two marks in the text there is nothing, or only a comment."""
    now, seen, full, aside = set(), set(), set(), 0
    for kind, el in filecomments._walk(root):
        name = "" if kind == "text" else _name(el.tag)[1]
        if name == "annotation":
            aside += 1 if kind == "start" else -1
        elif aside:
            continue
        elif kind == "start" and name in ("change-start", "change-end"):
            (now.add if name == "change-start" else now.discard)(_said(el, "change-id"))
            seen |= now
        elif el if kind == "text" else kind == "start" and name not in _MARKS:
            full |= now
    return seen - full


def _odf(root) -> list[str]:
    out, nothing = [], _odf_nothing(root)
    for region in (el for el in root.iter() if _name(el.tag)[1] == "changed-region" and _said(el, "id") not in nothing):
        for info in (i for change in region for i in change if _name(i.tag)[1] == "change-info"):   # not an annotation in deleted words
            out.append(next((el.text or "" for el in info if _name(el.tag)[1] == "creator"), ""))
    return out


def changes_in(data: bytes, ext: str) -> list[str] | None:
    """The author of each tracked change still open in a file, as the file names them; [] for a kind of file that has none, None
    for one that cannot be read."""
    ext = (ext or "").lower()
    if ext not in WORD + ODF:
        return []
    wanted, read, main = (_WORD_PARTS, _word, "word/document.xml") if ext in WORD else (_ODF_PARTS, _odf, "content.xml")
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            names = [i.filename for i in zf.infolist()]
            if main not in names or len(names) > filecomments.MAX_PARTS:
                return None
            parts, out = filecomments._Inflate(zf), []
            for n in dict.fromkeys(n for n in names if wanted.fullmatch(n)):
                root = parts.xml(n)
                if root is None:
                    return None
                out += read(root)
            return out
    except (zipfile.BadZipFile, OSError, ValueError, RuntimeError, NotImplementedError):
        return None


# ------------------------------------------------------------------------------------------------------- a record's files
def _of(hub, blob: str, ext: str) -> tuple | None:
    if (blob, ext) not in _kept:
        got = hub.db.get_file(blob)
        found = changes_in(got[0], ext) if got else None
        if len(_kept) >= MOST_KEPT:
            _kept.clear()
        _kept[(blob, ext)] = None if found is None else tuple(found)
    return _kept[(blob, ext)]


def _typed_now(hub, ref: str, field: str, blob: str) -> str:
    """The file as the editor has saved it since: a move makes that the record's version before anything else, so it is what
    the move is judged by."""
    host = getattr(hub, "editor", None)
    sess = host.db.find_one({"ref": ref, "field": field, "base": blob, "in_force": {"$ne": True}}) if host else None
    return (sess or {}).get("working") or blob


def in_files(hub, ref: str, rec: dict, *, now: bool = False) -> tuple[Counter, bool]:
    """The open changes of a record's own files, counted by author, and whether a file could not be read. ``now``: with what an
    open editor has saved and no version holds yet."""
    rt = hub.record_type_for_reading(ref.split("/", 1)[0])
    out, unread = Counter(), False
    for f in (rt.fields if rt is not None else ()):
        if f["type"] != "attachment":
            continue
        for a in (x for got in schema.get(rec, f["path"]) for x in (got if isinstance(got, list) else [got])):
            if not isinstance(a, dict) or not a.get("blob"):
                continue
            ext = extension(a.get("name") or "", a.get("contentType") or "").lower()
            if ext in WORD + ODF:
                found = _of(hub, _typed_now(hub, ref, f["name"], a["blob"]) if now else a["blob"], ext)
                unread = unread or found is None
                out.update(" ".join(who.split()) for who in found or ())
    return out, unread


def _agents(hub) -> dict[str, str]:
    """The agents here, switched off or not: ``{id: name}``."""
    return {m["id"]: " ".join(m["name"].split()) for m in hub.db.members.find({"kind": "agent"}, fields=["id", "name"])}


def _wrote_here(hub, ref: str, agents: dict) -> bool:
    rtype, _, rid = ref.partition("/")
    return any(set(agents) & {v.get("actor"), *(v.get("authors") or [])}
               for v in hub.db.record_versions.find({"type": rtype, "id": rid}, fields=["actor", "authors"]))


def settled(record: dict, settings: dict, hub, ref: str, reader: dict | None = None):
    """``GATES["dms.agent-changes-settled"]``: True when no change an agent made is open in the record's files, or in those of the
    documents a package holds; else how many are, and what has to be done, in words for ``reader``, who moves it. A document that a limit
    keeps from them holds the package too, and is said, with no number, only when nothing else does (``visibility.unsaid``)."""
    agents, total, held, unread, apart = _agents(hub), 0, 0, False, False
    below = [(r, hub.records.read(*r.split("/", 1)) or {}) for r in hub.package_contents(ref)]
    unsaid = visibility.unsaid(hub, reader, [r for r, _ in below], ref)
    for r, rec in [(ref, record), *below]:
        found, not_read = in_files(hub, r, rec, now=True)
        n = sum(found[name] for name in set(agents.values()))
        if r in unsaid:
            apart = apart or bool(n) or not_read and _wrote_here(hub, r, agents)
            continue
        total, held = total + n, held + bool(n)
        unread = unread or not_read and _wrote_here(hub, r, agents)
    where = "its file" if not below else "one of its documents" if held == 1 else f"{held} of its documents"
    if total == 1:
        return f"a tracked change an agent made is still open in {where}: a person has to accept or reject it first"
    if total:
        return f"{total} tracked changes an agent made are still open in {where}: a person has to accept or reject each of them first"
    if unread:
        return (f"{'a file in it' if below else 'its file'} cannot be read here, and an agent has written in it: Nova cannot tell whether a "
                f"change the agent made is still open")
    if apart:
        return f"changes an agent made are not all settled in {lib.package_fields.UNNAMED}: a person has to accept or reject them first"   # noqa: F821
    return True


GATES = {"dms.agent-changes-settled": settled}


# ------------------------------------------------------------------------------------------------------- the record's page
def _changes(n: int) -> str:
    return f"{n} change{'' if n == 1 else 's'}"


def panel(hub, member, ref: str, rec: dict) -> dict | None:
    """The card of a record's page that says how many tracked changes are open in its file and whose, an agent's first; of a
    package, in which of its documents. None when there are none."""
    mine, reach, below = in_files(hub, ref, rec)[0], hub.reach(member), []
    for r in hub.package_contents(ref):
        if hub.kept_from(member, r, reach=reach) or not hub.may(member, "view", r, reach=reach):
            continue
        doc = hub.redact_all(member, [hub.records.read(*r.split("/", 1)) or {}])[0]
        if found := in_files(hub, r, doc)[0]:
            below.append((r, doc, found))
    if not mine and not below:
        return None
    names = set(_agents(hub).values())
    lines = [f"{who or 'Someone the file does not name'}: {_changes(n)}"
             for who, n in sorted(mine.items(), key=lambda x: (x[0] not in names, -x[1], x[0]))]
    rows, agents = [], sum(mine[x] for x in names)
    for r, doc, found in below:
        n = sum(found[x] for x in names)
        people, agents = sum(found.values()) - n, agents + n
        rows.append({"ref": r, "text": f"{hub.key_of(r) or ''} {doc.get('title') or ''}".strip(),
                     "detail": ", ".join([f"{_changes(n)} by an agent"] * bool(n) + [f"{_changes(people)} by people"] * bool(people))})
    return {"title": "Open tracked changes", "lines": lines, "rows": rows, "note": "Each is accepted or rejected in the document itself.",
            "tags": [{"text": "An agent's are open", "tone": "attention"}] if agents else []}


PANELS = {"dms.open-changes": {"of": schema.ROOT, "show": panel}}
