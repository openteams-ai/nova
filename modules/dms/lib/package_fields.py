"""Every field of a document package filled (dms 26): what each document in a package still has to fill, filling it from a
map of values, the mark a field nobody could answer holds, and the check that holds a package back until every field is
filled.

A field is a Word document's fill-in field (a content control with a tag, of a kind whose words are written) or a workbook's
``fill_`` name. It is unfilled while it is empty, still shows the template's guidance (its placeholder), or holds
:data:`MARK` (``{REQUIRES INPUT}``, written in red where a person or a model gave no value). A package whose
``every_field_required`` is set is not sent for review, approved or released while any document in it has an unfilled field:
the refusal names each document by its key and title and each field by its title. A package without it keeps the warning of
dms 22 (the provider dms-still-to-fill). Standard library only."""

import hashlib
import json
import zipfile
from html import unescape

from nova import schema

DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
MARK = "{REQUIRES INPUT}"
HOW = {"empty": "empty", "guidance": "still shows the template's guidance", "marked": f"marked {MARK}"}


def _ext(att: dict) -> str:
    return lib.templates._ext(att)   # noqa: F821 - lib/templates.py


def _word_parts(zf) -> list[str]:
    """The parts of a Word document that hold its words: the document, then its headers and footers."""
    flat = lib.office_flip   # noqa: F821
    main = flat.main_part(zf, "word/document.xml")
    out = [main]
    for kind, part in flat.rels(zf, main).values():
        if kind.endswith(("/header", "/footer")) and part not in out:
            out.append(part)
    return out


GUIDANCE_CHARS = 400   # characters of one field's guidance a chunk carries: a longer one is cut at a word, ending in an ellipsis


def trimmed(words, limit: int = GUIDANCE_CHARS) -> str:
    """``words`` on one line, at most ``limit`` characters: a longer text is cut at the last whole word that fits and ends in an
    ellipsis (a cut that would leave no word is made mid-word)."""
    text = " ".join(str(words or "").split())
    if len(text) <= limit:
        return text
    cut = text[:max(limit - 1, 0)]
    if text[len(cut)] != " " and " " in cut:
        cut = cut[:cut.rindex(" ")]
    return cut.rstrip() + "…"


def file_fields(data: bytes, ext: str, context: bool = False, guidance: bool = False) -> list[dict] | None:
    """Each field of a Word document (``docx``) or a workbook (``xlsx``) once, in order: ``{key, title, state}``, ``key``
    the tag (or the ``fill_`` name without ``fill_``), ``state`` filled, empty, guidance or marked (a field that is in more
    than one place is unfilled when any of them is). With ``context``, each also has ``context``: the words around its first
    place (a Word field's label or the paragraph above it; the label cell beside a workbook name, else the one above it).
    With ``guidance``, each whose guidance can be read also has ``guidance``: the words it shows while unfilled, on one line
    and at most :data:`GUIDANCE_CHARS` characters (see :func:`trimmed`). A Word field's guidance is its placeholder, which is
    in the file only while the field shows it (state ``guidance``): once a field is empty, holds an answer or is marked, the
    placeholder is gone from the file and the key is left out. A workbook name's guidance is the input message of the data
    validation over its cells, so it is read in any state, when the cells have one. None when the file is neither, or cannot be
    read."""
    flat = lib.office_flip   # noqa: F821
    rank = {"filled": 0, "empty": 1, "marked": 2, "guidance": 3}
    out: dict[str, dict] = {}
    try:
        if ext == "docx":
            wc = lib.word_controls   # noqa: F821
            zf = flat.open_zip(data)
            for part in _word_parts(zf):
                xml = flat.xml_text(zf, part) or ""
                for c in wc.scan(xml):
                    if wc.is_field(c):
                        if c.tag not in out:
                            out[c.tag] = {"key": c.tag, "title": (c.alias or c.tag).strip(), "state": "filled",
                                          **({"context": wc.context_before(xml, c)} if context else {})}
                        got = out[c.tag]
                        st = wc.state(c)
                        if rank[st] > rank[got["state"]]:
                            got["state"] = st
                        if guidance and st == "guidance" and "guidance" not in got and (words := trimmed(unescape(c.shown))):
                            got["guidance"] = words
        elif ext == "xlsx":
            for fd, st in lib.xlsx_fill.field_states(data):   # noqa: F821
                out.setdefault(fd.alias, {"key": fd.alias, "title": fd.title, "state": st,
                                          **({"context": fd.labels.get("left") or fd.labels.get("above") or ""} if context else {}),
                                          **({"guidance": words} if guidance and (words := trimmed(fd.guidance)) else {})})
        else:
            return None
    except (flat.OfficeError, zipfile.BadZipFile, OSError, ValueError, KeyError):
        return None
    return list(out.values())


def _file(hub, doc: dict) -> tuple[bytes, str] | None:
    att = doc.get("file") if isinstance(doc.get("file"), dict) else None
    if not att or not att.get("blob"):
        return None
    ext = _ext(att)
    if ext not in ("docx", "xlsx"):
        return None
    got = hub.db.get_file(att["blob"])
    return (got[0], ext) if got is not None else None


def document_fields(hub, doc: dict) -> list[dict] | None:
    """:func:`file_fields` of a Document's own file; None when it has no Word document or workbook that can be read."""
    got = _file(hub, doc)
    return file_fields(*got) if got else None


def has_unfilled(hub, doc: dict) -> bool:
    """Whether a Document's own file (Word or workbook) has a field still to fill, read from the file itself: what a person
    attached after the document was made says so though its ``to_fill`` flag was never set."""
    return any(f["state"] != "filled" for f in document_fields(hub, doc) or [])


def package_documents(hub, pkg: str) -> list[tuple[str, dict]]:
    """The documents a package holds, nearest first: ``(ref, record)``."""
    refs = [r for r in hub.package_contents(pkg) if hub.is_a(r.split("/", 1)[0], "Document")]
    return [(r, d) for r in refs if (d := hub.records.read(*r.split("/", 1))) is not None]


def still_to_fill(hub, pkg: str) -> list[tuple[str, dict, list[dict]]]:
    """Each document in the package with a field still to fill, and those fields: ``(ref, record, [field])``."""
    out = []
    for ref, doc in package_documents(hub, pkg):
        left = [f for f in document_fields(hub, doc) or [] if f["state"] != "filled"]
        if left:
            out.append((ref, doc, left))
    return out


def _named(hub, ref: str, doc: dict) -> str:
    key, title = hub.key_of(ref), hub.short_title(doc)
    return f"{key} {title}" if key and key not in title else (title or key or ref)


LISTED = 12   # unfilled fields a refusal names, one by one: past this it says how many more there are


def _joined(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def refusal(hub, pkg: str, left: list, listed: int = LISTED) -> str:
    """Why a package whose every field is required does not go on, as one sentence and a list: how many fields in how many
    documents are not filled in, then each document by its key and title with its unfilled fields by title (and how each is
    unfilled), one document after another. A list past ``listed`` fields ends "and N more", never cut mid-word."""
    name = hub.key_of(pkg) or hub.short_title(hub.records.read(*pkg.split("/", 1)) or {}) or pkg
    n = sum(len(fields) for _, _, fields in left)
    room, parts = listed, []
    for ref, doc, fields in left:
        shown = fields[:max(room, 0)]
        room -= len(shown)
        if shown:
            parts.append(_joined([f"{f['title']} ({HOW[f['state']]})" for f in shown]) + f" in {_named(hub, ref, doc)}")
    more = n - (listed - max(room, 0))
    docs = "; ".join(parts) + (f"; and {more} more field{'' if more == 1 else 's'}" if more > 0 else "")
    return (f"Every field of every document in {name} must be filled before it goes on, and {n} field"
            f"{'' if n == 1 else 's'} in {len(left)} document{'' if len(left) == 1 else 's'} {'is' if n == 1 else 'are'} "
            f"not filled in: {docs}. Write them in the office editor (Edit), or with Fill in its fields on each document's "
            f"page, then try again.")


def check_package_filled(record: dict, hub, record_type=None) -> list[str]:
    """dms.package-filled, on the moves that send a package for review, approve it and release it: a package that says every
    field is required (``every_field_required``) goes on only once no document in it has a field that is empty, still
    shows the template's guidance, or holds :data:`MARK`. One that does not say so is not asked (dms-still-to-fill warns)."""
    if not record.get("every_field_required") or not record.get("id"):
        return []
    rtype = getattr(record_type, "id", None) or record.get("resourceType") or "DocumentPackage"
    pkg = f"{rtype}/{record['id']}"
    left = still_to_fill(hub, pkg)
    if not left:
        return []
    return [schema.Sentence(refusal(hub, pkg, left))]


# ------------------------------------------------------------------------------------------------------------- filling
def _sheet_values(data: bytes, values: dict, states: list) -> tuple[dict, list[str]]:
    """The values a workbook can take, of those given for its unfilled fields (by the name without ``fill_``, or the full
    name; a value of the wrong kind is left out), and the fields still unfilled after."""
    xf = lib.xlsx_fill   # noqa: F821
    folded = {str(k).casefold(): v for k, v in (values or {}).items()}
    book = xf.Book(lib.office_flip.template_to_document(data, "xltx")[0])   # noqa: F821
    good, left = {}, []
    for f in states:
        if f["state"] == "filled":
            continue
        v = folded.get(f["key"].casefold(), folded.get(f"fill_{f['key']}".casefold()))
        if v not in (None, "", []) and v != MARK:
            try:
                xf.plan(book, {f["key"]: v})
                good[f["key"]] = v
                continue
            except ValueError:
                pass
        left.append(f["key"])
    return good, left


def _chosen(mark, key: str) -> bool:
    """Whether ``mark`` (True, or a set of tags) says the field ``key`` is marked when it is left unfilled (a workbook's
    name may be given with or without ``fill_``)."""
    if isinstance(mark, (set, frozenset, list, tuple)):
        wanted = {str(t).casefold() for t in mark}
        return key.casefold() in wanted or f"fill_{key}".casefold() in wanted
    return bool(mark)


def fill_file(data: bytes, ext: str, values: dict, mark=False) -> tuple[bytes, list[str], list[str]]:
    """``(file, filled, marked)``: the Word document or workbook with each unfilled field given a value in ``values`` (by tag,
    or by the ``fill_`` name) holding it, and, with ``mark``, each one still unfilled holding :data:`MARK` in red. ``mark``
    is True (every field left unfilled) or a set of tags (only those of them that are left unfilled after the write). What a
    field already holds is never written over. ``filled`` and ``marked`` are field keys."""
    flat = lib.office_flip   # noqa: F821
    if ext == "docx":
        wc = lib.word_controls   # noqa: F821
        zf = flat.open_zip(data)
        replace, filled, marked = {}, [], []
        for part in _word_parts(zf):
            xml = flat.xml_text(zf, part) or ""
            new, f, m = wc.write_fields(xml, values, mark=mark)
            if new != xml:
                replace[part] = new.encode("utf-8")
            filled += f
            marked += m
        out = flat.rewrite(data, replace) if replace else data
        return out, list(dict.fromkeys(filled)), [k for k in dict.fromkeys(marked) if k not in filled]
    if ext == "xlsx":
        states = file_fields(data, "xlsx") or []
        good, left = _sheet_values(data, values, states)
        marks = [k for k in left if _chosen(mark, k) and next(f["state"] for f in states if f["key"] == k) != "marked"]
        if not good and not marks:
            return data, [], []
        return lib.xlsx_fill.fill(data, good, mark=marks), list(good), marks   # noqa: F821
    return data, [], []


def _digest(words) -> str:
    return hashlib.sha1(" ".join(str(words or "").split()).encode("utf-8")).hexdigest()[:12]


def _prefilled_lines(doc: dict) -> dict[str, tuple[str, str]]:
    """``prefilled`` as ``{key: (source, digest)}``: a line is ``key<TAB>source`` and, for a Word field, ``<TAB>digest`` of the
    words Nova wrote (a line from before has none)."""
    out = {}
    for line in str((doc or {}).get("prefilled") or "").splitlines():
        key, _, rest = line.partition("\t")
        src, _, digest = rest.partition("\t")
        if key.strip():
            out[key.strip()] = (src.strip(), digest.strip())
    return out


def _prefilled_text(held: dict[str, tuple[str, str]]) -> str:
    return "\n".join(f"{k}\t{src}" + (f"\t{dg}" if dg else "") for k, (src, dg) in held.items())


def prefilled_of(doc: dict) -> dict[str, str]:
    """The fields Nova filled when the document was made, by key, each with where its words came from (``prefilled``: a line
    ``key<TAB>source`` for each)."""
    return {k: src for k, (src, _) in _prefilled_lines(doc).items()}


def still_prefilled(doc: dict, data: bytes) -> dict[str, str]:
    """:func:`prefilled_of`, less the fields a person has changed since Nova filled them (a Word field holding other words than
    the ones Nova wrote, by the digest kept with the line): the fill-in form says "Filled from ..." only of what is still
    Nova's. A line with no digest (from before, or a workbook's) is kept."""
    now = lib.templates._held_words(data)   # noqa: F821
    return {k: src for k, (src, dg) in _prefilled_lines(doc).items() if not dg or _digest(now.get(k)) == dg}


def unmark_written(doc: dict, data: bytes, values: dict) -> str | None:
    """``prefilled`` once a person has written ``values`` (a fill-in, by tag): each field they gave words different from what the
    field held (what Nova filled) loses its mark. None when no mark is lost."""
    held = _prefilled_lines(doc)
    now = lib.templates._held_words(data)   # noqa: F821
    lost = [k for k in held if k in values and " ".join(str(values[k] or "").split())
            and " ".join(str(values[k]).split()) != now.get(k)]
    if not lost:
        return None
    return _prefilled_text({k: v for k, v in held.items() if k not in lost})


def fill_document(hub, actor: dict, ref: str, doc: dict, values: dict, mark=False, run_id=None,
                  said: str = "Filled", source: str = "") -> dict | None:
    """Fill a draft Document's own file (:func:`fill_file`), keep the new file as a new version of it, and say on it what was
    filled and what is marked, by field title. ``to_fill`` says whether any field is still unfilled. None when the document
    is not a draft, has no Word document or workbook, or nothing changed. ``mark``: True, or a set of tags (see :func:`fill_file`)."""
    if doc.get("status") != "draft":
        return None
    got = _file(hub, doc)
    if got is None:
        return None
    data, ext = got
    before = {f["key"]: f for f in file_fields(data, ext) or []}
    made, filled, marked = fill_file(data, ext, values, mark=mark)
    if made == data:
        return None
    att = doc["file"]
    new = hub.add_file(actor, "Document", made, att.get("name") or f"{hub.short_title(doc)}.{ext}",
                       DOCX if ext == "docx" else XLSX)
    left = [f for f in file_fields(made, ext) or [] if f["state"] != "filled"]

    def titles(keys) -> str:
        return ", ".join(before[k]["title"] if k in before else k for k in keys)
    words = []
    if filled:
        words.append(f"{said}: {titles(filled)}.")
    if marked:
        words.append(f"Marked {MARK} in red, for a person to write: {titles(marked)}.")
    more = {}
    if source and filled:   # where the words Nova wrote came from, for the form that asks for the rest
        held = _prefilled_lines(doc)
        written = lib.templates._held_words(made) if ext == "docx" else {}   # noqa: F821 - what Nova wrote, to tell a person's change
        held.update({k: (source, _digest(written[k]) if k in written else "") for k in filled})
        more = {"prefilled": _prefilled_text(held)}
    hub.update_record(actor, ref, {"file": new, "to_fill": bool(left), **more}, run_id=run_id, comment=" ".join(words))
    return {"reference": ref, "filled": [before[k]["title"] if k in before else k for k in filled],
            "marked": [before[k]["title"] if k in before else k for k in marked], "left": len(left)}


def fill_package(hub, actor: dict, pkg: str, values: dict, mark=False, run_id=None,
                 said: str = "Filled", source: str = "") -> dict:
    """Fill every draft document in the package from ``values`` (one map for all of them, by tag or ``fill_`` name), each as
    :func:`fill_document`. ``{documents: [what each said], filled: n, marked: n}``."""
    done = []
    for ref, doc in package_documents(hub, pkg):
        got = fill_document(hub, actor, ref, doc, values, mark=mark, run_id=run_id, said=said, source=source)
        if got:
            done.append({**got, "key": hub.key_of(ref) or ref, "title": hub.short_title(doc)})
    return {"documents": done, "filled": sum(len(d["filled"]) for d in done),
            "marked": sum(len(d["marked"]) for d in done)}


def unfilled_fields(hub, pkg: str) -> list[dict]:
    """What a person or a model is asked to fill in a package: each draft document with a field still to fill, by its key
    and title, with each such field's key, title and state."""
    return [{"document": hub.key_of(ref) or ref, "title": hub.short_title(doc),
             "fields": [{"key": f["key"], "title": f["title"], "state": f["state"]} for f in fields]}
            for ref, doc, fields in still_to_fill(hub, pkg) if doc.get("status") == "draft"]


# ------------------------------------------------------------------------------------------------------------- a chunk at a time
CHUNK_FIELDS = 30        # fields in one chunk
CHUNK_CHARS = 24000      # characters of titles, context and guidance in one chunk
DIGEST_CHARS = 12000     # characters of the digest of what is filled
DIGEST_VALUE = 300       # characters of one value in the digest


def next_to_fill(hub, pkg: str, limit: int = CHUNK_FIELDS, max_chars: int = CHUNK_CHARS) -> dict | None:
    """The next chunk of a package to fill, for a person or a model that fills a long package a piece at a time; None when no
    field is left to fill. It comes from the first draft document of the package, in the order the package holds them, that
    has a field which is empty or still shows the template's guidance (a marked field is passed over, so each pass leaves
    fewer): its first fields, at most ``limit`` of them, while their titles, context and guidance total at most ``max_chars``
    (one field is always given). ``{document, key, title, fields: [{key, title, state, context, guidance}], left,
    documents_left}``; ``context`` is the words around the field in the document; ``guidance`` is the text the field shows
    while unfilled, its placeholder (at most :data:`GUIDANCE_CHARS` characters, on one line), and is left out of a field that
    shows none, such as one that is empty (see :func:`file_fields`); ``left`` the fields to fill in the whole package and
    ``documents_left`` the documents that have any."""
    chunk, left, documents = None, 0, 0
    for ref, doc in package_documents(hub, pkg):
        if doc.get("status") != "draft":
            continue
        got = _file(hub, doc)
        todo = [f for f in (file_fields(*got, context=True, guidance=True) if got else None) or [] if f["state"] in ("empty", "guidance")]
        if not todo:
            continue
        left += len(todo)
        documents += 1
        if chunk is None:
            fields, used = [], 0
            for f in todo:
                used += len(f["title"]) + len(f.get("context") or "") + len(f.get("guidance") or "")
                if fields and (len(fields) >= limit or used > max_chars):
                    break
                fields.append({"key": f["key"], "title": f["title"], "state": f["state"], "context": f.get("context") or "",
                               **({"guidance": f["guidance"]} if f.get("guidance") else {})})
            chunk = {"document": ref, "key": hub.key_of(ref) or ref, "title": hub.short_title(doc), "fields": fields}
    if chunk is None:
        return None
    return {**chunk, "left": left, "documents_left": documents}


def _held(data: bytes, ext: str) -> dict[str, str]:
    """What each field of a Word document or workbook holds now, by key: only what has words of its own."""
    if ext == "docx":
        return lib.templates._held_words(data)   # noqa: F821
    return lib.xlsx_fill.field_words(data)   # noqa: F821


def package_digest(hub, pkg: str, cap: int = DIGEST_CHARS) -> str:
    """What the documents of a package say so far, so that what is written next agrees with it: for each document that holds a
    filled field, a line with its key and title, then a line ``tag: value`` for each (a long value is cut). A field that is
    empty, shows guidance or is marked is left out. Cut at ``cap`` characters, at the end of a line."""
    lines = []
    for ref, doc in package_documents(hub, pkg):
        got = _file(hub, doc)
        try:
            held = _held(*got) if got else {}
        except (OSError, ValueError, KeyError, zipfile.BadZipFile):
            held = {}
        if not held:
            continue
        lines.append(f"## {_named(hub, ref, doc)}")
        for key, words in held.items():
            words = " ".join(str(words).split())
            lines.append(f"{key}: {words[:DIGEST_VALUE]}{'…' if len(words) > DIGEST_VALUE else ''}")
    out = ""
    for line in lines:
        if len(out) + len(line) + (1 if out else 0) > cap:
            return out if out else line[:cap]
        out += ("\n" if out else "") + line
    return out


# ------------------------------------------------------------------------------------------------------------- actions
def _package(hub, run, params) -> str:
    ref = schema.ref_text(params.get("package")) or str(run.get("record") or "").strip()
    if "/" not in ref or not hub.is_a(ref.split("/", 1)[0], "DocumentPackage") or hub.records.read(*ref.split("/", 1)) is None:
        raise ValueError("Name the document package: DocumentPackage/<id>.")
    return ref


def _values(raw) -> dict:
    if isinstance(raw, str):
        try:
            raw = json.loads(raw) if raw.strip() else {}
        except ValueError:
            raise ValueError("values is a JSON object keyed by each field's tag (or fill_ name).") from None
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise ValueError("values is an object keyed by each field's tag (or fill_ name).")
    return {str(k): v for k, v in raw.items()}


def act_package_fields(engine, run, step, params, actor):
    """``dms.package-fields``: what is still to fill in a package (``package``, the run's record when not given): each draft
    document with a field still to fill, by its key and title, and each such field's key (its tag, or its ``fill_`` name
    without ``fill_``), title and state (empty, guidance, marked). ``next`` is true while a chunk is left to fill
    (:func:`next_to_fill`: a field that is empty or shows guidance; a marked one is not)."""
    hub = engine.hub
    pkg = _package(hub, run, params)
    docs = unfilled_fields(hub, pkg)
    n = sum(len(d["fields"]) for d in docs)
    return {"package": pkg, "documents": docs, "next": next_to_fill(hub, pkg) is not None,
            "summary": (f"{n} field(s) in {len(docs)} document(s) of {hub.key_of(pkg) or pkg} are still to fill."
                        if n else f"Every field of {hub.key_of(pkg) or pkg} is filled.")}


def act_fill_package(engine, run, step, params, actor):
    """``dms.fill-package``: fill the draft documents of a package (``package``, the run's record when not given) from
    ``values`` (one object for all of them, keyed by each field's tag or ``fill_`` name); with ``mark``, every field still
    unfilled after holds ``{REQUIRES INPUT}`` in red. What a field already holds is never written over. ``said`` leads what
    each document's history says was filled ("Filled by the review agent")."""
    hub = engine.hub
    pkg = _package(hub, run, params)
    got = fill_package(hub, actor, pkg, _values(params.get("values")), mark=params.get("mark") is True,
                       run_id=run.get("id"), said=str(params.get("said") or "Filled").strip()[:200] or "Filled")
    return {"package": pkg, **got,
            "summary": f"Filled {got['filled']} field(s) in {hub.key_of(pkg) or pkg}"
                       + (f"; {got['marked']} marked {MARK}." if got["marked"] else ".")}


ACTIONS = {"dms.package-fields": act_package_fields, "dms.fill-package": act_fill_package}
